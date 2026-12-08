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

        # Priority 3: Phone Companion QR & Scoped Customer Token Auth
        assert client.get("/api/companion/RO%20%234821").status_code == 401
        assert client.post("/api/companion/RO%20%234821/confirm", json={"action": "CONFIRM_ETA"}).status_code == 401
        assert client.get("/api/companion/RO%20%234821/events").status_code == 401
        with TestClient(app) as anon:
            assert anon.get("/api/companion/RO%20%234821/qr").status_code == 401

        qr = client.get("/api/companion/RO%20%234821/qr", headers=headers)
        assert qr.status_code == 200
        qr_body = qr.json()
        assert qr_body["svg_data_uri"].startswith("data:image/svg+xml;base64,")
        comp_token = qr_body["companion_token"]
        assert "?token=" in qr_body["companion_path"]

        # Scoped token works for RO #4821, fails for RO #4840
        conf = client.post(
            f"/api/companion/RO%20%234821/confirm?token={comp_token}",
            json={"action": "CONFIRM_ETA"},
        )
        assert conf.status_code == 200
        status = client.get(f"/api/companion/RO%20%234821?token={comp_token}")
        assert status.status_code == 200
        assert status.json()["customer_confirmation"]["action"] == "CONFIRM_ETA"

        wrong_ro = client.get(f"/api/companion/RO%20%234840?token={comp_token}")
        assert wrong_ro.status_code == 403
        wrong_ro_post = client.post(
            f"/api/companion/RO%20%234840/confirm?token={comp_token}",
            json={"action": "CONFIRM_ETA"},
        )
        assert wrong_ro_post.status_code == 403

        # Priority 5: Custom Dealership CSV Import is Isolated & Preserved in Challenge
        before_audits = client.get("/api/audit-logs", headers=headers).json()["total"]
        sample = client.get("/api/scenarios/sample-csv", headers=headers)
        assert sample.status_code == 200
        imp = client.post(
            "/api/scenarios/import-csv",
            json={"csv_text": sample.json()["csv_text"], "auto_solve": True},
            headers=headers,
        )
        assert imp.status_code == 200
        imp_body = imp.json()
        assert imp_body["isolated_sandbox"] is True
        assert imp_body["sandbox_id"]
        assert imp_body["resolution"]["outcome"] == "AUTONOMOUS_RECOVERED"

        # Shared DB records (RO #4821 audits/locks/ROs) must remain untouched after CSV import
        after_audits = client.get("/api/audit-logs", headers=headers).json()["total"]
        assert after_audits == before_audits

        # Challenge against imported CSV uses custom_shortage + sandbox inputs, not judge_case
        csv_challenge = client.post(
            "/api/challenge/compare",
            json={
                "ro_id": imp_body["primary_stalled_ro_id"],
                "scenario": "custom_shortage",
                "sandbox_id": imp_body["sandbox_id"],
                "judge_store_id": "STORE-02",
                "judge_bay_id": imp_body["bay_id"],
                "judge_tech_id": "TECH-101",
                "promised_completion_minutes": imp_body["promised_completion_minutes"],
            },
            headers=headers,
        )
        assert csv_challenge.status_code == 200
        assert csv_challenge.json()["promised_clock"] == imp_body["promised_clock"]
        assert csv_challenge.json()["judge_pick"]["feasible"] is False
        assert csv_challenge.json()["popcorn_pick"]["feasible"] is True

        # CSV customer journey actions (SMS acknowledge + fulfillment steps + companion QR) succeed cleanly
        csv_ro = imp_body["primary_stalled_ro_id"]
        csv_run = imp_body["resolution"]["run_id"]
        csv_lock = imp_body["resolution"]["lock_id"]
        assert client.post("/api/customer-sms/acknowledge", json={"ro_id": csv_ro, "run_id": csv_run}, headers=headers).status_code == 200
        assert client.post(f"/api/locks/{csv_lock}/demo-fulfillment/book-courier", headers=headers).status_code == 200
        assert client.post(f"/api/locks/{csv_lock}/demo-fulfillment/mark-delivered", headers=headers).status_code == 200
        assert client.post(f"/api/locks/{csv_lock}/demo-fulfillment/complete-repair", headers=headers).status_code == 200
        csv_qr = client.get(f"/api/companion/RO%20%239101/qr?sandbox_id={imp_body['sandbox_id']}", headers=headers)
        assert csv_qr.status_code == 200
        csv_tok = csv_qr.json()["companion_token"]
        assert client.get(f"/api/companion/RO%20%239101?token={csv_tok}").json()["step_number"] == 4


