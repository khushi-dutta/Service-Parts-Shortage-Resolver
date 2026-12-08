from unittest.mock import patch
import pytest
from app.solver import JobCandidate, SpilloverBayOption, solve_bay_schedule
from app.domain_fitment import verify_vin_fitment
from app.security import issue_manager_token, rate_limiter
from app.main import app
from fastapi import HTTPException
from fastapi.testclient import TestClient


def job(cert="HV", duration=150):
    return JobCandidate("TEST", "Test vehicle", cert, duration, False, "NORMAL", True, 165)


def test_certification_is_mandatory():
    result = solve_bay_schedule(job(), [], "Bay 1", ["BRAKES"], 45, 18)
    assert not result.feasible
    alternate = SpilloverBayOption("B2", "Bay 2", "Qualified", ["HV"], 200)
    result = solve_bay_schedule(job(), [], "Bay 1", ["BRAKES"], 45, 18, spillover_bays=[alternate])
    assert result.feasible and result.assigned_bay_id == "B2"


@pytest.mark.parametrize("vip", [False, True])
def test_shift_limit_for_all_priorities(vip):
    result = solve_bay_schedule(job(), [], "Bay 1", ["HV"], 300, 18, vip_locked=vip)
    assert not result.feasible and not result.same_day_preserved


def test_vip_requires_certification_and_unblocked_bay():
    assert not solve_bay_schedule(job(), [], "Bay 1", ["BRAKES"], 45, 18, vip_locked=True).feasible
    assert not solve_bay_schedule(job(), [], "Bay 1", ["HV"], 45, 18, vip_locked=True, primary_bay_blocked=True).feasible


def test_no_backfill_does_not_invent_revenue():
    result = solve_bay_schedule(job(), [], "Bay 1", ["HV"], 45, 18)
    assert result.feasible
    assert result.gross_recovered_usd == 0
    assert result.net_saved_usd == -18


def test_estimate_uses_backfill_overlap_and_keeps_losses():
    backfill = JobCandidate("BF", "Ready", "HV", 20, True, "NORMAL", True, 120)
    result = solve_bay_schedule(job(), [backfill], "Bay 1", ["HV"], 45, 200)
    assert result.feasible
    assert result.gross_recovered_usd == 40
    assert result.swap_buffer_usd == 13.75
    assert result.net_saved_usd == -173.75


@pytest.mark.parametrize("vin", ["abc", "INVALID-VIN", "IIIIIIIIIIIIIIIII", "12345678901234567"])
def test_arbitrary_vin_never_verified(vin):
    result = verify_vin_fitment("BC-902", "2023 BMW X3", vin)
    assert not result["fitment_verified"] and not result["demo_match"]


def test_demo_fitment_is_explicit_and_part_specific():
    result = verify_vin_fitment("BC-902", "2024 Audi Q7")
    assert result["demo_match"] and not result["fitment_verified"]
    assert not verify_vin_fitment("SR-774", "2024 Audi Q7")["demo_match"]
    assert not verify_vin_fitment("UNKNOWN", "2024 Audi Q7")["demo_match"]


def test_missing_manager_config_fails_closed(monkeypatch):
    monkeypatch.delenv("MANAGER_PIN")
    with pytest.raises(HTTPException) as error:
        issue_manager_token("4090")
    assert error.value.status_code == 503


def test_reset_and_login_rate_limit():
    rate_limiter.reset()
    with TestClient(app) as client:
        assert client.post("/api/reset").status_code == 401
        assert client.post("/api/reset", headers={"X-Manager-Auth": "4090"}).status_code == 401
        for i in range(5):
            assert client.post("/api/auth/manager-session", json={"pin": "bad"}, headers={"X-Forwarded-For": str(i)}).status_code == 401
        assert client.post("/api/auth/manager-session", json={"pin": "bad"}).status_code == 429
    rate_limiter.reset()


def test_reservation_failure_preserves_stock_for_reconciliation():
    from app.database import SessionLocal, ReservationAttempt, InventoryLock
    rate_limiter.reset()
    headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}
    with TestClient(app) as client:
        client.post("/api/reset", headers=headers)
        with patch("app.arc_client.MockARCClient.reserve_part", side_effect=TimeoutError("uncertain")) as reserve:
            response = client.post("/api/resolve", json={}, headers=headers)
            retry = client.post("/api/resolve", json={}, headers=headers)
        assert retry.json()["lock_id"] == response.json()["lock_id"]
        assert response.status_code == 200
        result = response.json()
        assert result["outcome"] == "HUMAN_HANDOFF_PRESERVED"
        assert result["lifecycle_stage"] == "RECONCILE"
        assert result["net_saved_usd"] == 0
        assert reserve.call_count == 1
        with SessionLocal() as db:
            assert db.get(ReservationAttempt, result["lock_id"]).status == "RECONCILE"
            assert db.get(InventoryLock, result["lock_id"]).status == "RECONCILE"


def test_manager_gate_does_not_reserve_before_approval():
    rate_limiter.reset()
    headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}
    with TestClient(app) as client:
        client.post("/api/reset", headers=headers)
        with patch("app.arc_client.MockARCClient.reserve_part", return_value={"status": "RESERVED", "reservation_id": "test-confirmation"}) as reserve:
            hold = client.post("/api/resolve", json={"scenario": "transfer_above_75"}, headers=headers).json()
            assert reserve.call_count == 0
            result = client.post(f"/api/locks/{hold['lock_id']}/approve", headers=headers, json={})
            assert result.status_code == 200
            assert reserve.call_count == 1
            assert reserve.call_args.kwargs["idempotency_key"] == hold["lock_id"]


def test_explicit_availability_and_promise():
    result = solve_bay_schedule(job(), [], "Bay", ["HV"], 45, 18, unavailable_intervals=[(45, 300)])
    assert not result.feasible
    result = solve_bay_schedule(job(), [], "Bay", ["HV"], 45, 18, promised_completion_minutes=180)
    assert not result.feasible


def test_reconciliation_releases_once_and_records_evidence():
    from app.database import SessionLocal, ReservationAttempt
    rate_limiter.reset()
    headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}
    with TestClient(app) as client:
        client.post("/api/reset", headers=headers)
        with patch("app.arc_client.MockARCClient.reserve_part", side_effect=TimeoutError("uncertain")):
            result = client.post("/api/resolve", json={}, headers=headers).json()
        endpoint = f"/api/locks/{result['lock_id']}/reconcile"
        payload = {"outcome": "NOT_RESERVED", "provider_reference": "CHECK-123",
                   "evidence": "Provider checked lock ID and confirmed no reservation exists."}
        assert client.post(endpoint, json=payload).status_code == 401
        response = client.post(endpoint, json=payload, headers=headers)
        assert response.status_code == 200
        assert response.json()["status"] == "RELEASED"
        assert client.post(endpoint, json=payload, headers=headers).status_code == 409
        with SessionLocal() as db:
            attempt = db.get(ReservationAttempt, result["lock_id"])
            assert "CHECK-123" in attempt.response_json
