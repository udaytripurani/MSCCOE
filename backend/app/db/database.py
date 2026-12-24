"""SQLite database management, exact Decimal helpers, and audit helpers."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Generator, Optional

from app.config import settings

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
TWO_PLACES = Decimal("0.01")


def new_id() -> str:
    """Return a new UUID4 string."""
    return str(uuid.uuid4())


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_decimal(value: Any, default: str = "0.00") -> Decimal:
    """Safely parse any numeric representation to an exact Decimal (2 decimal places)."""
    if value is None or value == "":
        return Decimal(default)
    if isinstance(value, Decimal):
        return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    try:
        return Decimal(str(value)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return Decimal(default)


def to_float_money(value: Any) -> float:
    """Convert a monetary value via Decimal to float for JSON/solver boundaries."""
    return float(to_decimal(value))


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """Open a configured SQLite connection with foreign keys and WAL mode."""
    target = Path(db_path) if db_path else settings.db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 30000;")
    return conn


@contextmanager
def db_session(db_path: Optional[Path] = None) -> Generator[sqlite3.Connection, None, None]:
    """Context manager yielding a SQLite connection with automatic commit/rollback."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[Path] = None) -> None:
    """Initialize database schema from schema.sql."""
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with db_session(db_path) as conn:
        conn.executescript(schema_sql)


def row_to_dict(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
    """Convert a sqlite3.Row into a plain dict."""
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    """Convert a list of sqlite3.Row objects into plain dicts."""
    return [{k: r[k] for k in r.keys()} for r in rows]


def log_audit(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: str,
    action: str,
    old_value: Any = None,
    new_value: Any = None,
    actor_id: str = "system",
    reason: Optional[str] = None,
) -> str:
    """Append an immutable entry to audit_log within the caller's transaction."""
    audit_id = new_id()
    conn.execute(
        """
        INSERT INTO audit_log (
            audit_id, entity_type, entity_id, action,
            old_value, new_value, actor_id, reason, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            audit_id,
            entity_type,
            entity_id,
            action,
            json.dumps(old_value, default=str) if old_value is not None else None,
            json.dumps(new_value, default=str) if new_value is not None else None,
            actor_id,
            reason,
            utc_now_iso(),
        ),
    )
    return audit_id
