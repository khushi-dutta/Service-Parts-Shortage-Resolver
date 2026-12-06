from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.security import issue_manager_token, rate_limiter  # noqa: E402


@pytest.fixture()
def client():
    rate_limiter.reset()
    with TestClient(app) as test_client:
        reset_resp = test_client.post("/api/reset", headers={"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]})
        assert reset_resp.status_code == 200
        yield test_client
    rate_limiter.reset()


def test_health_and_security_headers(client: TestClient) -> None:
    resp = client.get("/api/health", headers={"X-Request-ID": "req-health-001"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["x-request-id"] == "req-health-001"
    assert resp.headers["cache-control"] == "no-store"


def test_resolve_endpoint_and_validation(client: TestClient) -> None:
    resp = client.post(
        "/api/resolve",
        json={"ro_id": "RO #4821", "qty": 1, "scenario": "bay04_standard"},
    )
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"
    body = resp.json()
    assert body["outcome"] == "AUTONOMOUS_RECOVERED"
    assert body["vin_fitment"]["fitment_badge"] == "Demo catalog match (not OEM verified)"
    assert "engine=OR-Tools CP-SAT (NoOverlap Intervals)" in body["constraints_checked"]

    bad_scenario = client.post(
        "/api/resolve",
        json={"ro_id": "RO #4821", "scenario": "not_a_real_scenario"},
    )
    assert bad_scenario.status_code == 422

    bad_bay = client.post(
        "/api/resolve",
        json={"ro_id": "RO #4821", "scenario": "custom_shortage", "custom_bay_id": "../../etc/passwd"},
    )
    assert bad_bay.status_code == 422


def test_manager_session_auth_and_lock_rbac_and_idempotency(client: TestClient) -> None:
    wrong_pin = client.post(
        "/api/auth/manager-session",
        json={"pin": "0000", "approver_id": "MGR-T1-409 (K. Dutta)"},
    )
    assert wrong_pin.status_code == 401

    valid_pin = client.post(
        "/api/auth/manager-session",
        json={"pin": "4090", "approver_id": "MGR-T1-409 (K. Dutta)"},
    )
    assert valid_pin.status_code == 200
    token_payload = valid_pin.json()
    jwt_token = token_payload["access_token"]
    assert jwt_token
    assert token_payload["token_type"] == "bearer"

    hold_resp = client.post(
        "/api/resolve",
        json={"ro_id": "RO #4821", "scenario": "transfer_above_75"},
    )
    assert hold_resp.status_code == 200
    hold_body = hold_resp.json()
    assert hold_body["requires_manager_approval"] is True
    lock_id = hold_body["lock_id"]
    assert lock_id

    # Spoofing X-Role: MANAGER without Bearer JWT or X-Manager-Auth must fail with 401
    spoof_resp = client.post(
        f"/api/locks/{lock_id}/approve",
        headers={"X-Role": "MANAGER"},
        json={"approver_id": "MGR-T1-409 (K. Dutta)"},
    )
    assert spoof_resp.status_code == 401

    # ADVISOR role must fail with 403 even if valid PIN is provided in X-Manager-Auth
    advisor_resp = client.post(
        f"/api/locks/{lock_id}/approve",
        headers={"X-Role": "ADVISOR", "X-Manager-Auth": "4090"},
        json={"approver_id": "MGR-T1-409 (K. Dutta)"},
    )
    assert advisor_resp.status_code == 403

    # Valid Bearer JWT succeeds with 200
    approve_resp = client.post(
        f"/api/locks/{lock_id}/approve",
        headers={"X-Role": "MANAGER", "Authorization": f"Bearer {jwt_token}"},
        json={"approver_id": "MGR-T1-409 (K. Dutta)"},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "APPROVED"

    # Duplicate transition (approve or reject again) must return 409 Conflict
    dup_resp = client.post(
        f"/api/locks/{lock_id}/reject",
        headers={"X-Role": "MANAGER", "Authorization": f"Bearer {jwt_token}"},
        json={"approver_id": "MGR-T1-409 (K. Dutta)"},
    )
    assert dup_resp.status_code == 409

    # Also verify /reject succeeds with valid Bearer JWT on a fresh hold
    client.post("/api/reset", headers={"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]})
    hold_resp2 = client.post(
        "/api/resolve",
        json={"ro_id": "RO #4821", "scenario": "transfer_above_75"},
    )
    lock_id2 = hold_resp2.json()["lock_id"]
    reject_resp = client.post(
        f"/api/locks/{lock_id2}/reject",
        headers={"X-Role": "MANAGER", "Authorization": f"Bearer {jwt_token}"},
        json={"approver_id": "MGR-T1-409 (K. Dutta)"},
    )
    assert reject_resp.status_code == 200
    assert reject_resp.json()["status"] == "REJECTED"


def test_audit_logs_verify_endpoint(client: TestClient) -> None:
    res = client.post("/api/resolve", json={"ro_id": "RO #4821", "scenario": "bay04_standard"})
    assert res.status_code == 200

    verify_resp = client.get("/api/audit-logs/verify")
    assert verify_resp.status_code == 200
    data = verify_resp.json()
    assert data["valid"] is True
    assert data["total_records"] >= 1
    assert data["broken_at_id"] is None


def test_resolve_rate_limiting(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_RESOLVE_PER_MIN", "2")
    rate_limiter.reset()
    try:
        r1 = client.post("/api/resolve", json={"ro_id": "RO #4821", "scenario": "bay04_standard"})
        assert r1.status_code == 200
        r2 = client.post("/api/resolve", json={"ro_id": "RO #4840", "scenario": "safety_critical_vip"})
        assert r2.status_code == 200
        r3 = client.post("/api/resolve", json={"ro_id": "RO #4821", "scenario": "bay04_standard"})
        assert r3.status_code == 429
    finally:
        rate_limiter.reset()


def test_cors_preflight_for_vite_origin(client: TestClient) -> None:
    resp = client.options(
        "/api/resolve",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type,Authorization,X-Role",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "POST" in resp.headers.get("access-control-allow-methods", "")
