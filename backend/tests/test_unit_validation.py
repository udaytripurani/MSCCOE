"""Unit tests covering Section 17.1: financial, validation, scenarios & DB rules."""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.db.database import db_session, new_id
from app.services.ingestion import import_bank_transactions_csv, import_receipts_csv
from app.services.scenarios import (
    build_mandatory_obligations_schedule,
    build_receipt_schedule,
)
from app.services.validation import detect_dependency_cycles, validate_portfolio_data


def test_seeded_portfolio_passes_validation(seeded_db: Path) -> None:
    with db_session(seeded_db) as conn:
        res = validate_portfolio_data(conn, planning_date=date(2026, 12, 24))
    assert res["is_valid"] is True
    assert res["error_count"] == 0


def test_dependency_cycle_detection() -> None:
    ms = [
        {"milestone_id": "a", "code": "M1"},
        {"milestone_id": "b", "code": "M2"},
        {"milestone_id": "c", "code": "M3"},
    ]
    deps_acyclic = [
        {"predecessor_id": "a", "successor_id": "b"},
        {"predecessor_id": "b", "successor_id": "c"},
    ]
    assert detect_dependency_cycles(ms, deps_acyclic) == []

    deps_cyclic = deps_acyclic + [{"predecessor_id": "c", "successor_id": "a"}]
    cycles = detect_dependency_cycles(ms, deps_cyclic)
    assert len(cycles) == 1
    assert set(cycles[0]) == {"M1", "M2", "M3"}


def test_scenario_receipt_classification_and_no_double_counting() -> None:
    pdate = date(2026, 12, 24)
    receipts = [
        {"receipt_id": "r1", "expected_date": "2026-12-28", "amount": "1000000", "confidence_class": "confirmed", "status": "expected"},
        {"receipt_id": "r2", "expected_date": "2026-12-29", "amount": "2000000", "confidence_class": "high", "status": "expected"},
        {"receipt_id": "r3", "expected_date": "2026-12-30", "amount": "3000000", "confidence_class": "low", "status": "expected"},
        {"receipt_id": "r4", "expected_date": "2026-12-28", "amount": "500000", "confidence_class": "confirmed", "status": "received"},
        {"receipt_id": "r5", "expected_date": "2026-12-28", "amount": "500000", "confidence_class": "confirmed", "status": "expected", "linked_transaction_id": "tx-1"},
    ]
    cons, _ = build_receipt_schedule(receipts, pdate, 30, "conservative")
    base, _ = build_receipt_schedule(receipts, pdate, 30, "base")
    opt, _ = build_receipt_schedule(receipts, pdate, 30, "optimistic")

    assert sum(cons.values()) == Decimal("1000000.00")
    assert sum(base.values()) == Decimal("3000000.00")
    assert sum(opt.values()) == Decimal("6000000.00")


def test_obligations_exclude_milestone_cost_double_count() -> None:
    pdate = date(2026, 12, 24)
    obls = [
        {"obligation_id": "o1", "amount": "1000000", "paid_amount": "250000", "due_date": "2026-12-26", "is_mandatory": 1, "obligation_status": "partially_paid", "included_in_milestone_cost": 0},
        {"obligation_id": "o2", "amount": "2000000", "paid_amount": "0", "due_date": "2026-12-26", "is_mandatory": 1, "obligation_status": "approved", "included_in_milestone_cost": 1},
    ]
    sched = build_mandatory_obligations_schedule(obls, pdate, 10)
    assert sched[3] == Decimal("750000.00")
    assert sum(sched.values()) == Decimal("750000.00")


def test_duplicate_transaction_csv_rejected(seeded_db: Path) -> None:
    csv_text = (
        "account_name,transaction_type,amount,transaction_date,reference,description\n"
        "HDFC Operating Current,inflow,100000,2026-12-24,DUP-REF-1,First\n"
        "HDFC Operating Current,inflow,100000,2026-12-24,DUP-REF-1,Duplicate\n"
    )
    with db_session(seeded_db) as conn:
        res = import_bank_transactions_csv(conn, csv_text, "test.csv")
    assert res["imported_rows"] == 1
    assert res["error_rows"] == 1
    assert "Duplicate" in res["errors"][0]["error"]


def test_duplicate_receipt_csv_rejected(seeded_db: Path) -> None:
    csv_text = (
        "project_code,payer_name,expected_date,amount,probability,confidence_class,reference\n"
        "SITE-001,Buyer X,2027-01-10,500000,0.9,confirmed,REC-CSV-1\n"
        "SITE-001,Buyer X,2027-01-10,500000,0.9,confirmed,REC-CSV-1\n"
    )
    with db_session(seeded_db) as conn:
        res = import_receipts_csv(conn, csv_text, "receipts.csv")
    assert res["imported_rows"] == 1
    assert res["error_rows"] == 1


def test_handover_gate_trigger_blocks_unverified_handover(seeded_db: Path) -> None:
    with db_session(seeded_db) as conn:
        pid = conn.execute("SELECT project_id FROM project WHERE project_code = 'SITE-001'").fetchone()["project_id"]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE project SET status = 'handed_over' WHERE project_id = ?", (pid,))


def test_audit_log_is_immutable(seeded_db: Path) -> None:
    with db_session(seeded_db) as conn:
        aid = conn.execute("SELECT audit_id FROM audit_log LIMIT 1").fetchone()["audit_id"]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM audit_log WHERE audit_id = ?", (aid,))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE audit_log SET actor_id = 'hacker' WHERE audit_id = ?", (aid,))
