"""Optimization Tests A through G from Section 17.2 of the Technical Design Document."""

from __future__ import annotations

from app.optimizer.data_loader import (
    DependencyData,
    MilestoneData,
    OptimizationDataset,
    ProjectData,
    ResourceData,
)
from app.optimizer.solver import solve_lexicographic
from app.optimizer.validator import validate_solution_independently


def _ms(mid: str, pid: str, code: str, dur: int, cost: float, res: dict[str, float] | None = None, fixed: float = 0.0, mand: bool = True, status: str = "not_started") -> MilestoneData:
    return MilestoneData(
        milestone_id=mid,
        project_id=pid,
        code=code,
        name=code,
        category="construction",
        duration_days=dur,
        is_mandatory=mand,
        status=status,
        actual_progress=0.0,
        remaining_cost=cost,
        fixed_start_cost=fixed,
        expenditure_profile=[1.0 / max(dur, 1)] * max(dur, 1),
        resource_usage=res or {},
    )


def _proj(pid: str, code: str, milestones: list[MilestoneData], deps: list[DependencyData] | None = None, blocking: bool = False, interrupt_cost: float = 0.0) -> ProjectData:
    return ProjectData(
        project_id=pid,
        project_code=code,
        name=code,
        location="",
        status="active",
        target_handover_date=None,
        priority_rank=1,
        is_locked=False,
        pause_allowed=True,
        interruption_cost=interrupt_cost,
        general_site_cost=0.0,
        approval_overhead=0.0,
        delay_penalty_daily=0.0,
        has_blocking_unlinked_handover_req=blocking,
        milestones=milestones,
        dependencies=deps or [],
    )


def _ds(projects: list[ProjectData], opening_cash: float, horizon: int = 30, reserve: float = 0.0, receipts: dict[int, float] | None = None, obligations: dict[int, float] | None = None, resources: list[ResourceData] | None = None) -> OptimizationDataset:
    return OptimizationDataset(
        planning_date="2026-12-24",
        horizon_days=horizon,
        opening_cash=opening_cash,
        minimum_cash_reserve=reserve,
        scenario_name="base",
        projects=projects,
        resources=resources or [],
        daily_receipts={t: (receipts or {}).get(t, 0.0) for t in range(1, horizon + 1)},
        included_receipts=[],
        daily_mandatory_obligations={t: (obligations or {}).get(t, 0.0) for t in range(1, horizon + 1)},
        daily_preservation_total={t: 0.0 for t in range(1, horizon + 1)},
        daily_preservation_by_project={},
    )


def test_A_single_project_earliest_handover() -> None:
    p = _proj("p1", "S1", [_ms("m1", "p1", "A", 4, 400000), _ms("m2", "p1", "B", 3, 300000)], [DependencyData("m1", "m2", "FS", 0)])
    ds = _ds([p], opening_cash=2000000, horizon=20)
    sol = solve_lexicographic(ds)
    val = validate_solution_independently(ds, sol)
    assert sol.status == "optimal"
    assert sol.handover_count == 1
    assert sol.handover_days["p1"] == 7  # Days 1-4 then 5-7
    assert val["passed"] is True


def test_B_two_projects_insufficient_cash_selects_earliest() -> None:
    p1 = _proj("p1", "SLOW", [_ms("m1", "p1", "A", 12, 1000000)])
    p2 = _proj("p2", "FAST", [_ms("m2", "p2", "A", 6, 1000000)])
    ds = _ds([p1, p2], opening_cash=1100000, horizon=20)
    sol = solve_lexicographic(ds)
    val = validate_solution_independently(ds, sol)
    assert sol.status == "optimal"
    assert sol.handover_count == 1
    assert "p2" in sol.handover_days
    assert sol.handover_days["p2"] == 6
    assert val["passed"] is True


