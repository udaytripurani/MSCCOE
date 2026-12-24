"""Complete sparse, well-scaled Pyomo MILP formulation for MSCCOE (Sections 7, 8, 10, 13).

Reformulations applied for exact, fast HiGHS solving:
  * Monetary scaling: all cash equations are scaled in Lakhs (1e5 INR) internally
    so solver matrix coefficients stay well-conditioned (O(1)–O(10^3)).
  * Sparse recursion: cumulative start (scum), cumulative completion (y), and
    cumulative handover (Hcum) use 2-variable recursive equations rather than
    dense prefix sums.
  * Implied integrality: y, scum, and Hcum are declared continuous [0, 1] since
    z and h are binary — cutting binary variable count by >65% with exact parity.
"""

from __future__ import annotations

from typing import Any

import pyomo.environ as pyo

from app.optimizer.data_loader import MilestoneData, OptimizationDataset, ProjectData

MONEY_SCALE = 100000.0  # ₹1 Lakh internal scaling unit


def build_milp_model(dataset: OptimizationDataset) -> tuple[pyo.ConcreteModel, dict[str, Any]]:
    """Construct the sparse, scaled time-indexed MILP model using Pyomo."""
    m = pyo.ConcreteModel(name="MSCCOE_MILP_v1")

    H = dataset.horizon_days
    T = list(range(1, H + 1))
    projects: list[ProjectData] = dataset.projects
    P_ids = [p.project_id for p in projects]

    all_milestones: list[MilestoneData] = []
    ms_map: dict[str, MilestoneData] = {}
    for p in projects:
        for ms in p.milestones:
            all_milestones.append(ms)
            ms_map[ms.milestone_id] = ms

    M_ids = [ms.milestone_id for ms in all_milestones]
    R_ids = [r.resource_type_id for r in dataset.resources]
    res_map = {r.resource_type_id: r for r in dataset.resources}

    # Index sets
    m.T = pyo.Set(initialize=T, ordered=True)
    m.P = pyo.Set(initialize=P_ids)
    m.M = pyo.Set(initialize=M_ids)
    m.R = pyo.Set(initialize=R_ids)

    # Decision variables (binary only on true decisions: z, h, v)
    m.z = pyo.Var(m.M, m.T, domain=pyo.Binary)                        # starts on day t
    m.scum = pyo.Var(m.M, m.T, domain=pyo.NonNegativeReals, bounds=(0, 1))  # started by day t
    m.y = pyo.Var(m.M, m.T, domain=pyo.NonNegativeReals, bounds=(0, 1))     # completed by day t
    m.h = pyo.Var(m.P, m.T, domain=pyo.Binary)                        # handover on day t
    m.Hcum = pyo.Var(m.P, m.T, domain=pyo.NonNegativeReals, bounds=(0, 1))  # handed over by day t
    m.v = pyo.Var(m.P, domain=pyo.Binary)                             # project interrupted/paused
    m.B = pyo.Var(m.T, domain=pyo.Reals)                              # closing cash balance (in Lakhs)

    paused_set = set(dataset.paused_projects)
    locked_set = set(dataset.locked_projects) | {p.project_id for p in projects if p.is_locked}
    forced_handover_set = set(dataset.forced_handover_projects)

    # 1. Start, cumulative start, and completion constraints (all O(1) sparse!)
    m.c_start_once = pyo.ConstraintList()
    m.c_scum = pyo.ConstraintList()
    m.c_completion = pyo.ConstraintList()

    # Pre-compute daily spend expressions directly as functions of z (eliminates x vars!)
    spend_terms_by_day: dict[int, list[Any]] = {t: [] for t in T}
    spend_terms_by_proj: dict[str, list[Any]] = {pid: [] for pid in P_ids}
    # Pre-compute daily resource usage expressions
    res_terms: dict[tuple[str, int], list[Any]] = {}

    for ms in all_milestones:
        mid = ms.milestone_id
        pid = ms.project_id
        dur = ms.duration_days
        scaled_cost = ms.remaining_cost / MONEY_SCALE
        scaled_fixed = ms.fixed_start_cost / MONEY_SCALE

        if ms.status == "completed":
            for t in T:
                m.z[mid, t].fix(0)
                m.scum[mid, t].fix(1)
                m.y[mid, t].fix(1)
            continue

        if ms.status == "blocked" or pid in paused_set:
            for t in T:
                m.z[mid, t].fix(0)
                m.scum[mid, t].fix(0)
                m.y[mid, t].fix(0)
            continue

        if ms.status == "in_progress":
            eff_dur = max(dur, 1)
            m.z[mid, 1].fix(1)
            for t in T:
                if t > 1:
                    m.z[mid, t].fix(0)
                m.scum[mid, t].fix(1)
                m.y[mid, t].fix(1 if t >= eff_dur else 0)
                if t <= eff_dur:
                    c_t = scaled_cost * ms.expenditure_profile[t - 1]
                    if c_t > 1e-9:
                        spend_terms_by_day[t].append(c_t)
                        spend_terms_by_proj[pid].append(c_t)
                    for rid, qty in ms.resource_usage.items():
                        if qty > 0:
                            res_terms.setdefault((rid, t), []).append(qty)
            continue

        # Standard schedulable milestone
        if ms.locked_start_day is not None and 1 <= ms.locked_start_day <= H:
            for t in T:
                m.z[mid, t].fix(1 if t == ms.locked_start_day else 0)
        else:
            m.c_start_once.add(m.scum[mid, H] <= 1)

        # Recursive scum[mid, t] = scum[mid, t-1] + z[mid, t]
        m.c_scum.add(m.scum[mid, 1] == m.z[mid, 1])
        for t in range(2, H + 1):
            m.c_scum.add(m.scum[mid, t] == m.scum[mid, t - 1] + m.z[mid, t])

        # Recursive y[mid, t] = y[mid, t-1] + z[mid, t - dur + 1]
        if dur == 0:
            for t in T:
                m.c_completion.add(m.y[mid, t] == m.scum[mid, t])
        else:
            for t in T:
                start_idx = t - dur + 1
                if start_idx < 1:
                    m.y[mid, t].fix(0)
                elif start_idx == 1:
                    m.c_completion.add(m.y[mid, t] == m.z[mid, 1])
                else:
                    m.c_completion.add(m.y[mid, t] == m.y[mid, t - 1] + m.z[mid, start_idx])

        # Sparse spend & resource accumulation
        prof_len = len(ms.expenditure_profile)
        eff_dur = max(dur, 1)
        for tau in T:
            if ms.locked_start_day is not None and tau != ms.locked_start_day:
                continue
            if scaled_fixed > 1e-9:
                spend_terms_by_day[tau].append(scaled_fixed * m.z[mid, tau])
                spend_terms_by_proj[pid].append(scaled_fixed * m.z[mid, tau])
            if scaled_cost > 1e-9:
                for k in range(prof_len):
                    t_day = tau + k
                    if t_day > H:
                        break
                    c_k = scaled_cost * ms.expenditure_profile[k]
                    if c_k > 1e-9:
                        spend_terms_by_day[t_day].append(c_k * m.z[mid, tau])
                        spend_terms_by_proj[pid].append(c_k * m.z[mid, tau])
            for rid, qty in ms.resource_usage.items():
                if qty <= 0:
                    continue
                for k in range(eff_dur):
                    t_day = tau + k
                    if t_day > H:
                        break
                    res_terms.setdefault((rid, t_day), []).append(qty * m.z[mid, tau])

    # 2. Sparse dependency constraints (FS, SS, FF, SF — 2 vars per row!)
    m.c_deps = pyo.ConstraintList()
    for p in projects:
        for dep in p.dependencies:
            pred = dep.predecessor_id
            succ = dep.successor_id
            if pred not in ms_map or succ not in ms_map:
                continue
            pred_ms = ms_map[pred]
            succ_ms = ms_map[succ]
            if pred_ms.status == "completed" or succ_ms.status in ("completed", "blocked") or p.project_id in paused_set:
                continue
            lag = dep.lag_days
            dtype = dep.dependency_type

            for t in T:
                t_lag = t - lag
                if dtype == "FS":
                    t_fs = t - 1 - lag
                    rhs = 0 if t_fs < 1 else m.y[pred, t_fs]
                    m.c_deps.add(m.scum[succ, t] <= rhs)
                elif dtype == "SS":
                    rhs = 0 if t_lag < 1 else m.scum[pred, t_lag]
                    m.c_deps.add(m.scum[succ, t] <= rhs)
                elif dtype == "FF":
                    rhs = 0 if t_lag < 1 else m.y[pred, t_lag]
                    m.c_deps.add(m.y[succ, t] <= rhs)
                elif dtype == "SF":
                    rhs = 0 if t_lag < 1 else m.scum[pred, t_lag]
                    m.c_deps.add(m.y[succ, t] <= rhs)

    # 3. Shared Resource Capacity Constraints
    m.c_resources = pyo.ConstraintList()
    if dataset.include_resource_constraints and R_ids:
        for (rid, t), terms in res_terms.items():
            cap = res_map[rid].daily_capacity.get(t, 0.0)
            m.c_resources.add(sum(terms) <= cap)

    # 4. Handover constraints (sparse recursive Hcum)
    m.c_handover = pyo.ConstraintList()
    for p in projects:
        pid = p.project_id
        m.c_handover.add(m.Hcum[pid, 1] == m.h[pid, 1])
        for t in range(2, H + 1):
            m.c_handover.add(m.Hcum[pid, t] == m.Hcum[pid, t - 1] + m.h[pid, t])
        m.c_handover.add(m.Hcum[pid, H] <= 1)

        if p.has_blocking_unlinked_handover_req or pid in paused_set:
            m.Hcum[pid, H].fix(0)
            for t in T:
                m.h[pid, t].fix(0)
        else:
            mand_ms = [ms for ms in p.milestones if ms.is_mandatory] or p.milestones
            for ms in mand_ms:
                if ms.status == "completed":
                    continue
                for t in T:
                    m.c_handover.add(m.Hcum[pid, t] <= m.y[ms.milestone_id, t])

        if pid in forced_handover_set:
            m.c_handover.add(m.Hcum[pid, H] == 1)

    # 5. Interruption / Pause linkage
    m.c_interrupt = pyo.ConstraintList()
    for p in projects:
        pid = p.project_id
        active_ms = [ms for ms in p.milestones if ms.status not in ("completed", "blocked")]
        if pid in paused_set:
            m.v[pid].fix(1)
        elif not active_ms:
            m.v[pid].fix(0)
        else:
            total_starts = sum(m.scum[ms.milestone_id, H] for ms in active_ms)
            if not p.pause_allowed:
                m.v[pid].fix(0)
                m.c_interrupt.add(total_starts + m.Hcum[pid, H] >= 1)
            else:
                m.c_interrupt.add(m.v[pid] >= 1 - m.Hcum[pid, H] - total_starts)
        if pid in locked_set and pid not in paused_set and not p.has_blocking_unlinked_handover_req:
            if active_ms:
                m.v[pid].fix(0)
                m.c_interrupt.add(sum(m.scum[ms.milestone_id, H] for ms in active_ms) >= 1)

    # 6. Project Funding Caps / Floors (What-If Controls, scaled in Lakhs)
    m.c_funding = pyo.ConstraintList()
    for p in projects:
        pid = p.project_id
        terms = spend_terms_by_proj.get(pid, [])
        p_spend = sum(terms) if terms else 0.0
        if pid in dataset.fixed_funding_caps:
            m.c_funding.add(p_spend <= dataset.fixed_funding_caps[pid] / MONEY_SCALE)
        if pid in dataset.min_funding_floors:
            m.c_funding.add(p_spend >= dataset.min_funding_floors[pid] / MONEY_SCALE)

    # 7. Cash Balance & Minimum Reserve Constraints (scaled in Lakhs)
    m.c_cash = pyo.ConstraintList()
    min_res_scaled = dataset.minimum_cash_reserve / MONEY_SCALE
    prev_bal = dataset.opening_cash / MONEY_SCALE

    for t in T:
        inflow_t = dataset.daily_receipts.get(t, 0.0) / MONEY_SCALE
        obl_t = dataset.daily_mandatory_obligations.get(t, 0.0) / MONEY_SCALE
        pres_t = (dataset.daily_preservation_total.get(t, 0.0) / MONEY_SCALE) if dataset.include_site_preservation else 0.0
        ms_spend_terms = spend_terms_by_day.get(t, [])
        ms_spend_expr = sum(ms_spend_terms) if ms_spend_terms else 0.0

        m.c_cash.add(m.B[t] == prev_bal + inflow_t - obl_t - pres_t - ms_spend_expr)
        m.B[t].setlb(min_res_scaled)
        prev_bal = m.B[t]

    # Lexicographic objective expressions
    if dataset.objective_profile == "priority_weighted_handovers":
        n_p = max(len(projects), 1)
        max_rank = max((p.priority_rank for p in projects), default=1) + 1
        m.z1_expr = sum(
            (1.0 + 0.01 * (max_rank - p.priority_rank) / (max_rank * n_p)) * m.Hcum[p.project_id, H]
            for p in projects
        )
    else:
        m.z1_expr = sum(m.Hcum[p.project_id, H] for p in projects)

    m.z1_count_expr = sum(m.Hcum[p.project_id, H] for p in projects)
    m.z2_expr = sum(t * m.h[p.project_id, t] for p in projects for t in T)
    m.z3_expr = (
        sum((p.interruption_cost / MONEY_SCALE) * m.v[p.project_id] for p in projects)
        + sum(
            (ms.fixed_start_cost / MONEY_SCALE) * m.scum[ms.milestone_id, H]
            for ms in all_milestones
            if ms.fixed_start_cost > 0 and ms.status not in ("completed", "blocked", "in_progress")
        )
    )

    dev_terms = []
    if dataset.include_schedule_continuity and dataset.previous_schedule_starts:
        for ms in all_milestones:
            mid = ms.milestone_id
            prev_day = dataset.previous_schedule_starts.get(mid)
            if prev_day is not None and 1 <= prev_day <= H and ms.status not in ("completed", "blocked", "in_progress"):
                dev_terms.append(1.0 - m.z[mid, prev_day])
                for t in T:
                    if t != prev_day:
                        dev_terms.append(m.z[mid, t])

    tie_break = 1e-4 * sum(t * m.z[ms.milestone_id, t] for ms in all_milestones for t in T if not m.z[ms.milestone_id, t].fixed)
    m.z4_expr = (sum(dev_terms) if dev_terms else 0.0) + tie_break

    m.c_lex = pyo.ConstraintList()

    meta = {
        "proj_map": {p.project_id: p for p in projects},
        "ms_map": ms_map,
        "res_map": res_map,
        "horizon_days": H,
        "T": T,
        "money_scale": MONEY_SCALE,
    }
    return m, meta
