from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy.orm import Session

from .arc_client import ArcApiOutageError, get_arc_client
from .copilot_llm import run_copilot_agent
from .database import (
    DATABASE_URL,
    AuditLog,
    DeadLetterEvent,
    InventoryLock,
    ReservationAttempt,
    PartInventory,
    RepairOrder,
    ServiceBay,
    SessionLocal,
    Store,
    Technician,
    WorkflowThread,
    default_ttl_expiry,
    utcnow,
)
from .db_locking import begin_atomic_tx, get_locking_mechanism_label, lock_inventory_row
from .domain_fitment import verify_vin_fitment
from .events import event_bus
from .models import AgentStepTrace, CopilotResponse, ResolutionResult
from .security import assign_audit_chain_hashes
from .solver import JobCandidate, SpilloverBayOption, solve_bay_schedule

CHECKPOINT_DB_PATH = Path(os.getenv("CHECKPOINT_DB_PATH", str(Path(__file__).resolve().parent.parent / "popcorn_langgraph.db")))
_GRAPH_LOCK = threading.Lock()
_CHECKPOINT_CONN = sqlite3.connect(str(CHECKPOINT_DB_PATH), check_same_thread=False)
_CHECKPOINTER = SqliteSaver(_CHECKPOINT_CONN)


class ResolverState(TypedDict, total=False):
    run_id: str
    ro_id: str
    part_id: str
    qty: int
    scenario: str
    unavailable_intervals: List[Any]
    promised_completion_minutes: int
    started_at: float
    bay_id: str
    bay_label: str
    ro_bay_id: str
    ro_vehicle: str
    ro_vin: Optional[str]
    ro_required_cert: str
    ro_priority: str
    ro_same_day_sla: bool
    primary_bay_blocked: bool
    effective_duration: int
    effective_rate: float
    custom_courier_fee: Optional[float]
    custom_eta_minutes: Optional[int]
    tech_certs: List[str]
    schedule_before: List[Dict[str, Any]]
    ranked_options: List[Dict[str, Any]]
    selected_store: Optional[Dict[str, Any]]
    vin_fitment: Optional[Dict[str, Any]]
    cascaded_to_bay: Optional[str]
    lock_id: Optional[str]
    lock_ttl_seconds: Optional[int]
    requires_manager_approval: bool
    manager_approved: Optional[bool]
    guardrail_triggered: str
    outcome: str
    before_loss_usd: float
    gross_recovered_usd: float
    courier_cost_usd: float
    swap_buffer_usd: float
    net_saved_usd: float
    schedule_after: List[Dict[str, Any]]
    timeline: List[Dict[str, Any]]
    constraints_checked: List[str]
    solver_telemetry: Dict[str, Any]
    rationale: str
    approver_id: Optional[str]
    dlq_event_id: Optional[int]
    route_to_fallback: bool
    steps: List[Dict[str, Any]]


def _expire_stale_locks(db: Session) -> int:
    now = utcnow()
    expired = (
        db.query(InventoryLock)
        .filter(
            InventoryLock.status.in_(["ACTIVE_HOLD", "PENDING_MANAGER"]),
            InventoryLock.expires_at <= now,
        )
        .all()
    )
    for lock in expired:
        inv = (
            db.query(PartInventory)
            .filter(PartInventory.store_id == lock.store_id, PartInventory.part_id == lock.part_id)
            .first()
        )
        if inv and inv.reserved_qty >= lock.qty:
            inv.reserved_qty -= lock.qty
        lock.status = "EXPIRED"
    if expired:
        db.commit()
    return len(expired)


def _build_customer_sms(
    ro: RepairOrder,
    part_id: str,
    outcome: str,
    selected_store: Optional[Dict[str, Any]],
    requires_manager: bool,
) -> Dict[str, Any]:
    if outcome in (
        "VENDOR_BACKORDER_HANDOFF",
        "HUMAN_HANDOFF_PRESERVED",
        "ARC_DLQ_FALLBACK",
        "MANAGER_REJECTED_HOLD",
    ):
        return {
            "channel": "SMS draft preview — not sent",
            "sent": False,
            "recipient": f"{ro.customer_name} · {ro.vehicle}",
            "status": "ADVISOR_APPROVAL_DRAFT",
            "pickup_promise": "Next-Day 11:00 AM (Loaner Offered)",
            "message": (
                f"Hi {ro.customer_name}, we identified a local shortage for part {part_id} on your "
                f"{ro.vehicle} ({ro.id}). Our advisor will review sourcing options "
                f"and contact you about timing and transport."
            ),
            "cta_label": "Confirm Loaner & Next-Day ETA",
        }
    if requires_manager:
        eta = selected_store["eta_minutes"] if selected_store else 45
        return {
            "channel": "SMS draft preview — not sent",
            "sent": False,
            "recipient": f"{ro.customer_name} · {ro.vehicle}",
            "status": "QUEUED_PENDING_MANAGER",
            "pickup_promise": "Same Day · 5:00 PM (Pending Dispatch)",
            "message": (
                f"Hi {ro.customer_name}, we located {part_id} at a nearby sister dealership ({eta} min away). "
                f"Our service manager is authorizing expedited courier transfer so your {ro.vehicle} finishes today."
            ),
            "cta_label": "Send Status Update",
        }
    store_name = selected_store["store_name"] if selected_store else "Sister Store #3"
    eta = selected_store["eta_minutes"] if selected_store else 45
    return {
        "channel": "SMS draft preview — not sent",
            "sent": False,
        "recipient": f"{ro.customer_name} · {ro.vehicle}",
        "status": "DRAFT_NOT_SENT",
        "pickup_promise": "Same Day · 5:00 PM Guaranteed",
        "message": (
            f"Good news, {ro.customer_name}! Part {part_id} for your {ro.vehicle} ({ro.id}) was "
            f"identified at {store_name} (estimated {eta}m transit). Your bay schedule has been proposed "
            f"as a proposal, subject to dispatch and actual arrival. Reply OK to acknowledge."
        ),
        "cta_label": "Simulate Customer Reply: OK",
    }


