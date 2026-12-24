"""End-to-end optimization orchestrator, scenario evaluation, persistence & what-if comparison."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Optional

from app.config import settings
from app.db.database import log_audit, new_id, utc_now_iso
from app.models.schemas import OptimizationRunRequest, WhatIfModification
from app.optimizer.data_loader import OptimizationDataset, load_dataset_from_db
from app.optimizer.solver import SolvedResult, solve_lexicographic
from app.optimizer.validator import validate_solution_independently
from app.services.scenarios import SCENARIO_DEFINITIONS
from app.services.validation import validate_portfolio_data


def _build_daily_cash_table(dataset: OptimizationDataset, solution: SolvedResult) -> list[dict[str, Any]]:
    pdate = date.fromisoformat(dataset.planning_date)
    rows: list[dict[str, Any]] = []
    bal = dataset.opening_cash

    for t in range(1, dataset.horizon_days + 1):
        opening = round(bal, 2)
        receipts = round(dataset.daily_receipts.get(t, 0.0), 2)
        obl = round(dataset.daily_mandatory_obligations.get(t, 0.0), 2)
        pres = round(dataset.daily_preservation_total.get(t, 0.0), 2) if dataset.include_site_preservation else 0.0
        ms_spend = round(sum(solution.milestone_spend.get(mid, {}).get(t, 0.0) for mid in solution.milestone_spend), 2)
        fixed_start = 0.0
        for p in dataset.projects:
            for ms in p.milestones:
                if solution.milestone_starts.get(ms.milestone_id) == t:
                    fixed_start += ms.fixed_start_cost
        fixed_start = round(fixed_start, 2)
        total_out = round(obl + pres + ms_spend + fixed_start, 2)
        closing = round(opening + receipts - total_out, 2)
        bal = closing

        rows.append({
            "day_index": t,
            "date": (pdate + timedelta(days=t - 1)).isoformat(),
            "opening_cash": opening,
            "receipts": receipts,
            "mandatory_obligations": obl,
            "site_preservation": pres,
            "milestone_spend": ms_spend,
            "fixed_start_costs": fixed_start,
            "total_outflows": total_out,
            "closing_cash": closing,
            "minimum_reserve": dataset.minimum_cash_reserve,
            "reserve_headroom": round(closing - dataset.minimum_cash_reserve, 2),
        })
    return rows


def _diagnose_non_handover(
    dataset: OptimizationDataset,
    solution: SolvedResult,
) -> list[dict[str, Any]]:
    """Explain why each project was or was not handed over within the horizon."""
    diagnostics: list[dict[str, Any]] = []
    H = dataset.horizon_days

    for p in dataset.projects:
        pid = p.project_id
        hday = solution.handover_days.get(pid)
        if hday is not None:
            diagnostics.append({
                "project_id": pid,
                "project_code": p.project_code,
                "name": p.name,
                "handover_feasible": True,
                "planned_handover_day": hday,
                "planned_handover_date": (date.fromisoformat(dataset.planning_date) + timedelta(days=hday - 1)).isoformat(),
                "remaining_cost": p.total_cost_to_handover,
                "reasons": [],
            })
            continue

        reasons: list[str] = list(p.blocking_reasons)
        # Critical path length estimate (ignoring cash & resources)
        ms_map = {ms.milestone_id: ms for ms in p.milestones}
        memo: dict[str, int] = {}

        def earliest_finish(mid: str) -> int:
            if mid in memo:
                return memo[mid]
            ms = ms_map[mid]
            if ms.status == "completed":
                memo[mid] = 0
                return 0
            if ms.status == "blocked":
                memo[mid] = H + 999
                return memo[mid]
            preds = [d for d in p.dependencies if d.successor_id == mid]
            es = 1
            for d in preds:
                if d.predecessor_id not in ms_map:
                    continue
                if d.dependency_type == "FS":
                    es = max(es, earliest_finish(d.predecessor_id) + 1 + d.lag_days)
            ef = es + max(ms.duration_days, 1) - 1 if ms.duration_days > 0 else es
            memo[mid] = ef
            return ef

        cp_days = max((earliest_finish(ms.milestone_id) for ms in p.milestones), default=0)
        if cp_days > H and cp_days < H + 500:
            reasons.append(f"Minimum critical-path duration ({cp_days} days) exceeds {H}-day planning horizon.")
        if pid in dataset.paused_projects:
            reasons.append("Project is paused in this simulation scenario.")
        if not reasons:
            # Check if cash or shared resources constrained it
            uses_shared = any(ms.resource_usage for ms in p.milestones if ms.status != "completed")
            if p.total_remaining_milestone_cost > 0:
                reasons.append(
                    f"Prioritized out by capital constraint / cash timing (remaining milestone cost ₹{p.total_remaining_milestone_cost:,.0f})."
                )
            if uses_shared and dataset.include_resource_constraints:
                reasons.append("Competes for shared contractor capacity across higher-priority handovers.")

        diagnostics.append({
            "project_id": pid,
            "project_code": p.project_code,
            "name": p.name,
            "handover_feasible": False,
            "planned_handover_day": None,
            "planned_handover_date": None,
            "critical_path_days": cp_days if cp_days < H + 500 else None,
            "remaining_cost": p.total_cost_to_handover,
            "reasons": reasons,
        })
    return diagnostics


def _detect_bottlenecks(dataset: OptimizationDataset, solution: SolvedResult) -> list[dict[str, Any]]:
    bottlenecks: list[dict[str, Any]] = []
    for r in dataset.resources:
        rid = r.resource_type_id
        util_days = solution.resource_utilization.get(rid, {})
        saturated_days = [
            t for t, used in util_days.items()
            if r.daily_capacity.get(t, 0.0) > 0 and used >= r.daily_capacity.get(t, 0.0) - 1e-4
        ]
        peak_used = max(util_days.values(), default=0.0)
        avg_cap = sum(r.daily_capacity.values()) / max(len(r.daily_capacity), 1)
        if saturated_days:
            bottlenecks.append({
                "resource_type_id": rid,
                "resource_name": r.name,
                "unit": r.unit,
                "saturated_day_count": len(saturated_days),
                "first_saturated_day": min(saturated_days),
                "last_saturated_day": max(saturated_days),
                "peak_utilization": peak_used,
                "average_capacity": round(avg_cap, 2),
            })
    return bottlenecks


def _run_scenario_set(
    conn: sqlite3.Connection,
    request: OptimizationRunRequest,
    primary_scenario: str,
    run_all_three: bool = True,
    what_if: Optional[WhatIfModification] = None,
) -> tuple[dict[str, OptimizationDataset], dict[str, SolvedResult], dict[str, dict[str, Any]]]:
    scenarios_to_run = ["conservative", "base", "optimistic"] if run_all_three else [primary_scenario]
    if primary_scenario not in scenarios_to_run:
        scenarios_to_run.append(primary_scenario)

    datasets: dict[str, OptimizationDataset] = {}
    solutions: dict[str, SolvedResult] = {}
    validations: dict[str, dict[str, Any]] = {}

    eff_horizon = (what_if.horizon_days if what_if and what_if.horizon_days else request.horizon_days)
    eff_reserve = (
        what_if.minimum_cash_reserve
        if (what_if and what_if.minimum_cash_reserve is not None)
        else request.minimum_cash_reserve
    )

    for sname in scenarios_to_run:
        ds = load_dataset_from_db(
            conn=conn,
            planning_date=request.planning_date,
            horizon_days=eff_horizon,
            minimum_cash_reserve=eff_reserve,
            scenario_name=sname,
            include_resource_constraints=request.include_resource_constraints,
            include_site_preservation=request.include_site_preservation,
            include_schedule_continuity=request.include_schedule_continuity,
            objective_profile=request.objective_profile,
            opening_cash_delta=what_if.opening_cash_delta if what_if else Decimal("0.00"),
            cost_escalation_pct=what_if.cost_escalation_pct if what_if else Decimal("0.00"),
            project_cost_escalation_pct=what_if.project_cost_escalation_pct if what_if else None,
            delayed_receipts=what_if.delayed_receipts if what_if else None,
            cancelled_receipt_ids=set(what_if.cancelled_receipt_ids) if what_if else None,
            resource_capacity_scale=what_if.resource_capacity_scale if what_if else None,
            fixed_funding_caps={k: float(v) for k, v in (what_if.fixed_funding_caps.items())} if what_if else None,
            min_funding_floors={k: float(v) for k, v in (what_if.min_funding_floors.items())} if what_if else None,
            forced_handover_projects=what_if.forced_handover_projects if what_if else None,
            paused_projects=what_if.paused_projects if what_if else None,
            locked_projects=what_if.locked_projects if what_if else None,
            locked_milestone_starts=what_if.locked_milestone_starts if what_if else None,
        )
        sol = solve_lexicographic(
            ds,
            time_limit_seconds=request.solver_time_limit_seconds,
            full_stages=(sname == primary_scenario),
        )
        val = (
            validate_solution_independently(ds, sol)
            if sol.status in ("optimal", "feasible", "time_limit")
            else {"passed": False, "checks_total": 0, "checks_passed": 0, "lowest_projected_cash": None, "checks": [], "violations": []}
        )
        datasets[sname] = ds
        solutions[sname] = sol
        validations[sname] = val

    return datasets, solutions, validations


def execute_optimization_run(
    conn: sqlite3.Connection,
    request: OptimizationRunRequest,
    is_what_if: bool = False,
    baseline_run_id: Optional[str] = None,
    what_if: Optional[WhatIfModification] = None,
    actor_id: str = "user",
) -> dict[str, Any]:
    """Execute complete optimization pipeline and persist run, scenarios & recommendation."""
    # 1. Input data validation
    data_val = validate_portfolio_data(conn, planning_date=request.planning_date)
    if not data_val["is_valid"]:
        run_id = new_id()
        conn.execute(
            """INSERT INTO optimization_run (
                   run_id, created_at, planning_date, horizon_days, model_version,
                   solver_name, scenario_policy, objective_profile, minimum_cash_reserve,
                   is_what_if, baseline_run_id, status, validation_passed, request_json, diagnostics_json
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'validation_failed', 0, ?, ?)""",
            (
                run_id, utc_now_iso(), request.planning_date.isoformat(), request.horizon_days,
                settings.model_version, settings.solver_name, request.scenario_policy,
                request.objective_profile, str(request.minimum_cash_reserve),
                1 if is_what_if else 0, baseline_run_id,
                request.model_dump_json(),
                json.dumps({"data_validation": data_val}),
            ),
        )
        log_audit(conn, "optimization_run", run_id, "validation_failed", new_value={"errors": data_val["error_count"]}, actor_id=actor_id)
        return {
            "run_id": run_id,
            "status": "validation_failed",
            "data_validation": data_val,
            "message": "Optimization halted due to critical input data validation errors.",
        }

    # Resolve primary scenario
    policy_map = {
        "conservative_feasibility_base_plan": ("base", True),
        "all_scenarios": ("base", True),
        "conservative_only": ("conservative", False),
        "base_only": ("base", False),
        "optimistic_only": ("optimistic", False),
    }
    primary_scenario, run_all = policy_map.get(request.scenario_policy, ("base", True))
    if what_if and what_if.scenario_override:
        primary_scenario = what_if.scenario_override

    # Handle funding transfer convenience helper in what-if (e.g., move ₹20L from Site B to Site A)
    effective_what_if = what_if
    if what_if and what_if.transfer_from_project and what_if.transfer_to_project and what_if.transfer_amount and baseline_run_id:
        base_spend = _get_project_spend_from_run(conn, baseline_run_id)
        p_from = what_if.transfer_from_project
        p_to = what_if.transfer_to_project
        # Map code -> id if needed
        code_map = {r["project_code"]: r["project_id"] for r in conn.execute("SELECT project_id, project_code FROM project").fetchall()}
        from_id = code_map.get(p_from, p_from)
        to_id = code_map.get(p_to, p_to)
        t_amt = float(what_if.transfer_amount)
        effective_what_if = what_if.model_copy(deep=True)
        from_base = base_spend.get(from_id, 0.0)
        to_base = base_spend.get(to_id, 0.0)
        effective_what_if.fixed_funding_caps[from_id] = Decimal(f"{max(0.0, from_base - t_amt):.2f}")
        effective_what_if.min_funding_floors[to_id] = Decimal(f"{to_base + t_amt:.2f}")

    # 2. Run scenarios
    datasets, solutions, validations = _run_scenario_set(
        conn=conn,
        request=request,
        primary_scenario=primary_scenario,
        run_all_three=run_all,
        what_if=effective_what_if,
    )

    p_ds = datasets[primary_scenario]
    p_sol = solutions[primary_scenario]
    p_val = validations[primary_scenario]

    run_status = p_sol.status
    if p_sol.status in ("optimal", "feasible", "time_limit") and not p_val["passed"]:
        run_status = "validation_failed"

    project_diagnostics = _diagnose_non_handover(p_ds, p_sol) if p_sol.status in ("optimal", "feasible", "time_limit") else []
    bottlenecks = _detect_bottlenecks(p_ds, p_sol) if p_sol.status in ("optimal", "feasible", "time_limit") else []

    # Build infeasibility summary if needed
    infeas_hints: list[str] = []
    if p_sol.status == "infeasible":
        total_obl = sum(p_ds.daily_mandatory_obligations.values())
        total_pres = sum(p_ds.daily_preservation_total.values()) if p_ds.include_site_preservation else 0.0
        total_in = sum(p_ds.daily_receipts.values())
        if p_ds.opening_cash + total_in - total_obl - total_pres < p_ds.minimum_cash_reserve:
            infeas_hints.append(
                f"Mandatory obligations (₹{total_obl:,.0f}) + preservation (₹{total_pres:,.0f}) + reserve (₹{p_ds.minimum_cash_reserve:,.0f}) exceed opening cash + inflows (₹{p_ds.opening_cash + total_in:,.0f})."
            )
        if p_ds.forced_handover_projects:
            infeas_hints.append("Forced handover constraints could not be met simultaneously within horizon/cash/resource limits.")
        if p_ds.min_funding_floors:
            infeas_hints.append("Requested minimum funding floor exceeds available project scope or cash reserve.")
        if p_sol.error_message:
            infeas_hints.append(p_sol.error_message)

    diagnostics_payload = {
        "data_validation": data_val,
        "independent_validation": p_val,
        "stage_logs": p_sol.stage_logs,
        "project_diagnostics": project_diagnostics,
        "bottlenecks": bottlenecks,
        "infeasibility_hints": infeas_hints,
        "what_if_modifications": what_if.model_dump(mode="json") if what_if else None,
        "conservative_feasible": (
            solutions["conservative"].status in ("optimal", "feasible", "time_limit") and validations["conservative"]["passed"]
            if "conservative" in solutions else None
        ),
    }

    run_id = new_id()
    conn.execute(
        """INSERT INTO optimization_run (
               run_id, created_at, planning_date, horizon_days, model_version,
               solver_name, solver_version, scenario_policy, objective_profile,
               minimum_cash_reserve, is_what_if, baseline_run_id, status,
               objective_value, handover_count, handover_day_sum, disruption_cost,
               risk_score, optimality_gap, runtime_seconds, validation_passed,
               input_snapshot_json, request_json, diagnostics_json
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            run_id, utc_now_iso(), p_ds.planning_date, p_ds.horizon_days,
            settings.model_version, p_sol.solver_name, p_sol.solver_version,
            request.scenario_policy, request.objective_profile, str(p_ds.minimum_cash_reserve),
            1 if is_what_if else 0, baseline_run_id, run_status,
            p_sol.objective_value, p_sol.handover_count, p_sol.handover_day_sum,
            p_sol.disruption_cost, p_sol.risk_score, p_sol.optimality_gap,
            p_sol.runtime_seconds, 1 if p_val["passed"] else 0,
            json.dumps(p_ds.to_snapshot_dict()),
            request.model_dump_json(),
            json.dumps(diagnostics_payload),
        ),
    )

    # 3. Persist scenarios
    primary_scenario_id: Optional[str] = None
    scenario_summaries: dict[str, Any] = {}

    for sname, s_sol in solutions.items():
        s_ds = datasets[sname]
        s_val = validations[sname]
        sid = new_id()
        if sname == primary_scenario:
            primary_scenario_id = sid

        cash_rows = _build_daily_cash_table(s_ds, s_sol) if s_sol.status in ("optimal", "feasible", "time_limit") else []
        total_spend = round(sum(r["total_outflows"] for r in cash_rows), 2)
        lowest_cash = round(min((r["closing_cash"] for r in cash_rows), default=s_ds.opening_cash), 2)
        earliest_h = min(s_sol.handover_days.values(), default=None)
        funding_gap = round(max(0.0, s_ds.minimum_cash_reserve - lowest_cash), 2)

        s_meta = SCENARIO_DEFINITIONS.get(sname, {"probability": 1.0, "description": ""})
        conn.execute(
            """INSERT INTO optimization_scenario (
                   scenario_id, run_id, scenario_name, probability, assumptions,
                   projected_handovers, earliest_handover_day, total_planned_spend,
                   lowest_cash_balance, funding_gap, status, daily_cash_json
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                sid, run_id, sname, s_meta["probability"],
                json.dumps({
                    "description": s_meta["description"],
                    "included_receipts_count": len(s_ds.included_receipts),
                    "total_receipts": round(sum(s_ds.daily_receipts.values()), 2),
                    "validation_passed": s_val["passed"],
                    "runtime_seconds": s_sol.runtime_seconds,
                }),
                s_sol.handover_count if s_sol.status in ("optimal", "feasible", "time_limit") else None,
                earliest_h,
                total_spend if cash_rows else None,
                lowest_cash if cash_rows else None,
                funding_gap if cash_rows else None,
                s_sol.status,
                json.dumps(cash_rows),
            ),
        )
        scenario_summaries[sname] = {
            "scenario_id": sid,
            "status": s_sol.status,
            "expected_handovers": s_sol.handover_count if s_sol.status in ("optimal", "feasible", "time_limit") else 0,
            "earliest_handover_day": earliest_h,
            "total_planned_spend": total_spend,
            "lowest_projected_cash": lowest_cash,
            "funding_gap": funding_gap,
            "total_receipts": round(sum(s_ds.daily_receipts.values()), 2),
            "projects_with_funding_gaps": len(s_ds.projects) - s_sol.handover_count,
            "validation_passed": s_val["passed"],
        }

    # 4. Persist recommendation, recommended_allocation & schedule_plan
    rec_id: Optional[str] = None
    if p_sol.status in ("optimal", "feasible", "time_limit") and p_val["passed"]:
        rec_id = new_id()
        rec_status = "simulation" if is_what_if else "pending_approval"
        pdate = date.fromisoformat(p_ds.planning_date)

        recommended_handovers = [
            {
                "project_id": d["project_id"],
                "project_code": d["project_code"],
                "name": d["name"],
                "planned_handover_day": d["planned_handover_day"],
                "planned_handover_date": d["planned_handover_date"],
            }
            for d in project_diagnostics
            if d["handover_feasible"]
        ]
        recommended_handovers.sort(key=lambda x: x["planned_handover_day"])

        summary_obj = {
            "scenario": primary_scenario,
            "maximum_handovers": p_sol.handover_count,
            "handover_day_sum": p_sol.handover_day_sum,
            "disruption_cost": p_sol.disruption_cost,
            "lowest_projected_cash": p_val["lowest_projected_cash"],
            "recommended_handovers": recommended_handovers,
            "non_handover_count": len(p_ds.projects) - p_sol.handover_count,
            "opening_cash": p_ds.opening_cash,
            "minimum_cash_reserve": p_ds.minimum_cash_reserve,
            "bottleneck_count": len(bottlenecks),
            "is_what_if": is_what_if,
            "what_if_label": what_if.label if what_if else None,
        }

        conn.execute(
            """INSERT INTO recommendation (recommendation_id, run_id, scenario_id, status, summary, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (rec_id, run_id, primary_scenario_id, rec_status, json.dumps(summary_obj), utc_now_iso()),
        )

        # Schedule plan rows
        for p in p_ds.projects:
            for ms in p.milestones:
                mid = ms.milestone_id
                if ms.status == "completed":
                    pstatus = "completed"
                    sday = None
                    fday = None
                elif ms.status == "blocked":
                    pstatus = "blocked"
                    sday = None
                    fday = None
                elif mid in p_sol.milestone_starts:
                    pstatus = "in_progress" if ms.status == "in_progress" else "scheduled"
                    sday = p_sol.milestone_starts[mid]
                    fday = p_sol.milestone_finishes.get(mid, sday)
                else:
                    pstatus = "deferred"
                    sday = None
                    fday = None

                conn.execute(
                    """INSERT INTO schedule_plan (
                           schedule_id, recommendation_id, project_id, milestone_id,
                           planned_start, planned_finish, planned_start_day, planned_finish_day, planned_status
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        new_id(), rec_id, p.project_id, mid,
                        (pdate + timedelta(days=sday - 1)).isoformat() if sday else None,
                        (pdate + timedelta(days=fday - 1)).isoformat() if fday else None,
                        sday, fday, pstatus,
                    ),
                )

        # Recommended allocations (milestone spends + fixed starts + preservation)
        ms_lookup = {ms.milestone_id: ms for p in p_ds.projects for ms in p.milestones}
        for mid, day_map in p_sol.milestone_spend.items():
            ms = ms_lookup[mid]
            for day_idx, amt in day_map.items():
                conn.execute(
                    """INSERT INTO recommended_allocation (
                           allocation_id, recommendation_id, project_id, milestone_id,
                           allocation_date, day_index, amount, allocation_type, rationale
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, 'milestone_spend', ?)""",
                    (
                        new_id(), rec_id, ms.project_id, mid,
                        (pdate + timedelta(days=day_idx - 1)).isoformat(),
                        day_idx, f"{amt:.2f}",
                        f"Enables {ms.code}: {ms.name}",
                    ),
                )
        for mid, sday in p_sol.milestone_starts.items():
            ms = ms_lookup[mid]
            if ms.fixed_start_cost > 0:
                conn.execute(
                    """INSERT INTO recommended_allocation (
                           allocation_id, recommendation_id, project_id, milestone_id,
                           allocation_date, day_index, amount, allocation_type, rationale
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, 'fixed_start', ?)""",
                    (
                        new_id(), rec_id, ms.project_id, mid,
                        (pdate + timedelta(days=sday - 1)).isoformat(),
                        sday, f"{ms.fixed_start_cost:.2f}",
                        f"Mobilization / fixed start cost for {ms.code}",
                    ),
                )
        if p_ds.include_site_preservation:
            for pid, day_map in p_ds.daily_preservation_by_project.items():
                for day_idx, amt in day_map.items():
                    conn.execute(
                        """INSERT INTO recommended_allocation (
                               allocation_id, recommendation_id, project_id, milestone_id,
                               allocation_date, day_index, amount, allocation_type, rationale
                           ) VALUES (?, ?, ?, NULL, ?, ?, ?, 'site_preservation', 'Mandatory site preservation & safety')""",
                        (
                            new_id(), rec_id, pid,
                            (pdate + timedelta(days=day_idx - 1)).isoformat(),
                            day_idx, f"{amt:.2f}",
                        ),
                    )

    log_audit(
        conn,
        entity_type="optimization_run",
        entity_id=run_id,
        action="what_if_completed" if is_what_if else "run_completed",
        new_value={"status": run_status, "handovers": p_sol.handover_count, "recommendation_id": rec_id},
        actor_id=actor_id,
    )

    result = get_run_results(conn, run_id)
    result["scenario_comparison"] = scenario_summaries
    return result


def _get_project_spend_from_run(conn: sqlite3.Connection, run_id: str) -> dict[str, float]:
    rec = conn.execute("SELECT recommendation_id FROM recommendation WHERE run_id = ? LIMIT 1", (run_id,)).fetchone()
    if not rec:
        return {}
    rows = conn.execute(
        """SELECT project_id, SUM(amount) AS total_amt
           FROM recommended_allocation
           WHERE recommendation_id = ? AND allocation_type IN ('milestone_spend', 'fixed_start')
           GROUP BY project_id""",
        (rec["recommendation_id"],),
    ).fetchall()
    return {r["project_id"]: float(r["total_amt"] or 0.0) for r in rows}


def get_run_results(conn: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    """Return full persisted results, scenarios, schedule & allocations for a run."""
    run = conn.execute("SELECT * FROM optimization_run WHERE run_id = ?", (run_id,)).fetchone()
    if not run:
        return {}
    run_dict = dict(run)
    diagnostics = json.loads(run_dict.get("diagnostics_json") or "{}")
    request_obj = json.loads(run_dict.get("request_json") or "{}")

    scenarios_rows = conn.execute(
        "SELECT * FROM optimization_scenario WHERE run_id = ?", (run_id,)
    ).fetchall()
    scenarios = {}
    for sr in scenarios_rows:
        sd = dict(sr)
        sd["assumptions"] = json.loads(sd.get("assumptions") or "{}")
        sd["daily_cash"] = json.loads(sd.get("daily_cash_json") or "[]")
        sd.pop("daily_cash_json", None)
        scenarios[sd["scenario_name"]] = sd

    rec = conn.execute(
        "SELECT * FROM recommendation WHERE run_id = ? LIMIT 1", (run_id,)
    ).fetchone()
    rec_dict = None
    recommended_handovers = []
    project_allocations = []

    if rec:
        rec_dict = dict(rec)
        rec_dict["summary"] = json.loads(rec_dict.get("summary") or "{}")
        recommended_handovers = rec_dict["summary"].get("recommended_handovers", [])

        alloc_rows = conn.execute(
            """SELECT ra.project_id, p.project_code, p.name AS project_name,
                      ra.allocation_type, SUM(ra.amount) AS total_amount,
                      MIN(ra.day_index) AS first_day, MAX(ra.day_index) AS last_day
               FROM recommended_allocation ra
               JOIN project p ON p.project_id = ra.project_id
               WHERE ra.recommendation_id = ?
               GROUP BY ra.project_id, ra.allocation_type
               ORDER BY p.project_code, ra.allocation_type""",
            (rec_dict["recommendation_id"],),
        ).fetchall()
        project_allocations = [dict(r) for r in alloc_rows]

    lowest_cash = None
    if "base" in scenarios and scenarios["base"].get("lowest_cash_balance") is not None:
        lowest_cash = scenarios["base"]["lowest_cash_balance"]
    elif diagnostics.get("independent_validation"):
        lowest_cash = diagnostics["independent_validation"].get("lowest_projected_cash")

    return {
        "run_id": run_dict["run_id"],
        "created_at": run_dict["created_at"],
        "planning_date": run_dict["planning_date"],
        "horizon_days": run_dict["horizon_days"],
        "model_version": run_dict["model_version"],
        "solver_name": run_dict["solver_name"],
        "solver_version": run_dict["solver_version"],
        "scenario_policy": run_dict["scenario_policy"],
        "objective_profile": run_dict["objective_profile"],
        "minimum_cash_reserve": float(run_dict["minimum_cash_reserve"]),
        "is_what_if": bool(run_dict["is_what_if"]),
        "baseline_run_id": run_dict["baseline_run_id"],
        "status": run_dict["status"],
        "maximum_handovers": run_dict["handover_count"] or 0,
        "handover_day_sum": run_dict["handover_day_sum"],
        "disruption_cost": float(run_dict["disruption_cost"] or 0.0),
        "risk_score": float(run_dict["risk_score"] or 0.0),
        "optimality_gap": run_dict["optimality_gap"],
        "runtime_seconds": run_dict["runtime_seconds"],
        "validation_passed": bool(run_dict["validation_passed"]),
        "lowest_projected_cash": lowest_cash,
        "recommended_handovers": recommended_handovers,
        "recommendation_id": rec_dict["recommendation_id"] if rec_dict else None,
        "recommendation_status": rec_dict["status"] if rec_dict else None,
        "recommendation_summary": rec_dict["summary"] if rec_dict else None,
        "project_allocations": project_allocations,
        "scenarios": scenarios,
        "request": request_obj,
        "diagnostics": diagnostics,
    }


def compare_runs(conn: sqlite3.Connection, baseline_run_id: str, what_if_run_id: str) -> dict[str, Any]:
    """Compare two optimization runs side-by-side (Section 13.2)."""
    base = get_run_results(conn, baseline_run_id)
    alt = get_run_results(conn, what_if_run_id)
    if not base or not alt:
        return {}

    base_ho = {h["project_code"]: h["planned_handover_day"] for h in base.get("recommended_handovers", [])}
    alt_ho = {h["project_code"]: h["planned_handover_day"] for h in alt.get("recommended_handovers", [])}
    all_codes = sorted(
        {p["project_code"] for p in base.get("diagnostics", {}).get("project_diagnostics", [])}
        | {p["project_code"] for p in alt.get("diagnostics", {}).get("project_diagnostics", [])}
    )

    project_deltas = []
    for code in all_codes:
        bd = base_ho.get(code)
        ad = alt_ho.get(code)
        if bd is not None and ad is not None:
            delta = ad - bd
        else:
            delta = None
        project_deltas.append({
            "project_code": code,
            "baseline_handover_day": bd,
            "what_if_handover_day": ad,
            "day_delta": delta,
        })

    base_earliest = min(base_ho.values(), default=None)
    alt_earliest = min(alt_ho.values(), default=None)

    base_cash = base.get("lowest_projected_cash")
    alt_cash = alt.get("lowest_projected_cash")

    return {
        "baseline_run_id": baseline_run_id,
        "what_if_run_id": what_if_run_id,
        "baseline_status": base["status"],
        "what_if_status": alt["status"],
        "summary_comparison": [
            {
                "measure": "Number of handovers",
                "approved": base["maximum_handovers"],
                "what_if": alt["maximum_handovers"],
                "difference": alt["maximum_handovers"] - base["maximum_handovers"],
            },
            {
                "measure": "Earliest handover (day)",
                "approved": base_earliest,
                "what_if": alt_earliest,
                "difference": (alt_earliest - base_earliest) if (base_earliest is not None and alt_earliest is not None) else None,
            },
            {
                "measure": "Total handover-day sum",
                "approved": base["handover_day_sum"],
                "what_if": alt["handover_day_sum"],
                "difference": (
                    (alt["handover_day_sum"] - base["handover_day_sum"])
                    if (base["handover_day_sum"] is not None and alt["handover_day_sum"] is not None)
                    else None
                ),
            },
            {
                "measure": "Minimum cash (INR)",
                "approved": base_cash,
                "what_if": alt_cash,
                "difference": round(alt_cash - base_cash, 2) if (base_cash is not None and alt_cash is not None) else None,
            },
            {
                "measure": "Disruption cost (INR)",
                "approved": base["disruption_cost"],
                "what_if": alt["disruption_cost"],
                "difference": round(alt["disruption_cost"] - base["disruption_cost"], 2),
            },
        ],
        "project_deltas": project_deltas,
        "what_if_modifications": alt.get("diagnostics", {}).get("what_if_modifications"),
    }
