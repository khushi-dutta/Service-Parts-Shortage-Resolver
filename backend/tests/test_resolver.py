from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock
import uuid

from fastapi import HTTPException
import httpx
from pydantic import ValidationError
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.arc_client import (  # noqa: E402
    ArcApiOutageError,
    LiveArcHttpClient,
    MockARCClient,
    SimulatedArcClient,
    TekionARCClient,
    get_arc_client,
)
from app.database import AuditLog, PartInventory, ServiceBay, SessionLocal, init_db  # noqa: E402
from app.db_locking import (  # noqa: E402
    begin_atomic_tx,
    get_locking_mechanism_label,
    is_postgres,
    lock_inventory_row,
)
from app.events import event_bus  # noqa: E402
from app.main import (  # noqa: E402
    _csv_safe,
    _require_manager_role,
    acknowledge_customer_sms,
    approve_lock,
    autopilot_tick,
    calculate_economics,
    copilot_chat,
    export_audit_logs,
    get_dashboard,
    health,
    reject_lock,
    reset_simulation,
    resolve_shortage,
    stress_race_condition,
)
from app.models import (  # noqa: E402
    CopilotRequest,
    CustomerSmsAckRequest,
    EconomicsParams,
    ManagerDecisionRequest,
    ResolveRequest,
)
from app.security import assign_audit_chain_hashes, verify_audit_chain  # noqa: E402


def test_health_and_dashboard_baseline() -> None:
    init_db()
    with SessionLocal() as db:
        assert health()["status"] == "ok"
        reset_simulation(db)
        dash = get_dashboard(db)
        assert len(dash["stores"]) == 3
        assert len(dash["bays"]) == 20
        assert "bay_utilization_pct" in dash["fixed_ops_kpis"]
        bay04 = next(b for b in dash["bays"] if b["bay_number"] == 4)
        assert bay04["current_ro_id"] == "RO #4821"
        assert bay04["status"] == "STALLED"


def test_bay04_standard_recovery_math_and_sms() -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)
        data = resolve_shortage(
            ResolveRequest(ro_id="RO #4821", qty=1, scenario="bay04_standard"),
            db,
        )
        assert data.outcome == "AUTONOMOUS_RECOVERED"
        assert data.selected_store is not None
        assert data.selected_store["store_id"] == "STORE-03"
        assert data.before_loss_usd == 412.0
        assert data.net_saved_usd == 78.25
        assert "pickup_promise" in data.customer_sms
        assert "BC-902" in data.customer_sms["message"]


def test_custom_shortage_overrides_and_shift_infeasibility() -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)
        data = resolve_shortage(
            ResolveRequest(
                ro_id="RO #4821",
                scenario="custom_shortage",
                custom_bay_id="BAY-04",
                custom_duration_minutes=180,  # 3.0h
                custom_labour_rate=200.0,     # $600 gross
                custom_courier_fee=25.0,
                custom_eta_minutes=40,
            ),
            db,
        )
        assert data.before_loss_usd == 600.0
        assert data.courier_cost_usd == 25.0
        assert data.net_saved_usd == 75.0  # 35m during transit at $200/h, less courier and staging

        # Exceed remaining 390-minute shift horizon -> Safe Exception Path
        infeasible = resolve_shortage(
            ResolveRequest(
                ro_id="RO #4821",
                scenario="custom_shortage",
                custom_bay_id="BAY-04",
                custom_duration_minutes=360,
                custom_eta_minutes=90,
            ),
            db,
        )
        assert infeasible.outcome == "HUMAN_HANDOFF_PRESERVED"
        assert infeasible.net_saved_usd == 0.0