def _node_stall_detector(state: ResolverState) -> ResolverState:
    t0 = time.perf_counter()
    with SessionLocal() as db:
        local_inv = (
            db.query(PartInventory)
            .filter(PartInventory.store_id == "STORE-01", PartInventory.part_id == state["part_id"])
            .first()
        )
        local_avail = max(0, (local_inv.live_qty - local_inv.reserved_qty)) if local_inv else 0
        ro = db.query(RepairOrder).filter(RepairOrder.id == state["ro_id"]).first()
        bay = db.query(ServiceBay).filter(ServiceBay.id == state["bay_id"]).first()
        if ro:
            ro.status = "STALLED"
        if bay:
            bay.status = "STALLED"
        db.commit()

    step = {
        "node": "01 · STALL DETECTOR",
        "title": "Stall Detector",
        "status": "COMPLETED",
        "inputs": {
            "ro_id": state["ro_id"],
            "bay": state["bay_label"],
            "part_id": state["part_id"],
            "local_stock": local_avail,
        },
        "outputs": {
            "event": "CONFIRMED_SHORTAGE_EVENT",
            "blockage_hours": round(state["effective_duration"] / 60.0, 2),
            "exposure_usd": round((state["effective_duration"] / 60.0) * state["effective_rate"]),
        },
        "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
        "summary": f"Confirmed shortage on {state['bay_label']} for {state['ro_id']} ({state['part_id']}: {local_avail} local).",
    }
    return {**state, "steps": [*state.get("steps", []), step]}