def test_qr_encoder_decodes_long_signed_companion_urls_without_truncation() -> None:
    from app.qr_svg import _VERSION_SPECS, _build_qr_matrix, _encode_data_codewords, render_qr_data_uri
    from app.security import issue_companion_token

    tok = issue_companion_token("RO #4821", tenant_id="TENANT-DEMO", sandbox_id="CSV-1234567890")["token"]
    signed_url = f"http://192.168.1.42:8001/companion/RO%20%234821?token={tok}"
    raw_bytes = signed_url.encode("utf-8")
    assert len(raw_bytes) > 250

    # Pure-Python ISO/IEC 18004 verification (no optional C/image libs required in CI)
    ver, codewords = _encode_data_codewords(raw_bytes)
    spec = next(s for s in _VERSION_SPECS if s[0] == ver)
    ec_per_block, b_g1, d_g1, b_g2, d_g2 = spec[2], spec[3], spec[4], spec[5], spec[6]
    # Reconstruct sequential data stream from interleaved RS blocks
    blocks: list[list[int]] = [[] for _ in range(b_g1 + b_g2)]
    idx = 0
    for row_i in range(max(d_g1, d_g2 if b_g2 > 0 else 0)):
        for b_i in range(b_g1 + b_g2):
            limit = d_g1 if b_i < b_g1 else d_g2
            if row_i < limit:
                blocks[b_i].append(codewords[idx])
                idx += 1
    data_cw = [b for blk in blocks for b in blk]
    bits = "".join(f"{byte:08b}" for byte in data_cw)
    assert bits[:4] == "0100"  # Byte mode
    cci_len = 8 if ver <= 9 else 16
    decoded_len = int(bits[4 : 4 + cci_len], 2)
    assert decoded_len == len(raw_bytes)
    payload_start = 4 + cci_len
    decoded_bytes = bytes(
        int(bits[payload_start + i * 8 : payload_start + (i + 1) * 8], 2)
        for i in range(decoded_len)
    )
    assert decoded_bytes == raw_bytes

    matrix = _build_qr_matrix(signed_url)
    assert len(matrix) == ver * 4 + 17
    assert render_qr_data_uri(signed_url).startswith("data:image/svg+xml;base64,")

    # Optional cross-check with ZBar if installed locally
    try:
        import numpy as np
        from PIL import Image
        import pyzbar.pyzbar as zbar
    except ImportError:
        return
    arr = np.array([[0 if cell == 1 else 255 for cell in row] for row in matrix], dtype=np.uint8)
    arr = np.pad(arr, 4, constant_values=255)
    img = Image.fromarray(np.repeat(np.repeat(arr, 6, axis=0), 6, axis=1))
    decoded = zbar.decode(img)
    assert decoded and decoded[0].data.decode("utf-8") == signed_url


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
        qr_tok = client.get("/api/companion/RO%20%234821/qr", headers=headers).json()["companion_token"]
        assert client.post(f"/api/companion/RO%20%234821/confirm?token={qr_tok}", json={"action": "CONFIRM_ETA"}).status_code == 200
        rst = client.post("/api/reset", headers=headers)
        assert rst.status_code == 200
        dash = client.get("/api/dashboard", headers=headers).json()
        assert dash["companion_confirmations"] == {}
        assert dash["total_audit_runs"] == 0


