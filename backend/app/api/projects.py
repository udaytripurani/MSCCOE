"""Project, milestone, dependency, progress & handover APIs (Section 12.1)."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.db.database import db_session, log_audit, new_id, row_to_dict, rows_to_dicts, to_decimal, utc_now_iso
from app.models.schemas import (
    DependencyCreate,
    HandoverCheckUpdate,
    MilestoneCreate,
    MilestoneUpdate,
    ProgressUpdateCreate,
    ProjectCreate,
    ProjectUpdate,
)
from app.services.validation import would_create_cycle

router = APIRouter(tags=["Projects"])


def _enrich_project(conn: sqlite3.Connection, proj: dict[str, Any]) -> dict[str, Any]:
    pid = proj["project_id"]
    ms_rows = conn.execute(
        "SELECT * FROM project_milestone WHERE project_id = ? ORDER BY code ASC", (pid,)
    ).fetchall()
    rem_ms_cost = 0.0
    total_phys = 0.0
    total_fin = 0.0
    for mr in ms_rows:
        if mr["status"] != "completed":
            cr = conn.execute(
                "SELECT COALESCE(SUM(estimated_remaining), 0) AS rem FROM milestone_cost WHERE milestone_id = ?",
                (mr["milestone_id"],),
            ).fetchone()
            rem_ms_cost += float(to_decimal(cr["rem"]))
        total_phys += float(to_decimal(mr["actual_progress"]))
        total_fin += float(to_decimal(mr["financial_progress"]))

    n_ms = len(ms_rows)
    completed_ms = sum(1 for m in ms_rows if m["status"] == "completed")
    req_rows = conn.execute(
        """SELECT hr.is_mandatory, COALESCE(hc.status, 'pending') AS status
           FROM handover_requirement hr
           LEFT JOIN handover_check hc ON hc.requirement_id = hr.requirement_id
           WHERE hr.project_id = ?""",
        (pid,),
    ).fetchall()
    mand_total = sum(1 for r in req_rows if r["is_mandatory"])
    mand_done = sum(1 for r in req_rows if r["is_mandatory"] and r["status"] in ("verified", "waived"))

    proj["remaining_milestone_cost"] = round(rem_ms_cost, 2)
    proj["total_cost_to_handover"] = round(
        rem_ms_cost + float(to_decimal(proj["general_site_cost"])) + float(to_decimal(proj["approval_overhead"])), 2
    )
    proj["milestone_count"] = n_ms
    proj["completed_milestones"] = completed_ms
    proj["physical_progress"] = round(total_phys / n_ms, 1) if n_ms else 0.0
    proj["financial_progress"] = round(total_fin / n_ms, 1) if n_ms else 0.0
    proj["handover_requirements_total"] = mand_total
    proj["handover_requirements_verified"] = mand_done
    proj["is_locked"] = bool(proj["is_locked"])
    proj["pause_allowed"] = bool(proj["pause_allowed"])
    return proj


@router.get("/projects")
def list_projects() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM project ORDER BY priority_rank ASC, project_code ASC").fetchall()
        return [_enrich_project(conn, dict(r)) for r in rows]


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate) -> dict[str, Any]:
    pid = new_id()
    now = utc_now_iso()
    try:
        with db_session() as conn:
            conn.execute(
                """INSERT INTO project (
                       project_id, project_code, name, location, status, target_handover_date,
                       priority_rank, is_locked, pause_allowed, interruption_cost,
                       general_site_cost, approval_overhead, delay_penalty_daily,
                       currency, owner_name, source_ref, last_verified_at, created_at, updated_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    pid, payload.project_code.upper(), payload.name, payload.location, payload.status,
                    payload.target_handover_date.isoformat() if payload.target_handover_date else None,
                    payload.priority_rank, 1 if payload.is_locked else 0, 1 if payload.pause_allowed else 0,
                    str(payload.interruption_cost), str(payload.general_site_cost),
                    str(payload.approval_overhead), str(payload.delay_penalty_daily),
                    payload.currency.upper(), payload.owner_name, payload.source_ref, now, now, now,
                ),
            )
            log_audit(conn, "project", pid, "create", new_value=payload.model_dump(mode="json"), actor_id="user")
            row = conn.execute("SELECT * FROM project WHERE project_id = ?", (pid,)).fetchone()
            return _enrich_project(conn, dict(row))
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=400, detail=f"Project creation failed: {exc}")


