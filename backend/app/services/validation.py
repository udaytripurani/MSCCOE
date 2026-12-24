"""Data validation and quality control service (Section 16)."""

from __future__ import annotations

import sqlite3
from collections import defaultdict, deque
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from app.config import settings
from app.db.database import to_decimal


def detect_dependency_cycles(
    milestones: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
) -> list[list[str]]:
    """Return any cycles found in the milestone dependency graph using Kahn/DFS."""
    ms_map = {m["milestone_id"]: m for m in milestones}
    adj: dict[str, list[str]] = defaultdict(list)
    indegree: dict[str, int] = {m["milestone_id"]: 0 for m in milestones}

    for dep in dependencies:
        pred = dep["predecessor_id"]
        succ = dep["successor_id"]
        if pred in ms_map and succ in ms_map:
            adj[pred].append(succ)
            indegree[succ] += 1

    queue = deque([mid for mid, deg in indegree.items() if deg == 0])
    visited = 0
    while queue:
        node = queue.popleft()
        visited += 1
        for nxt in adj[node]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)

    if visited == len(ms_map):
        return []

    cycle_nodes = [
        ms_map[mid].get("code", mid)
        for mid, deg in indegree.items()
        if deg > 0
    ]
    return [cycle_nodes]


def would_create_cycle(
    conn: sqlite3.Connection,
    project_id: str,
    predecessor_id: str,
    successor_id: str,
) -> bool:
    """Check if adding predecessor_id -> successor_id creates a cycle."""
    if predecessor_id == successor_id:
        return True
    rows_m = conn.execute(
        "SELECT milestone_id, code FROM project_milestone WHERE project_id = ?",
        (project_id,),
    ).fetchall()
    rows_d = conn.execute(
        """SELECT d.predecessor_id, d.successor_id
           FROM milestone_dependency d
           JOIN project_milestone m ON m.milestone_id = d.predecessor_id
           WHERE m.project_id = ?""",
        (project_id,),
    ).fetchall()
    milestones = [dict(r) for r in rows_m]
    deps = [dict(r) for r in rows_d] + [
        {"predecessor_id": predecessor_id, "successor_id": successor_id}
    ]
    return len(detect_dependency_cycles(milestones, deps)) > 0