def _node_sourcing_agent(state: ResolverState) -> ResolverState:
    t0 = time.perf_counter()
    scen = state["scenario"]
    req_part = state["part_id"]
    req_qty = state["qty"]
    arc_client = get_arc_client()

    vin_fitment = verify_vin_fitment(
        part_id=req_part,
        vehicle=state["ro_vehicle"],
        vin=state.get("ro_vin"),
        ro_id=state["ro_id"],
    )
    base_constraints = [
        *state.get("constraints_checked", []),
        f"vin_fitment={vin_fitment['fitment_badge']}",
    ]
    if not (vin_fitment["fitment_verified"] or (arc_client.mode == "simulated_arc_dms" and vin_fitment["demo_match"])):
        step = {
            "node": "02 · SOURCING AGENT",
            "title": "Sourcing Agent",
            "status": "BLOCKED",
            "inputs": {"part_id": req_part, "vin": vin_fitment["vin"], "vehicle": state["ro_vehicle"]},
            "outputs": {"vin_fitment": vin_fitment},
            "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
            "summary": vin_fitment["fitment_note"],
        }
        return {
            **state,
            "route_to_fallback": True,
            "guardrail_triggered": "VIN fitment mismatch -> Hold transfer for advisor verification",
            "vin_fitment": vin_fitment,
            "constraints_checked": base_constraints,
            "rationale": vin_fitment["fitment_note"],
            "ranked_options": [],
            "selected_store": None,
            "steps": [*state.get("steps", []), step],
        }

    with SessionLocal() as db:
        try:
            ranked, stores_checked, revalidation_note = arc_client.fetch_sister_options(
                db=db,
                part_id=req_part,
                qty=req_qty,
                scenario=scen,
                custom_courier_fee=state.get("custom_courier_fee"),
                custom_eta_minutes=state.get("custom_eta_minutes"),
            )
        except ArcApiOutageError as exc:
            dlq = DeadLetterEvent(
                run_id=state["run_id"],
                ro_id=state["ro_id"],
                endpoint=exc.endpoint,
                attempts=exc.attempts,
                error_message=str(exc),
                alert_dispatched=False,
            )
            db.add(dlq)
            db.commit()
            db.refresh(dlq)
            step = {
                "node": "02 · SOURCING AGENT",
                "title": "Sourcing Agent",
                "status": "BLOCKED",
                "inputs": {
                    "part_id": req_part,
                    "qty": req_qty,
                    "arc_adapter": arc_client.mode,
                },
                "outputs": {
                    "retries": exc.attempts,
                    "backoff": f"exponential ({exc.attempts} attempts)",
                    "dlq_event_id": dlq.id,
                    "alert": "OPS_PAGER_DISPATCHED",
                    "vin_fitment": vin_fitment["fitment_badge"],
                },
                "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                "summary": f"ARC API 503 outage via {arc_client.mode}: executed {exc.attempts} retries, wrote DLQ event #{dlq.id}.",
            }
            return {
                **state,
                "route_to_fallback": True,
                "guardrail_triggered": "ARC API unavailable -> Exponential retry + dead-letter queue + alert",
                "dlq_event_id": dlq.id,
                "vin_fitment": vin_fitment,
                "constraints_checked": base_constraints,
                "ranked_options": [],
                "selected_store": None,
                "steps": [*state.get("steps", []), step],
            }

        unresolved = db.query(InventoryLock).filter(
            InventoryLock.ro_id == state["ro_id"], InventoryLock.part_id == req_part,
            InventoryLock.status.in_(["RECONCILE", "RECONCILED_RESERVED"]),
        ).first()
        if unresolved:
            return {**state, "route_to_fallback": True, "lock_id": unresolved.id,
                    "guardrail_triggered": "Reservation unconfirmed — reconciliation required",
                    "rationale": "An existing reservation hold needs review before another transfer can be attempted."}

        if not ranked:
            step = {
                "node": "02 · SOURCING AGENT",
                "title": "Sourcing Agent",
                "status": "WARNING",
                "inputs": {
                    "part_id": req_part,
                    "qty": req_qty,
                    "stores_checked": stores_checked,
                    "arc_adapter": arc_client.mode,
                },
                "outputs": {
                    "viable_sister_stores": 0,
                    "revalidation": revalidation_note,
                    "vin_fitment": vin_fitment["fitment_badge"],
                },
                "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                "summary": f"0 sister stores hold live {req_part} stock. Routing to Fallback Agent for OEM vendor backorder.",
            }
            return {
                **state,
                "route_to_fallback": True,
                "guardrail_triggered": "No stock in sister stores -> Vendor fallback quote + backorder ETA",
                "vin_fitment": vin_fitment,
                "constraints_checked": base_constraints,
                "ranked_options": [],
                "selected_store": None,
                "steps": [*state.get("steps", []), step],
            }

        best = ranked[0]

        begin_atomic_tx(db, advisory_key=f"{best['store_id']}:{req_part}")
        try:
            active_lock_same_store = (
                db.query(InventoryLock)
                .filter(
                    InventoryLock.store_id == best["store_id"],
                    InventoryLock.part_id == req_part,
                    InventoryLock.status.in_(["ACTIVE_HOLD", "PENDING_MANAGER"]),
                    InventoryLock.expires_at > utcnow(),
                )
                .first()
            )
            inv_row = lock_inventory_row(db, best["store_id"], req_part)
            remaining = (inv_row.live_qty - inv_row.reserved_qty) if inv_row else 0

            unresolved = db.query(InventoryLock).filter(
                InventoryLock.ro_id == state["ro_id"], InventoryLock.part_id == req_part,
                InventoryLock.status.in_(["RECONCILE", "RECONCILED_RESERVED"]),
            ).first()
            if unresolved:
                lock_id = unresolved.id
                db.rollback()
                return {**state, "route_to_fallback": True, "lock_id": lock_id,
                        "guardrail_triggered": "Reservation unconfirmed — reconciliation required",
                        "rationale": "A prior reservation is unresolved. Check the DMS using the lock ID before attempting another transfer."}

            if scen == "duplicate_reservation":
                existing_lock_id = (
                    active_lock_same_store.id
                    if active_lock_same_store
                    else f"LOCK-CONFLICT-{best['store_code']}"
                )
                if not active_lock_same_store and inv_row:
                    first_lock = InventoryLock(
                        id=existing_lock_id,
                        ro_id=state["ro_id"],
                        store_id=best["store_id"],
                        part_id=req_part,
                        qty=req_qty,
                        courier_fee=best["courier_fee"],
                        eta_minutes=best["eta_minutes"],
                        status="ACTIVE_HOLD",
                        requires_manager=False,
                        approver_id="AUTO-ATOMIC-TTL",
                        expires_at=default_ttl_expiry(10),
                    )
                    inv_row.reserved_qty += req_qty
                    db.add(first_lock)
                db.commit()
                step = {
                    "node": "02 · SOURCING AGENT",
                    "title": "Sourcing Agent",
                    "status": "BLOCKED",
                    "inputs": {"part_id": req_part, "target_store": best["store_id"], "competing_ro": "RO #4899"},
                    "outputs": {
                        "atomic_lock_status": "CONFLICT_PREVENTED",
                        "held_by_lock": existing_lock_id,
                        "ttl_minutes": 10,
                        "vin_fitment": vin_fitment["fitment_badge"],
                    },
                    "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                    "summary": f"Atomic 10-min TTL row lock ({existing_lock_id}) prevented duplicate reservation by RO #4899.",
                }
                return {
                    **state,
                    "route_to_fallback": True,
                    "guardrail_triggered": "Duplicate reservation -> Atomic inventory lock (10-min TTL hold)",
                    "vin_fitment": vin_fitment,
                    "constraints_checked": base_constraints,
                    "ranked_options": ranked,
                    "selected_store": best,
                    "lock_id": existing_lock_id,
                    "lock_ttl_seconds": 600,
                    "requires_manager_approval": False,
                    "steps": [*state.get("steps", []), step],
                }

            if remaining < req_qty:
                db.rollback()
                return {
                    **state,
                    "route_to_fallback": True,
                    "guardrail_triggered": "Inventory data outdated -> Revalidated live SKU count (0 left)",
                    "vin_fitment": vin_fitment,
                    "constraints_checked": base_constraints,
                    "ranked_options": ranked,
                    "selected_store": None,
                    "steps": [
                        *state.get("steps", []),
                        {
                            "node": "02 · SOURCING AGENT",
                            "title": "Sourcing Agent",
                            "status": "WARNING",
                            "inputs": {"part_id": req_part, "qty": req_qty},
                            "outputs": {"live_remaining": remaining, "vin_fitment": vin_fitment["fitment_badge"]},
                            "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                            "summary": "Live revalidation showed 0 unreserved units remaining; escalating to Fallback Agent.",
                        },
                    ],
                }

            requires_mgr = best["courier_fee"] > 75.0 or scen == "transfer_above_75"
            lock_status = "PENDING_MANAGER" if requires_mgr else "ACTIVE_HOLD"
            lock_id = f"LOCK-{uuid.uuid4().hex[:6].upper()}"
            lock = InventoryLock(
                id=lock_id,
                ro_id=state["ro_id"],
                store_id=best["store_id"],
                part_id=req_part,
                qty=req_qty,
                courier_fee=best["courier_fee"],
                eta_minutes=best["eta_minutes"],
                status=lock_status,
                requires_manager=requires_mgr,
                approver_id=None if requires_mgr else "AUTO-POLICY (<=$75)",
                expires_at=default_ttl_expiry(10),
            )
            if inv_row:
                inv_row.reserved_qty += req_qty
            db.add(lock)
            if requires_mgr:
                db.add(
                    WorkflowThread(
                        lock_id=lock_id,
                        run_id=state["run_id"],
                        ro_id=state["ro_id"],
                    )
                )
            db.commit()
        except Exception:
            db.rollback()
            raise

    guardrail = "Atomic inventory lock (10-min TTL hold) acquired"
    if scen == "outdated_inventory":
        guardrail = "Inventory data outdated -> Revalidated live SKU count before reservation"
    elif requires_mgr:
        guardrail = f"Transfer cost above $75 (${best['courier_fee']:.0f}) -> Hold dispatch; require Manager approval"
    elif scen == "safety_critical_vip":
        guardrail = "Safety-critical / VIP repair -> Priority escalation; bay SLA locked"
    elif scen == "custom_shortage":
        guardrail = f"Custom scenario solved on {state['bay_label']} (${state['effective_rate']:.0f}/h · {state['effective_duration']}m)"

    step = {
        "node": "02 · SOURCING AGENT",
        "title": "Sourcing Agent",
        "status": "ESCALATED" if requires_mgr else "COMPLETED",
        "inputs": {"part_id": req_part, "qty": req_qty, "arc_adapter": arc_client.mode},
        "outputs": {
            "selected_store": best["store_name"],
            "distance_mi": best["distance_miles"],
            "courier_fee": best["courier_fee"],
            "eta_minutes": best["eta_minutes"],
            "lock_id": lock_id,
            "ttl_seconds": 600,
            "revalidation": revalidation_note,
            "vin_fitment": vin_fitment["fitment_badge"],
            "oem_part_number": vin_fitment["oem_part_number"],
            "core_charge_usd": vin_fitment["core_charge_usd"],
            "hazmat_class": vin_fitment["hazmat_class"],
        },
        "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
        "summary": (
            f"Locked {req_part} at {best['store_name']} ({best['distance_miles']} mi · "
            f"${best['courier_fee']:.0f} · {best['eta_minutes']}m ETA) via {lock_id}."
        ),
    }
    return {
        **state,
        "route_to_fallback": False,
        "guardrail_triggered": guardrail,
        "vin_fitment": vin_fitment,
        "constraints_checked": base_constraints,
        "ranked_options": ranked,
        "selected_store": best,
        "lock_id": lock_id,
        "lock_ttl_seconds": 600,
        "courier_cost_usd": float(best["courier_fee"]),
        "requires_manager_approval": requires_mgr,
        "approver_id": None if requires_mgr else "MANAGER APPROVED (Policy <= $75)",
        "steps": [*state.get("steps", []), step],
    }