def test_all_guardrails_and_chaos_scenarios() -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)
        r1 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="no_stock_sisters"), db)
        assert r1.outcome == "VENDOR_BACKORDER_HANDOFF"

        reset_simulation(db)
        r2 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="outdated_inventory"), db)
        assert "outdated" in r2.guardrail_triggered.lower()

        reset_simulation(db)
        r3 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="duplicate_reservation"), db)
        assert r3.outcome == "DUPLICATE_LOCK_BLOCKED"

        reset_simulation(db)
        r4 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="transfer_above_75"), db)
        assert r4.requires_manager_approval is True
        assert r4.lock_id is not None
        assert approve_lock(r4.lock_id, ManagerDecisionRequest(), db)["status"] == "APPROVED"
        # Idempotency guard: re-approving or rejecting a finalized lock raises 409
        with pytest.raises(HTTPException) as exc_info:
            reject_lock(r4.lock_id, ManagerDecisionRequest(), db)
        assert exc_info.value.status_code == 409

        r4b = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="transfer_above_75"), db)
        assert r4b.lock_id is not None
        assert reject_lock(r4b.lock_id, ManagerDecisionRequest(), db)["status"] == "REJECTED"

        reset_simulation(db)
        r5 = resolve_shortage(ResolveRequest(ro_id="RO #4840", scenario="safety_critical_vip"), db)
        assert r5.outcome == "VIP_SLA_LOCKED"

        reset_simulation(db)
        r6 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="no_feasible_schedule"), db)
        assert r6.outcome == "HUMAN_HANDOFF_PRESERVED"

        reset_simulation(db)
        r7 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="arc_api_unavailable"), db)
        assert r7.outcome == "ARC_DLQ_FALLBACK"
        assert r7.dlq_event_id is not None


def test_security_validation_and_csv_sanitization() -> None:
    assert _csv_safe("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert _csv_safe("+cmd|' /C calc'!A0") == "'+cmd|' /C calc'!A0"
    assert _csv_safe("@EVIL") == "'@EVIL"
    assert _csv_safe("RO #4821") == "RO #4821"

    with pytest.raises(ValidationError):
        ResolveRequest(scenario="invalid_arbitrary_scenario")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        ResolveRequest(custom_bay_id="../../etc/passwd")


def test_copilot_autopilot_race_and_export() -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)
        race = stress_race_condition(db)
        assert race["double_booking_prevented"] is True
        statuses = {r["status"] for r in race["results"]}
        assert "LOCK_ACQUIRED" in statuses
        assert "RACE_BLOCKED_REROUTED" in statuses

        cop = copilot_chat(CopilotRequest(question="Why did we reject Store #2?"), db)
        assert "Store #3" in cop.answer
        assert len(cop.cited_facts) >= 2

        tick1 = autopilot_tick(tick_index=1, db=db)
        assert tick1["event_type"] == "ARC_SHORTAGE_DETECTED"
        assert tick1["resolved"]["outcome"] in ("AUTONOMOUS_RECOVERED", "VENDOR_BACKORDER_HANDOFF")

        exported_json = export_audit_logs(format="json", db=db)
        assert exported_json.status_code == 200


def test_economics_model() -> None:
    econ = calculate_economics(EconomicsParams())
    assert econ["exposure_min_usd"] == 19800
    assert econ["exposure_max_usd"] == 31680
    assert econ["recoverable_mid_usd"] == 18315


def test_sms_ack_lock_sms_and_custom_bay_backfill() -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)
        custom = resolve_shortage(
            ResolveRequest(
                ro_id="RO #4821",
                scenario="custom_shortage",
                custom_bay_id="BAY-12",
                custom_duration_minutes=120,
                custom_labour_rate=180.0,
                custom_courier_fee=20.0,
                custom_eta_minutes=45,
            ),
            db,
        )
        assert custom.bay_id == "BAY-12"
        assert custom.net_saved_usd > 0

        ack = acknowledge_customer_sms(CustomerSmsAckRequest(ro_id="RO #4821", run_id=custom.run_id), db)
        assert ack["status"] == "SIMULATED_REPLY_RECORDED"

        reset_simulation(db)
        mgr = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="transfer_above_75"), db)
        assert mgr.lock_id is not None
        approved = approve_lock(mgr.lock_id, ManagerDecisionRequest(), db)
        assert approved["outcome"] == "MANAGER_APPROVED_DISPATCH"
        assert approved["customer_sms"]["status"] == "DRAFT_NOT_SENT"

        dash = get_dashboard(db)
        assert dash["total_audit_runs"] >= 1


