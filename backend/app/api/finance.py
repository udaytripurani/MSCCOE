"""Financial APIs: cash position, snapshots, transactions, receipts, obligations & payments (Section 12.2)."""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.db.database import db_session, log_audit, new_id, row_to_dict, rows_to_dicts, to_decimal, utc_now_iso
from app.models.schemas import (
    CashSnapshotCreate,
    CashTransactionImportItem,
    ObligationCreate,
    PaymentCreate,
    ReceiptCreate,
    ReceiptUpdate,
)

router = APIRouter(prefix="/finance", tags=["Finance"])


@router.get("/cash-position")
def get_cash_position() -> dict[str, Any]:
    with db_session() as conn:
        accounts = conn.execute("SELECT * FROM cash_account WHERE is_active = 1 ORDER BY account_name").fetchall()
        acc_details = []
        total_balance = Decimal("0.00")
        total_available = Decimal("0.00")
        total_earmarked = Decimal("0.00")

        for acc in accounts:
            snap = conn.execute(
                "SELECT * FROM cash_snapshot WHERE account_id = ? ORDER BY as_of DESC LIMIT 1",
                (acc["account_id"],),
            ).fetchone()
            bal = to_decimal(snap["balance"]) if snap else Decimal("0.00")
            avail = to_decimal(snap["available_balance"]) if snap else Decimal("0.00")
            ear = to_decimal(snap["earmarked_balance"]) if snap else Decimal("0.00")
            if not acc["is_restricted"]:
                total_available += avail
            total_balance += bal
            total_earmarked += ear
            acc_details.append({
                "account_id": acc["account_id"],
                "account_name": acc["account_name"],
                "bank_name": acc["bank_name"],
                "account_type": acc["account_type"],
                "currency": acc["currency"],
                "is_restricted": bool(acc["is_restricted"]),
                "balance": float(bal),
                "available_balance": float(avail),
                "earmarked_balance": float(ear),
                "as_of": snap["as_of"] if snap else None,
            })

        # Outstanding mandatory obligations & expected receipts summary
        obl_row = conn.execute(
            """SELECT o.amount, COALESCE(SUM(pt.amount), 0) AS paid
               FROM payment_obligation o
               LEFT JOIN payment_transaction pt ON pt.obligation_id = o.obligation_id
               WHERE o.obligation_status NOT IN ('paid', 'cancelled')
               GROUP BY o.obligation_id"""
        ).fetchall()
        total_outstanding_obl = sum(
            max(Decimal("0.00"), to_decimal(r["amount"]) - to_decimal(r["paid"])) for r in obl_row
        )
        rec_rows = conn.execute(
            "SELECT confidence_class, amount FROM cash_receipt_forecast WHERE status = 'expected'"
        ).fetchall()
        confirmed_receipts = sum(to_decimal(r["amount"]) for r in rec_rows if r["confidence_class"] == "confirmed")
        base_receipts = sum(to_decimal(r["amount"]) for r in rec_rows if r["confidence_class"] in ("confirmed", "high", "medium"))
        all_receipts = sum(to_decimal(r["amount"]) for r in rec_rows)

        return {
            "total_balance": float(total_balance),
            "total_available_cash": float(total_available),
            "total_earmarked": float(total_earmarked),
            "outstanding_obligations": float(total_outstanding_obl),
            "expected_receipts_confirmed": float(confirmed_receipts),
            "expected_receipts_base": float(base_receipts),
            "expected_receipts_optimistic": float(all_receipts),
            "currency": "INR",
            "accounts": acc_details,
        }


@router.post("/cash-snapshots", status_code=status.HTTP_201_CREATED)
def create_cash_snapshot(payload: CashSnapshotCreate) -> dict[str, Any]:
    sid = new_id()
    as_of = payload.as_of or utc_now_iso()
    try:
        with db_session() as conn:
            conn.execute(
                """INSERT INTO cash_snapshot (snapshot_id, account_id, balance, available_balance, earmarked_balance, as_of, source_ref)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (sid, payload.account_id, str(payload.balance), str(payload.available_balance), str(payload.earmarked_balance), as_of, payload.source_ref),
            )
            log_audit(conn, "cash_snapshot", sid, "create", new_value=payload.model_dump(mode="json"), actor_id="user")
            return row_to_dict(conn.execute("SELECT * FROM cash_snapshot WHERE snapshot_id = ?", (sid,)).fetchone())
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/transactions")
def list_transactions() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """SELECT t.*, a.account_name, p.project_code
               FROM cash_transaction t
               JOIN cash_account a ON a.account_id = t.account_id
               LEFT JOIN project p ON p.project_id = t.project_id
               ORDER BY t.transaction_date DESC, t.created_at DESC"""
        ).fetchall()
        return rows_to_dicts(rows)


@router.post("/transactions/import", status_code=status.HTTP_201_CREATED)
def import_transactions(items: list[CashTransactionImportItem]) -> dict[str, Any]:
    imported = 0
    errors: list[dict[str, Any]] = []
    with db_session() as conn:
        for idx, item in enumerate(items):
            try:
                dup = conn.execute("SELECT 1 FROM cash_transaction WHERE reference = ?", (item.reference,)).fetchone()
                if dup:
                    raise ValueError(f"Duplicate reference '{item.reference}'")
                tid = new_id()
                conn.execute(
                    """INSERT INTO cash_transaction (
                           transaction_id, account_id, project_id, transaction_type, amount,
                           transaction_date, reference, description, source
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        tid, item.account_id, item.project_id, item.transaction_type,
                        str(item.amount), item.transaction_date.isoformat(),
                        item.reference, item.description, item.source,
                    ),
                )
                imported += 1
            except Exception as exc:
                errors.append({"index": idx, "reference": item.reference, "error": str(exc)})
        log_audit(conn, "cash_transaction", "bulk_import", "import", new_value={"imported": imported, "errors": len(errors)}, actor_id="user")
    return {"imported": imported, "errors": errors}


