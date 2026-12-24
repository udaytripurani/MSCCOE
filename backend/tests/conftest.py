"""Shared pytest fixtures for MSCCOE backend test suite."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db.database import db_session, init_db
from app.db.seed import DEFAULT_PLANNING_DATE, seed_demo_data


@pytest.fixture()
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_file = tmp_path / "test_msccoe.db"
    init_db(db_file)
    monkeypatch.setattr(settings, "db_path", db_file) if False else None
    # Patch db_path via Settings object replacement (frozen dataclass)
    import app.config as cfg
    import app.db.database as db_mod
    new_settings = cfg.Settings(db_path=db_file, seed_demo_on_startup=False)
    monkeypatch.setattr(cfg, "settings", new_settings)
    monkeypatch.setattr(db_mod, "settings", new_settings)
    return db_file


@pytest.fixture()
def seeded_db(temp_db: Path) -> Path:
    with db_session(temp_db) as conn:
        seed_demo_data(conn, planning_date=DEFAULT_PLANNING_DATE, force=True)
    return temp_db


@pytest.fixture()
def api_client(seeded_db: Path) -> TestClient:
    from app.main import app
    with TestClient(app) as client:
        yield client