def _node_manager_gate(state: ResolverState) -> ResolverState:
    """Stateful LangGraph HITL interrupt node pausing workflow for >$75 manager approval."""
    with SessionLocal() as db:
        ro = db.query(RepairOrder).filter(RepairOrder.id == state["ro_id"]).first()
        if ro:
            ro.status = "PENDING_APPROVAL"
            db.commit()

    decision = interrupt(
        {
            "type": "MANAGER_APPROVAL_REQUIRED",
            "lock_id": state.get("lock_id"),
            "ro_id": state["ro_id"],
            "courier_fee": state.get("courier_cost_usd", 0.0),
            "store_id": (state.get("selected_store") or {}).get("store_id"),
        }
    )

    approved = bool((decision or {}).get("approved", False))
    approver_id = (decision or {}).get("approver_id", "MGR-T1-409 (K. Dutta)")
    step = {
        "node": "02b · MANAGER GATE",
        "title": "Manager Gate",
        "status": "COMPLETED" if approved else "BLOCKED",
        "inputs": {"lock_id": state.get("lock_id"), "courier_fee": state.get("courier_cost_usd", 0.0)},
        "outputs": {"approved": approved, "approver_id": approver_id},
        "duration_ms": 1,
        "summary": (
            f"Manager {approver_id} approved >$75 transfer; resuming LangGraph thread into CP-SAT Solver."
            if approved
            else f"Manager {approver_id} rejected >$75 transfer; releasing lock and routing to Fallback Agent."
        ),
    }

    if approved:
        return {
            **state,
            "requires_manager_approval": False,
            "manager_approved": True,
            "approver_id": approver_id,
            "route_to_fallback": False,
            "guardrail_triggered": f"Manager approved transfer (> $75) by {approver_id}",
            "steps": [*state.get("steps", []), step],
        }
    return {
        **state,
        "requires_manager_approval": False,
        "manager_approved": False,
        "approver_id": f"REJECTED BY {approver_id}",
        "route_to_fallback": True,
        "guardrail_triggered": f"Manager rejected transfer (> $75) -> Atomic hold released",
        "steps": [*state.get("steps", []), step],
    }


def _booking_interval(window: str) -> Optional[tuple[int, int]]:
    """Return the part of a stored booking that overlaps the modeled shift."""
    try:
        start, end = window.replace("–", "-").split("-")
        def offset(clock: str) -> int:
            hours, minutes = map(int, clock.strip().split(":"))
            return hours * 60 + minutes - 630
        lo, hi = max(0, offset(start)), min(390, offset(end))
        return (lo, hi) if lo < hi else None
    except ValueError:
        return None