@router.get("/receipts")
def list_receipts() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """SELECT r.*, p.project_code, p.name AS project_name
               FROM cash_receipt_forecast r
               LEFT JOIN project p ON p.project_id = r.project_id
               ORDER BY r.expected_date ASC"""
        ).fetchall()
        return rows_to_dicts(rows)


@router.post("/receipts", status_code=status.HTTP_201_CREATED)
def create_receipt(payload: ReceiptCreate) -> dict[str, Any]:
    rid = new_id()
    try:
        with db_session() as conn:
            if payload.reference:
                dup = conn.execute("SELECT 1 FROM cash_receipt_forecast WHERE reference = ?", (payload.reference,)).fetchone()
                if dup:
                    raise HTTPException(status_code=400, detail=f"Duplicate receipt reference '{payload.reference}'.")
            conn.execute(
                """INSERT INTO cash_receipt_forecast (
                       receipt_id, project_id, payer_name, expected_date, amount, currency,
                       probability, confidence_class, status, reference, notes, last_updated
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    rid, payload.project_id, payload.payer_name, payload.expected_date.isoformat(),
                    str(payload.amount), payload.currency.upper(), str(payload.probability),
                    payload.confidence_class, payload.status, payload.reference, payload.notes, utc_now_iso(),
                ),
            )
            log_audit(conn, "cash_receipt_forecast", rid, "create", new_value=payload.model_dump(mode="json"), actor_id="user")
            return row_to_dict(conn.execute("SELECT * FROM cash_receipt_forecast WHERE receipt_id = ?", (rid,)).fetchone())
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.patch("/receipts/{receipt_id}")
def update_receipt(receipt_id: str, payload: ReceiptUpdate) -> dict[str, Any]:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    with db_session() as conn:
        row = conn.execute("SELECT * FROM cash_receipt_forecast WHERE receipt_id = ?", (receipt_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Receipt not found.")
        old = dict(row)
        set_parts = []
        vals = []
        for k, v in updates.items():
            if k == "expected_date":
                vals.append(v.isoformat() if v else None)
            else:
                vals.append(str(v) if v is not None else None)
            set_parts.append(f"{k} = ?")
        set_parts.append("last_updated = ?")
        vals.append(utc_now_iso())
        vals.append(receipt_id)
        conn.execute(f"UPDATE cash_receipt_forecast SET {', '.join(set_parts)} WHERE receipt_id = ?", vals)
        log_audit(conn, "cash_receipt_forecast", receipt_id, "update", old_value=old, new_value=payload.model_dump(exclude_unset=True, mode="json"), actor_id="user")
        return row_to_dict(conn.execute("SELECT * FROM cash_receipt_forecast WHERE receipt_id = ?", (receipt_id,)).fetchone())


@router.get("/obligations")
def list_obligations() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """SELECT o.*, p.project_code, p.name AS project_name, v.name AS vendor_name,
                      COALESCE(SUM(pt.amount), 0) AS paid_amount
               FROM payment_obligation o
               JOIN project p ON p.project_id = o.project_id
               LEFT JOIN vendor v ON v.vendor_id = o.vendor_id
               LEFT JOIN payment_transaction pt ON pt.obligation_id = o.obligation_id
               GROUP BY o.obligation_id
               ORDER BY o.due_date ASC"""
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["outstanding_amount"] = float(max(Decimal("0.00"), to_decimal(d["amount"]) - to_decimal(d["paid_amount"])))
            d["is_mandatory"] = bool(d["is_mandatory"])
            d["is_locked"] = bool(d["is_locked"])
            d["included_in_milestone_cost"] = bool(d["included_in_milestone_cost"])
            out.append(d)
        return out


@router.post("/obligations", status_code=status.HTTP_201_CREATED)
def create_obligation(payload: ObligationCreate) -> dict[str, Any]:
    oid = new_id()
    try:
        with db_session() as conn:
            conn.execute(
                """INSERT INTO payment_obligation (
                       obligation_id, project_id, vendor_id, milestone_id, invoice_reference,
                       description, amount, currency, due_date, priority, obligation_status,
                       is_mandatory, is_locked, included_in_milestone_cost, late_penalty_daily
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved', ?, ?, ?, ?)""",
                (
                    oid, payload.project_id, payload.vendor_id, payload.milestone_id,
                    payload.invoice_reference, payload.description, str(payload.amount),
                    payload.currency.upper(), payload.due_date.isoformat(), payload.priority,
                    1 if payload.is_mandatory else 0, 1 if payload.is_locked else 0,
                    1 if payload.included_in_milestone_cost else 0, str(payload.late_penalty_daily),
                ),
            )
            log_audit(conn, "payment_obligation", oid, "create", new_value=payload.model_dump(mode="json"), actor_id="user")
            return row_to_dict(conn.execute("SELECT * FROM payment_obligation WHERE obligation_id = ?", (oid,)).fetchone())
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/payments", status_code=status.HTTP_201_CREATED)
def record_payment(payload: PaymentCreate) -> dict[str, Any]:
    """Record an actual bank outflow payment against an obligation (with overpayment guard)."""
    try:
        with db_session() as conn:
            if payload.obligation_id:
                obl = conn.execute("SELECT * FROM payment_obligation WHERE obligation_id = ?", (payload.obligation_id,)).fetchone()
                if not obl:
                    raise HTTPException(status_code=404, detail="Payment obligation not found.")
                paid_row = conn.execute(
                    "SELECT COALESCE(SUM(amount), 0) AS paid FROM payment_transaction WHERE obligation_id = ?",
                    (payload.obligation_id,),
                ).fetchone()
                outstanding = to_decimal(obl["amount"]) - to_decimal(paid_row["paid"])
                if payload.amount > outstanding and not payload.exception_reason:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Payment amount ({payload.amount}) exceeds outstanding obligation balance ({outstanding}). Provide exception_reason to override.",
                    )

            tid = new_id()
            pid_pay = new_id()
            conn.execute(
                """INSERT INTO cash_transaction (
                       transaction_id, account_id, project_id, transaction_type, amount,
                       transaction_date, reference, description, source
                   ) VALUES (?, ?, ?, 'outflow', ?, ?, ?, ?, 'payment_record')""",
                (
                    tid, payload.account_id, payload.project_id,
                    str(payload.amount), payload.transaction_date.isoformat(),
                    payload.reference, payload.description,
                ),
            )
            conn.execute(
                """INSERT INTO payment_transaction (payment_id, obligation_id, transaction_id, amount, paid_at, exception_reason)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (pid_pay, payload.obligation_id, tid, str(payload.amount), utc_now_iso(), payload.exception_reason),
            )

            # Update latest snapshot balance on account
            snap = conn.execute(
                "SELECT * FROM cash_snapshot WHERE account_id = ? ORDER BY as_of DESC LIMIT 1",
                (payload.account_id,),
            ).fetchone()
            if snap:
                new_bal = to_decimal(snap["balance"]) - payload.amount
                new_avail = to_decimal(snap["available_balance"]) - payload.amount
                conn.execute(
                    """INSERT INTO cash_snapshot (snapshot_id, account_id, balance, available_balance, earmarked_balance, as_of, source_ref)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (new_id(), payload.account_id, str(new_bal), str(new_avail), snap["earmarked_balance"], utc_now_iso(), payload.reference),
                )

            if payload.obligation_id:
                new_paid = conn.execute(
                    "SELECT COALESCE(SUM(amount), 0) AS paid FROM payment_transaction WHERE obligation_id = ?",
                    (payload.obligation_id,),
                ).fetchone()["paid"]
                obl_amt = to_decimal(conn.execute("SELECT amount FROM payment_obligation WHERE obligation_id = ?", (payload.obligation_id,)).fetchone()["amount"])
                new_status = "paid" if to_decimal(new_paid) >= obl_amt else "partially_paid"
                conn.execute("UPDATE payment_obligation SET obligation_status = ? WHERE obligation_id = ?", (new_status, payload.obligation_id))

            log_audit(conn, "payment_transaction", pid_pay, "payment_recorded", new_value=payload.model_dump(mode="json"), actor_id=payload.approved_by, reason=payload.exception_reason)
            return {
                "payment_id": pid_pay,
                "transaction_id": tid,
                "amount": float(payload.amount),
                "reference": payload.reference,
            }
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/vendors")
def list_vendors() -> list[dict[str, Any]]:
    with db_session() as conn:
        return rows_to_dicts(conn.execute("SELECT * FROM vendor ORDER BY name").fetchall())


@router.get("/commitments")
def list_commitments() -> list[dict[str, Any]]:
    with db_session() as conn:
        return rows_to_dicts(conn.execute(
            """SELECT c.*, p.project_code, p.name AS project_name
               FROM site_financial_commitment c
               JOIN project p ON p.project_id = c.project_id
               ORDER BY p.project_code, c.start_date"""
        ).fetchall())
