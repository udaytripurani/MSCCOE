"""Health check and demo dataset administration routes."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter

from app.config import settings
from app.db.database import db_session
from app.db.seed import DEFAULT_PLANNING_DATE, seed_demo_data
from app.models.schemas import OptimizationRunRequest
from app.optimizer.orchestrator import execute_optimization_run

router = APIRouter(tags=["System"])


@router.get("/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.app_version,
        "model_version": settings.model_version,
        "solver": settings.solver_name,
        "db_path": str(settings.db_path),
    }


@router.post("/admin/seed-demo")
def reset_and_seed_demo(force: bool = False, run_initial_optimization: bool = True) -> dict[str, Any]:
    with db_session() as conn:
        res = seed_demo_data(conn, planning_date=DEFAULT_PLANNING_DATE, force=force)
        opt_summary = None
        if run_initial_optimization and (res.get("seeded") or force):
            req = OptimizationRunRequest(
                planning_date=DEFAULT_PLANNING_DATE,
                horizon_days=90,
                minimum_cash_reserve=settings.default_min_cash_reserve,
            )
            opt_res = execute_optimization_run(conn, req, actor_id="system")
            opt_summary = {
                "run_id": opt_res.get("run_id"),
                "status": opt_res.get("status"),
                "maximum_handovers": opt_res.get("maximum_handovers"),
            }
        return {"seed": res, "initial_optimization": opt_summary}
