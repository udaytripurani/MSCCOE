"""Optimization runs, what-if counterfactuals & management approval APIs (Section 12.3)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from app.db.database import db_session, log_audit, new_id, rows_to_dicts, utc_now_iso
from app.models.schemas import (
    ApprovalDecisionRequest,
    OptimizationRunRequest,
    OverrideRequest,
    WhatIfModification,
)
from app.optimizer.orchestrator import compare_runs, execute_optimization_run, get_run_results

router = APIRouter(tags=["Optimization"])


@router.post("/optimization/runs", status_code=status.HTTP_201_CREATED)
def start_optimization_run(payload: OptimizationRunRequest) -> dict[str, Any]:
    with db_session() as conn:
        return execute_optimization_run(conn, payload, is_what_if=False, actor_id="user")


@router.get("/optimization/runs")
def list_optimization_runs(limit: int = Query(25, ge=1, le=200)) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """SELECT r.run_id, r.created_at, r.planning_date, r.horizon_days, r.model_version,
                      r.solver_name, r.scenario_policy, r.minimum_cash_reserve, r.is_what_if,
                      r.baseline_run_id, r.status, r.handover_count, r.handover_day_sum,
                      r.disruption_cost, r.optimality_gap, r.runtime_seconds, r.validation_passed,
                      rec.recommendation_id, rec.status AS recommendation_status
               FROM optimization_run r
               LEFT JOIN recommendation rec ON rec.run_id = r.run_id
               ORDER BY r.created_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_what_if"] = bool(d["is_what_if"])
            d["validation_passed"] = bool(d["validation_passed"])
            out.append(d)
        return out


@router.get("/optimization/runs/{run_id}")
def get_optimization_run_status(run_id: str) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM optimization_run WHERE run_id = ?", (run_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Optimization run not found.")
        d = dict(row)
        d["is_what_if"] = bool(d["is_what_if"])
        d["validation_passed"] = bool(d["validation_passed"])
        d.pop("input_snapshot_json", None)
        d["diagnostics"] = json.loads(d.pop("diagnostics_json") or "{}")
        d["request"] = json.loads(d.pop("request_json") or "{}")
        return d


@router.get("/optimization/runs/{run_id}/results")
def get_optimization_run_results(run_id: str) -> dict[str, Any]:
    with db_session() as conn:
        res = get_run_results(conn, run_id)
        if not res:
            raise HTTPException(status_code=404, detail="Optimization run not found.")
        return res


@router.get("/optimization/runs/{run_id}/diagnostics")
def get_optimization_run_diagnostics(run_id: str) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT run_id, status, solver_name, solver_version, runtime_seconds, optimality_gap, validation_passed, diagnostics_json FROM optimization_run WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Optimization run not found.")
        return {
            "run_id": row["run_id"],
            "status": row["status"],
            "solver_name": row["solver_name"],
            "solver_version": row["solver_version"],
            "runtime_seconds": row["runtime_seconds"],
            "optimality_gap": row["optimality_gap"],
            "validation_passed": bool(row["validation_passed"]),
            "diagnostics": json.loads(row["diagnostics_json"] or "{}"),
        }


@router.post("/optimization/runs/{run_id}/what-if", status_code=status.HTTP_201_CREATED)
def run_what_if(run_id: str, mod: WhatIfModification) -> dict[str, Any]:
    with db_session() as conn:
        base_row = conn.execute("SELECT request_json FROM optimization_run WHERE run_id = ?", (run_id,)).fetchone()
        if not base_row:
            raise HTTPException(status_code=404, detail="Baseline optimization run not found.")
        base_req = OptimizationRunRequest.model_validate_json(base_row["request_json"])
        # Ensure we use single fast scenario override if provided, else run full policy
        alt_res = execute_optimization_run(
            conn=conn,
            request=base_req,
            is_what_if=True,
            baseline_run_id=run_id,
            what_if=mod,
            actor_id="user",
        )
        comparison = compare_runs(conn, run_id, alt_res["run_id"])
        return {
            "simulation": alt_res,
            "comparison": comparison,
        }


