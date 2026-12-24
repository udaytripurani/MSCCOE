"""Cash-flow scenario builder (Section 9)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.db.database import to_decimal

SCENARIO_DEFINITIONS: dict[str, dict[str, Any]] = {
    "conservative": {
        "label": "Conservative",
        "probability": 0.25,
        "included_confidence": {"confirmed"},
        "description": "Only cash already in bank accounts and confirmed receipts.",
    },
    "base": {
        "label": "Base",
        "probability": 0.55,
        "included_confidence": {"confirmed", "high", "medium"},
        "description": "Confirmed, high-confidence, and medium-confidence expected receipts.",
    },
    "optimistic": {
        "label": "Optimistic",
        "probability": 0.20,
        "included_confidence": {"confirmed", "high", "medium", "low"},
        "description": "Includes all expected receipts including low-confidence upside collections.",
    },
}


def build_receipt_schedule(
    receipts: list[dict[str, Any]],
    planning_date: date,
    horizon_days: int,
    scenario_name: str,
    delayed_receipts: dict[str, int] | None = None,
    cancelled_receipt_ids: set[str] | None = None,
) -> tuple[dict[int, Decimal], list[dict[str, Any]]]:
    """Compute daily receipt inflows (day 1..horizon_days) for a scenario.

    Strictly excludes receipts already marked 'received' or linked to an actual
    bank transaction to prevent double-counting.
    """
    cfg = SCENARIO_DEFINITIONS.get(scenario_name, SCENARIO_DEFINITIONS["base"])
    allowed = cfg["included_confidence"]
    delays = delayed_receipts or {}
    cancelled = cancelled_receipt_ids or set()

    daily_inflows: dict[int, Decimal] = {t: Decimal("0.00") for t in range(1, horizon_days + 1)}
    included_items: list[dict[str, Any]] = []

    for r in receipts:
        rid = r["receipt_id"]
        if rid in cancelled:
            continue
        if r.get("status") in ("received", "cancelled"):
            continue
        if r.get("linked_transaction_id"):
            continue
        if r.get("confidence_class") not in allowed:
            continue

        exp_date = date.fromisoformat(str(r["expected_date"]))
        delay = int(delays.get(rid, 0))
        eff_date = exp_date + timedelta(days=delay)
        day_idx = (eff_date - planning_date).days + 1

        if 1 <= day_idx <= horizon_days:
            amt = to_decimal(r["amount"])
            daily_inflows[day_idx] += amt
            included_items.append({
                "receipt_id": rid,
                "reference": r.get("reference") or rid[:8],
                "project_id": r.get("project_id"),
                "payer_name": r.get("payer_name", ""),
                "effective_date": eff_date.isoformat(),
                "day_index": day_idx,
                "amount": float(amt),
                "confidence_class": r.get("confidence_class"),
                "probability": float(r.get("probability", 1.0)),
                "delay_days": delay,
            })

    return daily_inflows, included_items


def build_mandatory_obligations_schedule(
    obligations: list[dict[str, Any]],
    planning_date: date,
    horizon_days: int,
) -> dict[int, Decimal]:
    """Sum unpaid mandatory contractual obligations by day.

    Excludes obligations marked `included_in_milestone_cost == 1` to avoid double-counting.
    """
    daily: dict[int, Decimal] = {t: Decimal("0.00") for t in range(1, horizon_days + 1)}
    for o in obligations:
        if o.get("obligation_status") in ("paid", "cancelled", "deferred"):
            continue
        if not o.get("is_mandatory"):
            continue
        if o.get("included_in_milestone_cost"):
            continue
        paid_amt = to_decimal(o.get("paid_amount", "0.00"))
        outstanding = max(Decimal("0.00"), to_decimal(o["amount"]) - paid_amt)
        if outstanding <= 0:
            continue
        due_date = date.fromisoformat(str(o["due_date"]))
        day_idx = (due_date - planning_date).days + 1
        if day_idx < 1:
            day_idx = 1  # Overdue mandatory obligations due immediately on Day 1
        if 1 <= day_idx <= horizon_days:
            daily[day_idx] += outstanding
    return daily


def build_preservation_schedule(
    commitments: list[dict[str, Any]],
    planning_date: date,
    horizon_days: int,
) -> tuple[dict[int, Decimal], dict[tuple[str, int], Decimal]]:
    """Compute mandatory daily site-level preservation/contractual commitments."""
    total_by_day: dict[int, Decimal] = {t: Decimal("0.00") for t in range(1, horizon_days + 1)}
    by_project_day: dict[tuple[str, int], Decimal] = {}

    for c in commitments:
        if not c.get("is_mandatory"):
            continue
        pid = c["project_id"]
        amt = to_decimal(c["amount"])
        if amt <= 0:
            continue
        freq = c.get("frequency", "daily")
        s_date = date.fromisoformat(str(c["start_date"]))
        e_date = date.fromisoformat(str(c["end_date"]))

        if freq == "daily":
            for t in range(1, horizon_days + 1):
                cur = planning_date + timedelta(days=t - 1)
                if s_date <= cur <= e_date:
                    total_by_day[t] += amt
                    by_project_day[(pid, t)] = by_project_day.get((pid, t), Decimal("0.00")) + amt
        elif freq == "one_time":
            t = (s_date - planning_date).days + 1
            if 1 <= t <= horizon_days:
                total_by_day[t] += amt
                by_project_day[(pid, t)] = by_project_day.get((pid, t), Decimal("0.00")) + amt
        elif freq == "monthly":
            cur = s_date
            while cur <= e_date:
                t = (cur - planning_date).days + 1
                if 1 <= t <= horizon_days:
                    total_by_day[t] += amt
                    by_project_day[(pid, t)] = by_project_day.get((pid, t), Decimal("0.00")) + amt
                # Advance ~30 days
                cur = cur + timedelta(days=30)

    return total_by_day, by_project_day