@router.get("/projects/{project_id}")
def get_project(project_id: str) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM project WHERE project_id = ? OR project_code = ?",
            (project_id, project_id.upper()),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Project not found.")
        proj = _enrich_project(conn, dict(row))
        pid = proj["project_id"]

        milestones = _get_project_milestones_internal(conn, pid)
        deps = rows_to_dicts(conn.execute(
            """SELECT d.*, pm.code AS predecessor_code, sm.code AS successor_code
               FROM milestone_dependency d
               JOIN project_milestone pm ON pm.milestone_id = d.predecessor_id
               JOIN project_milestone sm ON sm.milestone_id = d.successor_id
               WHERE pm.project_id = ?""",
            (pid,),
        ).fetchall())
        updates = rows_to_dicts(conn.execute(
            "SELECT * FROM progress_update WHERE project_id = ? ORDER BY reported_at DESC LIMIT 20",
            (pid,),
        ).fetchall())
        commitments = rows_to_dicts(conn.execute(
            "SELECT * FROM site_financial_commitment WHERE project_id = ?", (pid,)
        ).fetchall())
        handover = _get_handover_status_internal(conn, pid)

        proj["milestones"] = milestones
        proj["dependencies"] = deps
        proj["recent_progress_updates"] = updates
        proj["site_commitments"] = commitments
        proj["handover_status"] = handover
        return proj


@router.patch("/projects/{project_id}")
def update_project(project_id: str, payload: ProjectUpdate) -> dict[str, Any]:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields supplied for update.")
    try:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM project WHERE project_id = ? OR project_code = ?",
                (project_id, project_id.upper()),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Project not found.")
            old = dict(row)
            pid = old["project_id"]

            set_parts = []
            vals = []
            for k, v in updates.items():
                if k in ("is_locked", "pause_allowed"):
                    vals.append(1 if v else 0)
                elif k == "target_handover_date":
                    vals.append(v.isoformat() if v else None)
                else:
                    vals.append(str(v) if v is not None else None)
                set_parts.append(f"{k} = ?")
            set_parts.append("updated_at = ?")
            vals.append(utc_now_iso())
            vals.append(pid)

            conn.execute(f"UPDATE project SET {', '.join(set_parts)} WHERE project_id = ?", vals)
            log_audit(conn, "project", pid, "update", old_value=old, new_value=updates, actor_id="user")
            new_row = conn.execute("SELECT * FROM project WHERE project_id = ?", (pid,)).fetchone()
            return _enrich_project(conn, dict(new_row))
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _get_project_milestones_internal(conn: sqlite3.Connection, pid: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM project_milestone WHERE project_id = ? ORDER BY code ASC", (pid,)
    ).fetchall()
    out = []
    for r in rows:
        m = dict(r)
        mid = m["milestone_id"]
        c_row = conn.execute(
            "SELECT COALESCE(SUM(estimated_remaining), 0) AS rem, COALESCE(SUM(baseline_budget), 0) AS base, COALESCE(SUM(amount_paid), 0) AS paid FROM milestone_cost WHERE milestone_id = ?",
            (mid,),
        ).fetchone()
        res_rows = conn.execute(
            """SELECT mr.requirement_id, mr.resource_type_id, rt.name AS resource_name, rt.unit, mr.quantity
               FROM milestone_resource mr
               JOIN resource_type rt ON rt.resource_type_id = mr.resource_type_id
               WHERE mr.milestone_id = ?""",
            (mid,),
        ).fetchall()
        m["estimated_remaining_cost"] = float(to_decimal(c_row["rem"]))
        m["baseline_budget"] = float(to_decimal(c_row["base"]))
        m["amount_paid"] = float(to_decimal(c_row["paid"]))
        m["resources"] = [dict(rr) for rr in res_rows]
        m["is_mandatory"] = bool(m["is_mandatory"])
        m["is_verified"] = bool(m["is_verified"])
        out.append(m)
    return out


@router.get("/projects/{project_id}/milestones")
def list_milestones(project_id: str) -> list[dict[str, Any]]:
    with db_session() as conn:
        proj = conn.execute(
            "SELECT project_id FROM project WHERE project_id = ? OR project_code = ?",
            (project_id, project_id.upper()),
        ).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        return _get_project_milestones_internal(conn, proj["project_id"])


