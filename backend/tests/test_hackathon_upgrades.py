from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.security import issue_manager_token, rate_limiter  # noqa: E402
from app.vpic_client import decode_vin_nhtsa  # noqa: E402


def test_circular_rescue_sustainability_benchmarking_and_apc_contracts() -> None:
    rate_limiter.reset()
    headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}

    with TestClient(app) as client:
        client.post("/api/reset", headers=headers)

        # 1. Dashboard includes 500-RO cross-store benchmarking & NADA/Cox/Tekion industry benchmarks
        dash = client.get("/api/dashboard", headers=headers)
        assert dash.status_code == 200
        dash_body = dash.json()
        assert dash_body["cross_store_benchmarking"]["sample_size_ros"] == 500
        assert len(dash_body["cross_store_benchmarking"]["stores"]) == 3
        assert dash_body["industry_benchmarks"]["nada_2025"]["us_franchised_dealerships"] == 16990

        # 2. Benchmarking & Tekion APC Contracts endpoints
        bench = client.get("/api/benchmarking", headers=headers)
        assert bench.status_code == 200
        apc = client.get("/api/apc/contracts?ro_id=RO%20%234821", headers=headers)
        assert apc.status_code == 200
        assert len(apc.json()["contracts"]) == 4

        # 3. Standard no_stock_sisters surfaces Circular Rescue option; allow_circular rescues same-day!
        no_stock = client.post(
            "/api/resolve",
            json={"ro_id": "RO #4840", "part_id": "HV-410", "scenario": "no_stock_sisters"},
            headers=headers,
        )
        assert no_stock.status_code == 200
        ns_body = no_stock.json()
        assert ns_body["outcome"] == "VENDOR_BACKORDER_HANDOFF"
        assert ns_body["sustainability"]["circular_rescue_available"] is True

        rescued = client.post(
            "/api/resolve",
            json={
                "ro_id": "RO #4840",
                "part_id": "HV-410",
                "scenario": "no_stock_sisters",
                "allow_circular": True,
            },
            headers=headers,
        )
        assert rescued.status_code == 200
        res_body = rescued.json()
        assert res_body["outcome"] == "AUTONOMOUS_RECOVERED"
        assert res_body["sustainability"]["part_condition"] == "OEM_REMAN_CIRCULAR"
        assert res_body["sustainability"]["customer_part_savings_usd"] == 115.0
        assert res_body["sustainability"]["total_co2_saved_kg"] > 18.0


def test_five_judge_interactive_additions_end_to_end() -> None:
    rate_limiter.reset()
    headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}

    with TestClient(app) as client:
        client.post("/api/reset", headers=headers)

        # Priority 1: Beat Popcorn Challenge
        ch = client.post(
            "/api/challenge/compare",
            json={
                "ro_id": "RO #4821",
                "scenario": "judge_case",
                "judge_store_id": "STORE-02",
                "judge_bay_id": "BAY-04",
                "judge_tech_id": "TECH-04",
            },
            headers=headers,
        )
        assert ch.status_code == 200
        assert ch.json()["winner"] == "POPCORN"
        assert ch.json()["judge_pick"]["feasible"] is False
        assert ch.json()["popcorn_pick"]["feasible"] is True

        # Priority 4 + Priority 2: Decision Evidence & Live Disruption Controls (tech_absence + stockout)
        base = client.post(
            "/api/resolve",
            json={"ro_id": "RO #4821", "scenario": "bay04_standard"},
            headers=headers,
        )
        assert base.status_code == 200
        base_body = base.json()
        assert len(base_body["decision_evidence"]) >= 4

        d_tech = client.post(
            f"/api/plans/{base_body['run_id']}/disrupt",
            json={"disruption_type": "tech_absence", "expected_plan_version": 1},
            headers=headers,
        )
        assert d_tech.status_code == 200
        assert d_tech.json()["cascaded_to_bay"] is not None
        assert d_tech.json()["what_changed"]["disruption_type"] == "tech_absence"

        d_stock = client.post(
            f"/api/plans/{d_tech.json()['run_id']}/disrupt",
            json={"disruption_type": "stockout", "stockout_store_id": "STORE-03", "expected_plan_version": 2},
            headers=headers,
        )
        assert d_stock.status_code == 200
        assert d_stock.json()["selected_store"]["store_id"] == "STORE-02"
        assert d_stock.json()["what_changed"]["supplier_changed"] is True

        # Priority 3: Phone Companion QR & Public Status Confirmation
        qr = client.get("/api/companion/RO%20%234821/qr")
        assert qr.status_code == 200
        assert qr.json()["svg_data_uri"].startswith("data:image/svg+xml;base64,")
        conf = client.post("/api/companion/RO%20%234821/confirm", json={"action": "CONFIRM_ETA"})
        assert conf.status_code == 200
        status = client.get("/api/companion/RO%20%234821")
        assert status.status_code == 200
        assert status.json()["customer_confirmation"]["action"] == "CONFIRM_ETA"

        # Priority 5: Custom Dealership CSV Import & Live Solve
        sample = client.get("/api/scenarios/sample-csv", headers=headers)
        assert sample.status_code == 200
        imp = client.post(
            "/api/scenarios/import-csv",
            json={"csv_text": sample.json()["csv_text"], "auto_solve": True},
            headers=headers,
        )
        assert imp.status_code == 200
        assert imp.json()["resolution"]["outcome"] == "AUTONOMOUS_RECOVERED"