@router.get("/optimization/compare")
def compare_optimization_runs(baseline_run_id: str, what_if_run_id: str) -> dict[str, Any]:
    with db_session() as conn:
        comp = compare_runs(conn, baseline_run_id, what_if_run_id)
        if not comp:
            raise HTTPException(status_code=404, detail="One or both optimization runs not found.")
        return comp


@router.get("/recommendations")
def list_recommendations() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """SELECT rec.*, r.planning_date, r.horizon_days, r.status AS run_status,
                      r.is_what_if, r.handover_count, r.handover_day_sum, r.runtime_seconds
               FROM recommendation rec
               JOIN optimization_run r ON r.run_id = rec.run_id
               ORDER BY rec.created_at DESC LIMIT 50"""
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["summary"] = json.loads(d.get("summary") or "{}")
            d["is_what_if"] = bool(d["is_what_if"])
            out.append(d)
        return out


@router.get("/recommendations/{recommendation_id}")
def get_recommendation(recommendation_id: str) -> dict[str, Any]:
    with db_session() as conn:
        rec = conn.execute(
            "SELECT * FROM recommendation WHERE recommendation_id = ?", (recommendation_id,)
        ).fetchone()
        if not rec:
            raise HTTPException(status_code=404, detail="Recommendation not found.")
        d = dict(rec)
        d["summary"] = json.loads(d.get("summary") or "{}")

        schedules = rows_to_dicts(conn.execute(
            """SELECT sp.*, p.project_code, p.name AS project_name,
                      pm.code AS milestone_code, pm.name AS milestone_name, pm.category, pm.duration_days
               FROM schedule_plan sp
               JOIN project p ON p.project_id = sp.project_id
               JOIN project_milestone pm ON pm.milestone_id = sp.milestone_id
               WHERE sp.recommendation_id = ?
               ORDER BY p.project_code, COALESCE(sp.planned_start_day, 999), pm.code""",
            (recommendation_id,),
        ).fetchall())

        allocations = rows_to_dicts(conn.execute(
            """SELECT ra.*, p.project_code, p.name AS project_name, pm.code AS milestone_code
               FROM recommended_allocation ra
               JOIN project p ON p.project_id = ra.project_id
               LEFT JOIN project_milestone pm ON pm.milestone_id = ra.milestone_id
               WHERE ra.recommendation_id = ?
               ORDER BY ra.day_index, p.project_code""",
            (recommendation_id,),
        ).fetchall())

        approvals = rows_to_dicts(conn.execute(
            "SELECT * FROM approval WHERE recommendation_id = ? ORDER BY decision_at DESC",
            (recommendation_id,),
        ).fetchall())

        overrides = rows_to_dicts(conn.execute(
            "SELECT * FROM decision_override WHERE recommendation_id = ? ORDER BY created_at DESC",
            (recommendation_id,),
        ).fetchall())
        for ov in overrides:
            ov["old_value"] = json.loads(ov["old_value"]) if ov["old_value"] else None
            ov["new_value"] = json.loads(ov["new_value"]) if ov["new_value"] else None

        # Compare against previous approved plan if available
        prev = conn.execute(
            """SELECT recommendation_id, run_id, summary, created_at
               FROM recommendation
               WHERE status = 'approved' AND recommendation_id <> ?
               ORDER BY created_at DESC LIMIT 1""",
            (recommendation_id,),
        ).fetchone()
        prev_info = None
        if prev:
            prev_info = {
                "recommendation_id": prev["recommendation_id"],
                "run_id": prev["run_id"],
                "created_at": prev["created_at"],
                "summary": json.loads(prev["summary"] or "{}"),
            }

        d["schedule_plan"] = schedules
        d["allocations"] = allocations
        d["approvals"] = approvals
        d["overrides"] = overrides
        d["previous_approved"] = prev_info
        return d


