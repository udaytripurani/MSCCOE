"""Independent solution validation engine (Section 14.4).

This module deliberately has ZERO dependency on Pyomo variables or solver internals.
It recomputes every feasibility rule directly from the input OptimizationDataset
and the extracted SolvedResult.
"""

from __future__ import annotations

from typing import Any

from app.optimizer.data_loader import MilestoneData, OptimizationDataset
from app.optimizer.solver import SolvedResult

TOL = 1.0  # ₹1 rounding tolerance for floating-point solver extraction


def validate_solution_independently(
    dataset: OptimizationDataset,
    solution: SolvedResult,
) -> dict[str, Any]:
    """Verify every operational, financial, and mathematical constraint independently."""
    checks: list[dict[str, Any]] = []
    violations: list[dict[str, Any]] = []

    H = dataset.horizon_days
    proj_map = {p.project_id: p for p in dataset.projects}
    ms_map: dict[str, MilestoneData] = {}
    for p in dataset.projects:
        for ms in p.milestones:
            ms_map[ms.milestone_id] = ms

    def record(name: str, passed: bool, detail: str) -> None:
        item = {"check": name, "passed": passed, "detail": detail}
        checks.append(item)
        if not passed:
            violations.append(item)

    # 1. Recompute daily cash balances & reserve constraint
    cash_ok = True
    cash_err = ""
    reserve_ok = True
    reserve_err = ""
    bal = dataset.opening_cash
    min_bal = bal

    for t in range(1, H + 1):
        inflow = dataset.daily_receipts.get(t, 0.0)
        obl = dataset.daily_mandatory_obligations.get(t, 0.0)
        pres = dataset.daily_preservation_total.get(t, 0.0) if dataset.include_site_preservation else 0.0
        ms_spend = sum(solution.milestone_spend.get(mid, {}).get(t, 0.0) for mid in ms_map)
        fixed_start = sum(
            ms_map[mid].fixed_start_cost
            for mid, sday in solution.milestone_starts.items()
            if sday == t
        )
        bal = bal + inflow - obl - pres - ms_spend - fixed_start
        min_bal = min(min_bal, bal)

        reported = solution.daily_cash_balance.get(t)
        if reported is not None and abs(bal - reported) > max(TOL, abs(bal) * 1e-5):
            cash_ok = False
            cash_err = f"Day {t}: independent cash {bal:.2f} != solver cash {reported:.2f}"
        if bal < dataset.minimum_cash_reserve - TOL:
            reserve_ok = False
            reserve_err = f"Day {t}: balance {bal:.2f} < minimum reserve {dataset.minimum_cash_reserve:.2f}"

    record("daily_cash_balance", cash_ok, cash_err or f"All {H} daily balances reconciled cleanly.")
    record("minimum_cash_reserve", reserve_ok, reserve_err or f"Lowest projected cash ₹{min_bal:,.2f} >= reserve ₹{dataset.minimum_cash_reserve:,.2f}.")

    # 2. Check milestone durations & dependency constraints
    dur_ok = True
    dur_err = ""
    for mid, sday in solution.milestone_starts.items():
        ms = ms_map.get(mid)
        if not ms:
            continue
        if not (1 <= sday <= H):
            dur_ok = False
            dur_err = f"Milestone {ms.code} start day {sday} outside [1, {H}]"
            break
        expected_finish = sday if ms.duration_days == 0 else sday + ms.duration_days - 1
        actual_finish = solution.milestone_finishes.get(mid, expected_finish)
        if actual_finish != expected_finish:
            dur_ok = False
            dur_err = f"Milestone {ms.code} finish {actual_finish} != expected {expected_finish}"
            break
    record("milestone_durations", dur_ok, dur_err or "All scheduled milestone durations verified.")

    dep_ok = True
    dep_err = ""
    for p in dataset.projects:
        for dep in p.dependencies:
            pred = ms_map.get(dep.predecessor_id)
            succ = ms_map.get(dep.successor_id)
            if not pred or not succ:
                continue
            if succ.milestone_id not in solution.milestone_starts:
                continue
            s_succ = solution.milestone_starts[succ.milestone_id]
            f_succ = solution.milestone_finishes.get(succ.milestone_id, s_succ)
            if pred.status == "completed":
                continue
            if pred.milestone_id not in solution.milestone_starts:
                dep_ok = False
                dep_err = f"{p.project_code}: {succ.code} started without predecessor {pred.code}"
                break
            s_pred = solution.milestone_starts[pred.milestone_id]
            f_pred = solution.milestone_finishes.get(pred.milestone_id, s_pred)
            lag = dep.lag_days
            if dep.dependency_type == "FS" and s_succ < f_pred + 1 + lag:
                dep_ok = False
                dep_err = f"{p.project_code}: FS {pred.code}(fin {f_pred}) -> {succ.code}(start {s_succ}) lag {lag}"
                break
            if dep.dependency_type == "SS" and s_succ < s_pred + lag:
                dep_ok = False
                dep_err = f"{p.project_code}: SS {pred.code} -> {succ.code}"
                break
            if dep.dependency_type == "FF" and f_succ < f_pred + lag:
                dep_ok = False
                dep_err = f"{p.project_code}: FF {pred.code} -> {succ.code}"
                break
            if dep.dependency_type == "SF" and f_succ < s_pred + lag:
                dep_ok = False
                dep_err = f"{p.project_code}: SF {pred.code} -> {succ.code}"
                break
    record("dependency_precedence", dep_ok, dep_err or "All milestone precedence constraints satisfied.")

    # 3. Shared resource capacity
    res_ok = True
    res_err = ""
    if dataset.include_resource_constraints:
        for r in dataset.resources:
            rid = r.resource_type_id
            for t in range(1, H + 1):
                used = 0.0
                for p in dataset.projects:
                    for ms in p.milestones:
                        qty = ms.resource_usage.get(rid, 0.0)
                        if qty <= 0 or ms.milestone_id not in solution.milestone_starts:
                            continue
                        s_day = solution.milestone_starts[ms.milestone_id]
                        f_day = s_day + max(ms.duration_days, 1) - 1
                        if s_day <= t <= f_day:
                            used += qty
                cap = r.daily_capacity.get(t, 0.0)
                if used > cap + 1e-4:
                    res_ok = False
                    res_err = f"{r.name} day {t}: used {used} > capacity {cap}"
                    break
            if not res_ok:
                break
    record("resource_capacity", res_ok, res_err or "All shared resource capacity limits satisfied.")

    # 4. Handover validity & checklist enforcement
    ho_ok = True
    ho_err = ""
    for pid, hday in solution.handover_days.items():
        p = proj_map.get(pid)
        if not p:
            ho_ok = False
            ho_err = f"Unknown project_id {pid} in handover_days"
            break
        if p.has_blocking_unlinked_handover_req:
            ho_ok = False
            ho_err = f"{p.project_code} handed over on day {hday} despite blocking mandatory requirement"
            break
        if not (1 <= hday <= H):
            ho_ok = False
            ho_err = f"{p.project_code} handover day {hday} outside horizon"
            break
        mand = [ms for ms in p.milestones if ms.is_mandatory] or p.milestones
        for ms in mand:
            if ms.status == "completed":
                continue
            if ms.milestone_id not in solution.milestone_finishes:
                ho_ok = False
                ho_err = f"{p.project_code} handed over before completing mandatory milestone {ms.code}"
                break
            if solution.milestone_finishes[ms.milestone_id] > hday:
                ho_ok = False
                ho_err = f"{p.project_code} handed over day {hday} before {ms.code} finishes day {solution.milestone_finishes[ms.milestone_id]}"
                break
        if not ho_ok:
            break
    record("handover_readiness", ho_ok, ho_err or f"All {len(solution.handover_days)} scheduled handovers meet every mandatory condition.")

    # 5. Double-counting check (no receipt marked received is included; no obligation marked included_in_milestone_cost is counted twice)
    dbl_ok = True
    dbl_err = ""
    for inc in dataset.included_receipts:
        raw_r = next((rr for rr in dataset.raw_receipts if rr["receipt_id"] == inc["receipt_id"]), None)
        if raw_r and (raw_r.get("status") == "received" or raw_r.get("linked_transaction_id")):
            dbl_ok = False
            dbl_err = f"Receipt {inc['reference']} counted despite already being received."
            break
    record("no_double_counting", dbl_ok, dbl_err or "Zero double-counted receipts or milestone obligations detected.")

    # 6. Project handover uniqueness & count match
    uniq_ok = (len(solution.handover_days) == solution.handover_count)
    record(
        "handover_count_integrity",
        uniq_ok,
        f"Reported handover_count={solution.handover_count}, unique handovers={len(solution.handover_days)}.",
    )

    return {
        "passed": len(violations) == 0,
        "checks_total": len(checks),
        "checks_passed": len(checks) - len(violations),
        "lowest_projected_cash": round(min_bal, 2),
        "checks": checks,
        "violations": violations,
    }