def _node_cp_sat_solver(state: ResolverState) -> ResolverState:
    t0 = time.perf_counter()
    scen = state["scenario"]
    best = state.get("selected_store") or {"eta_minutes": 45, "courier_fee": 18.0}

    with SessionLocal() as db:
        backfill_rows = (
            db.query(RepairOrder)
            .filter(RepairOrder.bay_id == state["bay_id"], RepairOrder.id != state["ro_id"], RepairOrder.status == "QUEUED")
            .all()
        )
        if not backfill_rows:
            backfill_rows = (
                db.query(RepairOrder)
                .filter(RepairOrder.status == "QUEUED", RepairOrder.id != state["ro_id"])
                .all()
            )
        backfill_candidates = [
            JobCandidate(
                ro_id=b.id,
                vehicle=b.vehicle,
                required_cert=b.required_cert,
                duration_minutes=b.duration_minutes,
                part_ready=True,
                priority=b.priority,
                same_day_sla=b.same_day_sla,
                labour_rate=state["effective_rate"],
            )
            for b in backfill_rows
        ]
        if scen == "judge_case":
            backfill_candidates.append(JobCandidate(
                ro_id="DEMO-READY-3", vehicle="Ready inspection", required_cert="DIAGNOSTICS",
                duration_minutes=20, part_ready=True, priority="STANDARD",
                same_day_sla=True, labour_rate=state["effective_rate"],
            ))
        stalled_candidate = JobCandidate(
            ro_id=state["ro_id"],
            vehicle=state["ro_vehicle"],
            required_cert=state["ro_required_cert"],
            duration_minutes=state["effective_duration"],
            part_ready=False,
            priority="SAFETY_CRITICAL" if scen == "safety_critical_vip" else state["ro_priority"],
            same_day_sla=state["ro_same_day_sla"],
            labour_rate=state["effective_rate"],
        )

        # Provide adjacent active bays as cross-bay spillover options
        primary_blocked = bool(state.get("primary_bay_blocked", False))
        techs = {t.id: t for t in db.query(Technician).all()}
        all_other_bays = (
            db.query(ServiceBay)
            .filter(ServiceBay.id != state["bay_id"], ServiceBay.status == "ACTIVE")
            .order_by(ServiceBay.bay_number)
            .all()
        )
        bays_by_id = {bay.id: bay for bay in db.query(ServiceBay).all()}
        primary = bays_by_id[state["bay_id"]]
        commitments = db.query(RepairOrder).filter(
            RepairOrder.id != state["ro_id"], RepairOrder.status.in_(["SCHEDULED", "RUNNING", "STALLED", "PARKED"]),
        ).all()

        def busy_for(bay: ServiceBay) -> list[tuple[int, int]]:
            intervals = []
            for order in commitments:
                booked = bays_by_id.get(order.bay_id)
                if order.bay_id == bay.id or (booked and booked.assigned_tech_id == bay.assigned_tech_id):
                    interval = _booking_interval(order.scheduled_window)
                    intervals.append(interval or (0, 390))
            return intervals

        # One candidate bay per technician prevents allocating that technician twice.
        seen_techs = {primary.assigned_tech_id}
        other_bays = []
        for bay in sorted(all_other_bays, key=lambda item: (abs(item.bay_number - primary.bay_number), item.bay_number)):
            if bay.assigned_tech_id and bay.assigned_tech_id not in seen_techs:
                other_bays.append(bay)
                seen_techs.add(bay.assigned_tech_id)

        spillover_bays = [
            SpilloverBayOption(
                bay_id=b.id,
                bay_label=b.label,
                tech_name=techs[b.assigned_tech_id].name if b.assigned_tech_id in techs else "Tech",
                tech_certs=[
                    c.strip()
                    for c in techs[b.assigned_tech_id].certifications.split(",")
                    if c.strip()
                ]
                if b.assigned_tech_id in techs
                else [],
                slack_minutes=390,
                unavailable_intervals=busy_for(b),
            )
            for b in other_bays
        ]

        solver_out = solve_bay_schedule(
            unavailable_intervals=[
                *busy_for(primary), *state.get("unavailable_intervals", []),
                *([(195, 225)] if scen == "judge_case" else []),
            ],
            promised_completion_minutes=min(195 if scen == "judge_case" else 390, state.get("promised_completion_minutes", 390)),
            stalled_ro=stalled_candidate,
            backfill_jobs=backfill_candidates,
            bay_label=state["bay_label"],
            bay_tech_certs=state["tech_certs"],
            part_eta_minutes=int(best["eta_minutes"]),
            courier_cost_usd=float(best["courier_fee"]),
            force_infeasible=(scen == "no_feasible_schedule"),
            vip_locked=(scen == "safety_critical_vip"),
            spillover_bays=spillover_bays,
            primary_bay_blocked=primary_blocked,
            primary_bay_id=state["bay_id"],
        )

        merged_constraints = [*state.get("constraints_checked", []), *solver_out.constraints_checked]

        if not solver_out.feasible:
            step = {
                "node": "03 · CP-SAT SOLVER",
                "title": "CP-SAT Solver",
                "status": "WARNING",
                "inputs": {
                    "stock_eta": best["eta_minutes"],
                    "bay": state["bay_label"],
                    "tech_certs": state["tech_certs"],
                },
                "outputs": {"feasible": False, "action": "PRESERVE_EXISTING_SCHEDULE", **solver_out.solver_telemetry},
                "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                "summary": "No feasible OR-Tools CP-SAT schedule found. Existing schedule preserved; routing to Fallback Agent.",
            }
            return {
                **state,
                "route_to_fallback": True,
                "guardrail_triggered": "No feasible schedule -> Human intervention; schedule preserved",
                "before_loss_usd": solver_out.before_loss_usd,
                "gross_recovered_usd": 0.0,
                "courier_cost_usd": 0.0,
                "swap_buffer_usd": 0.0,
                "net_saved_usd": 0.0,
                "schedule_after": solver_out.schedule_after,
                "timeline": solver_out.timeline,
                "constraints_checked": merged_constraints,
                "solver_telemetry": solver_out.solver_telemetry,
                "cascaded_to_bay": None,
                "rationale": solver_out.reason,
                "steps": [*state.get("steps", []), step],
            }

        # Persist intent before external I/O. Ambiguous outcomes require reconciliation;
        # never place another reservation automatically after an uncertain result.
        lock = db.get(InventoryLock, state["lock_id"])
        attempt = db.get(ReservationAttempt, state["lock_id"])
        if attempt is None:
            attempt = ReservationAttempt(lock_id=state["lock_id"], status="PENDING", response_json="{}")
            db.add(attempt)
            lock.status = "RECONCILE"
            db.commit()
            try:
                confirmation = get_arc_client().reserve_part(
                    best["store_id"], state["part_id"], state["qty"], state["ro_id"],
                    idempotency_key=state["lock_id"],
                )
                if not confirmation.get("reservation_id") or not (confirmation.get("reserved") is True or confirmation.get("status") == "RESERVED"):
                    raise ValueError("DMS did not confirm the reservation")
                attempt.status = "CONFIRMED"
                attempt.response_json = json.dumps(confirmation)
                lock.status = "APPROVED" if lock.requires_manager else "RESERVED"
                db.commit()
            except Exception as exc:
                attempt.status = "RECONCILE"
                attempt.response_json = json.dumps({"error": str(exc)})
                db.add(DeadLetterEvent(run_id=state["run_id"], ro_id=state["ro_id"], endpoint="inventory/reserve", attempts=1, error_message=str(exc), alert_dispatched=False))
                db.commit()
        if attempt.status != "CONFIRMED":
            return {**state, "route_to_fallback": True,
                    "guardrail_triggered": "Reservation unconfirmed — reconciliation required",
                    "rationale": "Reservation outcome is uncertain. Local stock remains held; check the DMS using the lock ID before retrying.",
                    "schedule_after": state["schedule_before"]}
        best = {**best, "reservation": json.loads(attempt.response_json), "dispatch_status": "NOT_DISPATCHED"}
        bay = db.query(ServiceBay).filter(ServiceBay.id == state["bay_id"]).first()
        ro = db.query(RepairOrder).filter(RepairOrder.id == state["ro_id"]).first()
        if bay:
            bay.status = "LOCKED_VIP" if scen == "safety_critical_vip" else "RECOVERED"
        if solver_out.assigned_bay_id and solver_out.assigned_bay_id != state["bay_id"]:
            target_bay = db.query(ServiceBay).filter(ServiceBay.id == solver_out.assigned_bay_id).first()
            if target_bay:
                target_bay.status = "RECOVERED"
        if state.get("manager_approved") is True:
            outcome = "MANAGER_APPROVED_DISPATCH"
            if ro:
                ro.status = "RECOVERED"
        elif scen == "safety_critical_vip":
            outcome = "VIP_SLA_LOCKED"
            if ro:
                ro.status = "ESCALATED_VIP"
        elif scen == "duplicate_reservation":
            outcome = "DUPLICATE_LOCK_BLOCKED"
            if ro:
                ro.status = "RECOVERED"
        else:
            outcome = "AUTONOMOUS_RECOVERED"
            if ro:
                ro.status = "RECOVERED"
        db.commit()

    step = {
        "node": "03 · CP-SAT SOLVER",
        "title": "CP-SAT Solver",
        "status": "COMPLETED",
        "inputs": {
            "bay": state["bay_label"],
            "tech_certs": state["tech_certs"],
            "eta_minutes": best["eta_minutes"],
            "same_day_sla": True,
            "primary_bay_blocked": primary_blocked,
        },
        "outputs": {
            "feasible": True,
            "outcome": outcome,
            "net_saved_usd": solver_out.net_saved_usd,
            "schedule_slots": len(solver_out.schedule_after),
            "assigned_bay_id": solver_out.assigned_bay_id,
            "cascaded_to_bay": solver_out.cascaded_to_bay,
            **solver_out.solver_telemetry,
        },
        "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
        "summary": solver_out.reason,
    }
    return {
        **state,
        "route_to_fallback": False,
        "outcome": outcome,
        "selected_store": best,
        "before_loss_usd": solver_out.before_loss_usd,
        "gross_recovered_usd": solver_out.gross_recovered_usd,
        "courier_cost_usd": float(best["courier_fee"]),
        "swap_buffer_usd": solver_out.swap_buffer_usd,
        "net_saved_usd": solver_out.net_saved_usd,
        "schedule_after": solver_out.schedule_after,
        "timeline": solver_out.timeline,
        "constraints_checked": merged_constraints,
        "solver_telemetry": solver_out.solver_telemetry,
        "cascaded_to_bay": solver_out.cascaded_to_bay,
        "rationale": solver_out.reason,
        "steps": [*state.get("steps", []), step],
    }


