"""Snapshot loader creating an immutable OptimizationDataset for reproducibility."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Optional

from app.db.database import to_decimal
from app.services.scenarios import (
    build_mandatory_obligations_schedule,
    build_preservation_schedule,
    build_receipt_schedule,
)


@dataclass
class MilestoneData:
    milestone_id: str
    project_id: str
    code: str
    name: str
    category: str
    duration_days: int
    is_mandatory: bool
    status: str  # not_started, in_progress, completed, suspended, blocked
    actual_progress: float
    remaining_cost: float
    fixed_start_cost: float
    expenditure_profile: list[float]  # Fractions summing to 1.0 over max(duration_days, 1)
    resource_usage: dict[str, float]  # resource_type_id -> daily quantity
    locked_start_day: Optional[int] = None


@dataclass
class DependencyData:
    predecessor_id: str
    successor_id: str
    dependency_type: str  # FS, SS, FF, SF
    lag_days: int


@dataclass
class ProjectData:
    project_id: str
    project_code: str
    name: str
    location: str
    status: str
    target_handover_date: Optional[str]
    priority_rank: int
    is_locked: bool
    pause_allowed: bool
    interruption_cost: float
    general_site_cost: float
    approval_overhead: float
    delay_penalty_daily: float
    has_blocking_unlinked_handover_req: bool
    blocking_reasons: list[str] = field(default_factory=list)
    milestones: list[MilestoneData] = field(default_factory=list)
    dependencies: list[DependencyData] = field(default_factory=list)

    @property
    def total_remaining_milestone_cost(self) -> float:
        return round(sum(m.remaining_cost for m in self.milestones if m.status != "completed"), 2)

    @property
    def total_cost_to_handover(self) -> float:
        return round(self.total_remaining_milestone_cost + self.general_site_cost + self.approval_overhead, 2)


@dataclass
class ResourceData:
    resource_type_id: str
    name: str
    unit: str
    daily_capacity: dict[int, float]  # day 1..horizon -> capacity


@dataclass
class OptimizationDataset:
    planning_date: str
    horizon_days: int
    opening_cash: float
    minimum_cash_reserve: float
    scenario_name: str
    projects: list[ProjectData]
    resources: list[ResourceData]
    daily_receipts: dict[int, float]
    included_receipts: list[dict[str, Any]]
    daily_mandatory_obligations: dict[int, float]
    daily_preservation_total: dict[int, float]
    daily_preservation_by_project: dict[str, dict[int, float]]
    previous_schedule_starts: dict[str, int] = field(default_factory=dict)  # milestone_id -> day_index
    include_resource_constraints: bool = True
    include_site_preservation: bool = True
    include_schedule_continuity: bool = True
    objective_profile: str = "maximum_handovers_then_earliest"
    # Optional what-if controls
    fixed_funding_caps: dict[str, float] = field(default_factory=dict)  # project_id -> max spend
    min_funding_floors: dict[str, float] = field(default_factory=dict)  # project_id -> min spend
    forced_handover_projects: list[str] = field(default_factory=list)
    paused_projects: list[str] = field(default_factory=list)
    locked_projects: list[str] = field(default_factory=list)
    raw_receipts: list[dict[str, Any]] = field(default_factory=list)
    raw_obligations: list[dict[str, Any]] = field(default_factory=list)
    raw_commitments: list[dict[str, Any]] = field(default_factory=list)

    def to_snapshot_dict(self) -> dict[str, Any]:
        return asdict(self)


def _normalize_profile(raw_profile: Optional[str], duration: int) -> list[float]:
    steps = max(duration, 1)
    if raw_profile:
        try:
            arr = json.loads(raw_profile)
            if isinstance(arr, list) and len(arr) == steps and sum(arr) > 0:
                total = float(sum(arr))
                return [float(x) / total for x in arr]
        except Exception:
            pass
    return [1.0 / steps] * steps


def load_dataset_from_db(
    conn: sqlite3.Connection,
    planning_date: date,
    horizon_days: int,
    minimum_cash_reserve: Decimal,
    scenario_name: str = "base",
    include_resource_constraints: bool = True,
    include_site_preservation: bool = True,
    include_schedule_continuity: bool = True,
    objective_profile: str = "maximum_handovers_then_earliest",
    opening_cash_delta: Decimal = Decimal("0.00"),
    cost_escalation_pct: Decimal = Decimal("0.00"),
    project_cost_escalation_pct: Optional[dict[str, Decimal]] = None,
    delayed_receipts: Optional[dict[str, int]] = None,
    cancelled_receipt_ids: Optional[set[str]] = None,
    resource_capacity_scale: Optional[dict[str, Decimal]] = None,
    fixed_funding_caps: Optional[dict[str, float]] = None,
    min_funding_floors: Optional[dict[str, float]] = None,
    forced_handover_projects: Optional[list[str]] = None,
    paused_projects: Optional[list[str]] = None,
    locked_projects: Optional[list[str]] = None,
    locked_milestone_starts: Optional[dict[str, int]] = None,
) -> OptimizationDataset:
    """Build a consistent OptimizationDataset snapshot from SQLite."""
    p_esc = project_cost_escalation_pct or {}
    locked_ms = locked_milestone_starts or {}
    res_scale = resource_capacity_scale or {}
    paused_set = set(paused_projects or [])
    locked_set = set(locked_projects or [])

    # 1. Opening available cash (latest snapshot per active non-restricted account)
    accounts = conn.execute(
        "SELECT * FROM cash_account WHERE is_active = 1 AND is_restricted = 0"
    ).fetchall()
    opening_cash = Decimal("0.00")
    for acc in accounts:
        snap = conn.execute(
            "SELECT available_balance FROM cash_snapshot WHERE account_id = ? ORDER BY as_of DESC LIMIT 1",
            (acc["account_id"],),
        ).fetchone()
        if snap:
            opening_cash += to_decimal(snap["available_balance"])
    opening_cash = max(Decimal("0.00"), opening_cash + opening_cash_delta)

    # 2. Cash receipts
    raw_receipts = [dict(r) for r in conn.execute("SELECT * FROM cash_receipt_forecast").fetchall()]
    daily_receipts_dec, included_receipts = build_receipt_schedule(
        raw_receipts,
        planning_date=planning_date,
        horizon_days=horizon_days,
        scenario_name=scenario_name,
        delayed_receipts=delayed_receipts,
        cancelled_receipt_ids=cancelled_receipt_ids,
    )

    # 3. Payment obligations (attach paid sum per obligation)
    obl_rows = conn.execute(
        """SELECT o.*, COALESCE(SUM(pt.amount), 0) AS paid_amount
           FROM payment_obligation o
           LEFT JOIN payment_transaction pt ON pt.obligation_id = o.obligation_id
           GROUP BY o.obligation_id"""
    ).fetchall()
    raw_obligations = [dict(r) for r in obl_rows]
    daily_obl_dec = build_mandatory_obligations_schedule(
        raw_obligations, planning_date=planning_date, horizon_days=horizon_days
    )

    # 4. Site-level commitments
    raw_commitments = [dict(r) for r in conn.execute("SELECT * FROM site_financial_commitment").fetchall()]
    daily_pres_total_dec, daily_pres_by_proj_dec = build_preservation_schedule(
        raw_commitments, planning_date=planning_date, horizon_days=horizon_days
    )
    pres_by_proj: dict[str, dict[int, float]] = {}
    for (pid, day_idx), amt in daily_pres_by_proj_dec.items():
        pres_by_proj.setdefault(pid, {})[day_idx] = float(amt)

    # 5. Resources & daily capacities
    res_rows = conn.execute("SELECT * FROM resource_type").fetchall()
    resources: list[ResourceData] = []
    for r in res_rows:
        rid = r["resource_type_id"]
        rname = r["name"]
        cap_rows = conn.execute(
            """SELECT available_date, SUM(capacity) AS total_cap
               FROM resource_capacity
               WHERE resource_type_id = ?
               GROUP BY available_date""",
            (rid,),
        ).fetchall()
        cap_by_date = {cr["available_date"]: float(to_decimal(cr["total_cap"])) for cr in cap_rows}
        default_cap = float(next(iter(cap_by_date.values()), 1.0)) if cap_by_date else 1.0

        scale = Decimal("1.0")
        if rid in res_scale:
            scale = res_scale[rid]
        elif rname in res_scale:
            scale = res_scale[rname]

        daily_cap: dict[int, float] = {}
        for t in range(1, horizon_days + 1):
            d_str = (planning_date + timedelta(days=t - 1)).isoformat()
            base_c = cap_by_date.get(d_str, default_cap)
            daily_cap[t] = round(base_c * float(scale), 4)
        resources.append(ResourceData(resource_type_id=rid, name=rname, unit=r["unit"], daily_capacity=daily_cap))

    # 6. Previous approved plan starts (for schedule continuity penalty)
    prev_starts: dict[str, int] = {}
    prev_rec = conn.execute(
        """SELECT recommendation_id FROM recommendation
           WHERE status = 'approved' ORDER BY created_at DESC LIMIT 1"""
    ).fetchone()
    if prev_rec:
        srows = conn.execute(
            "SELECT milestone_id, planned_start_day FROM schedule_plan WHERE recommendation_id = ? AND planned_start_day IS NOT NULL",
            (prev_rec["recommendation_id"],),
        ).fetchall()
        for sr in srows:
            prev_starts[sr["milestone_id"]] = int(sr["planned_start_day"])

    # 7. Projects, milestones, dependencies, handover checks
    proj_rows = conn.execute(
        "SELECT * FROM project WHERE status NOT IN ('cancelled', 'handed_over') ORDER BY priority_rank ASC, project_code ASC"
    ).fetchall()
    projects: list[ProjectData] = []

    for pr in proj_rows:
        pid = pr["project_id"]
        pcode = pr["project_code"]

        esc_pct = cost_escalation_pct + p_esc.get(pid, p_esc.get(pcode, Decimal("0.00")))
        esc_mult = max(0.0, 1.0 + float(esc_pct) / 100.0)

        # Unverified mandatory handover requirements without linked milestone block handover
        reqs = conn.execute(
            """SELECT hr.description, hr.milestone_id, hr.is_mandatory, COALESCE(hc.status, 'pending') AS status
               FROM handover_requirement hr
               LEFT JOIN handover_check hc ON hc.requirement_id = hr.requirement_id
               WHERE hr.project_id = ?""",
            (pid,),
        ).fetchall()
        blocking_reasons: list[str] = []
        has_blocking = False
        for req in reqs:
            if req["is_mandatory"] and req["status"] not in ("verified", "waived") and not req["milestone_id"]:
                has_blocking = True
                blocking_reasons.append(f"Unverified mandatory requirement: {req['description']}")

        ms_rows = conn.execute(
            "SELECT * FROM project_milestone WHERE project_id = ? ORDER BY code ASC",
            (pid,),
        ).fetchall()
        milestones: list[MilestoneData] = []
        for mr in ms_rows:
            mid = mr["milestone_id"]
            # Remaining cost sum
            cost_row = conn.execute(
                "SELECT COALESCE(SUM(estimated_remaining), 0) AS rem FROM milestone_cost WHERE milestone_id = ?",
                (mid,),
            ).fetchone()
            rem_cost = float(to_decimal(cost_row["rem"])) * esc_mult if mr["status"] != "completed" else 0.0

            dur = int(mr["remaining_duration_days"]) if mr["remaining_duration_days"] > 0 else int(mr["duration_days"])
            if mr["status"] == "completed":
                dur = 0

            # Resource usage
            r_rows = conn.execute(
                "SELECT resource_type_id, quantity FROM milestone_resource WHERE milestone_id = ?",
                (mid,),
            ).fetchall()
            usage = {rr["resource_type_id"]: float(to_decimal(rr["quantity"])) for rr in r_rows}

            locked_day: Optional[int] = None
            if mid in locked_ms:
                locked_day = int(locked_ms[mid])
            elif mr["locked_start_date"]:
                ld = date.fromisoformat(str(mr["locked_start_date"]))
                locked_day = (ld - planning_date).days + 1

            if mr["status"] == "blocked":
                has_blocking = True if mr["is_mandatory"] else has_blocking
                blocking_reasons.append(f"Milestone {mr['code']} ({mr['name']}) is marked blocked")

            milestones.append(
                MilestoneData(
                    milestone_id=mid,
                    project_id=pid,
                    code=mr["code"],
                    name=mr["name"],
                    category=mr["category"],
                    duration_days=dur,
                    is_mandatory=bool(mr["is_mandatory"]),
                    status=mr["status"],
                    actual_progress=float(to_decimal(mr["actual_progress"])),
                    remaining_cost=round(rem_cost, 2),
                    fixed_start_cost=float(to_decimal(mr["fixed_start_cost"])) * esc_mult,
                    expenditure_profile=_normalize_profile(mr["expenditure_profile"], dur),
                    resource_usage=usage,
                    locked_start_day=locked_day,
                )
            )

        dep_rows = conn.execute(
            """SELECT d.predecessor_id, d.successor_id, d.dependency_type, d.lag_days
               FROM milestone_dependency d
               JOIN project_milestone m ON m.milestone_id = d.predecessor_id
               WHERE m.project_id = ?""",
            (pid,),
        ).fetchall()
        deps = [
            DependencyData(
                predecessor_id=dr["predecessor_id"],
                successor_id=dr["successor_id"],
                dependency_type=dr["dependency_type"],
                lag_days=int(dr["lag_days"]),
            )
            for dr in dep_rows
        ]

        projects.append(
            ProjectData(
                project_id=pid,
                project_code=pcode,
                name=pr["name"],
                location=pr["location"],
                status=pr["status"],
                target_handover_date=pr["target_handover_date"],
                priority_rank=int(pr["priority_rank"]),
                is_locked=bool(pr["is_locked"]) or (pid in locked_set) or (pcode in locked_set),
                pause_allowed=bool(pr["pause_allowed"]),
                interruption_cost=float(to_decimal(pr["interruption_cost"])),
                general_site_cost=float(to_decimal(pr["general_site_cost"])) * esc_mult,
                approval_overhead=float(to_decimal(pr["approval_overhead"])) * esc_mult,
                delay_penalty_daily=float(to_decimal(pr["delay_penalty_daily"])),
                has_blocking_unlinked_handover_req=has_blocking,
                blocking_reasons=blocking_reasons,
                milestones=milestones,
                dependencies=deps,
            )
        )

    # Resolve project codes to project_ids in what-if dicts
    code_to_id = {p.project_code: p.project_id for p in projects}

    def resolve_pid_dict(d: Optional[dict[str, float]]) -> dict[str, float]:
        out: dict[str, float] = {}
        for k, v in (d or {}).items():
            out[code_to_id.get(k, k)] = float(v)
        return out

    def resolve_pid_list(lst: Optional[list[str]]) -> list[str]:
        return [code_to_id.get(k, k) for k in (lst or [])]

    return OptimizationDataset(
        planning_date=planning_date.isoformat(),
        horizon_days=horizon_days,
        opening_cash=float(opening_cash),
        minimum_cash_reserve=float(minimum_cash_reserve),
        scenario_name=scenario_name,
        projects=projects,
        resources=resources,
        daily_receipts={t: float(v) for t, v in daily_receipts_dec.items()},
        included_receipts=included_receipts,
        daily_mandatory_obligations={t: float(v) for t, v in daily_obl_dec.items()},
        daily_preservation_total={t: float(v) for t, v in daily_pres_total_dec.items()},
        daily_preservation_by_project=pres_by_proj,
        previous_schedule_starts=prev_starts,
        include_resource_constraints=include_resource_constraints,
        include_site_preservation=include_site_preservation,
        include_schedule_continuity=include_schedule_continuity,
        objective_profile=objective_profile,
        fixed_funding_caps=resolve_pid_dict(fixed_funding_caps),
        min_funding_floors=resolve_pid_dict(min_funding_floors),
        forced_handover_projects=resolve_pid_list(forced_handover_projects),
        paused_projects=resolve_pid_list(paused_projects),
        locked_projects=resolve_pid_list(locked_projects),
        raw_receipts=raw_receipts,
        raw_obligations=raw_obligations,
        raw_commitments=raw_commitments,
    )
