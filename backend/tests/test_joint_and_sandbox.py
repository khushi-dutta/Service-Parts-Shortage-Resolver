from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
import uvicorn

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.arc_client import ArcApiOutageError, TekionARCClient  # noqa: E402
from app.copilot_llm import run_copilot_agent  # noqa: E402
from app.database import SessionLocal, init_db  # noqa: E402
from app.main import app, reset_simulation  # noqa: E402
from app.sandbox_provider import app as sandbox_app  # noqa: E402
from app.scenarios import build_scenario_catalog  # noqa: E402
from app.security import issue_manager_token, rate_limiter  # noqa: E402
from app.solver import JobCandidate, SpilloverBayOption, solve_bay_schedule  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def live_sandbox_url():
    port = _free_port()
    config = uvicorn.Config(sandbox_app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5.0
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    url = f"http://127.0.0.1:{port}"
    yield url
    server.should_exit = True
    thread.join(timeout=3.0)


def test_shared_scenario_catalog_reconciles_judge_and_standard_numbers() -> None:
    catalog = build_scenario_catalog()
    by_id = {s["scenario"]: s for s in catalog["scenarios"]}
    assert by_id["judge_case"]["computed"]["gross_capacity_value_usd"] == 192.5
    assert by_id["judge_case"]["computed"]["net_capacity_value_usd"] == 86.75
    assert by_id["judge_case"]["computed"]["backfill_minutes"] == 70
    assert by_id["bay04_standard"]["computed"]["gross_capacity_value_usd"] == 110.0
    assert by_id["bay04_standard"]["computed"]["net_capacity_value_usd"] == 78.25
    assert by_id["bay04_standard"]["computed"]["backfill_minutes"] == 40


def test_practical_constraints_affect_feasibility_and_recommendations() -> None:
    stalled = JobCandidate("RO-1", "2024 Audi Q7", "BRAKES", 120, False, "STANDARD", True, 165.0)
    ready = [
        JobCandidate("BF-1", "2023 Civic", "BRAKES", 35, True, "STANDARD", True, 165.0, promised_completion_minutes=80),
        JobCandidate("BF-2", "2024 Accord", "BRAKES", 35, True, "STANDARD", True, 165.0, promised_completion_minutes=40),
    ]

    # 1. Backfill job deadline (BF-2 due by offset 40m) forces BF-2 first (5..40) and BF-1 second (40..75)
    res_deadlines = solve_bay_schedule(stalled, ready, "Bay 04", ["BRAKES"], 75, 18.0, promised_completion_minutes=195)
    assert res_deadlines.feasible
    bf_slots = {s["ro_id"]: s["slot"] for s in res_deadlines.schedule_after if s["state"] == "BACKFILL_RUN"}
    assert bf_slots["BF-2"] == "10:35–11:10"  # must finish by 11:10 (offset 40m)
    assert bf_slots["BF-1"] == "11:10–11:45"

    # 2. Immovable vehicle forbids parking off-lift (0 backfill, 0 movement) and forbids cascading
    immovable = JobCandidate("RO-IMM", "2024 Audi Q7", "BRAKES", 120, False, "STANDARD", True, 165.0, vehicle_movable=False)
    res_immov = solve_bay_schedule(immovable, ready, "Bay 04", ["BRAKES"], 75, 18.0, promised_completion_minutes=195)
    assert res_immov.feasible
    assert res_immov.backfill_minutes == 0
    assert res_immov.movement_minutes == 0
    assert res_immov.swap_buffer_usd == 0.0

    res_immov_blocked = solve_bay_schedule(
        immovable,
        [],
        "Bay 04",
        ["BRAKES"],
        45,
        18.0,
        primary_bay_blocked=True,
        spillover_bays=[SpilloverBayOption("BAY-09", "Bay 09", "Tech", ["BRAKES"], 390)],
    )
    assert not res_immov_blocked.feasible
    assert "immovable" in res_immov_blocked.reason.lower()

    # 3. Lift incompatibility forces cascade to matching lift, or infeasible if none match
    lift_job = JobCandidate("RO-LIFT", "2024 Audi Q7", "BRAKES", 120, False, "STANDARD", True, 165.0, required_lift_type="Alignment Rack")
    no_match_spill = [SpilloverBayOption("BAY-05", "Bay 05", "Tech", ["BRAKES"], 390, lift_type="EV Express Bay")]
    res_no_lift = solve_bay_schedule(lift_job, [], "Bay 04", ["BRAKES"], 45, 18.0, bay_lift_type="Heavy Two-Post Lift", spillover_bays=no_match_spill)
    assert not res_no_lift.feasible

    match_spill = [SpilloverBayOption("BAY-09", "Bay 09", "Tech", ["BRAKES"], 390, lift_type="Alignment Rack")]
    res_with_lift = solve_bay_schedule(lift_job, [], "Bay 04", ["BRAKES"], 45, 18.0, bay_lift_type="Heavy Two-Post Lift", spillover_bays=match_spill)
    assert res_with_lift.feasible and res_with_lift.cascaded_to_bay == "Bay 09"

    # 4. Technician break + ETA uncertainty protection
    res_uncertain = solve_bay_schedule(
        stalled,
        [],
        "Bay 04",
        ["BRAKES"],
        part_eta_minutes=70,
        courier_cost_usd=18.0,
        promised_completion_minutes=195,
        eta_uncertainty_minutes=15,
        protect_eta_uncertainty=True,
    )
    assert not res_uncertain.feasible  # 70 + 15 + 120 = 205 > 195

    res_break = solve_bay_schedule(
        stalled,
        [],
        "Bay 04",
        ["BRAKES"],
        part_eta_minutes=45,
        courier_cost_usd=18.0,
        tech_breaks=[(60, 90)],  # 11:30-12:00 break pushes start to 90 -> 90+120=210
        promised_completion_minutes=200,
    )
    assert not res_break.feasible


def test_joint_sourcing_rejects_cheaper_store_that_misses_deadline() -> None:
    rate_limiter.reset()
    headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}
    with TestClient(app) as client:
        client.post("/api/reset", headers=headers)
        res = client.post("/api/resolve", json={"ro_id": "RO #4821", "scenario": "judge_case"}, headers=headers)
        assert res.status_code == 200
        body = res.json()
        assert body["requires_manager_approval"] is True
        assert body["selected_store"]["store_id"] == "STORE-03"
        plans = {p["store_id"]: p for p in body["supplier_plans"]}
        # Store 2 is cheaper ($29) but 95m ETA misses the 13:45 promise!
        assert plans["STORE-02"]["feasible"] is False
        assert plans["STORE-03"]["feasible"] is True
        assert plans["STORE-03"]["selected"] is True
        assert plans["STORE-03"]["gross_capacity_value_usd"] == 192.5
        assert plans["STORE-03"]["net_capacity_value_usd"] == 86.75


