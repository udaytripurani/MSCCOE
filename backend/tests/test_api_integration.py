"""Integration tests covering APIs, optimization runs, what-if, approval & audit trail (Section 17.3)."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_and_overview(api_client: TestClient) -> None:
    r = api_client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    ov = api_client.get("/api/v1/dashboard/overview")
    assert ov.status_code == 200
    data = ov.json()
    assert data["project_count"] == 7
    assert data["cash_position"]["total_available_cash"] == 45000000.0


def test_project_crud_and_cycle_guard(api_client: TestClient) -> None:
    p = api_client.post("/api/v1/projects", json={
        "project_code": "SITE-999",
        "name": "Test Annex",
        "location": "Jaipur, RJ",
    })
    assert p.status_code == 201
    pid = p.json()["project_id"]

    m1 = api_client.post(f"/api/v1/projects/{pid}/milestones", json={
        "code": "M1", "name": "Step 1", "duration_days": 5, "estimated_remaining_cost": 100000,
    }).json()["milestone_id"]
    m2 = api_client.post(f"/api/v1/projects/{pid}/milestones", json={
        "code": "M2", "name": "Step 2", "duration_days": 5, "estimated_remaining_cost": 100000,
    }).json()["milestone_id"]

    d1 = api_client.post(f"/api/v1/milestones/{m2}/dependencies", json={"predecessor_id": m1, "dependency_type": "FS"})
    assert d1.status_code == 201

    # Reverse edge creates a cycle -> must be rejected
    d_cyc = api_client.post(f"/api/v1/milestones/{m1}/dependencies", json={"predecessor_id": m2, "dependency_type": "FS"})
    assert d_cyc.status_code == 400
    assert "cycle" in d_cyc.json()["detail"].lower()


def test_optimization_whatif_approval_and_audit(api_client: TestClient) -> None:
    # 1. Run base optimization (fast single scenario)
    run_res = api_client.post("/api/v1/optimization/runs", json={
        "horizon_days": 90,
        "planning_date": "2026-12-24",
        "scenario_policy": "base_only",
        "minimum_cash_reserve": 5000000,
    })
    assert run_res.status_code == 201
    run_data = run_res.json()
    assert run_data["status"] in ("optimal", "feasible", "time_limit")
    assert run_data["validation_passed"] is True
    assert run_data["maximum_handovers"] >= 4
    run_id = run_data["run_id"]
    rec_id = run_data["recommendation_id"]

    # 2. Run what-if counterfactual (pause SITE-001)
    wi = api_client.post(f"/api/v1/optimization/runs/{run_id}/what-if", json={
        "label": "Pause Emerald Heights",
        "scenario_override": "base",
        "paused_projects": ["SITE-001"],
    })
    assert wi.status_code == 201
    wi_data = wi.json()
    assert wi_data["simulation"]["is_what_if"] is True
    assert wi_data["simulation"]["recommendation_status"] == "simulation"
    assert wi_data["comparison"]["summary_comparison"][0]["measure"] == "Number of handovers"

    # 3. Approve primary recommendation
    app_res = api_client.post(f"/api/v1/recommendations/{rec_id}/approve", json={
        "approved_by": "CFO",
        "comments": "Approved daily plan",
    })
    assert app_res.status_code == 200
    assert app_res.json()["decision"] == "approved"

    # 4. Record override with mandatory reason
    ov_res = api_client.post(f"/api/v1/recommendations/{rec_id}/override", json={
        "override_type": "manual_allocation_shift",
        "new_value": {"shift": "20L to SITE-003"},
        "reason": "Client commitment letter received",
        "approved_by": "MD",
    })
    assert ov_res.status_code == 201

    # 5. Audit log contains entries
    audits = api_client.get("/api/v1/audit?limit=20").json()
    actions = {a["action"] for a in audits}
    assert "approved" in actions
    assert "override_recorded" in actions