def test_review_hardening_auth_double_booking_and_companion_token_expiry() -> None:
    import jwt as pyjwt
    from app.security import issue_session_token, _get_auth_secret_key

    rate_limiter.reset()
    mgr_headers = {"Authorization": "Bearer " + issue_manager_token("4090")["access_token"]}
    adv_headers = {"Authorization": "Bearer " + issue_session_token("2040", role="ADVISOR")["access_token"]}

    with TestClient(app) as client:
        client.post("/api/reset", headers=mgr_headers)

        # 1. Advisor cannot run destructive/manager-only CSV import (403); unauth is 401
        sample_csv = client.get("/api/scenarios/sample-csv", headers=adv_headers).json()["csv_text"]
        assert client.post("/api/scenarios/import-csv", json={"csv_text": sample_csv}, headers=adv_headers).status_code == 403
        with TestClient(app) as anon:
            assert anon.post("/api/scenarios/import-csv", json={"csv_text": sample_csv}).status_code == 401

        # 2. Beat Popcorn detects selected technician's existing commitment (TECH-03 busy on BAY-07 RO #4840 11:00-13:30)
        double_booked = client.post(
            "/api/challenge/compare",
            json={
                "ro_id": "RO #4821",
                "scenario": "judge_case",
                "judge_store_id": "STORE-03",
                "judge_bay_id": "BAY-04",
                "judge_tech_id": "TECH-03",
            },
            headers=mgr_headers,
        )
        assert double_booked.status_code == 200
        db_body = double_booked.json()
        assert db_body["judge_pick"]["feasible"] is False
        assert db_body["popcorn_pick"]["feasible"] is True

        # 3. Expired companion JWT rejected with 401
        expired_tok = pyjwt.encode(
            {
                "sub": "companion:RO #4821",
                "token_type": "companion",
                "scope": "customer_companion",
                "ro_id": "RO #4821",
                "tenant_id": "TENANT-DEMO",
                "iat": 1000,
                "exp": 1001,
            },
            _get_auth_secret_key(),
            algorithm="HS256",
        )
        assert client.get(f"/api/companion/RO%20%234821?token={expired_tok}").status_code == 401
        assert client.get(f"/api/companion/RO%20%234821/events?token={expired_tok}").status_code == 401


def test_companion_sse_filters_events_by_ro_and_tenant() -> None:
    import asyncio
    import json
    from app.events import event_bus
    from app.main import stream_companion_events

    class _FakeRequest:
        def __init__(self) -> None:
            self.checks = 0

        async def is_disconnected(self) -> bool:
            self.checks += 1
            return self.checks > 4

    async def _collect():
        req = _FakeRequest()
        resp = await stream_companion_events(
            ro_id="RO #4821",
            request=req,
            claims={"ro_id": "RO #4821", "tenant_id": "TENANT-DEMO", "sandbox_id": ""},
        )
        gen = resp.body_iterator
        first = await anext(gen)
        # Publish unrelated RO event, cross-tenant event, then matching RO event
        event_bus.publish("COMPANION_UPDATE", {"ro_id": "RO #4840", "tenant_id": "TENANT-DEMO", "action": "OTHER_RO"})
        event_bus.publish("COMPANION_UPDATE", {"ro_id": "RO #4821", "tenant_id": "TENANT-WEST", "action": "OTHER_TENANT"})
        event_bus.publish("COMPANION_UPDATE", {"ro_id": "RO #4821", "tenant_id": "TENANT-DEMO", "action": "CONFIRM_ETA"})

        chunks = [first]
        async for item in gen:
            chunks.append(item)
            if "CONFIRM_ETA" in item:
                break
        return chunks

    lines = asyncio.run(_collect())
    joined = "".join(lines)
    assert "COMPANION_CONNECTED" in joined
    assert "OTHER_RO" not in joined
    assert "OTHER_TENANT" not in joined
    assert "CONFIRM_ETA" in joined
    data_events = [
        json.loads(line[6:])
        for line in lines
        if line.startswith("data: ")
    ]
    assert all(evt.get("ro_id") == "RO #4821" for evt in data_events)


def test_vpic_includes_recall_metadata_for_seeded_vin(monkeypatch) -> None:
    monkeypatch.setattr("app.vpic_client.httpx.get", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("offline")))
    info = decode_vin_nhtsa("WP1AB2A56SLB44840")
    assert info["vehicle_identity_only"] is True
    assert info["fitment_verified"] is False
    assert info["open_recalls_count"] is None
    assert info["potential_campaigns_count"] is None
    assert info["recall_status"] == "demo_fallback"
    assert info["recalls_preview"][0]["is_demo"] is True
    assert info["safety_escalation_recommended"] is False