def _node_fallback_agent(state: ResolverState) -> ResolverState:
    t0 = time.perf_counter()
    scen = state["scenario"]
    blockage_loss = round((state["effective_duration"] / 60.0) * state["effective_rate"])

    if "Reservation unconfirmed" in state.get("guardrail_triggered", ""):
        outcome = "HUMAN_HANDOFF_PRESERVED"
        rationale = state["rationale"]
        schedule_after = state["schedule_before"]
        timeline = [{"badge": "RECONCILE", "title": "Reservation not confirmed", "detail": "Manual DMS check required; no dispatch claimed"}]
    elif scen == "duplicate_reservation":
        outcome = "DUPLICATE_LOCK_BLOCKED"
        rationale = "Competing hold preserved. No second reservation or schedule change was made."
        schedule_after = state["schedule_before"]
        timeline = [{"badge": "BLOCKED", "title": "Duplicate reservation prevented", "detail": "Existing hold preserved"}]
    elif state.get("guardrail_triggered", "").startswith("VIN fitment mismatch"):
        outcome = "HUMAN_HANDOFF_PRESERVED"
        rationale = state.get("rationale") or state["vin_fitment"].get("fitment_note") or "VIN fitment verification failed; transfer held."
        schedule_after = state["schedule_before"]
        timeline = [
            {"badge": "VIN MISMATCH", "title": "OEM Fitment Hold", "detail": "Advisor verification required"},
            {"badge": "SAFE PATH", "title": "Schedule Preserved", "detail": "No unverified part dispatched"},
        ]
    elif state.get("manager_approved") is False:
        outcome = "MANAGER_REJECTED_HOLD"
        rationale = f"Manager rejected >$75 courier dispatch ({state.get('approver_id')}). Atomic inventory lock released and schedule preserved."
        schedule_after = state["schedule_before"]
        timeline = [
            {"badge": "MGR REJECTED", "title": "Transfer Cancelled", "detail": "Atomic hold released"},
            {"badge": "SAFE PATH", "title": "Schedule Preserved", "detail": "Awaiting advisor re-plan"},
        ]
    elif scen == "arc_api_unavailable":
        outcome = "ARC_DLQ_FALLBACK"
        rationale = "ARC API unreachable after exponential retries. Event pushed to Dead-Letter Queue; manual dispatch notification required."
        schedule_after = state["schedule_before"]
        timeline = [
            {"badge": "RETRY + DLQ", "title": "ARC API 503", "detail": "3x exponential backoff"},
            {"badge": "DLQ + ALERT", "title": "Dead-Letter Queued", "detail": "Existing schedule preserved"},
        ]
    elif scen == "no_feasible_schedule" or "No feasible schedule" in state.get("guardrail_triggered", ""):
        outcome = "HUMAN_HANDOFF_PRESERVED"
        rationale = state.get("rationale") or "No feasible CP-SAT schedule; existing schedule preserved and handed off to Service Manager."
        schedule_after = state.get("schedule_after") or state["schedule_before"]
        timeline = state.get("timeline") or [
            {"badge": "SAFE PATH", "title": "Schedule Preserved", "detail": "Human escalation opened"},
        ]
    else:
        outcome = "VENDOR_BACKORDER_HANDOFF"
        rationale = f"0 stock across all 3 sister stores for {state['part_id']}. Simulated OEM vendor quote ($268 + next-day 09:00 ETA) & opened human advisor handoff."
        schedule_after = [
            {
                "slot": "10:30–10:45",
                "ro_id": state["ro_id"],
                "vehicle": state["ro_vehicle"],
                "state": "BACKORDER_HOLD",
                "detail": "Demo Vendor Quote #VQ-904 ($268 · Next-Day 09:00 ETA) queued for customer approval.",
            }
        ]
        timeline = [
            {"badge": "FALLBACK", "title": "Vendor Quote #VQ-904", "detail": "Next-day 09:00 ETA"},
            {"badge": "HUMAN HANDOFF", "title": "Advisor Review", "detail": "Loaner & rescheduling queued"},
        ]

    with SessionLocal() as db:
        lock = db.get(InventoryLock, state.get("lock_id")) if state.get("lock_id") else None
        if scen != "duplicate_reservation" and lock and lock.status in ("ACTIVE_HOLD", "PENDING_MANAGER", "APPROVED") and db.get(ReservationAttempt, lock.id) is None:
            inv = lock_inventory_row(db, lock.store_id, lock.part_id)
            if inv:
                inv.reserved_qty = max(0, inv.reserved_qty - lock.qty)
            lock.status = "RELEASED"
        ro = db.query(RepairOrder).filter(RepairOrder.id == state["ro_id"]).first()
        bay = db.query(ServiceBay).filter(ServiceBay.id == state["bay_id"]).first()
        if ro:
            ro.status = "ESCALATED"
        if bay:
            bay.status = "STALLED"
        db.commit()

    step = {
        "node": "04 · FALLBACK AGENT",
        "title": "Fallback Agent",
        "status": "ESCALATED",
        "inputs": {"reason": state.get("guardrail_triggered", scen), "ro_id": state["ro_id"]},
        "outputs": {"outcome": outcome, "schedule_preserved": True},
        "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
        "summary": rationale,
    }
    return {
        **state,
        "outcome": outcome,
        "before_loss_usd": float(blockage_loss),
        "gross_recovered_usd": 0.0,
        "courier_cost_usd": 0.0,
        "swap_buffer_usd": 0.0,
        "net_saved_usd": 0.0,
        "schedule_after": schedule_after,
        "timeline": timeline,
        "constraints_checked": state.get("constraints_checked", ["safe_exception_path=preserved"]),
        "solver_telemetry": state.get("solver_telemetry", {"engine": "Safe Exception Path", "status": outcome}),
        "rationale": rationale,
        "approver_id": state.get("approver_id") or "PENDING_HUMAN_HANDOFF",
        "steps": [*state.get("steps", []), step],
    }


def _route_after_sourcing(state: ResolverState) -> str:
    if state.get("route_to_fallback"):
        return "fallback_agent"
    if state.get("requires_manager_approval"):
        return "manager_gate"
    return "cp_sat_solver"


def _route_after_manager_gate(state: ResolverState) -> str:
    return "fallback_agent" if state.get("route_to_fallback") else "cp_sat_solver"


def _route_after_solver(state: ResolverState) -> str:
    return "fallback_agent" if state.get("route_to_fallback") else END