def test_sandbox_http_provider_end_to_end_and_timeout_reconciliation(
    live_sandbox_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    httpx.post(f"{live_sandbox_url}/sandbox/reset", timeout=3.0).raise_for_status()
    sbx = TekionARCClient(base_url=live_sandbox_url, timeout_seconds=1.0)

    # 1. Request carries stable operation_id -> returns provider_reference; replay is idempotent
    op_id = "OP-SANDBOX-001"
    r1 = sbx.reserve_part("STORE-03", "BC-902", 1, "RO #4821", idempotency_key=op_id)
    r2 = sbx.reserve_part("STORE-03", "BC-902", 1, "RO #4821", idempotency_key=op_id)
    assert r1["provider_reference"].startswith("SBX-RES-")
    assert r2["provider_reference"] == r1["provider_reference"]
    assert r2.get("idempotent_replay") is True

    # 2. Status lookup returns confirmed reservation
    lookup = sbx.lookup_reservation_status(op_id)
    assert lookup["found"] is True
    assert lookup["provider_reference"] == r1["provider_reference"]

    # 3. Timeout after commit -> raises ArcApiOutageError; status lookup reconciles without duplicate!
    op_timeout = "OP-SANDBOX-TIMEOUT"
    with pytest.raises(ArcApiOutageError):
        sbx.reserve_part(
            "STORE-03",
            "BC-902",
            1,
            "RO #4821",
            idempotency_key=op_timeout,
            extra_headers={"X-Sandbox-Fault": "timeout_after_commit"},
        )
    after_timeout_lookup = sbx.lookup_reservation_status(op_timeout)
    assert after_timeout_lookup["found"] is True
    assert after_timeout_lookup["status"] == "RESERVED"

    # 4. Wire main app to live sandbox HTTP provider and verify status lookup + fulfillment lifecycle
    httpx.post(f"{live_sandbox_url}/sandbox/reset", timeout=3.0).raise_for_status()
    monkeypatch.setenv("ARC_API_BASE_URL", live_sandbox_url)
    rate_limiter.reset()
    headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}
    with TestClient(app) as client:
        # Reset local DB while ARC_API_BASE_URL is temporarily cleared, then re-enable
        monkeypatch.delenv("ARC_API_BASE_URL", raising=False)
        client.post("/api/reset", headers=headers)
        monkeypatch.setenv("ARC_API_BASE_URL", live_sandbox_url)

        res = client.post("/api/resolve", json={"ro_id": "RO #4821", "scenario": "bay04_standard"}, headers=headers)
        assert res.status_code == 200
        body = res.json()
        assert body["integration_mode"] == "sandbox"
        assert body["provider_reference"].startswith("SBX-RES-")
        assert body["lifecycle_stage"] == "RESERVED"

        lock_id = body["lock_id"]
        status_resp = client.get(f"/api/locks/{lock_id}/provider-status", headers=headers)
        assert status_resp.status_code == 200
        assert status_resp.json()["provider_lookup"]["found"] is True

        # Dispatch -> Deliver -> Complete
        d = client.post(f"/api/locks/{lock_id}/fulfillment/book-courier", headers=headers)
        assert d.status_code == 200 and d.json()["lifecycle_stage"] == "DISPATCHED"
        deliv = client.post(f"/api/locks/{lock_id}/fulfillment/mark-delivered", headers=headers)
        assert deliv.status_code == 200 and deliv.json()["lifecycle_stage"] == "DELIVERED"
        comp = client.post(f"/api/locks/{lock_id}/fulfillment/complete-repair", headers=headers)
        assert comp.status_code == 200 and comp.json()["lifecycle_stage"] == "COMPLETED"