def test_stress_invalid_csv_impossible_deadline_repeat_actions_and_reset() -> None:
    rate_limiter.reset()
    headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}

    with TestClient(app) as client:
        client.post("/api/reset", headers=headers)

        # 1. Invalid CSV returns clear 422 line-numbered guidance
        bad_csv = client.post(
            "/api/scenarios/import-csv",
            json={"csv_text": "record_type,id,bay_id,vehicle,part_id,duration_minutes\nRO,RO-BAD,BAY-99,2024 Audi Q7,BC-902,5\n"},
            headers=headers,
        )
        assert bad_csv.status_code == 422
        assert "BAY-99" in bad_csv.json()["detail"]

        # 2. Impossible deadline returns safe escalation with constructive options
        impossible = client.post(
            "/api/resolve",
            json={"ro_id": "RO #4821", "scenario": "custom_shortage", "promised_completion_minutes": 60},
            headers=headers,
        )
        assert impossible.status_code == 200
        imp_body = impossible.json()
        assert imp_body["outcome"] == "HUMAN_HANDOFF_PRESERVED"
        assert len(imp_body["infeasibility_options"]) >= 1

        # 3. Repeated approval and stale disruption clicks return explicit 409 rather than silent corruption
        hold = client.post(
            "/api/resolve",
            json={"ro_id": "RO #4821", "scenario": "judge_case"},
            headers=headers,
        ).json()
        lock_id = hold["lock_id"]
        assert client.post(f"/api/locks/{lock_id}/approve", json={"expected_plan_version": 1}, headers=headers).status_code == 200
        repeat_app = client.post(f"/api/locks/{lock_id}/approve", json={"expected_plan_version": 1}, headers=headers)
        assert repeat_app.status_code == 409

        # 4. Reset restores clean baseline (no confirmations, clean inventory, default ROs)
        client.post("/api/companion/RO%20%234821/confirm", json={"action": "CONFIRM_ETA"})
        rst = client.post("/api/reset", headers=headers)
        assert rst.status_code == 200
        dash = client.get("/api/dashboard", headers=headers).json()
        assert dash["companion_confirmations"] == {}
        assert dash["total_audit_runs"] == 0


def test_vpic_includes_recall_metadata_for_seeded_vin(monkeypatch) -> None:
    monkeypatch.setattr("app.vpic_client.httpx.get", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("offline")))
    info = decode_vin_nhtsa("WP1AB2A56SLB44840")
    assert info["vehicle_identity_only"] is True
    assert info["fitment_verified"] is False
    assert info["open_recalls_count"] == 1
    assert info["safety_escalation_recommended"] is True
