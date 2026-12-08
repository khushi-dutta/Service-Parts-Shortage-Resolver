from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.security import issue_manager_token, issue_session_token, rate_limiter  # noqa: E402


@pytest.fixture()
def ops_client():
    rate_limiter.reset()
    mgr_headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}
    with TestClient(app) as client:
        resp = client.post("/api/operations/reset", headers=mgr_headers)
        assert resp.status_code == 200
        client.headers.update(mgr_headers)
        yield client
    rate_limiter.reset()


def test_appointments_booking_noshow_urgent_and_manager_publish(ops_client: TestClient) -> None:
    adv_headers = {"Authorization": "Bearer " + issue_session_token("2040", "ADVISOR")["access_token"]}

    # Overview loads initial state
    overview = ops_client.get("/api/operations")
    assert overview.status_code == 200
    data = overview.json()
    assert len(data["appointments"]) == 6
    assert len(data["resources"]) == 3
    assert data["plan"]["status"] == "proposal"

    # Advisor books urgent walk-in -> automatically replanned
    booked = ops_client.post(
        "/api/operations/appointments",
        headers=adv_headers,
        json={
            "customer": "Urgent Walk-in",
            "vehicle": "2025 Ioniq 5",
            "cert": "EV_HV",
            "duration": 45,
            "arrival": 60,
            "promise": 150,
            "urgent": True,
        },
    )
    assert booked.status_code == 200
    booked_data = booked.json()
    assert len(booked_data["appointments"]) == 7
    assert booked_data["plan"]["version"] > data["plan"]["version"]

    # Advisor marks no-show -> replans
    noshow = ops_client.post(
        "/api/operations/appointments/event",
        headers=adv_headers,
        json={"action": "no_show", "target": "APT-001", "plan_version": booked_data["plan"]["version"]},
    )
    assert noshow.status_code == 200
    noshow_data = noshow.json()
    assert next(a for a in noshow_data["appointments"] if a["id"] == "APT-001")["status"] == "no_show"
    assert all(a["id"] != "APT-001" for a in noshow_data["plan"]["assignments"])

    # Advisor cannot publish dispatch board (manager-only)
    adv_pub = ops_client.post(
        "/api/operations/appointments/event",
        headers=adv_headers,
        json={"action": "publish", "plan_version": noshow_data["plan"]["version"]},
    )
    assert adv_pub.status_code == 403

    # Manager publishes dispatch board
    mgr_pub = ops_client.post(
        "/api/operations/appointments/event",
        json={"action": "publish", "plan_version": noshow_data["plan"]["version"]},
    )
    assert mgr_pub.status_code == 200
    assert mgr_pub.json()["plan"]["status"] == "published_locally"

    # Toggling resource availability replans and resets published status back to proposal
    toggled = ops_client.post(
        "/api/operations/appointments/event",
        json={"action": "resource_toggle", "target": "PAIR-1", "plan_version": mgr_pub.json()["plan"]["version"]},
    )
    assert toggled.status_code == 200
    assert toggled.json()["plan"]["status"] == "proposal"
    assert next(r for r in toggled.json()["resources"] if r["id"] == "PAIR-1")["available"] is False


def test_document_extraction_editing_ca_rules_and_review_gate(ops_client: TestClient) -> None:
    # Submit insurance with mismatched VIN and low OCR confidence -> blocked from review
    doc_resp = ops_client.post(
        "/api/operations/documents",
        json={
            "kind": "insurance",
            "text": (
                "NAMED INSURED: Jordan Lee\n"
                "VIN: WA1VAAF77RD018429\n"
                "STATE: CA\n"
                "POLICY NUMBER: CA-992841\n"
                "EFFECTIVE: 2026-01-01\n"
                "EXPIRATION: 2027-06-30\n"
                "LIABILITY: $30,000 / $60,000 / $15,000"
            ),
            "expected_vin": "WA1VAAF77RD018421",
            "expected_owner": "Jordan Lee",
            "state": "CA",
            "source": "browser_ocr",
            "confidence": 65.0,
        },
    )
    assert doc_resp.status_code == 200
    doc = doc_resp.json()["documents"][0]
    assert len(doc["issues"]) == 2  # VIN mismatch + low OCR confidence
    assert "dmv.ca.gov" in doc["rule_source"]

    # Review queue blocks unresolved mismatches
    blocked = ops_client.post("/api/operations/documents/review", json={"document_id": doc["id"]})
    assert blocked.status_code == 409

    # Edit extracted fields in-place to fix VIN & confirm human inspection
    updated = ops_client.post(
        "/api/operations/documents/update",
        json={
            "document_id": doc["id"],
            "fields": {**doc["fields"], "vin": "WA1VAAF77RD018421"},
            "expected_vin": "WA1VAAF77RD018421",
            "expected_owner": "Jordan Lee",
            "state": "CA",
        },
    )
    assert updated.status_code == 200
    clean_doc = updated.json()["documents"][0]
    assert clean_doc["id"] == doc["id"]
    assert clean_doc["issues"] == []

    # Manager can now mark reviewed
    reviewed = ops_client.post("/api/operations/documents/review", json={"document_id": doc["id"]})
    assert reviewed.status_code == 200
    assert reviewed.json()["documents"][0]["reviewed"] is True


def test_voice_lot_walk_preview_sync_optimistic_lock_and_history(ops_client: TestClient) -> None:
    preview = ops_client.post(
        "/api/operations/lot/preview",
        json={"transcript": "Stock 101 row B space 4 condition minor scratch on rear bumper"},
    )
    assert preview.status_code == 200
    p = preview.json()
    assert p["stock"] == "LOT-101"
    assert p["location"] == "Row B space 4"
    assert p["condition"] == "minor scratch on rear bumper"
    assert p["errors"] == []

    # Sync to local inventory
    synced = ops_client.post(
        "/api/operations/lot/sync",
        json={
            "stock": p["stock"],
            "location": p["location"],
            "condition": p["condition"],
            "vehicle_version": p["vehicle_version"],
            "transcript": p["transcript"],
        },
    )
    assert synced.status_code == 200
    s_data = synced.json()
    v101 = next(v for v in s_data["vehicles"] if v["stock"] == "LOT-101")
    assert v101["location"] == "Row B space 4"
    assert v101["condition"] == "minor scratch on rear bumper"
    assert v101["version"] == 1
    assert len(s_data["lot_events"]) == 1
    assert s_data["lot_events"][0]["sync_status"] == "Synced to local inventory"

    # Stale vehicle_version is rejected with 409
    stale = ops_client.post(
        "/api/operations/lot/sync",
        json={
            "stock": "LOT-101",
            "location": "Row C space 1",
            "condition": "clean",
            "vehicle_version": 0,
            "transcript": "Stock 101 row C space 1 condition clean",
        },
    )
    assert stale.status_code == 409