def test_copilot_advisor_questions() -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)
        a1 = run_copilot_agent(db, "Why this store?", "RO #4821")
        assert "Store #3" in a1.answer

        a2 = run_copilot_agent(db, "What if the courier is late?", "RO #4821")
        assert "15 minutes late" in a2.answer

        a3 = run_copilot_agent(db, "Which promise is at risk?", "RO #4821")
        assert "RO #4821" in a3.answer or "risk" in a3.answer.lower()

        a4 = run_copilot_agent(db, "Why this supplier?", "RO #4821")
        assert "Store #3" in a4.answer

        a5 = run_copilot_agent(db, "What evidence is missing before we can reserve?", "RO #4821")
        assert "BC-902" in a5.answer


def test_objective_semantics_alternatives_and_constructive_infeasibility() -> None:
    from app.domain_fitment import verify_vin_fitment
    from app.planner import evaluate_supplier_plans

    stalled = JobCandidate("RO-4821", "2024 Audi Q7", "BRAKES", 150, False, "STANDARD", True, 165.0)
    ready = [
        JobCandidate("BF-1", "2023 BMW X3", "DIAGNOSTICS", 20, True, "STANDARD", True, 165.0),
        JobCandidate("BF-2", "2024 Volvo XC60", "BRAKES", 25, True, "STANDARD", True, 165.0),
    ]
    candidates = [
        {"store_id": "STORE-03", "store_name": "Store #3", "store_code": "ST-03", "distance_miles": 6.2, "courier_fee": 18.0, "eta_minutes": 45, "live_avail": 2},
        {"store_id": "STORE-02", "store_name": "Store #2", "store_code": "ST-02", "distance_miles": 11.8, "courier_fee": 29.0, "eta_minutes": 65, "live_avail": 1},
    ]
    vin_fit = verify_vin_fitment("BC-902", "2024 Audi Q7")

    # Under earliest_completion, Store #3 (45m ETA -> finishes 13:45) wins cleanly.
    res_fast = evaluate_supplier_plans(
        candidate_options=candidates,
        vin_fitment=vin_fit,
        stalled_ro=stalled,
        backfill_jobs=ready,
        bay_label="Bay 04",
        bay_tech_certs=["BRAKES", "DIAGNOSTICS"],
        objective="earliest_completion",
    )
    assert res_fast.selected_option["store_id"] == "STORE-03"
    assert len(res_fast.alternative_plans) == 3

    # Under net_capacity, STORE-02 enables 45m transit overlap ($123.75 - $29 - $13.75 = $81.00 > $78.25) and wins!
    res_net = evaluate_supplier_plans(
        candidate_options=candidates,
        vin_fitment=vin_fit,
        stalled_ro=stalled,
        backfill_jobs=ready,
        bay_label="Bay 04",
        bay_tech_certs=["BRAKES", "DIAGNOSTICS"],
        objective="net_capacity",
    )
    assert res_net.selected_option["store_id"] == "STORE-02"
    assert res_net.selected_solver.net_saved_usd == 81.0

    # Constructive infeasibility gives actionable recovery options
    res_infeas = evaluate_supplier_plans(
        candidate_options=candidates,
        vin_fitment=vin_fit,
        stalled_ro=stalled,
        backfill_jobs=ready,
        bay_label="Bay 04",
        bay_tech_certs=["BRAKES", "DIAGNOSTICS"],
        promised_completion_minutes=150,
    )
    assert res_infeas.selected_solver is not None and not res_infeas.selected_solver.feasible
    assert len(res_infeas.infeasibility_options) >= 1
    assert res_infeas.infeasibility_options[0]["action_key"] == "EXTEND_PROMISE"