@router.post("/recommendations/{recommendation_id}/approve")
def approve_recommendation(recommendation_id: str, payload: ApprovalDecisionRequest) -> dict[str, Any]:
    with db_session() as conn:
        rec = conn.execute("SELECT * FROM recommendation WHERE recommendation_id = ?", (recommendation_id,)).fetchone()
        if not rec:
            raise HTTPException(status_code=404, detail="Recommendation not found.")
        if rec["status"] == "simulation":
            raise HTTPException(status_code=400, detail="What-if simulations cannot be directly approved. Run a standard optimization plan instead.")

        aid = new_id()
        now = utc_now_iso()
        # Supersede any prior approved recommendation without deleting history
        conn.execute(
            "UPDATE recommendation SET status = 'superseded' WHERE status = 'approved' AND recommendation_id <> ?",
            (recommendation_id,),
        )
        conn.execute("UPDATE recommendation SET status = 'approved' WHERE recommendation_id = ?", (recommendation_id,))
        conn.execute(
            """INSERT INTO approval (approval_id, recommendation_id, decision, approved_by, decision_at, comments)
               VALUES (?, ?, 'approved', ?, ?, ?)""",
            (aid, recommendation_id, payload.approved_by, now, payload.comments),
        )
        log_audit(conn, "recommendation", recommendation_id, "approved", old_value={"status": rec["status"]}, new_value={"status": "approved", "comments": payload.comments}, actor_id=payload.approved_by, reason=payload.comments)
        return {"approval_id": aid, "recommendation_id": recommendation_id, "decision": "approved", "decision_at": now}


@router.post("/recommendations/{recommendation_id}/reject")
def reject_recommendation(recommendation_id: str, payload: ApprovalDecisionRequest) -> dict[str, Any]:
    with db_session() as conn:
        rec = conn.execute("SELECT * FROM recommendation WHERE recommendation_id = ?", (recommendation_id,)).fetchone()
        if not rec:
            raise HTTPException(status_code=404, detail="Recommendation not found.")
        aid = new_id()
        now = utc_now_iso()
        conn.execute("UPDATE recommendation SET status = 'rejected' WHERE recommendation_id = ?", (recommendation_id,))
        conn.execute(
            """INSERT INTO approval (approval_id, recommendation_id, decision, approved_by, decision_at, comments)
               VALUES (?, ?, 'rejected', ?, ?, ?)""",
            (aid, recommendation_id, payload.approved_by, now, payload.comments),
        )
        log_audit(conn, "recommendation", recommendation_id, "rejected", old_value={"status": rec["status"]}, new_value={"status": "rejected", "comments": payload.comments}, actor_id=payload.approved_by, reason=payload.comments)
        return {"approval_id": aid, "recommendation_id": recommendation_id, "decision": "rejected", "decision_at": now}


@router.post("/recommendations/{recommendation_id}/override", status_code=status.HTTP_201_CREATED)
def override_recommendation(recommendation_id: str, payload: OverrideRequest) -> dict[str, Any]:
    with db_session() as conn:
        rec = conn.execute("SELECT * FROM recommendation WHERE recommendation_id = ?", (recommendation_id,)).fetchone()
        if not rec:
            raise HTTPException(status_code=404, detail="Recommendation not found.")
        oid = new_id()
        now = utc_now_iso()
        conn.execute(
            """INSERT INTO decision_override (
                   override_id, recommendation_id, project_id, override_type,
                   old_value, new_value, reason, approved_by, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                oid, recommendation_id, payload.project_id, payload.override_type,
                json.dumps(payload.old_value) if payload.old_value is not None else None,
                json.dumps(payload.new_value),
                payload.reason, payload.approved_by, now,
            ),
        )
        log_audit(conn, "decision_override", oid, "override_recorded", old_value=payload.old_value, new_value=payload.new_value, actor_id=payload.approved_by, reason=payload.reason)
        return {
            "override_id": oid,
            "recommendation_id": recommendation_id,
            "override_type": payload.override_type,
            "reason": payload.reason,
            "approved_by": payload.approved_by,
            "created_at": now,
        }
