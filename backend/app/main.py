"""Main FastAPI application entrypoint for MSCCOE."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, finance, optimization, projects, resources
from app.config import settings
from app.db.database import db_session, init_db
from app.db.seed import DEFAULT_PLANNING_DATE, seed_demo_data
from app.models.schemas import OptimizationRunRequest
from app.optimizer.orchestrator import execute_optimization_run


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    init_db()
    if settings.seed_demo_on_startup:
        with db_session() as conn:
            seed_res = seed_demo_data(conn, planning_date=DEFAULT_PLANNING_DATE, force=False)
            run_count = conn.execute("SELECT COUNT(*) AS cnt FROM optimization_run").fetchone()["cnt"]
            if seed_res.get("seeded") or run_count == 0:
                req = OptimizationRunRequest(
                    planning_date=DEFAULT_PLANNING_DATE,
                    horizon_days=settings.default_horizon_days,
                    minimum_cash_reserve=settings.default_min_cash_reserve,
                )
                execute_optimization_run(conn, req, actor_id="system")
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Multi-Site Construction Capital Optimization Engine (MSCCOE). "
        "Decision-support REST API powered by Pyomo + HiGHS MILP."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(admin.router, prefix=settings.api_prefix)
app.include_router(projects.router, prefix=settings.api_prefix)
app.include_router(finance.router, prefix=settings.api_prefix)
app.include_router(optimization.router, prefix=settings.api_prefix)
app.include_router(resources.router, prefix=settings.api_prefix)


@app.get("/")
def root() -> dict[str, str]:
    return {
        "service": settings.app_name,
        "version": settings.app_version,
        "docs": "/docs",
        "health": f"{settings.api_prefix}/health",
    }