def test_delay_replanning_version_conflict_eight_state_and_tenant_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.arc_client import get_integration_mode

    # Explicit integration mode check (never infers live from hostname)
    monkeypatch.setenv("POPCORN_INTEGRATION_MODE", "local_simulator")
    monkeypatch.setenv("ARC_API_BASE_URL", "https://api.example-dealer-dms.com")
    assert get_integration_mode() == "local_simulator"
    monkeypatch.delenv("ARC_API_BASE_URL", raising=False)
    monkeypatch.delenv("POPCORN_INTEGRATION_MODE", raising=False)

    rate_limiter.reset()
    mgr_headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}
    with TestClient(app) as client:
        client.post("/api/reset", headers=mgr_headers)

        # 1. Resolve Bay 04 standard -> v1 RESERVED
        r1 = client.post("/api/resolve", json={"ro_id": "RO #4821", "scenario": "bay04_standard"}, headers=mgr_headers)
        assert r1.status_code == 200
        v1 = r1.json()
        assert v1["plan_version"] == 1

        # 2. Inject +25m delay (45m -> 70m ETA) -> v2 What Changed? diff + stale v1 conflict test
        r2 = client.post(
            f"/api/plans/{v1['run_id']}/replan",
            json={"courier_eta_minutes": 70, "expected_plan_version": 1, "reason": "Traffic delay +25m"},
            headers=mgr_headers,
        )
        assert r2.status_code == 200
        v2 = r2.json()
        assert v2["plan_version"] == 2
        assert v2["what_changed"]["previous_plan_version"] == 1
        assert v2["what_changed"]["new_plan_version"] == 2
        assert v2["what_changed"]["renewed_approval_required"] is True

        # Replanning again with stale expected_plan_version=1 fails with 409 Conflict
        stale = client.post(
            f"/api/plans/{v1['run_id']}/replan",
            json={"courier_eta_minutes": 80, "expected_plan_version": 1},
            headers=mgr_headers,
        )
        assert stale.status_code == 409

        # 3. 8-state fulfillment: approve v2 -> DISPATCH_PENDING -> DISPATCHED -> DELIVERED -> COMPLETED
        if v2["requires_manager_approval"] and v2["lock_id"]:
            app_res = client.post(
                f"/api/locks/{v2['lock_id']}/approve",
                json={"expected_plan_version": 2},
                headers=mgr_headers,
            )
            assert app_res.status_code == 200
        lock_id = v2["lock_id"]
        assert client.post(f"/api/locks/{lock_id}/fulfillment/queue-dispatch", headers=mgr_headers).json()["lifecycle_stage"] == "DISPATCH_PENDING"
        assert client.post(f"/api/locks/{lock_id}/fulfillment/book-courier", headers=mgr_headers).json()["lifecycle_stage"] == "DISPATCHED"
        assert client.post(f"/api/locks/{lock_id}/fulfillment/mark-delivered", headers=mgr_headers).json()["lifecycle_stage"] == "DELIVERED"
        assert client.post(f"/api/locks/{lock_id}/fulfillment/complete-repair", headers=mgr_headers).json()["lifecycle_stage"] == "COMPLETED"

        # 4. Cancellation test on a fresh lock releases reserved stock cleanly
        vip = client.post("/api/resolve", json={"ro_id": "RO #4840", "scenario": "safety_critical_vip"}, headers=mgr_headers).json()
        cancelled = client.post(f"/api/locks/{vip['lock_id']}/cancel", headers=mgr_headers)
        assert cancelled.status_code == 200 and cancelled.json()["lifecycle_stage"] == "CANCELLED"

        # 5. Server-controlled multi-tenant account isolation & forgery prevention
        monkeypatch.setenv("ALT_TENANT_MANAGER_PIN", "west-pin-999")
        # Spoofing tenant_id in request payload with TENANT-DEMO PIN stays bound to TENANT-DEMO
        demo_signin = client.post(
            "/api/auth/session",
            json={"pin": "4090", "role": "MANAGER", "tenant_id": "TENANT-WEST"},
        )
        assert demo_signin.status_code == 200
        assert demo_signin.json()["tenant_id"] == "TENANT-DEMO"

        west_signin = client.post(
            "/api/auth/session",
            json={"pin": "west-pin-999", "role": "MANAGER", "account_id": "west-manager"},
        )
        assert west_signin.status_code == 200
        assert west_signin.json()["tenant_id"] == "TENANT-WEST"
        other_headers = {"Authorization": f"Bearer {west_signin.json()['access_token']}"}
        assert client.get("/api/dashboard", headers=other_headers).json()["repair_orders"] == []
        assert client.get(f"/api/locks/{lock_id}/provider-status", headers=other_headers).status_code == 404
        assert client.post("/api/resolve", json={"ro_id": "RO #4821", "scenario": "bay04_standard"}, headers=other_headers).status_code == 404

        # 6. VIN identity endpoint (offline fallback or live NHTSA) is strictly vehicle-identity-only
        vin_resp = client.get("/api/vin/WA1VAAF77RD018421", headers=mgr_headers)
        assert vin_resp.status_code == 200
        assert vin_resp.json()["vehicle_identity_only"] is True
        assert vin_resp.json()["fitment_verified"] is False