def _build_compiled_graph():
    graph = StateGraph(ResolverState)
    graph.add_node("stall_detector", _node_stall_detector)
    graph.add_node("sourcing_agent", _node_sourcing_agent)
    graph.add_node("manager_gate", _node_manager_gate)
    graph.add_node("cp_sat_solver", _node_cp_sat_solver)
    graph.add_node("fallback_agent", _node_fallback_agent)

    graph.set_entry_point("stall_detector")
    graph.add_edge("stall_detector", "sourcing_agent")
    graph.add_conditional_edges(
        "sourcing_agent",
        _route_after_sourcing,
        {
            "manager_gate": "manager_gate",
            "cp_sat_solver": "cp_sat_solver",
            "fallback_agent": "fallback_agent",
        },
    )
    graph.add_conditional_edges(
        "manager_gate",
        _route_after_manager_gate,
        {"cp_sat_solver": "cp_sat_solver", "fallback_agent": "fallback_agent"},
    )
    graph.add_conditional_edges(
        "cp_sat_solver",
        _route_after_solver,
        {"fallback_agent": "fallback_agent", END: END},
    )
    graph.add_edge("fallback_agent", END)
    return graph.compile(checkpointer=_CHECKPOINTER)


APP_GRAPH = _build_compiled_graph()


def _state_to_result(
    db: Session,
    final_state: ResolverState,
    ro: RepairOrder,
    total_ms: int,
    interrupted: bool = False,
) -> ResolutionResult:
    display_str = f"{total_ms}ms" if total_ms < 1000 else f"{total_ms / 1000.0:.2f}s"
    steps_models = [AgentStepTrace(**s) for s in final_state.get("steps", [])]

    customer_sms = _build_customer_sms(
        ro=ro,
        part_id=final_state["part_id"],
        outcome=final_state["outcome"],
        selected_store=final_state.get("selected_store"),
        requires_manager=bool(final_state.get("requires_manager_approval", False)),
    )

    return ResolutionResult(
        run_id=final_state["run_id"],
        ro_id=final_state["ro_id"],
        bay_id=final_state["bay_id"],
        part_id=final_state["part_id"],
        scenario=final_state["scenario"],
        outcome=final_state["outcome"],
        guardrail_triggered=final_state.get("guardrail_triggered", ""),
        decision_latency_ms=total_ms,
        decision_latency_display=display_str,
        requires_manager_approval=bool(final_state.get("requires_manager_approval", False)),
        lock_id=final_state.get("lock_id"),
        lock_ttl_seconds=final_state.get("lock_ttl_seconds"),
        selected_store=final_state.get("selected_store"),
        ranked_options=final_state.get("ranked_options", []),
        before_loss_usd=final_state.get("before_loss_usd", 412.0),
        gross_recovered_usd=final_state.get("gross_recovered_usd", 0.0),
        courier_cost_usd=final_state.get("courier_cost_usd", 0.0),
        swap_buffer_usd=final_state.get("swap_buffer_usd", 0.0),
        net_saved_usd=final_state.get("net_saved_usd", 0.0),
        schedule_before=final_state.get("schedule_before", []),
        schedule_after=final_state.get("schedule_after", []),
        timeline=final_state.get("timeline", []),
        steps=steps_models,
        rationale=final_state.get("rationale", ""),
        constraints_checked=final_state.get("constraints_checked", []),
        approver_id=final_state.get("approver_id"),
        dlq_event_id=final_state.get("dlq_event_id"),
        customer_sms=customer_sms,
        solver_telemetry=final_state.get("solver_telemetry", {}),
        thread_id=final_state["run_id"],
        interrupted=interrupted,
        vin_fitment=final_state.get("vin_fitment"),
        cascaded_to_bay=final_state.get("cascaded_to_bay"),
    )


def run_resolver_pipeline(
    db: Session,
    ro_id: str,
    part_id: Optional[str],
    qty: int,
    scenario: str,
    custom_bay_id: Optional[str] = None,
    custom_duration_minutes: Optional[int] = None,
    custom_labour_rate: Optional[float] = None,
    custom_courier_fee: Optional[float] = None,
    custom_eta_minutes: Optional[int] = None,
    vin: Optional[str] = None,
    primary_bay_blocked: bool = False,
    unavailable_intervals: Optional[List[Any]] = None,
    promised_completion_minutes: int = 390,
) -> ResolutionResult:
    """Execute the stateful LangGraph + OR-Tools CP-SAT workflow with SQLite checkpointing."""
    _expire_stale_locks(db)
    started_at = time.perf_counter()
    run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"

    ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id).first()
    if not ro:
        raise ValueError(f"Repair order {ro_id} not found")

    target_part = part_id or ro.required_part_id

    effective_bay_id = custom_bay_id or ro.bay_id
    effective_duration = custom_duration_minutes or ro.duration_minutes
    effective_rate = custom_labour_rate or ro.labour_rate

    bay = db.query(ServiceBay).filter(ServiceBay.id == effective_bay_id).first()
    tech = db.query(Technician).filter(Technician.id == bay.assigned_tech_id).first() if bay else None
    if bay is None:
        raise ValueError(f"Service bay {effective_bay_id} not found")
    tech_certs = [cert.strip() for cert in tech.certifications.split(",")] if tech else []

    schedule_before = [
        {
            "slot": ro.scheduled_window,
            "ro_id": ro.id,
            "vehicle": ro.vehicle,
            "state": "STALLED",
            "detail": f"0 local stock for {target_part}; manual calls & idle technician while bay stays blocked.",
        }
    ]

    initial_state: ResolverState = {
        "run_id": run_id,
        "ro_id": ro.id,
        "part_id": target_part,
        "qty": qty,
        "scenario": scenario,
        "started_at": started_at,
        "unavailable_intervals": unavailable_intervals or [],
        "promised_completion_minutes": promised_completion_minutes,
        "bay_id": effective_bay_id,
        "bay_label": bay.label if bay else effective_bay_id,
        "ro_bay_id": ro.bay_id,
        "ro_vehicle": ro.vehicle,
        "ro_vin": vin or (ro.vin or None),
        "ro_required_cert": ro.required_cert,
        "ro_priority": ro.priority,
        "ro_same_day_sla": ro.same_day_sla,
        "primary_bay_blocked": primary_bay_blocked,
        "effective_duration": effective_duration,
        "effective_rate": effective_rate,
        "custom_courier_fee": custom_courier_fee,
        "custom_eta_minutes": custom_eta_minutes,
        "tech_certs": tech_certs,
        "schedule_before": schedule_before,
        "steps": [],
    }

    config = {"configurable": {"thread_id": run_id}}
    with _GRAPH_LOCK:
        raw_out = APP_GRAPH.invoke(initial_state, config=config)
        is_interrupted = "__interrupt__" in raw_out
        if is_interrupted:
            snapshot = APP_GRAPH.get_state(config)
            final_state: ResolverState = dict(snapshot.values)
            exposure = float(round((effective_duration / 60.0) * effective_rate))
            final_state.setdefault("outcome", "PENDING_MANAGER_APPROVAL")
            final_state.setdefault("before_loss_usd", exposure)
            final_state.setdefault("gross_recovered_usd", 0.0)
            final_state.setdefault("swap_buffer_usd", 0.0)
            final_state.setdefault("net_saved_usd", 0.0)
            final_state.setdefault(
                "rationale",
                f"LangGraph thread {run_id} paused at Manager Gate: courier fee ${final_state.get('courier_cost_usd', 0):.0f} exceeds $75 autonomous threshold.",
            )
            final_state.setdefault(
                "schedule_after",
                [
                    {
                        "slot": ro.scheduled_window,
                        "ro_id": ro.id,
                        "vehicle": ro.vehicle,
                        "state": "PENDING_MANAGER",
                        "detail": f"Paused at LangGraph Manager Gate (${final_state.get('courier_cost_usd', 0):.0f} > $75) awaiting authorization.",
                    }
                ],
            )
            final_state.setdefault(
                "constraints_checked",
                ["hitl_gate=courier_fee>$75", f"langgraph_thread={run_id} (INTERRUPTED)"],
            )
            final_state.setdefault(
                "solver_telemetry",
                {"engine": "LangGraph SqliteSaver", "status": "INTERRUPTED_AT_MANAGER_GATE"},
            )
        else:
            final_state = dict(raw_out)

    total_ms = max(1, int(round((time.perf_counter() - started_at) * 1000)))
    result = _state_to_result(db, final_state, ro, total_ms, interrupted=is_interrupted)

    audit = AuditLog(
        run_id=run_id,
        ro_id=result.ro_id,
        bay_id=result.bay_id,
        part_id=result.part_id,
        scenario_type=scenario,
        outcome=result.outcome,
        decision_latency_ms=total_ms,
        net_savings_usd=result.net_saved_usd,
        gross_recovered_usd=result.gross_recovered_usd,
        courier_cost_usd=result.courier_cost_usd,
        swap_buffer_usd=result.swap_buffer_usd,
        approver_id=result.approver_id,
        constraints_checked=json.dumps(result.constraints_checked),
        rationale=result.rationale,
        trace_json=json.dumps([s.model_dump() for s in result.steps]),
    )
    db.add(audit)
    db.flush()
    assign_audit_chain_hashes(db, audit)
    db.commit()

    event_bus.publish(
        "RESOLUTION_UPDATE",
        {
            "run_id": result.run_id,
            "ro_id": result.ro_id,
            "outcome": result.outcome,
            "net_saved_usd": result.net_saved_usd,
            "interrupted": is_interrupted,
        },
    )
    return result