def test_ortools_cpsat_langgraph_resume_copilot_tools_and_rbac() -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)
        std = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="bay04_standard"), db)
        assert std.solver_telemetry.get("engine") == "OR-Tools CP-SAT"
        assert std.solver_telemetry.get("status") == "OPTIMAL"

        reset_simulation(db)
        held = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="transfer_above_75"), db)
        assert held.interrupted is True
        assert held.outcome == "PENDING_MANAGER_APPROVAL"
        assert held.lock_id is not None

        resumed = approve_lock(held.lock_id, ManagerDecisionRequest(), db)
        assert resumed["status"] == "APPROVED"
        assert resumed["outcome"] == "MANAGER_APPROVED_DISPATCH"
        assert resumed["resolution"]["interrupted"] is False
        assert resumed["resolution"]["net_saved_usd"] == 4.25
        assert any(s["title"] == "Manager Gate" for s in resumed["resolution"]["steps"])

        cop = copilot_chat(CopilotRequest(question="Why did we reject Store #2?"), db)
        assert len(cop.tools_invoked) >= 1
        assert cop.mode in ("offline_grounded", "live_llm_gemini", "live_llm_openai", "live_llm_anthropic")

    # Test RBAC role enforcement (_require_manager_role) & SSE EventBus
    with pytest.raises(HTTPException) as rbac_exc:
        _require_manager_role("ADVISOR")
    assert rbac_exc.value.status_code == 403
    assert _require_manager_role("MANAGER") == "MANAGER"

    sub = event_bus.subscribe()
    try:
        with SessionLocal() as db:
            reset_simulation(db)
            evt = json.loads(sub.get(timeout=1.0))
            assert evt["event_type"] == "SIMULATION_RESET"
    finally:
        event_bus.unsubscribe(sub)

    assert isinstance(get_arc_client(), SimulatedArcClient)
    assert isinstance(LiveArcHttpClient("https://arc.example.com"), LiveArcHttpClient)


def test_vin_fitment_verified_and_mismatch_fallback() -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)
        verified = resolve_shortage(
            ResolveRequest(ro_id="RO #4821", scenario="bay04_standard"),
            db,
        )
        assert verified.vin_fitment is not None
        assert verified.vin_fitment["fitment_verified"] is False
        assert verified.vin_fitment["demo_match"] is True
        assert verified.vin_fitment["fitment_badge"] == "Demo catalog match (not OEM verified)"
        assert "vin_fitment=Demo catalog match (not OEM verified)" in verified.constraints_checked

        reset_simulation(db)
        mismatch = resolve_shortage(
            ResolveRequest(
                ro_id="RO #4821",
                scenario="bay04_standard",
                vin="INVALID-VIN-999",
            ),
            db,
        )
        assert mismatch.vin_fitment is not None
        assert mismatch.vin_fitment["fitment_verified"] is False
        assert mismatch.vin_fitment["fitment_badge"] == "Fitment unverified — manual check required"
        assert mismatch.outcome == "HUMAN_HANDOFF_PRESERVED"
        assert "vin fitment mismatch" in mismatch.guardrail_triggered.lower()
        assert mismatch.net_saved_usd == 0.0
        assert mismatch.selected_store is None