def test_replan_preserves_custom_inputs_and_safe_cancel_reconcile(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import patch
    from app.database import InventoryLock, PartInventory

    rate_limiter.reset()
    mgr_headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}
    with TestClient(app) as client:
        client.post("/api/reset", headers=mgr_headers)

        # 1. Custom shortage with non-default duration, rate, promise, movability, objective
        custom = client.post(
            "/api/resolve",
            json={
                "ro_id": "RO #4821",
                "scenario": "custom_shortage",
                "custom_duration_minutes": 120,
                "custom_labour_rate": 200.0,
                "promised_completion_minutes": 210,
                "vehicle_movable": False,
                "objective": "net_capacity",
            },
            headers=mgr_headers,
        )
        assert custom.status_code == 200
        c1 = custom.json()
        assert c1["backfill_minutes"] == 0  # vehicle_movable=False must hold across replan

        # Replan with external cancel failure -> MUST keep local reserved stock & move lock to RECONCILE!
        with patch("app.arc_client.MockARCClient.cancel_reservation", side_effect=TimeoutError("Cancel gateway timeout")):
            fail_replan = client.post(
                f"/api/plans/{c1['run_id']}/replan",
                json={"courier_eta_minutes": 65, "expected_plan_version": 1},
                headers=mgr_headers,
            )
            assert fail_replan.status_code == 409
            with SessionLocal() as db:
                lk = db.get(InventoryLock, c1["lock_id"])
                inv = db.query(PartInventory).filter_by(store_id=lk.store_id, part_id=lk.part_id).first()
                assert lk.status == "RECONCILE"
                assert inv.reserved_qty >= 1  # stock kept held until external cancel reconciled!

        # 2. Fresh custom run -> successful cancel on replan preserves original custom inputs (vehicle_movable=False -> 0 backfill, 14:00 promise preserved)
        client.post("/api/reset", headers=mgr_headers)
        c_ok = client.post(
            "/api/resolve",
            json={
                "ro_id": "RO #4821",
                "scenario": "custom_shortage",
                "custom_duration_minutes": 120,
                "custom_labour_rate": 200.0,
                "promised_completion_minutes": 210,
                "vehicle_movable": False,
                "objective": "net_capacity",
            },
            headers=mgr_headers,
        ).json()
        replan_ok = client.post(
            f"/api/plans/{c_ok['run_id']}/replan",
            json={"courier_eta_minutes": 60, "expected_plan_version": 1},
            headers=mgr_headers,
        )
        assert replan_ok.status_code == 200
        c2 = replan_ok.json()
        assert c2["promised_clock"] == "14:00"  # 210m offset from 10:30 preserved!
        assert c2["backfill_minutes"] == 0  # vehicle_movable=False preserved!
        assert c2["before_loss_usd"] == 400.0  # 2.0h * $200/h preserved!
