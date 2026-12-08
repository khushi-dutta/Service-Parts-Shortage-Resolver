from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import time
from typing import Any, Dict
import uuid

from sqlalchemy.orm import Session

from .database import (
    DATABASE_URL,
    InventoryLock,
    PartInventory,
    SessionLocal,
    default_ttl_expiry,
)
from .db_locking import begin_atomic_tx, get_locking_mechanism_label, lock_inventory_row
from .events import event_bus
from .workflow import run_resolver_pipeline


def run_concurrent_race_test(db: Session) -> Dict[str, Any]:
    """
    Fire two concurrent threads competing for the last 1 available unit of BC-902
    at Sister Store #3 using SQLite BEGIN IMMEDIATE / PostgreSQL row locking.
    """
    inv_store3 = (
        db.query(PartInventory)
        .filter(PartInventory.store_id == "STORE-03", PartInventory.part_id == "BC-902")
        .first()
    )
    if inv_store3:
        inv_store3.live_qty = 1
        inv_store3.reserved_qty = 0
    db.query(InventoryLock).filter(
        InventoryLock.store_id == "STORE-03", InventoryLock.part_id == "BC-902"
    ).delete()
    db.commit()

    def _attempt_claim(worker_name: str, ro_id: str) -> Dict[str, Any]:
        t0 = time.perf_counter()
        with SessionLocal() as thread_db:
            begin_atomic_tx(thread_db, advisory_key="STORE-03:BC-902")
            try:
                inv = lock_inventory_row(thread_db, "STORE-03", "BC-902")
                avail = (inv.live_qty - inv.reserved_qty) if inv else 0
                if avail >= 1 and inv:
                    inv.reserved_qty += 1
                    lock_id = f"RACE-{uuid.uuid4().hex[:6].upper()}"
                    thread_db.add(
                        InventoryLock(
                            id=lock_id,
                            ro_id=ro_id,
                            store_id="STORE-03",
                            part_id="BC-902",
                            qty=1,
                            courier_fee=18.0,
                            eta_minutes=45,
                            status="ACTIVE_HOLD",
                            requires_manager=False,
                            approver_id=f"RACE-WINNER-{worker_name}",
                            expires_at=default_ttl_expiry(10),
                        )
                    )
                    thread_db.commit()
                    return {
                        "worker": worker_name,
                        "ro_id": ro_id,
                        "status": "LOCK_ACQUIRED",
                        "assigned_store": "Sister Store #3 ($18 · 45m ETA)",
                        "lock_id": lock_id,
                        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
                    }
                thread_db.rollback()
                return {
                    "worker": worker_name,
                    "ro_id": ro_id,
                    "status": "RACE_BLOCKED_REROUTED",
                    "assigned_store": "Re-routed to Sister Store #2 ($29 · 65m ETA)",
                    "lock_id": None,
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
                }
            except Exception as exc:
                thread_db.rollback()
                return {
                    "worker": worker_name,
                    "ro_id": ro_id,
                    "status": "CONTENTION_HANDLED",
                    "assigned_store": str(exc),
                    "lock_id": None,
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
                }

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_attempt_claim, "Bay 04 Thread", "RO #4821")
        f2 = pool.submit(_attempt_claim, "Bay 09 Thread", "RO #4809")
        r1 = f1.result()
        r2 = f2.result()

    event_bus.publish("RACE_TEST_COMPLETED", {"results": [r1, r2]})
    return {
        "race_target": "BC-902 @ STORE-03 (1 unit remaining)",
        "mechanism": get_locking_mechanism_label(DATABASE_URL),
        "results": [r1, r2],
        "double_booking_prevented": (
            [r1["status"], r2["status"]].count("LOCK_ACQUIRED") == 1
        ),
    }


def run_autopilot_tick(db: Session, tick_index: int) -> Dict[str, Any]:
    """Simulate an incoming DMS webhook event and auto-resolve when a shortage occurs."""
    cycle = tick_index % 4
    if cycle == 0:
        evt = {
            "event_type": "DMS_TECH_CLOCK_ON",
            "bay_id": "BAY-11",
            "ro_id": "RO #4811",
            "message": "Tech D. Morales clocked onto Bay 11 (Alignment Rack). All parts verified in bin.",
            "resolved": None,
        }
        event_bus.publish("AUTOPILOT_WEBHOOK", evt)
        return evt
    if cycle == 1:
        res = run_resolver_pipeline(db, "RO #4821", None, 1, "bay04_standard")
        if res.selected_store:
            msg = (
                f"Proposed & reserved BC-902 via {res.selected_store['store_code']} in "
                f"{res.decision_latency_display} (est. net capacity ${res.net_saved_usd:.0f})."
            )
        else:
            msg = f"Sister stock depleted; triggered {res.outcome} in {res.decision_latency_display} (safe fallback)."
        evt = {
            "event_type": "ARC_SHORTAGE_DETECTED",
            "bay_id": res.bay_id,
            "ro_id": res.ro_id,
            "message": msg,
            "resolved": res.model_dump(),
        }
        event_bus.publish("AUTOPILOT_WEBHOOK", {"event_type": evt["event_type"], "ro_id": evt["ro_id"], "message": msg})
        return evt
    if cycle == 2:
        evt = {
            "event_type": "DMS_COURIER_UPDATE",
            "bay_id": "BAY-04",
            "ro_id": "RO #4821",
            "message": "Simulated courier telemetry: Sister Store #3 (6.2 mi) queued.",
            "resolved": None,
        }
        event_bus.publish("AUTOPILOT_WEBHOOK", evt)
        return evt
    res = run_resolver_pipeline(db, "RO #4840", None, 1, "safety_critical_vip")
    evt = {
        "event_type": "DMS_VIP_ESCALATION",
        "bay_id": res.bay_id,
        "ro_id": res.ro_id,
        "message": f"VIP safety-critical SR-774 shortage on Bay 07: planned outcome {res.outcome}.",
        "resolved": res.model_dump(),
    }
    event_bus.publish("AUTOPILOT_WEBHOOK", {"event_type": evt["event_type"], "ro_id": evt["ro_id"], "message": evt["message"]})
    return evt