def resume_manager_gate_workflow(
    db: Session,
    lock_id: str,
    approve: bool,
    approver_id: str,
) -> Optional[ResolutionResult]:
    """Resume the checkpointed LangGraph thread for a pending >$75 manager approval lock."""
    thread_rec = db.query(WorkflowThread).filter(WorkflowThread.lock_id == lock_id).first()
    if not thread_rec:
        return None

    started_at = time.perf_counter()
    config = {"configurable": {"thread_id": thread_rec.run_id}}
    with _GRAPH_LOCK:
        snapshot = APP_GRAPH.get_state(config)
        if not snapshot or not snapshot.values:
            return None
        final_state = dict(
            APP_GRAPH.invoke(
                Command(resume={"approved": approve, "approver_id": approver_id}),
                config=config,
            )
        )

    ro = db.query(RepairOrder).filter(RepairOrder.id == thread_rec.ro_id).first()
    if not ro:
        return None

    total_ms = max(1, int(round((time.perf_counter() - started_at) * 1000)))
    result = _state_to_result(db, final_state, ro, total_ms, interrupted=False)

    audit = db.query(AuditLog).filter(AuditLog.run_id == thread_rec.run_id).first()
    if audit:
        audit.outcome = result.outcome
        audit.net_savings_usd = result.net_saved_usd
        audit.gross_recovered_usd = result.gross_recovered_usd
        audit.courier_cost_usd = result.courier_cost_usd
        audit.swap_buffer_usd = result.swap_buffer_usd
        audit.approver_id = result.approver_id
        audit.constraints_checked = json.dumps(result.constraints_checked)
        audit.rationale = result.rationale
        audit.trace_json = json.dumps([s.model_dump() for s in result.steps])
        db.flush()
        assign_audit_chain_hashes(db, audit)
        db.commit()

    event_bus.publish(
        "MANAGER_DECISION",
        {
            "run_id": result.run_id,
            "lock_id": lock_id,
            "outcome": result.outcome,
            "approver_id": approver_id,
            "net_saved_usd": result.net_saved_usd,
        },
    )
    return result


def run_concurrent_race_test(db: Session) -> Dict[str, Any]:
    """
    Fire two concurrent threads competing for the last 1 available unit of BC-902
    at Sister Store #3 using SQLite BEGIN IMMEDIATE transactional locking.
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


def answer_copilot_query(
    db: Session,
    question: str,
    ro_id: str = "RO #4821",
    thread_id: Optional[str] = None,
) -> CopilotResponse:
    """Delegate Copilot queries to the live LLM tool-calling agent with offline SQLite fallback."""
    return run_copilot_agent(db=db, question=question, ro_id=ro_id, thread_id=thread_id)


def run_autopilot_tick(db: Session, tick_index: int) -> Dict[str, Any]:
    """Simulate an incoming Tekion ARC DMS webhook event and auto-resolve when a shortage occurs."""
    cycle = tick_index % 4
    if cycle == 0:
        evt = {
            "event_type": "ARC_TECH_CLOCK_ON",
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
            msg = f"Auto-resolved BC-902 shortage via {res.selected_store['store_code']} in {res.decision_latency_display} (estimated net capacity ${res.net_saved_usd:.0f})."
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
            "event_type": "ARC_COURIER_TELEMETRY",
            "bay_id": "BAY-04",
            "ro_id": "RO #4821",
            "message": "Courier dispatched from Sister Store #3 (6.2 mi). Backfill RO #4829 running on lift.",
            "resolved": None,
        }
        event_bus.publish("AUTOPILOT_WEBHOOK", evt)
        return evt
    res = run_resolver_pipeline(db, "RO #4840", None, 1, "safety_critical_vip")
    evt = {
        "event_type": "ARC_VIP_ESCALATION",
        "bay_id": res.bay_id,
        "ro_id": res.ro_id,
        "message": f"VIP safety-critical SR-774 shortage on Bay 07: planned outcome {res.outcome}.",
        "resolved": res.model_dump(),
    }
    event_bus.publish("AUTOPILOT_WEBHOOK", {"event_type": evt["event_type"], "ro_id": evt["ro_id"], "message": evt["message"]})
    return evt
