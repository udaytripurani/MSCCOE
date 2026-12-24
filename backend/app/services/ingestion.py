"""CSV spreadsheet ingestion service with validation and row traceability."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from datetime import date
from typing import Any

from app.db.database import log_audit, new_id, to_decimal, utc_now_iso


def import_bank_transactions_csv(
    conn: sqlite3.Connection,
    csv_text: str,
    filename: str = "transactions.csv",
    uploaded_by: str = "user",
) -> dict[str, Any]:
    """Import bank transactions CSV with duplicate reference detection.

    Expected columns: account_name, transaction_type, amount, transaction_date, reference, description
    """
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    total = 0
    imported = 0
    errors: list[dict[str, Any]] = []
    batch_id = new_id()

    accounts = {
        r["account_name"].strip().lower(): r["account_id"]
        for r in conn.execute("SELECT account_id, account_name FROM cash_account").fetchall()
    }

    for idx, row in enumerate(reader, start=2):
        total += 1
        try:
            acc_name = (row.get("account_name") or "").strip().lower()
            acc_id = accounts.get(acc_name)
            if not acc_id:
                raise ValueError(f"Unknown account_name '{row.get('account_name')}'")
            ttype = (row.get("transaction_type") or "").strip().lower()
            if ttype not in ("inflow", "outflow", "transfer_in", "transfer_out", "opening"):
                raise ValueError(f"Invalid transaction_type '{ttype}'")
            amt = to_decimal(row.get("amount"))
            if amt < 0:
                raise ValueError("Amount cannot be negative")
            tdate = date.fromisoformat((row.get("transaction_date") or "").strip()).isoformat()
            ref = (row.get("reference") or "").strip()
            if not ref:
                raise ValueError("Missing transaction reference")

            existing = conn.execute(
                "SELECT 1 FROM cash_transaction WHERE reference = ?", (ref,)
            ).fetchone()
            if existing:
                raise ValueError(f"Duplicate reference '{ref}'")

            conn.execute(
                """INSERT INTO cash_transaction (
                       transaction_id, account_id, transaction_type, amount,
                       transaction_date, reference, description, source, source_ref
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, 'csv_import', ?)""",
                (
                    new_id(), acc_id, ttype, str(amt), tdate, ref,
                    (row.get("description") or "").strip(), f"{filename}:row_{idx}",
                ),
            )
            imported += 1
        except Exception as exc:
            errors.append({"row": idx, "error": str(exc)})

    conn.execute(
        """INSERT INTO import_batch (batch_id, import_type, filename, total_rows, imported_rows, error_rows, errors_json, uploaded_by, created_at)
           VALUES (?, 'bank_transactions', ?, ?, ?, ?, ?, ?, ?)""",
        (batch_id, filename, total, imported, len(errors), json.dumps(errors), uploaded_by, utc_now_iso()),
    )
    log_audit(conn, "import_batch", batch_id, "import_transactions", new_value={"imported": imported, "errors": len(errors)}, actor_id=uploaded_by)

    return {
        "batch_id": batch_id,
        "import_type": "bank_transactions",
        "filename": filename,
        "total_rows": total,
        "imported_rows": imported,
        "error_rows": len(errors),
        "errors": errors,
    }


def import_receipts_csv(
    conn: sqlite3.Connection,
    csv_text: str,
    filename: str = "receipts.csv",
    uploaded_by: str = "user",
) -> dict[str, Any]:
    """Import expected cash receipts CSV.

    Expected columns: project_code, payer_name, expected_date, amount, probability, confidence_class, reference
    """
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    total = 0
    imported = 0
    errors: list[dict[str, Any]] = []
    batch_id = new_id()

    projects = {
        r["project_code"].strip().upper(): r["project_id"]
        for r in conn.execute("SELECT project_id, project_code FROM project").fetchall()
    }

    for idx, row in enumerate(reader, start=2):
        total += 1
        try:
            pcode = (row.get("project_code") or "").strip().upper()
            pid = projects.get(pcode) if pcode else None
            if pcode and not pid:
                raise ValueError(f"Unknown project_code '{pcode}'")
            edate = date.fromisoformat((row.get("expected_date") or "").strip()).isoformat()
            amt = to_decimal(row.get("amount"))
            if amt <= 0:
                raise ValueError("Amount must be positive")
            prob = float(row.get("probability") or 0.8)
            if not (0.0 <= prob <= 1.0):
                raise ValueError("Probability must be between 0 and 1")
            conf = (row.get("confidence_class") or "high").strip().lower()
            if conf not in ("received", "confirmed", "high", "medium", "low"):
                raise ValueError(f"Invalid confidence_class '{conf}'")
            ref = (row.get("reference") or "").strip() or None
            if ref:
                dup = conn.execute("SELECT 1 FROM cash_receipt_forecast WHERE reference = ?", (ref,)).fetchone()
                if dup:
                    raise ValueError(f"Duplicate receipt reference '{ref}'")

            conn.execute(
                """INSERT INTO cash_receipt_forecast (
                       receipt_id, project_id, payer_name, expected_date, amount, currency,
                       probability, confidence_class, status, reference, source_ref, last_updated
                   ) VALUES (?, ?, ?, ?, ?, 'INR', ?, ?, 'expected', ?, ?, ?)""",
                (
                    new_id(), pid, (row.get("payer_name") or "").strip(), edate, str(amt),
                    f"{prob:.4f}", conf, ref, f"{filename}:row_{idx}", utc_now_iso(),
                ),
            )
            imported += 1
        except Exception as exc:
            errors.append({"row": idx, "error": str(exc)})

    conn.execute(
        """INSERT INTO import_batch (batch_id, import_type, filename, total_rows, imported_rows, error_rows, errors_json, uploaded_by, created_at)
           VALUES (?, 'receipts', ?, ?, ?, ?, ?, ?, ?)""",
        (batch_id, filename, total, imported, len(errors), json.dumps(errors), uploaded_by, utc_now_iso()),
    )
    log_audit(conn, "import_batch", batch_id, "import_receipts", new_value={"imported": imported, "errors": len(errors)}, actor_id=uploaded_by)

    return {
        "batch_id": batch_id,
        "import_type": "receipts",
        "filename": filename,
        "total_rows": total,
        "imported_rows": imported,
        "error_rows": len(errors),
        "errors": errors,
    }
