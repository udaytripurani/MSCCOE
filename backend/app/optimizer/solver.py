"""Pluggable MILP solver wrapper with strict 4-stage lexicographic optimization."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

import pyomo.environ as pyo
from pyomo.opt import SolverStatus, TerminationCondition

from app.config import settings
from app.optimizer.data_loader import OptimizationDataset
from app.optimizer.milp_model import build_milp_model


@dataclass
class SolvedResult:
    status: str  # optimal, feasible, infeasible, time_limit, unbounded, error
    solver_name: str
    solver_version: str
    runtime_seconds: float
    optimality_gap: Optional[float]
    handover_count: int = 0
    handover_day_sum: int = 0
    disruption_cost: float = 0.0
    risk_score: float = 0.0
    objective_value: float = 0.0
    stage_logs: list[dict[str, Any]] = field(default_factory=list)
    # Extracted solution values
    milestone_starts: dict[str, int] = field(default_factory=dict)  # milestone_id -> start_day
    milestone_finishes: dict[str, int] = field(default_factory=dict)  # milestone_id -> finish_day
    milestone_spend: dict[str, dict[int, float]] = field(default_factory=dict)  # ms_id -> {day: amt}
    handover_days: dict[str, int] = field(default_factory=dict)  # project_id -> day
    interrupted_projects: list[str] = field(default_factory=list)
    daily_cash_balance: dict[int, float] = field(default_factory=dict)
    resource_utilization: dict[str, dict[int, float]] = field(default_factory=dict)
    error_message: Optional[str] = None


def _create_solver(solver_name: str, time_limit: int, mip_gap: float) -> tuple[Any, str]:
    """Instantiate a Pyomo solver (pluggable: defaults to appsi_highs)."""
    candidates = [solver_name]
    if solver_name != "appsi_highs":
        candidates.append("appsi_highs")
    if "highs" not in candidates:
        candidates.append("highs")

    for name in candidates:
        try:
            opt = pyo.SolverFactory(name)
            if opt is not None and opt.available():
                if name in ("appsi_highs", "highs"):
                    opt.options["time_limit"] = float(time_limit)
                    opt.options["mip_rel_gap"] = float(mip_gap)
                    opt.options["output_flag"] = False
                elif name == "cbc":
                    opt.options["seconds"] = time_limit
                    opt.options["ratio"] = mip_gap
                elif name == "gurobi":
                    opt.options["TimeLimit"] = time_limit
                    opt.options["MIPGap"] = mip_gap
                return opt, name
        except Exception:
            continue
    raise RuntimeError(f"No available MILP solver found (tried: {candidates}).")


def _get_solver_version(solver_name: str) -> str:
    if "highs" in solver_name:
        try:
            import highspy
            return f"highspy-{getattr(highspy, '__version__', 'installed')}"
        except Exception:
            return "highs"
    return solver_name


def _map_status(res: Any) -> tuple[str, bool]:
    """Map Pyomo SolverResults strictly per Section 14.3."""
    tc = res.solver.termination_condition
    st = res.solver.status
    if tc == TerminationCondition.optimal:
        return "optimal", True
    if tc in (TerminationCondition.feasible, TerminationCondition.globallyOptimal, TerminationCondition.locallyOptimal):
        return "feasible", True
    if tc in (TerminationCondition.infeasible, TerminationCondition.infeasibleOrUnbounded):
        return "infeasible", False
    if tc == TerminationCondition.unbounded:
        return "unbounded", False
    if tc in (TerminationCondition.maxTimeLimit, TerminationCondition.maxIterations):
        if st in (SolverStatus.ok, SolverStatus.warning, SolverStatus.aborted):
            return "time_limit", True
        return "time_limit", False
    return "error", False


def _extract_gap(res: Any) -> Optional[float]:
    try:
        lb = res.problem[0].lower_bound
        ub = res.problem[0].upper_bound
        if lb is not None and ub is not None and abs(ub) > 1e-9:
            return round(abs(ub - lb) / max(abs(ub), 1.0), 6)
    except Exception:
        pass
    return None


def solve_lexicographic(
    dataset: OptimizationDataset,
    solver_name: Optional[str] = None,
    time_limit_seconds: Optional[int] = None,
    mip_gap: Optional[float] = None,
    full_stages: bool = True,
) -> SolvedResult:
    """Solve the MSCCOE MILP through sequential lexicographic priority stages."""
    t0 = time.perf_counter()
    chosen_solver = solver_name or settings.solver_name
    tlim = time_limit_seconds or settings.solver_time_limit_seconds
    gap = mip_gap if mip_gap is not None else settings.solver_mip_gap

    try:
        opt, actual_solver = _create_solver(chosen_solver, tlim, gap)
    except Exception as exc:
        return SolvedResult(
            status="error",
            solver_name=chosen_solver,
            solver_version="unknown",
            runtime_seconds=round(time.perf_counter() - t0, 3),
            optimality_gap=None,
            error_message=str(exc),
        )

    solver_ver = _get_solver_version(actual_solver)
    m, meta = build_milp_model(dataset)
    H = meta["horizon_days"]
    T = meta["T"]

    stage_logs: list[dict[str, Any]] = []
    worst_status = "optimal"
    last_gap: Optional[float] = 0.0

    def _run_stage(stage_name: str, expr: Any, sense: int, stage_tlim: Optional[float] = None, stage_gap: Optional[float] = None) -> tuple[bool, Optional[float], str]:
        nonlocal worst_status, last_gap
        if hasattr(m, "active_obj"):
            m.del_component(m.active_obj)
        m.active_obj = pyo.Objective(expr=expr, sense=sense)

        if actual_solver in ("appsi_highs", "highs"):
            if stage_tlim is not None:
                opt.options["time_limit"] = float(stage_tlim)
            if stage_gap is not None:
                opt.options["mip_rel_gap"] = float(stage_gap)

        st_start = time.perf_counter()
        try:
            res = opt.solve(m, load_solutions=False)
        except Exception as exc:
            stage_logs.append({"stage": stage_name, "status": "error", "error": str(exc)})
            return False, None, "error"

        status_str, has_sol = _map_status(res)
        st_gap = _extract_gap(res)
        if status_str == "optimal":
            st_gap = 0.0
        elapsed = round(time.perf_counter() - st_start, 3)

        if has_sol and len(res.solution) > 0:
            m.solutions.load_from(res)
            val = float(pyo.value(expr))
        else:
            stage_logs.append({"stage": stage_name, "status": status_str, "seconds": elapsed, "gap": st_gap})
            return False, None, status_str

        if status_str != "optimal":
            worst_status = status_str
            last_gap = st_gap if st_gap is not None else last_gap

        stage_logs.append({
            "stage": stage_name,
            "status": status_str,
            "objective": round(val, 4),
            "seconds": elapsed,
            "gap": st_gap,
        })
        return True, val, status_str

    # Stage 1: Maximize number of handovers (strictly optimal priority)
    ok, z1_val, s1 = _run_stage("priority_1_max_handovers", m.z1_expr, pyo.maximize, stage_tlim=min(tlim, 30), stage_gap=gap)
    if not ok:
        return SolvedResult(
            status=s1,
            solver_name=actual_solver,
            solver_version=solver_ver,
            runtime_seconds=round(time.perf_counter() - t0, 3),
            optimality_gap=last_gap,
            stage_logs=stage_logs,
            error_message=f"Stage 1 terminated with status '{s1}'. Check cash reserve, mandatory obligations, or resource feasibility.",
        )

    handover_count_opt = int(round(float(pyo.value(m.z1_count_expr))))
    # Lock exact Stage 1 handover count (and weighted value if priority-weighted)
    m.c_lex.add(m.z1_count_expr >= handover_count_opt - 1e-4)
    if dataset.objective_profile == "priority_weighted_handovers" and z1_val is not None:
        m.c_lex.add(m.z1_expr >= z1_val - 1e-4)

    # Stage 2: Minimize sum of handover dates
    ok2, z2_val, s2 = _run_stage("priority_2_earliest_handovers", m.z2_expr, pyo.minimize, stage_tlim=min(tlim, 12), stage_gap=max(gap, 0.01))
    if ok2 and z2_val is not None:
        m.c_lex.add(m.z2_expr <= z2_val + (0.05 if s2 == "optimal" else max(1.0, abs(z2_val) * 0.01)))

    # Stage 3: Minimize interruption & fixed milestone start costs
    z3_val = None
    z4_val = 0.0
    if full_stages:
        ok3, z3_val, s3 = _run_stage("priority_3_min_disruption", m.z3_expr, pyo.minimize, stage_tlim=min(tlim, 8), stage_gap=max(gap, 0.01))
        if ok3 and z3_val is not None:
            m.c_lex.add(m.z3_expr <= z3_val + max(1.0, abs(z3_val) * 0.01))

        # Stage 4: Minimize schedule change deviation when a previous approved plan exists
        if dataset.include_schedule_continuity and dataset.previous_schedule_starts:
            _ok4, z4_val, _s4 = _run_stage("priority_4_stability_and_risk", m.z4_expr, pyo.minimize, stage_tlim=min(tlim, 6), stage_gap=0.05)

    # Extract final incumbent solution (rescale Lakh values back to INR)
    scale = meta.get("money_scale", 1.0)
    ms_starts: dict[str, int] = {}
    ms_finishes: dict[str, int] = {}
    ms_spend: dict[str, dict[int, float]] = {}

    for p in dataset.projects:
        for ms in p.milestones:
            mid = ms.milestone_id
            if ms.status == "completed":
                continue
            for t in T:
                if (pyo.value(m.z[mid, t]) or 0.0) > 0.5:
                    ms_starts[mid] = t
                    eff_dur = max(ms.duration_days, 1) if ms.status == "in_progress" else ms.duration_days
                    ms_finishes[mid] = t if eff_dur == 0 else min(H + 10, t + eff_dur - 1)
                    # Exact expenditure profile aligned to chosen start day
                    day_spends: dict[int, float] = {}
                    for k, frac in enumerate(ms.expenditure_profile):
                        d_idx = t + k
                        if d_idx > H:
                            break
                        amt = round(ms.remaining_cost * frac, 2)
                        if amt > 0.01:
                            day_spends[d_idx] = amt
                    if day_spends:
                        ms_spend[mid] = day_spends
                    break

    handover_days: dict[str, int] = {}
    interrupted_projects: list[str] = []
    for p in dataset.projects:
        pid = p.project_id
        for t in T:
            if (pyo.value(m.h[pid, t]) or 0.0) > 0.5:
                handover_days[pid] = t
                break
        if (pyo.value(m.v[pid]) or 0.0) > 0.5:
            interrupted_projects.append(pid)

    daily_cash = {t: round(float(pyo.value(m.B[t]) or 0.0) * scale, 2) for t in T}

    # Resource utilization per resource and day
    res_util: dict[str, dict[int, float]] = {}
    for r in dataset.resources:
        rid = r.resource_type_id
        u_by_day: dict[int, float] = {}
        for t in T:
            total_u = 0.0
            for p in dataset.projects:
                for ms in p.milestones:
                    qty = ms.resource_usage.get(rid, 0.0)
                    if qty <= 0 or ms.milestone_id not in ms_starts:
                        continue
                    s_day = ms_starts[ms.milestone_id]
                    f_day = s_day + max(ms.duration_days, 1) - 1
                    if s_day <= t <= f_day:
                        total_u += qty
            if total_u > 0:
                u_by_day[t] = round(total_u, 2)
        res_util[rid] = u_by_day

    h_count = len(handover_days)
    h_day_sum = sum(handover_days.values())
    disruption = round(float(pyo.value(m.z3_expr) or 0.0) * scale, 2)
    risk = round(float(z4_val or 0.0), 4)

    return SolvedResult(
        status=worst_status,
        solver_name=actual_solver,
        solver_version=solver_ver,
        runtime_seconds=round(time.perf_counter() - t0, 3),
        optimality_gap=0.0 if worst_status == "optimal" else last_gap,
        handover_count=h_count,
        handover_day_sum=h_day_sum,
        disruption_cost=disruption,
        risk_score=risk,
        objective_value=float(h_count),
        stage_logs=stage_logs,
        milestone_starts=ms_starts,
        milestone_finishes=ms_finishes,
        milestone_spend=ms_spend,
        handover_days=handover_days,
        interrupted_projects=interrupted_projects,
        daily_cash_balance=daily_cash,
        resource_utilization=res_util,
    )