def validate_portfolio_data(
    conn: sqlite3.Connection,
    planning_date: date | None = None,
    stale_days_threshold: int | None = None,
) -> dict[str, Any]:
    """Run all Section 16 financial and construction validation checks."""
    pdate = planning_date or date.today()
    stale_days = stale_days_threshold if stale_days_threshold is not None else settings.stale_data_days_threshold

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    def add_issue(severity: str, category: str, code: str, message: str, entity_type: str = "", entity_id: str = "") -> None:
        item = {
            "severity": severity,
            "category": category,
            "code": code,
            "message": message,
            "entity_type": entity_type,
            "entity_id": entity_id,
        }
        if severity == "error":
            errors.append(item)
        else:
            warnings.append(item)

    # ------------------------------------------------------------------
    # Financial Validation (Section 16.1)
    # ------------------------------------------------------------------
    accounts = conn.execute("SELECT * FROM cash_account WHERE is_active = 1").fetchall()
    currencies = {a["currency"] for a in accounts}
    if len(currencies) > 1:
        add_issue(
            "error", "financial", "CURRENCY_MISMATCH",
            f"Multiple currencies found in active cash accounts without FX conversion: {sorted(currencies)}",
            "cash_account", "",
        )

    for acc in accounts:
        snap = conn.execute(
            "SELECT * FROM cash_snapshot WHERE account_id = ? ORDER BY as_of DESC LIMIT 1",
            (acc["account_id"],),
        ).fetchone()
        if not snap:
            add_issue(
                "warning", "financial", "MISSING_SNAPSHOT",
                f"Account '{acc['account_name']}' has no cash balance snapshot.",
                "cash_account", acc["account_id"],
            )
            continue

        tx_rows = conn.execute(
            "SELECT transaction_type, amount FROM cash_transaction WHERE account_id = ?",
            (acc["account_id"],),
        ).fetchall()
        if tx_rows:
            computed = Decimal("0.00")
            for tx in tx_rows:
                amt = to_decimal(tx["amount"])
                if tx["transaction_type"] in ("opening", "inflow", "transfer_in"):
                    computed += amt
                else:
                    computed -= amt
            snap_bal = to_decimal(snap["balance"])
            diff = abs(computed - snap_bal)
            if diff > Decimal("0.01"):
                add_issue(
                    "warning", "financial", "BANK_RECON_VARIANCE",
                    f"Account '{acc['account_name']}' snapshot balance ({snap_bal}) differs from ledger sum ({computed}) by {diff}.",
                    "cash_account", acc["account_id"],
                )

    # Check forecast receipts that are already marked received or linked to a transaction
    dup_receipts = conn.execute(
        """SELECT receipt_id, reference, status, linked_transaction_id
           FROM cash_receipt_forecast
           WHERE status = 'received' AND linked_transaction_id IS NULL"""
    ).fetchall()
    for r in dup_receipts:
        add_issue(
            "warning", "financial", "RECEIPT_UNLINKED",
            f"Receipt '{r['reference'] or r['receipt_id']}' is marked received but not linked to a bank transaction.",
            "cash_receipt_forecast", r["receipt_id"],
        )

    # Duplicate receipt reference check
    dup_refs = conn.execute(
        """SELECT reference, COUNT(*) AS cnt FROM cash_receipt_forecast
           WHERE reference IS NOT NULL AND trim(reference) <> ''
           GROUP BY reference HAVING cnt > 1"""
    ).fetchall()
    for d in dup_refs:
        add_issue(
            "error", "financial", "DUPLICATE_RECEIPT_REF",
            f"Duplicate receipt reference '{d['reference']}' appears {d['cnt']} times.",
            "cash_receipt_forecast", d["reference"],
        )

    # Unrealistic or missing dates
    bad_receipts = conn.execute(
        """SELECT receipt_id, reference, expected_date, status FROM cash_receipt_forecast
           WHERE status = 'expected' AND expected_date < ?""",
        (pdate.isoformat(),),
    ).fetchall()
    for r in bad_receipts:
        add_issue(
            "warning", "financial", "PAST_EXPECTED_RECEIPT",
            f"Expected receipt '{r['reference'] or r['receipt_id']}' has expected date {r['expected_date']} before planning date {pdate}.",
            "cash_receipt_forecast", r["receipt_id"],
        )

    # Check invoice overpayment
    obls = conn.execute(
        """SELECT o.obligation_id, o.invoice_reference, o.amount, o.obligation_status,
                  COALESCE(SUM(pt.amount), 0) AS paid_sum
           FROM payment_obligation o
           LEFT JOIN payment_transaction pt ON pt.obligation_id = o.obligation_id
           GROUP BY o.obligation_id"""
    ).fetchall()
    for o in obls:
        if to_decimal(o["paid_sum"]) > to_decimal(o["amount"]):
            add_issue(
                "error", "financial", "OBLIGATION_OVERPAID",
                f"Obligation '{o['invoice_reference'] or o['obligation_id']}' paid ({o['paid_sum']}) exceeds obligation amount ({o['amount']}).",
                "payment_obligation", o["obligation_id"],
            )

    # ------------------------------------------------------------------
    # Construction Validation (Section 16.2)
    # ------------------------------------------------------------------
    projects = conn.execute("SELECT * FROM project WHERE status NOT IN ('cancelled')").fetchall()
    for proj in projects:
        pid = proj["project_id"]
        pcode = proj["project_code"]

        if proj["currency"] not in (currencies or {"INR"}):
            add_issue(
                "error", "financial", "PROJECT_CURRENCY_MISMATCH",
                f"Project {pcode} uses currency {proj['currency']} which does not match cash account currencies.",
                "project", pid,
            )

        # Freshness check
        lv = proj["last_verified_at"]
        if lv:
            try:
                dt = datetime.fromisoformat(lv.replace("Z", "+00:00")).date()
                age = (pdate - dt).days
                if age > stale_days:
                    add_issue(
                        "warning", "freshness", "STALE_PROJECT_DATA",
                        f"Project {pcode} last verified {age} days ago (threshold: {stale_days} days).",
                        "project", pid,
                    )
            except ValueError:
                pass
        else:
            add_issue(
                "warning", "freshness", "UNVERIFIED_PROJECT",
                f"Project {pcode} has no last_verified_at timestamp.",
                "project", pid,
            )

        ms_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM project_milestone WHERE project_id = ?", (pid,)
        ).fetchall()]
        dep_rows = [dict(r) for r in conn.execute(
            """SELECT d.* FROM milestone_dependency d
               JOIN project_milestone m ON m.milestone_id = d.predecessor_id
               WHERE m.project_id = ?""",
            (pid,),
        ).fetchall()]

        if not ms_rows:
            add_issue(
                "warning", "construction", "NO_MILESTONES",
                f"Project {pcode} has no milestones defined.",
                "project", pid,
            )
            continue

        # Cycle check
        cycles = detect_dependency_cycles(ms_rows, dep_rows)
        for cyc in cycles:
            add_issue(
                "error", "construction", "DEPENDENCY_CYCLE",
                f"Circular milestone dependency detected in {pcode}: {', '.join(cyc)}.",
                "project", pid,
            )

        # Milestone checks
        for m in ms_rows:
            prog = to_decimal(m["actual_progress"])
            if prog < 0 or prog > 100:
                add_issue(
                    "error", "construction", "INVALID_PROGRESS",
                    f"Milestone {pcode}/{m['code']} has invalid progress {prog}%.",
                    "project_milestone", m["milestone_id"],
                )
            if m["duration_days"] < 0 or m["remaining_duration_days"] < 0:
                add_issue(
                    "error", "construction", "NEGATIVE_DURATION",
                    f"Milestone {pcode}/{m['code']} has negative duration.",
                    "project_milestone", m["milestone_id"],
                )
            if m["status"] == "completed" and not m["is_verified"]:
                add_issue(
                    "warning", "construction", "UNVERIFIED_COMPLETION",
                    f"Milestone {pcode}/{m['code']} is marked completed without verification.",
                    "project_milestone", m["milestone_id"],
                )
            if m["actual_start"] and m["actual_finish"] and m["actual_finish"] < m["actual_start"]:
                add_issue(
                    "error", "construction", "INVALID_ACTUAL_DATES",
                    f"Milestone {pcode}/{m['code']} actual_finish precedes actual_start.",
                    "project_milestone", m["milestone_id"],
                )

            cost_rows = conn.execute(
                "SELECT estimated_remaining FROM milestone_cost WHERE milestone_id = ?",
                (m["milestone_id"],),
            ).fetchall()
            for cr in cost_rows:
                if to_decimal(cr["estimated_remaining"]) < 0:
                    add_issue(
                        "error", "construction", "NEGATIVE_COST",
                        f"Milestone {pcode}/{m['code']} has negative remaining cost.",
                        "project_milestone", m["milestone_id"],
                    )

        # Handover checklist check
        reqs = conn.execute(
            """SELECT hr.requirement_id, hr.description, hr.milestone_id, hr.is_mandatory,
                      COALESCE(hc.status, 'pending') AS check_status
               FROM handover_requirement hr
               LEFT JOIN handover_check hc ON hc.requirement_id = hr.requirement_id
               WHERE hr.project_id = ?""",
            (pid,),
        ).fetchall()
        for req in reqs:
            if req["is_mandatory"] and req["check_status"] not in ("verified", "waived") and not req["milestone_id"]:
                add_issue(
                    "warning", "handover", "BLOCKING_HANDOVER_ITEM",
                    f"Project {pcode} has unverified mandatory handover requirement without linked milestone: '{req['description']}'.",
                    "handover_requirement", req["requirement_id"],
                )

    return {
        "planning_date": pdate.isoformat(),
        "is_valid": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