def test_C_three_projects_shared_contractor_capacity() -> None:
    lift_res = ResourceData("r1", "Lift Team", "team", {t: 1.0 for t in range(1, 31)})
    p1 = _proj("p1", "S1", [_ms("m1", "p1", "LFT", 5, 100000, {"r1": 1.0})])
    p2 = _proj("p2", "S2", [_ms("m2", "p2", "LFT", 5, 100000, {"r1": 1.0})])
    p3 = _proj("p3", "S3", [_ms("m3", "p3", "LFT", 5, 100000, {"r1": 1.0})])
    ds = _ds([p1, p2, p3], opening_cash=5000000, horizon=20, resources=[lift_res])
    sol = solve_lexicographic(ds)
    val = validate_solution_independently(ds, sol)
    assert sol.status == "optimal"
    assert sol.handover_count == 3
    # Non-overlapping sequence of 5-day tasks => handovers on 5, 10, 15 (sum = 30)
    assert sorted(sol.handover_days.values()) == [5, 10, 15]
    assert val["passed"] is True


def test_D_uncertain_collection_conservative_vs_optimistic() -> None:
    p = _proj("p1", "S1", [_ms("m1", "p1", "A", 5, 2000000)])
    ds_cons = _ds([p], opening_cash=500000, horizon=20, receipts={})
    ds_opt = _ds([p], opening_cash=500000, horizon=20, receipts={3: 2000000})

    sol_cons = solve_lexicographic(ds_cons)
    sol_opt = solve_lexicographic(ds_opt)

    assert sol_cons.handover_count == 0
    assert sol_opt.handover_count == 1
    assert validate_solution_independently(ds_cons, sol_cons)["passed"] is True
    assert validate_solution_independently(ds_opt, sol_opt)["passed"] is True


def test_E_mandatory_unverified_approval_blocks_handover() -> None:
    p_blocked = _proj("p1", "S1", [_ms("m1", "p1", "CON", 3, 100000, status="completed")], blocking=True)
    ds = _ds([p_blocked], opening_cash=5000000, horizon=15)
    sol = solve_lexicographic(ds)
    assert sol.status == "optimal"
    assert sol.handover_count == 0
    assert validate_solution_independently(ds, sol)["passed"] is True


def test_F_mandatory_contractual_obligation_respected() -> None:
    p = _proj("p1", "S1", [_ms("m1", "p1", "CON", 5, 1000000)])
    # Opening 1.2M, mandatory obligation 0.5M on day 2 => only 0.7M available < 1.0M cost
    ds = _ds([p], opening_cash=1200000, horizon=15, obligations={2: 500000})
    sol = solve_lexicographic(ds)
    val = validate_solution_independently(ds, sol)
    assert sol.status == "optimal"
    assert sol.handover_count == 0
    assert val["passed"] is True


def test_G_site_interruption_cost_considered_in_stage_3() -> None:
    # Two projects with identical handover outcome (0 achievable in 12 days due to duration 15).
    # Each requires an ₹800k upfront commitment on start; budget is ₹1.0M so only one can start.
    m_exp = _ms("m1", "p1", "A", 15, 800000)
    m_exp.expenditure_profile = [1.0] + [0.0] * 14
    m_cheap = _ms("m2", "p2", "A", 15, 800000)
    m_cheap.expenditure_profile = [1.0] + [0.0] * 14
    p_exp = _proj("p1", "EXP", [m_exp], interrupt_cost=900000)
    p_cheap = _proj("p2", "CHP", [m_cheap], interrupt_cost=100000)
    ds = _ds([p_exp, p_cheap], opening_cash=1000000, horizon=12)
    sol = solve_lexicographic(ds)
    val = validate_solution_independently(ds, sol)
    assert sol.status == "optimal"
    assert sol.handover_count == 0
    # Model avoids interrupting the expensive site (p_exp) so disruption_cost == 100,000
    assert abs(sol.disruption_cost - 100000.0) < 50.0
    assert "p2" in sol.interrupted_projects
    assert "p1" not in sol.interrupted_projects
    assert val["passed"] is True
