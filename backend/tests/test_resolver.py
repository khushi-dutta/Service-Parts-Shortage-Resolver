from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import SessionLocal, init_db  # noqa: E402
from app.main import (  # noqa: E402
    approve_lock,
    calculate_economics,
    get_dashboard,
    health,
    reject_lock,
    reset_simulation,
    resolve_shortage,
)
from app.models import EconomicsParams, ManagerDecisionRequest, ResolveRequest  # noqa: E402


def test_health_and_dashboard_baseline() -> None:
    init_db()
    with SessionLocal() as db:
        assert health()["status"] == "ok"
        reset_simulation(db)
        dash = get_dashboard(db)
        assert len(dash["stores"]) == 3
        assert len(dash["bays"]) == 20
        bay04 = next(b for b in dash["bays"] if b["bay_number"] == 4)
        assert bay04["current_ro_id"] == "RO #4821"
        assert bay04["status"] == "STALLED"


def test_bay04_standard_recovery_math() -> None:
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
        assert data.selected_store["eta_minutes"] == 45
        assert data.courier_cost_usd == 18.0
        assert data.swap_buffer_usd == 9.0
        # 2.5h x $165/h = 412.5 -> round 412 -> 412 - 18 - 9 = 385
        assert data.before_loss_usd == 412.0
        assert data.net_saved_usd == 385.0
        assert len(data.steps) == 3  # Stall Detector -> Sourcing -> CP-SAT Solver


def test_all_guardrails_and_chaos_scenarios() -> None:
    init_db()
    with SessionLocal() as db:
        # 1. No stock in sister stores -> Vendor fallback
        reset_simulation(db)
        r1 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="no_stock_sisters"), db)
        assert r1.outcome == "VENDOR_BACKORDER_HANDOFF"
        assert len(r1.steps) == 3

        # 2. Inventory data outdated -> Revalidate live SKU
        reset_simulation(db)
        r2 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="outdated_inventory"), db)
        assert "outdated" in r2.guardrail_triggered.lower()
        assert r2.selected_store is not None
        assert r2.selected_store["store_id"] == "STORE-03"

        # 3. Duplicate reservation -> Atomic lock hold
        reset_simulation(db)
        r3 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="duplicate_reservation"), db)
        assert r3.outcome == "DUPLICATE_LOCK_BLOCKED"
        assert r3.lock_ttl_seconds == 600

        # 4. Transfer cost above $75 -> Manager approval hold + approve & reject endpoints
        reset_simulation(db)
        r4 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="transfer_above_75"), db)
        assert r4.requires_manager_approval is True
        assert r4.outcome == "PENDING_MANAGER_APPROVAL"
        assert r4.lock_id is not None
        approved = approve_lock(
            r4.lock_id,
            ManagerDecisionRequest(approver_id="MGR-T1-409 (K. Dutta)"),
            db,
        )
        assert approved["status"] == "APPROVED"

        r4b = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="transfer_above_75"), db)
        assert r4b.lock_id is not None
        rejected = reject_lock(
            r4b.lock_id,
            ManagerDecisionRequest(approver_id="MGR-T1-409 (K. Dutta)"),
            db,
        )
        assert rejected["status"] == "REJECTED"

        # 5. Safety-critical / VIP repair -> SLA locked
        reset_simulation(db)
        r5 = resolve_shortage(ResolveRequest(ro_id="RO #4840", scenario="safety_critical_vip"), db)
        assert r5.outcome == "VIP_SLA_LOCKED"

        # 6. No feasible schedule -> Safe exception path preserves schedule
        reset_simulation(db)
        r6 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="no_feasible_schedule"), db)
        assert r6.outcome == "HUMAN_HANDOFF_PRESERVED"
        assert r6.net_saved_usd == 0.0

        # 7. ARC API unavailable -> Exponential retry + DLQ
        reset_simulation(db)
        r7 = resolve_shortage(ResolveRequest(ro_id="RO #4821", scenario="arc_api_unavailable"), db)
        assert r7.outcome == "ARC_DLQ_FALLBACK"
        assert r7.dlq_event_id is not None


def test_economics_model() -> None:
    econ = calculate_economics(EconomicsParams())
    assert econ["exposure_min_usd"] == 19800
    assert econ["exposure_max_usd"] == 31680
    assert econ["recoverable_mid_usd"] == 18315
