from __future__ import annotations

import sys
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import SessionLocal, init_db  # noqa: E402
from app.main import (  # noqa: E402
    _csv_safe,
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
    EconomicsParams,
    ManagerDecisionRequest,
    ResolveRequest,
)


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
        assert data.net_saved_usd == 385.0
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
        assert data.net_saved_usd == 566.0  # 600 - 25 - 9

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
