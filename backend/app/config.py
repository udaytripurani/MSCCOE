"""Application configuration for MSCCOE backend."""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    app_name: str = "MSCCOE — Multi-Site Construction Capital Optimization Engine"
    app_version: str = "1.0.0"
    model_version: str = "1.0"
    api_prefix: str = "/api/v1"
    db_path: Path = Path(os.getenv("MSCCOE_DB_PATH", str(BASE_DIR / "data" / "msccoe.db")))
    solver_name: str = os.getenv("MSCCOE_SOLVER", "appsi_highs")
    solver_time_limit_seconds: int = int(os.getenv("MSCCOE_SOLVER_TIME_LIMIT", "120"))
    solver_mip_gap: float = float(os.getenv("MSCCOE_SOLVER_MIP_GAP", "0.001"))
    default_currency: str = os.getenv("MSCCOE_CURRENCY", "INR")
    default_horizon_days: int = int(os.getenv("MSCCOE_HORIZON_DAYS", "90"))
    default_min_cash_reserve: Decimal = Decimal(os.getenv("MSCCOE_MIN_RESERVE", "5000000.00"))
    seed_demo_on_startup: bool = os.getenv("MSCCOE_SEED_DEMO", "true").lower() in ("1", "true", "yes")
    stale_data_days_threshold: int = int(os.getenv("MSCCOE_STALE_DAYS", "7"))


settings = Settings()