def test_multibay_cpsat_cascade_to_bay09_with_brakes_cert() -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)
        dash = get_dashboard(db)
        bay09 = next(b for b in dash["bays"] if b["id"] == "BAY-09")
        assert "BRAKES" in bay09["technician"]["certifications"]

        # When primary Bay 04 is blocked, CP-SAT cascades RO #4821 to a BRAKES-certified spillover bay
        cascaded = resolve_shortage(
            ResolveRequest(
                ro_id="RO #4821",
                scenario="bay04_standard",
                primary_bay_blocked=True,
            ),
            db,
        )
        assert cascaded.outcome == "AUTONOMOUS_RECOVERED"
        assert cascaded.cascaded_to_bay is not None
        assert cascaded.net_saved_usd == -31.75  # no proven primary-bay capacity recovered
        assert "engine=OR-Tools CP-SAT (NoOverlap Intervals)" in cascaded.constraints_checked
        cascade_slots = [s for s in cascaded.schedule_after if s.get("state") == "CASCADE_BAY"]
        assert len(cascade_slots) == 1
        target_bay = next(b for b in dash["bays"] if b["id"] == cascade_slots[0]["bay_id"])
        assert "BRAKES" in target_bay["technician"]["certifications"]

        # When other active bays are occupied, CP-SAT deterministically cascades to Bay 09 (BRAKES cert)
        reset_simulation(db)
        db.query(ServiceBay).filter(ServiceBay.id.notin_(["BAY-04", "BAY-09"])).update(
            {"status": "RECOVERED"}, synchronize_session=False
        )
        db.commit()
        cascaded_bay09 = resolve_shortage(
            ResolveRequest(
                ro_id="RO #4821",
                scenario="bay04_standard",
                primary_bay_blocked=True,
            ),
            db,
        )
        assert cascaded_bay09.outcome == "AUTONOMOUS_RECOVERED"
        assert cascaded_bay09.cascaded_to_bay == "Bay 09"
        assert any(
            "cascade_bay=Bay 04->Bay 09" in c and "cert=BRAKES" in c
            for c in cascaded_bay09.constraints_checked
        )
        bay09_slots = [s for s in cascaded_bay09.schedule_after if s.get("state") == "CASCADE_BAY"]
        assert len(bay09_slots) == 1
        assert bay09_slots[0]["bay_id"] == "BAY-09"


def test_arc_clients_and_db_locking_sqlite_and_mocked_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)

        mock_client = MockARCClient()
        assert mock_client.mode == "simulated_arc_dms"
        options, count, note = mock_client.fetch_sister_options(db, "BC-902", 1, "bay04_standard")
        assert count >= 2
        assert options[0]["store_id"] == "STORE-03"
        assert "verified" in note.lower()
        reservation = mock_client.reserve_part("STORE-03", "BC-902", 1, "RO #4821")
        assert reservation["reserved"] is True
        assert reservation["adapter"] == "simulated_arc_dms"

        # SQLite db_locking verification
        assert is_postgres(db) is False
        assert "SQLite BEGIN IMMEDIATE" in get_locking_mechanism_label("sqlite:///popcorn_resolver.db")
        assert "PostgreSQL SELECT ... FOR UPDATE SKIP LOCKED" in get_locking_mechanism_label(
            "postgresql+psycopg://user:pass@localhost:5432/popcorn"
        )
        begin_atomic_tx(db)
        locked_row = lock_inventory_row(db, "STORE-03", "BC-902")
        assert locked_row is not None
        assert locked_row.store_id == "STORE-03"
        db.commit()

    # Mocked PostgreSQL session path: verify advisory lock & with_for_update(skip_locked=True)
    mock_pg_db = MagicMock()
    mock_pg_db.get_bind.return_value.dialect.name = "postgresql"
    mock_pg_db.in_transaction.return_value = False
    mock_pg_db.info = {}
    fake_row = PartInventory(store_id="STORE-03", part_id="BC-902", live_qty=2, reserved_qty=0)
    mock_query = mock_pg_db.query.return_value.filter.return_value
    mock_query.with_for_update.return_value.first.return_value = fake_row

    assert is_postgres(mock_pg_db) is True
    begin_atomic_tx(mock_pg_db, advisory_key="STORE-03:BC-902")
    mock_pg_db.begin.assert_called_once()
    mock_pg_db.execute.assert_called_once()
    sql_arg = str(mock_pg_db.execute.call_args.args[0])
    assert "pg_advisory_xact_lock" in sql_arg

    pg_row = lock_inventory_row(mock_pg_db, "STORE-03", "BC-902")
    assert pg_row is fake_row
    mock_query.with_for_update.assert_called_once_with(skip_locked=True)

    # TekionARCClient OAuth2 token caching, HTTP fetch/reserve, and 503 retry exhaustion
    token_calls = {"count": 0}
    request_calls = {"count": 0}

    def fake_post(url: str, data=None, headers=None, timeout=None):
        token_calls["count"] += 1
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"access_token": "tok-abc-123", "expires_in": 3600}
        resp.raise_for_status.return_value = None
        return resp

    def fake_request(method: str, url: str, params=None, json=None, headers=None, timeout=None):
        request_calls["count"] += 1
        resp = MagicMock()
        if method == "GET":
            resp.status_code = 200
            resp.json.return_value = {
                "options": [
                    {"store_id": "STORE-02", "eta_minutes": 65, "courier_fee": 29.0},
                    {"store_id": "STORE-03", "eta_minutes": 45, "courier_fee": 18.0},
                ]
            }
        else:
            resp.status_code = 201
            resp.json.return_value = {"status": "RESERVED", "reserved": True, "reservation_id": "LIVE-99"}
        return resp

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(httpx, "request", fake_request)
    monkeypatch.setattr("app.arc_client.time.sleep", lambda _s: None)

    live_client = TekionARCClient(
        base_url="https://arc.example.com",
        api_key="key-1",
        client_id="cid",
        client_secret="csec",
        token_url="https://auth.example.com/oauth/token",
    )
    opts, cnt, _ = live_client.fetch_sister_options(MagicMock(), "BC-902", 1, "bay04_standard")
    assert cnt == 2
    assert opts[0]["store_id"] == "STORE-03"
    resv = live_client.reserve_part("STORE-03", "BC-902", 1, "RO #4821")
    assert resv["reservation_id"] == "LIVE-99"
    assert token_calls["count"] == 1  # cached across both HTTP calls
    assert request_calls["count"] == 2

    def failing_request(*args, **kwargs):
        resp = MagicMock()
        resp.status_code = 503
        return resp

    monkeypatch.setattr(httpx, "request", failing_request)
    with pytest.raises(ArcApiOutageError) as outage:
        live_client.reserve_part("STORE-03", "BC-902", 1, "RO #4821")
    assert outage.value.attempts == 1

    monkeypatch.setenv("ARC_API_BASE_URL", "https://arc.example.com")
    assert isinstance(get_arc_client(), TekionARCClient)
    monkeypatch.delenv("ARC_API_BASE_URL", raising=False)
    assert isinstance(get_arc_client(), MockARCClient)


