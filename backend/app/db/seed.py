"""Illustrative demo seed dataset for MSCCOE.

IMPORTANT:
All figures below are ILLUSTRATIVE sample data created to demonstrate and verify
the MSCCOE optimization engine, APIs, and dashboard while real project records
listed in Section 23 of the Technical Design Document are being collected.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta

from app.db.database import db_session, log_audit, new_id

DEFAULT_PLANNING_DATE = date(2026, 12, 24)


def _d(base: date, offset_days: int) -> str:
    return (base + timedelta(days=offset_days)).isoformat()


def seed_demo_data(conn: sqlite3.Connection, planning_date: date = DEFAULT_PLANNING_DATE, force: bool = False) -> dict:
    """Populate the database with a realistic 7-site Indian construction portfolio."""
    existing = conn.execute("SELECT COUNT(*) AS cnt FROM project").fetchone()["cnt"]
    if existing > 0 and not force:
        return {"seeded": False, "reason": "Database already contains projects", "project_count": existing}

    if force:
        # Clean mutable operational tables (audit_log/approval remain immutable if present)
        for tbl in [
            "decision_override", "recommended_allocation", "schedule_plan",
            "recommendation", "optimization_scenario", "optimization_run",
            "payment_transaction", "payment_obligation", "site_financial_commitment",
            "cash_receipt_forecast", "cash_transaction", "cash_snapshot", "cash_account",
            "resource_capacity", "milestone_resource", "milestone_cost",
            "milestone_dependency", "handover_check", "handover_requirement",
            "progress_update", "project_milestone", "project", "resource_type", "vendor",
        ]:
            try:
                conn.execute(f"DELETE FROM {tbl}")
            except sqlite3.OperationalError:
                pass

    pdate = planning_date
    now_iso = f"{pdate.isoformat()}T08:00:00Z"
    source_tag = "DEMO_SEED_V1"

    # 1. Vendors
    vendors = [
        ("Kaveri Elevators Pvt Ltd", "lifts_equipment", {"city": "Bengaluru", "phone": "+91-80-4001-1200"}),
        ("Surya Power & HT Systems", "electrical", {"city": "Hyderabad", "phone": "+91-40-2311-9040"}),
        ("Deccan MEP Contractors", "plumbing", {"city": "Pune", "phone": "+91-20-6620-4410"}),
        ("Apex Interiors & Finishes", "finishes", {"city": "Mumbai", "phone": "+91-22-4190-7788"}),
        ("Metro Fire & Safety Corp", "inspection", {"city": "Chennai", "phone": "+91-44-2815-6630"}),
        ("Navbharat Civil Works", "structure", {"city": "Ahmedabad", "phone": "+91-79-2658-3320"}),
    ]
    vendor_ids: dict[str, str] = {}
    for name, trade, contact in vendors:
        vid = new_id()
        vendor_ids[name] = vid
        conn.execute(
            "INSERT INTO vendor (vendor_id, name, trade, contact_details, status) VALUES (?, ?, ?, ?, 'active')",
            (vid, name, trade, json.dumps(contact)),
        )

    # 2. Cash Accounts, Historical Reconciled Transactions & Opening Snapshots
    # Total opening available cash = ₹4.50 Cr (₹45,000,000)
    # Operating Current Account: ₹3.40 Cr | Escrow Account: ₹1.10 Cr
    acc_op = new_id()
    acc_esc = new_id()
    conn.execute(
        """INSERT INTO cash_account (account_id, account_name, bank_name, account_number_mask, account_type, currency, is_restricted, is_active)
           VALUES (?, 'HDFC Operating Current', 'HDFC Bank', 'XXXX-4821', 'operating', 'INR', 0, 1)""",
        (acc_op,),
    )
    conn.execute(
        """INSERT INTO cash_account (account_id, account_name, bank_name, account_number_mask, account_type, currency, is_restricted, is_active)
           VALUES (?, 'ICICI Project Escrow', 'ICICI Bank', 'XXXX-9104', 'escrow', 'INR', 0, 1)""",
        (acc_esc,),
    )

    # Reconciled historical ledger entries summing exactly to ₹3.40 Cr and ₹1.10 Cr
    hist_txs = [
        (acc_op, "opening", "42000000.00", _d(pdate, -15), "OPEN-HDFC-001", "Opening bank balance", "bank_import"),
        (acc_op, "inflow", "6500000.00", _d(pdate, -8), "UTR-20261216-011", "Customer tranche - Emerald Heights", "bank_import"),
        (acc_op, "outflow", "9800000.00", _d(pdate, -5), "NEFT-20261219-042", "Civil & finishing RA bill settlement", "bank_import"),
        (acc_op, "outflow", "4700000.00", _d(pdate, -2), "NEFT-20261222-078", "Electrical switchgear vendor payment", "bank_import"),
        (acc_esc, "opening", "13500000.00", _d(pdate, -15), "OPEN-ICICI-001", "Opening escrow balance", "bank_import"),
        (acc_esc, "outflow", "2500000.00", _d(pdate, -4), "ESC-20261220-019", "Statutory utility deposit release", "bank_import"),
    ]
    for acc_id, ttype, amt, tdate, ref, desc, src in hist_txs:
        conn.execute(
            """INSERT INTO cash_transaction (transaction_id, account_id, transaction_type, amount, transaction_date, reference, description, source, source_ref)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (new_id(), acc_id, ttype, amt, tdate, ref, desc, src, source_tag),
        )

    conn.execute(
        """INSERT INTO cash_snapshot (snapshot_id, account_id, balance, available_balance, earmarked_balance, as_of, source_ref)
           VALUES (?, ?, '34000000.00', '34000000.00', '2000000.00', ?, ?)""",
        (new_id(), acc_op, now_iso, source_tag),
    )
    conn.execute(
        """INSERT INTO cash_snapshot (snapshot_id, account_id, balance, available_balance, earmarked_balance, as_of, source_ref)
           VALUES (?, ?, '11000000.00', '11000000.00', '0.00', ?, ?)""",
        (new_id(), acc_esc, now_iso, source_tag),
    )

    # 3. Shared Resource Types & 90-Day Daily Capacity
    resources_def = [
        ("Lift Installation Team", "team", 1, "Specialist passenger & service lift erection crew (bottleneck across sites)."),
        ("HT Electrical Testing Crew", "crew", 2, "High-tension panel testing, earthing & CEIG commissioning crew."),
        ("MEP Commissioning Team", "team", 2, "Integrated plumbing, fire hydrant & pressure testing team."),
        ("Finishing Gang", "gang", 4, "Skilled flooring, painting, doors & fixture installation gang."),
    ]
    res_ids: dict[str, str] = {}
    for rname, unit, cap, desc in resources_def:
        rid = new_id()
        res_ids[rname] = rid
        conn.execute(
            "INSERT INTO resource_type (resource_type_id, name, unit, is_shared, description) VALUES (?, ?, ?, 1, ?)",
            (rid, rname, unit, desc),
        )
        for day_offset in range(0, 120):
            # Realistic brief festival maintenance dip for Finishing Gang on days 7-9
            day_cap = cap
            if rname == "Lift Installation Team" and 18 <= day_offset <= 22:
                day_cap = 1
            conn.execute(
                """INSERT INTO resource_capacity (capacity_id, resource_type_id, available_date, capacity, location)
                   VALUES (?, ?, ?, ?, 'PORTFOLIO')""",
                (new_id(), rid, _d(pdate, day_offset), day_cap),
            )

    # 4. Projects (7 realistic Indian residential & commercial sites)
    # Designed so Conservative/Base/Optimistic scenarios yield genuinely distinct handover counts!
    projects_spec = [
        {
            "code": "SITE-001",
            "name": "Emerald Heights Tower A",
            "location": "Bengaluru, KA",
            "status": "active",
            "target": _d(pdate, 35),
            "priority_rank": 1,
            "interruption_cost": "450000.00",
            "general_site_cost": "350000.00",
            "approval_overhead": "180000.00",
            "delay_penalty_daily": "25000.00",
            "owner": "R. Kulkarni",
            "preservation_daily": "18000.00",
            "milestones": [
                ("STR", "Structural Completion", "structure", 0, 0, "completed", 100, 100, "0.00", [], "0.00", None, None, True),
                ("FIN", "Flooring & Final Painting", "finishes", 10, 10, "not_started", 65, 60, "3400000.00", [("Finishing Gang", 1)], "0.00", None, None, True),
                ("ELE", "HT Electrical Testing & CEIG", "electrical", 7, 7, "not_started", 40, 35, "1800000.00", [("HT Electrical Testing Crew", 1)], "0.00", None, None, True),
                ("SNG", "Snagging & Defect Rectification", "snagging", 5, 5, "not_started", 0, 0, "900000.00", [("Finishing Gang", 1)], "0.00", None, None, True),
                ("APP", "Fire NOC & Occupancy Approval", "approval", 6, 6, "not_started", 0, 0, "700000.00", [], "0.00", None, None, True),
                ("DOC", "Handover Documentation Pack", "documentation", 3, 3, "not_started", 0, 0, "200000.00", [], "0.00", None, None, True),
            ],
            "deps": [("STR", "FIN"), ("STR", "ELE"), ("FIN", "SNG"), ("ELE", "SNG"), ("SNG", "APP"), ("APP", "DOC")],
            "handover_reqs": [
                ("construction", "All residential floors finishing verified", "FIN", "pending"),
                ("statutory", "Fire Department NOC issued", "APP", "pending"),
                ("utility", "Permanent BESCOM HT power energized", "ELE", "pending"),
                ("snagging", "Zero critical snag defects open", "SNG", "pending"),
                ("documentation", "As-built drawings & handover dossier signed", "DOC", "pending"),
            ],
        },
        {
            "code": "SITE-002",
            "name": "Skyline Residency Block B",
            "location": "Pune, MH",
            "status": "active",
            "target": _d(pdate, 55),
            "priority_rank": 2,
            "interruption_cost": "650000.00",
            "general_site_cost": "520000.00",
            "approval_overhead": "240000.00",
            "delay_penalty_daily": "30000.00",
            "owner": "M. Deshmukh",
            "preservation_daily": "22000.00",
            "milestones": [
                ("PLM", "Plumbing & Fire Hydrant Testing", "plumbing", 9, 9, "not_started", 50, 45, "2200000.00", [("MEP Commissioning Team", 1)], "0.00", None, None, True),
                ("FIN", "Flooring, Doors & Fixtures", "finishes", 14, 14, "not_started", 35, 30, "4600000.00", [("Finishing Gang", 1)], "0.00", None, None, True),
                ("LFT", "Lift Installation & Certification", "lifts_equipment", 16, 16, "not_started", 20, 25, "5400000.00", [("Lift Installation Team", 1)], "150000.00", None, None, True),
                ("UTL", "Permanent Water & Sewerage Link", "utilities", 8, 8, "not_started", 10, 10, "1400000.00", [], "0.00", None, None, True),
                ("SNG", "Final Inspection & Snagging", "snagging", 6, 6, "not_started", 0, 0, "800000.00", [("Finishing Gang", 1)], "0.00", None, None, True),
                ("APP", "PMC Occupancy Certificate", "approval", 9, 9, "not_started", 0, 0, "900000.00", [], "0.00", None, None, True),
            ],
            "deps": [("PLM", "FIN"), ("PLM", "UTL"), ("FIN", "SNG"), ("LFT", "SNG"), ("UTL", "APP"), ("SNG", "APP")],
            "handover_reqs": [
                ("construction", "Lift safety load test & license", "LFT", "pending"),
                ("utility", "Permanent municipal water & STP link", "UTL", "pending"),
                ("inspection", "Final MEP pressure test sign-off", "PLM", "pending"),
                ("statutory", "PMC Occupancy Certificate received", "APP", "pending"),
            ],
        },
        {
            "code": "SITE-003",
            "name": "Harbourview Suites",
            "location": "Chennai, TN",
            "status": "active",
            "target": _d(pdate, 45),
            "priority_rank": 3,
            "interruption_cost": "500000.00",
            "general_site_cost": "410000.00",
            "approval_overhead": "190000.00",
            "delay_penalty_daily": "22000.00",
            "owner": "S. Subramanian",
            "preservation_daily": "16000.00",
            "milestones": [
                ("EXT", "External Drainage & Approach Road", "external_works", 10, 10, "not_started", 40, 40, "2600000.00", [], "0.00", None, None, True),
                ("ELE", "Electrical Finishing & DG Sync", "electrical", 11, 11, "not_started", 45, 50, "2900000.00", [("HT Electrical Testing Crew", 1)], "0.00", None, None, True),
                ("FIN", "Lobby Interiors & Glass Balustrades", "finishes", 12, 12, "not_started", 30, 35, "3100000.00", [("Finishing Gang", 1)], "0.00", None, None, True),
                ("SNG", "Final Inspection & Snagging", "snagging", 5, 5, "not_started", 0, 0, "650000.00", [("Finishing Gang", 1)], "0.00", None, None, True),
                ("APP", "CMDA Completion & Handover Pack", "approval", 8, 8, "not_started", 0, 0, "850000.00", [], "0.00", None, None, True),
            ],
            "deps": [("EXT", "SNG"), ("ELE", "SNG"), ("FIN", "SNG"), ("SNG", "APP")],
            "handover_reqs": [
                ("construction", "External approach & drainage complete", "EXT", "pending"),
                ("utility", "DG synchronization & TANGEDCO meter", "ELE", "pending"),
                ("statutory", "CMDA Completion Certificate", "APP", "pending"),
                ("snagging", "Suite walkthrough defects cleared", "SNG", "pending"),
            ],
        },
        {
            "code": "SITE-004",
            "name": "Metro Park Commercial",
            "location": "Hyderabad, TS",
            "status": "active",
            "target": _d(pdate, 70),
            "priority_rank": 4,
            "interruption_cost": "780000.00",
            "general_site_cost": "680000.00",
            "approval_overhead": "290000.00",
            "delay_penalty_daily": "35000.00",
            "owner": "V. Reddy",
            "preservation_daily": "25000.00",
            "milestones": [
                ("MAS", "Remaining Masonry & Plastering", "masonry_plaster", 12, 12, "not_started", 55, 50, "3200000.00", [], "0.00", None, None, True),
                ("MEP", "Electrical & Plumbing First Fix", "plumbing", 13, 13, "not_started", 25, 20, "4800000.00", [("MEP Commissioning Team", 1)], "0.00", None, None, True),
                ("LFT", "High-Speed Lift Installation", "lifts_equipment", 18, 18, "not_started", 0, 10, "6200000.00", [("Lift Installation Team", 1)], "200000.00", None, None, True),
                ("FIN", "Facade Glazing & Floor Finishes", "finishes", 14, 14, "not_started", 10, 10, "3800000.00", [("Finishing Gang", 1)], "0.00", None, None, True),
                ("INS", "GHMC Inspection & Fire Clearance", "inspection", 7, 7, "not_started", 0, 0, "950000.00", [], "0.00", None, None, True),
                ("DOC", "Occupancy & Commercial Handover", "approval", 7, 7, "not_started", 0, 0, "750000.00", [], "0.00", None, None, True),
            ],
            "deps": [("MAS", "MEP"), ("MAS", "LFT"), ("MEP", "FIN"), ("LFT", "INS"), ("FIN", "INS"), ("INS", "DOC")],
            "handover_reqs": [
                ("construction", "All MEP shafts commissioned", "MEP", "pending"),
                ("construction", "High-speed lift certified", "LFT", "pending"),
                ("statutory", "GHMC Occupancy Clearance", "DOC", "pending"),
                ("inspection", "Commercial fire safety sign-off", "INS", "pending"),
            ],
        },
        {
            "code": "SITE-005",
            "name": "Greenfield Villas Phase 2",
            "location": "Mumbai, MH",
            "status": "active",
            "target": _d(pdate, 78),
            "priority_rank": 5,
            "interruption_cost": "900000.00",
            "general_site_cost": "750000.00",
            "approval_overhead": "310000.00",
            "delay_penalty_daily": "40000.00",
            "owner": "A. Mehta",
            "preservation_daily": "28000.00",
            "milestones": [
                ("MAS", "Compound Wall & External Plaster", "masonry_plaster", 15, 15, "not_started", 35, 40, "4900000.00", [], "0.00", None, None, True),
                ("ELE", "Underground Cabling & Substation", "electrical", 14, 14, "not_started", 15, 15, "5800000.00", [("HT Electrical Testing Crew", 1)], "0.00", None, None, True),
                ("FIN", "Villa Flooring & Sanitaryware", "finishes", 18, 18, "not_started", 10, 12, "7600000.00", [("Finishing Gang", 1)], "0.00", None, None, True),
                ("UTL", "Municipal Water & Rainwater Link", "utilities", 12, 12, "not_started", 0, 0, "2800000.00", [], "0.00", None, None, True),
                ("APP", "BMC Inspection & OC", "approval", 10, 10, "not_started", 0, 0, "1400000.00", [], "0.00", None, None, True),
            ],
            "deps": [("MAS", "ELE"), ("MAS", "FIN"), ("ELE", "UTL"), ("FIN", "APP"), ("UTL", "APP")],
            "handover_reqs": [
                ("utility", "Permanent BMC water connection", "UTL", "pending"),
                ("statutory", "BMC Occupancy Certificate", "APP", "pending"),
                ("snagging", "Villa client snag sign-off", "FIN", "pending"),
            ],
        },
        {
            "code": "SITE-006",
            "name": "Sunrise Tech Annex",
            "location": "Noida, UP",
            "status": "active",
            "target": _d(pdate, 82),
            "priority_rank": 6,
            "interruption_cost": "550000.00",
            "general_site_cost": "490000.00",
            "approval_overhead": "260000.00",
            "delay_penalty_daily": "18000.00",
            "owner": "P. Sharma",
            "preservation_daily": "19000.00",
            "milestones": [
                ("FIN", "Office Floor Finishes & HVAC Ducts", "finishes", 15, 15, "not_started", 40, 38, "5200000.00", [("Finishing Gang", 1)], "0.00", None, None, True),
                ("ELE", "Transformer & Electrical Panel Test", "electrical", 10, 10, "not_started", 30, 28, "3400000.00", [("HT Electrical Testing Crew", 1)], "0.00", None, None, True),
                ("ENV", "Environmental & Statutory Clearance", "approval", 35, 35, "not_started", 10, 50, "1800000.00", [], "0.00", None, None, True),
                ("SNG", "Final Walkthrough & Snagging", "snagging", 7, 7, "not_started", 0, 0, "900000.00", [("Finishing Gang", 1)], "0.00", None, None, True),
                ("DOC", "Handover & Fit-Out Permit", "documentation", 5, 5, "not_started", 0, 0, "600000.00", [], "0.00", None, None, True),
            ],
            "deps": [("FIN", "SNG"), ("ELE", "SNG"), ("SNG", "DOC"), ("ENV", "DOC")],
            "handover_reqs": [
                ("statutory", "UPPCB Environmental & Authority NOC", "ENV", "pending"),
                ("inspection", "Electrical safety audit complete", "ELE", "pending"),
                ("documentation", "Tenant fit-out handover dossier", "DOC", "pending"),
            ],
        },
        {
            "code": "SITE-007",
            "name": "Lotus Courtyard Wing C",
            "location": "Ahmedabad, GJ",
            "status": "active",
            "target": _d(pdate, 118),
            "priority_rank": 7,
            "interruption_cost": "700000.00",
            "general_site_cost": "620000.00",
            "approval_overhead": "220000.00",
            "delay_penalty_daily": "15000.00",
            "owner": "K. Patel",
            "preservation_daily": "15000.00",
            "milestones": [
                ("STR", "Upper Floor RCC Structure", "structure", 34, 34, "not_started", 25, 30, "12800000.00", [], "0.00", None, None, True),
                ("MAS", "Blockwork & Internal Plastering", "masonry_plaster", 26, 26, "not_started", 0, 0, "6400000.00", [], "0.00", None, None, True),
                ("MEP", "Full Electrical & Plumbing Works", "plumbing", 24, 24, "not_started", 0, 0, "7200000.00", [("MEP Commissioning Team", 1)], "0.00", None, None, True),
                ("FIN", "Flooring, Painting & Fixtures", "finishes", 20, 20, "not_started", 0, 0, "5800000.00", [("Finishing Gang", 1)], "0.00", None, None, True),
                ("APP", "AMC Building Use Permission", "approval", 12, 12, "not_started", 0, 0, "1200000.00", [], "0.00", None, None, True),
            ],
            "deps": [("STR", "MAS"), ("MAS", "MEP"), ("MEP", "FIN"), ("FIN", "APP")],
            "handover_reqs": [
                ("construction", "Structural RCC certification", "STR", "pending"),
                ("statutory", "AMC Building Use (BU) Permission", "APP", "pending"),
            ],
        },
    ]

    proj_ids: dict[str, str] = {}
    ms_ids_by_proj: dict[str, dict[str, str]] = {}

    for p in projects_spec:
        pid = new_id()
        proj_ids[p["code"]] = pid
        ms_ids_by_proj[p["code"]] = {}
        conn.execute(
            """INSERT INTO project (
                   project_id, project_code, name, location, status, target_handover_date,
                   priority_rank, is_locked, pause_allowed, interruption_cost,
                   general_site_cost, approval_overhead, delay_penalty_daily,
                   currency, source_ref, last_verified_at, owner_name
               ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?, ?, ?, 'INR', ?, ?, ?)""",
            (
                pid, p["code"], p["name"], p["location"], p["status"], p["target"],
                p["priority_rank"], p["interruption_cost"], p["general_site_cost"],
                p["approval_overhead"], p["delay_penalty_daily"], source_tag, now_iso, p["owner"],
            ),
        )

        # Daily site preservation commitment over the 90-day horizon
        conn.execute(
            """INSERT INTO site_financial_commitment (
                   commitment_id, project_id, commitment_type, description,
                   amount, currency, frequency, start_date, end_date, is_mandatory, source_ref
               ) VALUES (?, ?, 'site_preservation', 'Security, safety & minimum site preservation', ?, 'INR', 'daily', ?, ?, 1, ?)""",
            (new_id(), pid, p["preservation_daily"], _d(pdate, 0), _d(pdate, 89), source_tag),
        )

        for (code, name, cat, dur, rem_dur, st, phys, fin, rem_cost, req_res, fixed_cost, astart, afinish, mand) in p["milestones"]:
            mid = new_id()
            ms_ids_by_proj[p["code"]][code] = mid
            conn.execute(
                """INSERT INTO project_milestone (
                       milestone_id, project_id, code, name, category, duration_days,
                       remaining_duration_days, is_mandatory, status, actual_progress,
                       financial_progress, fixed_start_cost, actual_start, actual_finish,
                       is_verified, verified_by, source_ref, last_updated
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)""",
                (
                    mid, pid, code, name, cat, dur, rem_dur, 1 if mand else 0,
                    st, phys, fin, fixed_cost, astart, afinish, p["owner"], source_tag, now_iso,
                ),
            )
            if float(rem_cost) > 0:
                conn.execute(
                    """INSERT INTO milestone_cost (
                           cost_id, milestone_id, cost_category, estimated_remaining,
                           baseline_budget, amount_paid, currency, confidence_class, source_ref, last_updated
                       ) VALUES (?, ?, ?, ?, ?, ?, 'INR', 'high', ?, ?)""",
                    (
                        new_id(), mid, cat, rem_cost,
                        f"{float(rem_cost) * 1.45:.2f}",
                        f"{float(rem_cost) * 0.45:.2f}",
                        source_tag, now_iso,
                    ),
                )
            for rname, qty in req_res:
                conn.execute(
                    """INSERT INTO milestone_resource (requirement_id, milestone_id, resource_type_id, quantity)
                       VALUES (?, ?, ?, ?)""",
                    (new_id(), mid, res_ids[rname], qty),
                )

        for pred_code, succ_code in p["deps"]:
            conn.execute(
                """INSERT INTO milestone_dependency (dependency_id, predecessor_id, successor_id, dependency_type, lag_days, source_ref)
                   VALUES (?, ?, ?, 'FS', 0, ?)""",
                (new_id(), ms_ids_by_proj[p["code"]][pred_code], ms_ids_by_proj[p["code"]][succ_code], source_tag),
            )

        for rtype, desc, linked_code, chk_status in p["handover_reqs"]:
            req_id = new_id()
            linked_mid = ms_ids_by_proj[p["code"]].get(linked_code) if linked_code else None
            conn.execute(
                """INSERT INTO handover_requirement (requirement_id, project_id, milestone_id, requirement_type, description, is_mandatory, source_ref)
                   VALUES (?, ?, ?, ?, ?, 1, ?)""",
                (req_id, pid, linked_mid, rtype, desc, source_tag),
            )
            conn.execute(
                """INSERT INTO handover_check (check_id, requirement_id, status, notes)
                   VALUES (?, ?, ?, ?)""",
                (new_id(), req_id, chk_status, "Seeded checklist item"),
            )

        # Latest progress update
        avg_phys = sum(m[6] for m in p["milestones"]) / len(p["milestones"])
        avg_fin = sum(m[7] for m in p["milestones"]) / len(p["milestones"])
        conn.execute(
            """INSERT INTO progress_update (
                   update_id, project_id, physical_progress, financial_progress,
                   reported_at, reported_by, verification_status, notes, source_ref
               ) VALUES (?, ?, ?, ?, ?, ?, 'verified', 'Initial verified site baseline snapshot', ?)""",
            (new_id(), pid, round(avg_phys, 2), round(avg_fin, 2), now_iso, p["owner"], source_tag),
        )

    # 5. Expected Cash Receipts across confidence classes
    receipts = [
        ("SITE-001", "Flat buyers — Final possession demand (Batch A)", _d(pdate, 10), "8000000.00", "0.9800", "confirmed", "REC-001"),
        ("SITE-002", "Bank home loan disbursement — Block B", _d(pdate, 24), "10500000.00", "0.9500", "confirmed", "REC-002"),
        ("SITE-003", "Anchor unit milestone receipt — Harbourview", _d(pdate, 18), "12000000.00", "0.8500", "high", "REC-003"),
        ("SITE-004", "Commercial lease deposit tranche", _d(pdate, 34), "14500000.00", "0.8000", "high", "REC-004"),
        ("SITE-005", "Villa phase 2 buyer installment", _d(pdate, 48), "9500000.00", "0.6500", "medium", "REC-005"),
        ("SITE-006", "Tech annex corporate buyer tranche", _d(pdate, 29), "16000000.00", "0.4000", "low", "REC-006"),
        ("SITE-002", "Clubhouse & parking receipts", _d(pdate, 44), "11000000.00", "0.3500", "low", "REC-007"),
    ]
    for pcode, payer, edate, amt, prob, conf, ref in receipts:
        conn.execute(
            """INSERT INTO cash_receipt_forecast (
                   receipt_id, project_id, payer_name, expected_date, amount, currency,
                   probability, confidence_class, status, reference, source_ref, last_updated
               ) VALUES (?, ?, ?, ?, ?, 'INR', ?, ?, 'expected', ?, ?, ?)""",
            (new_id(), proj_ids[pcode], payer, edate, amt, prob, conf, ref, source_tag, now_iso),
        )

    # 6. Mandatory Contractual Payment Obligations (NOT double-counted in milestone costs)
    obligations = [
        ("SITE-001", "Metro Fire & Safety Corp", "INV-2026-101", "Certified prior-month fire equipment bill", "1200000.00", _d(pdate, 6), "critical", 1),
        ("SITE-002", "Kaveri Elevators Pvt Ltd", "INV-2026-102", "Contractual lift factory dispatch advance", "1800000.00", _d(pdate, 14), "high", 1),
        ("SITE-003", "Surya Power & HT Systems", "INV-2026-103", "Prior HT cable supply retention release", "950000.00", _d(pdate, 21), "high", 1),
        ("SITE-004", "Deccan MEP Contractors", "INV-2026-104", "Prior completed riser billing", "1600000.00", _d(pdate, 27), "high", 1),
        ("SITE-005", "Apex Interiors & Finishes", "INV-2026-105", "Material import commitment LC settlement", "2100000.00", _d(pdate, 38), "critical", 1),
        ("SITE-007", "Navbharat Civil Works", "INV-2026-106", "Completed podium RCC retention payment", "1500000.00", _d(pdate, 16), "high", 1),
    ]
    for pcode, vname, inv, desc, amt, ddate, prio, mand in obligations:
        conn.execute(
            """INSERT INTO payment_obligation (
                   obligation_id, project_id, vendor_id, invoice_reference, description,
                   amount, currency, due_date, priority, obligation_status, is_mandatory,
                   is_locked, included_in_milestone_cost, source_ref
               ) VALUES (?, ?, ?, ?, ?, ?, 'INR', ?, ?, 'approved', ?, 0, 0, ?)""",
            (new_id(), proj_ids[pcode], vendor_ids[vname], inv, desc, amt, ddate, prio, mand, source_tag),
        )

    log_audit(
        conn,
        entity_type="system",
        entity_id="seed_demo",
        action="seed_initialized",
        new_value={"projects": len(projects_spec), "planning_date": pdate.isoformat(), "illustrative": True},
        actor_id="system",
        reason="Initial illustrative demo portfolio seed",
    )

    return {
        "seeded": True,
        "planning_date": pdate.isoformat(),
        "project_count": len(projects_spec),
        "opening_cash": 45000000.0,
        "receipt_count": len(receipts),
        "obligation_count": len(obligations),
        "note": "Illustrative sample dataset — replace with validated project records before operational use.",
    }
