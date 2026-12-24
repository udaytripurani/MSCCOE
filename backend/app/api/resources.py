"""Resources, dashboard overview, validation, CSV imports & audit log APIs."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, UploadFile

from app.api.finance import get_cash_position
from app.api.projects import _enrich_project
from app.db.database import db_session, log_audit, new_id, rows_to_dicts
from app.models.schemas import ResourceCapacityUpdate
from app.optimizer.orchestrator import get_run_results
from app.services.ingestion import import_bank_transactions_csv, import_receipts_csv
from app.services.validation import validate_portfolio_data

router = APIRouter(tags=["Platform"])


@router.get("/dashboard/overview")
def get_dashboard_overview() -> dict[str, Any]:
    """Unified payload for Page 1 — Portfolio Overview."""
    cash = get_cash_position()
    with db_session() as conn:
        projects = [_enrich_project(conn, dict(r)) for r in conn.execute("SELECT * FROM project ORDER BY priority_rank ASC, project_code ASC").fetchall()]
        latest_run_row = conn.execute(
            """SELECT run_id FROM optimization_run
               WHERE is_what_if = 0 AND status IN ('optimal', 'feasible', 'time_limit')
               ORDER BY created_at DESC LIMIT 1"""
        ).fetchone()
        latest_run = get_run_results(conn, latest_run_row["run_id"]) if latest_run_row else None
        validation = validate_portfolio_data(conn, planning_date=date.fromisoformat(latest_run["planning_date"]) if latest_run else date.today())
        pending_recs = conn.execute("SELECT COUNT(*) AS cnt FROM recommendation WHERE status = 'pending_approval'").fetchone()["cnt"]
        approved_rec = conn.execute("SELECT recommendation_id, run_id, created_at FROM recommendation WHERE status = 'approved' ORDER BY created_at DESC LIMIT 1").fetchone()

        return {
            "cash_position": cash,
            "projects": projects,
            "project_count": len(projects),
            "latest_run": latest_run,
            "validation": validation,
            "pending_approvals": pending_recs,
            "active_approved_recommendation": dict(approved_rec) if approved_rec else None,
        }


@router.get("/resources")
def list_resources() -> list[dict[str, Any]]:
    with db_session() as conn:
        types = conn.execute("SELECT * FROM resource_type ORDER BY name").fetchall()
        out = []
        for rt in types:
            d = dict(rt)
            caps = conn.execute(
                """SELECT MIN(capacity) AS min_cap, MAX(capacity) AS max_cap,
                          AVG(capacity) AS avg_cap, COUNT(*) AS day_count
                   FROM resource_capacity WHERE resource_type_id = ?""",
                (rt["resource_type_id"],),
            ).fetchone()
            d["min_capacity"] = float(caps["min_cap"] or 0)
            d["max_capacity"] = float(caps["max_cap"] or 0)
            d["avg_capacity"] = round(float(caps["avg_cap"] or 0), 2)
            d["scheduled_days"] = int(caps["day_count"] or 0)
            d["is_shared"] = bool(d["is_shared"])
            out.append(d)
        return out


@router.post("/resources/capacity")
def update_resource_capacity(payload: ResourceCapacityUpdate) -> dict[str, Any]:
    if payload.end_date < payload.start_date:
        raise HTTPException(status_code=400, detail="end_date must be >= start_date.")
    with db_session() as conn:
        rt = conn.execute("SELECT * FROM resource_type WHERE resource_type_id = ?", (payload.resource_type_id,)).fetchone()
        if not rt:
            raise HTTPException(status_code=404, detail="Resource type not found.")
        cur = payload.start_date
        updated = 0
        while cur <= payload.end_date:
            d_str = cur.isoformat()
            existing = conn.execute(
                "SELECT capacity_id FROM resource_capacity WHERE resource_type_id = ? AND available_date = ? AND location = ?",
                (payload.resource_type_id, d_str, payload.location),
            ).fetchone()
            if existing:
                conn.execute("UPDATE resource_capacity SET capacity = ? WHERE capacity_id = ?", (str(payload.capacity), existing["capacity_id"]))
            else:
                conn.execute(
                    "INSERT INTO resource_capacity (capacity_id, resource_type_id, available_date, capacity, location) VALUES (?, ?, ?, ?, ?)",
                    (new_id(), payload.resource_type_id, d_str, str(payload.capacity), payload.location),
                )
            cur += timedelta(days=1)
            updated += 1
        log_audit(conn, "resource_capacity", payload.resource_type_id, "bulk_update", new_value=payload.model_dump(mode="json"), actor_id="user")
        return {"resource_type_id": payload.resource_type_id, "days_updated": updated, "capacity": float(payload.capacity)}


@router.get("/validation")
def run_data_validation(planning_date: date | None = None) -> dict[str, Any]:
    with db_session() as conn:
        return validate_portfolio_data(conn, planning_date=planning_date or date(2026, 12, 24))


@router.get("/audit")
def list_audit_logs(limit: int = Query(100, ge=1, le=500), entity_type: str | None = None) -> list[dict[str, Any]]:
    with db_session() as conn:
        if entity_type:
            rows = conn.execute(
                "SELECT * FROM audit_log WHERE entity_type = ? ORDER BY created_at DESC LIMIT ?",
                (entity_type, limit),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["old_value"] = json.loads(d["old_value"]) if d["old_value"] else None
            d["new_value"] = json.loads(d["new_value"]) if d["new_value"] else None
            out.append(d)
        return out


@router.post("/imports/transactions-csv")
async def upload_transactions_csv(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    with db_session() as conn:
        return import_bank_transactions_csv(conn, raw, filename=file.filename or "transactions.csv")


@router.post("/imports/receipts-csv")
async def upload_receipts_csv(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    with db_session() as conn:
        return import_receipts_csv(conn, raw, filename=file.filename or "receipts.csv")


@router.get("/imports/batches")
def list_import_batches() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = rows_to_dicts(conn.execute("SELECT * FROM import_batch ORDER BY created_at DESC LIMIT 30").fetchall())
        for r in rows:
            r["errors"] = json.loads(r.pop("errors_json") or "[]")
        return rows