def test_audit_log_sha256_hash_chain_tamper_and_recovery() -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)
        resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="bay04_standard"), db)
        resolve_shortage(ResolveRequest(ro_id="RO #4840", scenario="safety_critical_vip"), db)

        ok = verify_audit_chain(db)
        assert ok["valid"] is True
        assert ok["total_records"] >= 2
        assert ok["broken_at_id"] is None

        first_row = db.query(AuditLog).order_by(AuditLog.id.asc()).first()
        assert first_row is not None
        original_rationale = first_row.rationale
        first_row.rationale = "TAMPERED_AUDIT_RECORD"
        db.commit()

        tampered = verify_audit_chain(db)
        assert tampered["valid"] is False
        assert tampered["broken_at_id"] == first_row.id

        # Restore and re-chain hashes
        first_row.rationale = original_rationale
        db.flush()
        assign_audit_chain_hashes(db, first_row)
        db.commit()

        recovered = verify_audit_chain(db)
        assert recovered["valid"] is True
        assert recovered["broken_at_id"] is None


def test_copilot_multiturn_langgraph_constraint_resolution() -> None:
    init_db()
    with SessionLocal() as db:
        reset_simulation(db)
        thread_id = f"test-copilot-{uuid.uuid4().hex[:8]}"

        turn1 = copilot_chat(
            CopilotRequest(
                question="Tech M. Vance called in sick at 1 PM—re-solve Bay 04 with R. Patel",
                ro_id="RO #4821",
                thread_id=thread_id,
            ),
            db,
        )
        assert "FEASIBLE" in turn1.answer
        assert "R. Patel" in turn1.answer
        assert "BAY-04" in turn1.answer
        assert any("trigger_cp_sat_reschedule" in t for t in turn1.tools_invoked)

        turn2 = copilot_chat(
            CopilotRequest(
                question="What certs does he hold and what is the revised schedule?",
                ro_id="RO #4821",
                thread_id=thread_id,
            ),
            db,
        )
        assert "turn 2" in turn2.answer.lower()
        assert "R. Patel" in turn2.answer
        assert "BRAKES" in turn2.answer
        assert "FEASIBLE" in turn2.answer