@router.post("/projects/{project_id}/milestones", status_code=status.HTTP_201_CREATED)
def create_milestone(project_id: str, payload: MilestoneCreate) -> dict[str, Any]:
    try:
        with db_session() as conn:
            proj = conn.execute(
                "SELECT project_id FROM project WHERE project_id = ? OR project_code = ?",
                (project_id, project_id.upper()),
            ).fetchone()
            if not proj:
                raise HTTPException(status_code=404, detail="Project not found.")
            pid = proj["project_id"]
            mid = new_id()
            rem_dur = payload.remaining_duration_days if payload.remaining_duration_days is not None else payload.duration_days
            conn.execute(
                """INSERT INTO project_milestone (
                       milestone_id, project_id, code, name, category, duration_days,
                       remaining_duration_days, is_mandatory, status, actual_progress,
                       financial_progress, fixed_start_cost, planned_start, actual_start,
                       actual_finish, locked_start_date, is_verified, source_ref, last_updated
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    mid, pid, payload.code.upper(), payload.name, payload.category,
                    payload.duration_days, rem_dur, 1 if payload.is_mandatory else 0,
                    payload.status, str(payload.actual_progress), str(payload.financial_progress),
                    str(payload.fixed_start_cost),
                    payload.planned_start.isoformat() if payload.planned_start else None,
                    payload.actual_start.isoformat() if payload.actual_start else None,
                    payload.actual_finish.isoformat() if payload.actual_finish else None,
                    payload.locked_start_date.isoformat() if payload.locked_start_date else None,
                    1 if payload.is_verified else 0, payload.source_ref, utc_now_iso(),
                ),
            )
            if payload.estimated_remaining_cost > 0:
                conn.execute(
                    """INSERT INTO milestone_cost (cost_id, milestone_id, cost_category, estimated_remaining, currency, last_updated)
                       VALUES (?, ?, ?, ?, 'INR', ?)""",
                    (new_id(), mid, payload.category, str(payload.estimated_remaining_cost), utc_now_iso()),
                )
            log_audit(conn, "project_milestone", mid, "create", new_value=payload.model_dump(mode="json"), actor_id="user")
            return row_to_dict(conn.execute("SELECT * FROM project_milestone WHERE milestone_id = ?", (mid,)).fetchone())
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=400, detail=f"Milestone creation failed: {exc}")


@router.patch("/milestones/{milestone_id}")
def update_milestone(milestone_id: str, payload: MilestoneUpdate) -> dict[str, Any]:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    try:
        with db_session() as conn:
            row = conn.execute("SELECT * FROM project_milestone WHERE milestone_id = ?", (milestone_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Milestone not found.")
            old = dict(row)

            est_cost = updates.pop("estimated_remaining_cost", None)
            if updates:
                set_parts = []
                vals = []
                for k, v in updates.items():
                    if k in ("is_mandatory", "is_verified"):
                        vals.append(1 if v else 0)
                    elif k in ("planned_start", "actual_start", "actual_finish", "locked_start_date"):
                        vals.append(v.isoformat() if v else None)
                    else:
                        vals.append(str(v) if v is not None else None)
                    set_parts.append(f"{k} = ?")
                set_parts.append("last_updated = ?")
                vals.append(utc_now_iso())
                vals.append(milestone_id)
                conn.execute(f"UPDATE project_milestone SET {', '.join(set_parts)} WHERE milestone_id = ?", vals)

            if est_cost is not None:
                existing_cost = conn.execute(
                    "SELECT cost_id FROM milestone_cost WHERE milestone_id = ? LIMIT 1", (milestone_id,)
                ).fetchone()
                if existing_cost:
                    conn.execute(
                        "UPDATE milestone_cost SET estimated_remaining = ?, last_updated = ? WHERE cost_id = ?",
                        (str(est_cost), utc_now_iso(), existing_cost["cost_id"]),
                    )
                else:
                    conn.execute(
                        "INSERT INTO milestone_cost (cost_id, milestone_id, cost_category, estimated_remaining, currency, last_updated) VALUES (?, ?, ?, ?, 'INR', ?)",
                        (new_id(), milestone_id, old["category"], str(est_cost), utc_now_iso()),
                    )

            log_audit(conn, "project_milestone", milestone_id, "update", old_value=old, new_value=payload.model_dump(exclude_unset=True, mode="json"), actor_id="user")
            return row_to_dict(conn.execute("SELECT * FROM project_milestone WHERE milestone_id = ?", (milestone_id,)).fetchone())
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/milestones/{successor_id}/dependencies", status_code=status.HTTP_201_CREATED)
def add_dependency(successor_id: str, payload: DependencyCreate) -> dict[str, Any]:
    with db_session() as conn:
        succ = conn.execute("SELECT * FROM project_milestone WHERE milestone_id = ?", (successor_id,)).fetchone()
        pred = conn.execute("SELECT * FROM project_milestone WHERE milestone_id = ?", (payload.predecessor_id,)).fetchone()
        if not succ or not pred:
            raise HTTPException(status_code=404, detail="Predecessor or successor milestone not found.")
        if succ["project_id"] != pred["project_id"]:
            raise HTTPException(status_code=400, detail="Dependency milestones must belong to the same project.")
        if would_create_cycle(conn, succ["project_id"], payload.predecessor_id, successor_id):
            raise HTTPException(status_code=400, detail="Adding this dependency creates a circular dependency cycle.")
        dep_id = new_id()
        try:
            conn.execute(
                """INSERT INTO milestone_dependency (dependency_id, predecessor_id, successor_id, dependency_type, lag_days)
                   VALUES (?, ?, ?, ?, ?)""",
                (dep_id, payload.predecessor_id, successor_id, payload.dependency_type, payload.lag_days),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        log_audit(conn, "milestone_dependency", dep_id, "create", new_value=payload.model_dump(mode="json"), actor_id="user")
        return row_to_dict(conn.execute("SELECT * FROM milestone_dependency WHERE dependency_id = ?", (dep_id,)).fetchone())


def _get_handover_status_internal(conn: sqlite3.Connection, pid: str) -> dict[str, Any]:
    rows = conn.execute(
        """SELECT hr.requirement_id, hr.requirement_type, hr.description, hr.is_mandatory,
                  hr.milestone_id, pm.code AS milestone_code, pm.status AS milestone_status,
                  hc.check_id, COALESCE(hc.status, 'pending') AS status,
                  hc.verified_by, hc.verified_at, hc.evidence_uri, hc.notes
           FROM handover_requirement hr
           LEFT JOIN project_milestone pm ON pm.milestone_id = hr.milestone_id
           LEFT JOIN handover_check hc ON hc.requirement_id = hr.requirement_id
           WHERE hr.project_id = ?
           ORDER BY hr.requirement_type, hr.description""",
        (pid,),
    ).fetchall()
    items = [dict(r) for r in rows]
    mandatory = [i for i in items if i["is_mandatory"]]
    pending_mand = [i for i in mandatory if i["status"] not in ("verified", "waived")]
    return {
        "project_id": pid,
        "ready_for_handover": len(pending_mand) == 0,
        "mandatory_total": len(mandatory),
        "mandatory_verified": len(mandatory) - len(pending_mand),
        "pending_mandatory_count": len(pending_mand),
        "requirements": items,
    }


@router.get("/projects/{project_id}/handover-status")
def get_handover_status(project_id: str) -> dict[str, Any]:
    with db_session() as conn:
        proj = conn.execute(
            "SELECT project_id FROM project WHERE project_id = ? OR project_code = ?",
            (project_id, project_id.upper()),
        ).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        return _get_handover_status_internal(conn, proj["project_id"])


@router.patch("/handover-checks/{check_id}")
def update_handover_check(check_id: str, payload: HandoverCheckUpdate) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM handover_check WHERE check_id = ?", (check_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Handover check not found.")
        old = dict(row)
        verified_at = utc_now_iso() if payload.status in ("verified", "waived") else old["verified_at"]
        conn.execute(
            """UPDATE handover_check
               SET status = ?, verified_by = COALESCE(?, verified_by), verified_at = ?,
                   evidence_uri = COALESCE(?, evidence_uri), notes = COALESCE(?, notes)
               WHERE check_id = ?""",
            (payload.status, payload.verified_by, verified_at, payload.evidence_uri, payload.notes, check_id),
        )
        log_audit(conn, "handover_check", check_id, "update", old_value=old, new_value=payload.model_dump(mode="json"), actor_id=payload.verified_by or "user")
        return row_to_dict(conn.execute("SELECT * FROM handover_check WHERE check_id = ?", (check_id,)).fetchone())


@router.post("/projects/{project_id}/progress", status_code=status.HTTP_201_CREATED)
def record_progress_update(project_id: str, payload: ProgressUpdateCreate) -> dict[str, Any]:
    with db_session() as conn:
        proj = conn.execute(
            "SELECT project_id FROM project WHERE project_id = ? OR project_code = ?",
            (project_id, project_id.upper()),
        ).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        pid = proj["project_id"]
        uid = new_id()
        now = utc_now_iso()
        conn.execute(
            """INSERT INTO progress_update (
                   update_id, project_id, milestone_id, physical_progress, financial_progress,
                   reported_at, reported_by, verification_status, evidence_uri, notes
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                uid, pid, payload.milestone_id, str(payload.physical_progress),
                str(payload.financial_progress), now, payload.reported_by,
                payload.verification_status, payload.evidence_uri, payload.notes,
            ),
        )
        if payload.milestone_id and payload.verification_status == "verified":
            conn.execute(
                """UPDATE project_milestone SET actual_progress = ?, financial_progress = ?, last_updated = ?
                   WHERE milestone_id = ?""",
                (str(payload.physical_progress), str(payload.financial_progress), now, payload.milestone_id),
            )
        conn.execute("UPDATE project SET last_verified_at = ?, updated_at = ? WHERE project_id = ?", (now, now, pid))
        log_audit(conn, "progress_update", uid, "create", new_value=payload.model_dump(mode="json"), actor_id=payload.reported_by)
        return row_to_dict(conn.execute("SELECT * FROM progress_update WHERE update_id = ?", (uid,)).fetchone())
