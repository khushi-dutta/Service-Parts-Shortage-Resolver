from __future__ import annotations

from contextlib import contextmanager
import contextvars
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Callable, Dict, Generator, List, Optional, Tuple, TypedDict
import uuid

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy.orm import Session, sessionmaker

from .arc_client import ArcApiOutageError, get_arc_client, get_integration_mode
from .database import (
    AuditLog,
    DeadLetterEvent,
    InventoryLock,
    PartInventory,
    RepairOrder,
    ReservationAttempt,
    ServiceBay,
    SessionLocal,
    Technician,
    WorkflowThread,
    default_ttl_expiry,
    utcnow,
)
from .db_locking import begin_atomic_tx, lock_inventory_row
from .domain_fitment import verify_vin_fitment
from .events import event_bus
from .models import AgentStepTrace, ResolutionResult
from .planner import evaluate_supplier_plans
from .scenarios import get_scenario_spec
from .security import assign_audit_chain_hashes
from .solver import JobCandidate, SpilloverBayOption, fmt_clock, solve_bay_schedule
from .sustainability import build_resolution_sustainability, get_circular_listings

CHECKPOINT_DB_PATH = Path(
    os.getenv("CHECKPOINT_DB_PATH", str(Path(__file__).resolve().parent.parent / "popcorn_langgraph.db"))
)
_GRAPH_LOCK = threading.Lock()
_ACTIVE_SESSION_FACTORY: contextvars.ContextVar[Optional[Callable[[], Session]]] = contextvars.ContextVar(
    "_ACTIVE_SESSION_FACTORY", default=None
)


@contextmanager
def _open_workflow_db() -> Generator[Session, None, None]:
    factory = _ACTIVE_SESSION_FACTORY.get() or SessionLocal
    session = factory()
    try:
        yield session
    finally:
        session.close()
_CHECKPOINT_CONN = sqlite3.connect(str(CHECKPOINT_DB_PATH), check_same_thread=False)
_CHECKPOINTER = SqliteSaver(_CHECKPOINT_CONN)


class ResolverState(TypedDict, total=False):
    run_id: str
    ro_id: str
    part_id: str
    qty: int
    scenario: str
    unavailable_intervals: List[Any]
    tech_breaks: List[Any]
    promised_completion_minutes: int
    started_at: float
    bay_id: str
    bay_label: str
    bay_lift_type: Optional[str]
    ro_bay_id: str
    ro_vehicle: str
    ro_vin: Optional[str]
    ro_required_cert: str
    ro_priority: str
    ro_same_day_sla: bool
    primary_bay_blocked: bool
    vehicle_movable: bool
    required_lift_type: Optional[str]
    movement_minutes: int
    eta_uncertainty_minutes: int
    protect_eta_uncertainty: bool
    objective: str
    allow_circular: bool
    tenant_id: str
    store_id: str
    store_timezone: str
    plan_version: int
    parent_run_id: Optional[str]
    what_changed: Optional[Dict[str, Any]]
    eta_override_by_store: Dict[str, Dict[str, Any]]
    previous_assigned_bay_id: Optional[str]
    previous_backfill_ro_ids: List[str]
    schedule_change_penalty_usd: float
    require_approval_override: bool
    changed_assignments_count: int
    alternative_plans: List[Dict[str, Any]]
    infeasibility_options: List[Dict[str, Any]]
    decision_evidence: List[Dict[str, Any]]
    effective_duration: int
    effective_rate: float
    custom_courier_fee: Optional[float]
    custom_eta_minutes: Optional[int]
    tech_certs: List[str]
    schedule_before: List[Dict[str, Any]]
    ranked_options: List[Dict[str, Any]]
    supplier_plans: List[Dict[str, Any]]
    decision_priorities: List[str]
    selection_summary: str
    selected_store: Optional[Dict[str, Any]]
    vin_fitment: Optional[Dict[str, Any]]
    cascaded_to_bay: Optional[str]
    lock_id: Optional[str]
    operation_id: Optional[str]
    provider_reference: Optional[str]
    integration_mode: str
    lifecycle_stage: str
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
    projected_completion_clock: Optional[str]
    worst_case_completion_clock: Optional[str]
    promised_clock: Optional[str]
    promise_preserved: bool
    promise_preserved_under_uncertainty: bool
    backfill_minutes: int
    backfill_jobs_count: int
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


def _booking_interval(window: str) -> Optional[Tuple[int, int]]:
    """Return the part of a stored booking that overlaps the modeled shift."""
    try:
        start, end = window.replace("–", "-").split("-")

        def offset(clock: str) -> int:
            hours, mins = map(int, clock.strip().split(":"))
            return hours * 60 + mins - 630

        lo, hi = max(0, offset(start)), min(390, offset(end))
        return (lo, hi) if lo < hi else None
    except ValueError:
        return None


def _build_scheduling_inputs(db: Session, state: ResolverState) -> Dict[str, Any]:
    scen = state["scenario"]
    spec = get_scenario_spec(scen)
    tenant_id = state.get("tenant_id", "TENANT-DEMO")

    # Multi-shortage protection: exclude backfill jobs & bays already committed by other active plans
    active_other_locks = (
        db.query(InventoryLock)
        .filter(
            InventoryLock.tenant_id == tenant_id,
            InventoryLock.ro_id != state["ro_id"],
            InventoryLock.status.in_(["ACTIVE_HOLD", "PENDING_MANAGER", "APPROVED", "RESERVED", "RECONCILED_RESERVED"]),
            InventoryLock.expires_at > utcnow(),
        )
        .all()
    )
    reserved_backfill_ids: set[str] = set()
    for other_lock in active_other_locks:
        try:
            for item in json.loads(other_lock.backfill_ro_ids_json or "[]"):
                reserved_backfill_ids.add(str(item))
        except Exception:
            pass

    backfill_rows = (
        db.query(RepairOrder)
        .filter(
            RepairOrder.tenant_id == tenant_id,
            RepairOrder.bay_id == state["bay_id"],
            RepairOrder.id != state["ro_id"],
            RepairOrder.status == "QUEUED",
        )
        .all()
    )
    if not backfill_rows:
        backfill_rows = (
            db.query(RepairOrder)
            .filter(
                RepairOrder.tenant_id == tenant_id,
                RepairOrder.status == "QUEUED",
                RepairOrder.id != state["ro_id"],
            )
            .all()
        )
    backfill_rows = [b for b in backfill_rows if b.id not in reserved_backfill_ids]

    local_inv_by_part = {
        inv.part_id: max(0, inv.live_qty - inv.reserved_qty)
        for inv in db.query(PartInventory).filter(PartInventory.store_id == state.get("store_id", "STORE-01")).all()
    }

    if spec.get("backfill_overrides"):
        backfill_candidates = [
            JobCandidate(
                ro_id=b["ro_id"],
                vehicle=b["vehicle"],
                required_cert=b["required_cert"],
                duration_minutes=int(b["duration_minutes"]),
                part_ready=True,
                priority="STANDARD",
                same_day_sla=True,
                labour_rate=state["effective_rate"],
                promised_completion_minutes=int(b.get("promised_completion_minutes", 390)),
                stock_verified=True,
            )
            for b in spec["backfill_overrides"]
            if b["ro_id"] not in reserved_backfill_ids
        ]
    else:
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
                promised_completion_minutes=(_booking_interval(b.scheduled_window) or (0, 390))[1]
                if b.same_day_sla
                else 390,
                stock_verified=(local_inv_by_part.get(b.required_part_id, 1) >= b.required_qty)
                if b.required_part_id in local_inv_by_part
                else True,
            )
            for b in backfill_rows
        ]

    duration_override = spec.get("repair_duration_minutes")
    stalled_candidate = JobCandidate(
        ro_id=state["ro_id"],
        vehicle=state["ro_vehicle"],
        required_cert=state["ro_required_cert"],
        duration_minutes=int(duration_override) if duration_override else state["effective_duration"],
        part_ready=False,
        priority="SAFETY_CRITICAL" if scen == "safety_critical_vip" else state["ro_priority"],
        same_day_sla=state["ro_same_day_sla"],
        labour_rate=state["effective_rate"],
        promised_completion_minutes=min(
            int(spec.get("promised_completion_minutes", 390)),
            state.get("promised_completion_minutes", 390),
        ),
        vehicle_movable=bool(state.get("vehicle_movable", True)),
        required_lift_type=state.get("required_lift_type"),
    )

    techs = {
        t.id: t
        for t in db.query(Technician).filter(Technician.tenant_id == tenant_id).all()
    }
    all_other_bays = (
        db.query(ServiceBay)
        .filter(
            ServiceBay.tenant_id == tenant_id,
            ServiceBay.id != state["bay_id"],
            ServiceBay.status == "ACTIVE",
        )
        .order_by(ServiceBay.bay_number)
        .all()
    )
    bays_by_id = {
        bay.id: bay
        for bay in db.query(ServiceBay).filter(ServiceBay.tenant_id == tenant_id).all()
    }
    primary = bays_by_id[state["bay_id"]]
    commitments = (
        db.query(RepairOrder)
        .filter(
            RepairOrder.tenant_id == tenant_id,
            RepairOrder.id != state["ro_id"],
            RepairOrder.status.in_(["SCHEDULED", "RUNNING", "STALLED", "PARKED"]),
        )
        .all()
    )

    def busy_for(bay: ServiceBay) -> List[Tuple[int, int]]:
        intervals: List[Tuple[int, int]] = []
        for order in commitments:
            booked = bays_by_id.get(order.bay_id)
            if order.bay_id == bay.id or (booked and booked.assigned_tech_id == bay.assigned_tech_id):
                iv = _booking_interval(order.scheduled_window)
                intervals.append(iv or (0, 390))
        return intervals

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
            lift_type=b.lift_type,
        )
        for b in other_bays
    ]

    spec_unavail = [tuple(iv) for iv in (spec.get("unavailable_intervals") or [])]
    primary_unavail = [*busy_for(primary), *state.get("unavailable_intervals", []), *spec_unavail]
    promised_minutes = min(
        int(spec.get("promised_completion_minutes", 390)),
        state.get("promised_completion_minutes", 390),
    )

    return {
        "stalled_ro": stalled_candidate,
        "backfill_jobs": backfill_candidates,
        "spillover_bays": spillover_bays,
        "primary_unavailable": primary_unavail,
        "promised_minutes": promised_minutes,
        "primary_lift_type": primary.lift_type,
    }


def _build_customer_sms(
    ro: RepairOrder,
    part_id: str,
    outcome: str,
    selected_store: Optional[Dict[str, Any]],
    requires_manager: bool,
    projected_clock: Optional[str] = None,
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
                f"{ro.vehicle} ({ro.id}). Our advisor is reviewing sourcing options "
                f"and will confirm your updated pickup time shortly."
            ),
            "cta_label": "Confirm Loaner & Next-Day ETA",
        }
    eta = selected_store["eta_minutes"] if selected_store else 45
    finish_text = projected_clock or "5:00 PM"
    if requires_manager:
        return {
            "channel": "SMS draft preview — not sent",
            "sent": False,
            "recipient": f"{ro.customer_name} · {ro.vehicle}",
            "status": "QUEUED_PENDING_MANAGER",
            "pickup_promise": f"Same Day · {finish_text} (Pending Manager Approval)",
            "message": (
                f"Hi {ro.customer_name}, we located {part_id} at a sister dealership ({eta}m ETA). "
                f"Our service manager is reviewing the transfer so your {ro.vehicle} can target {finish_text} today."
            ),
            "cta_label": "Send Status Update",
        }
    store_name = selected_store["store_name"] if selected_store else "Sister Store #3"
    return {
        "channel": "SMS draft preview — not sent",
        "sent": False,
        "recipient": f"{ro.customer_name} · {ro.vehicle}",
        "status": "DRAFT_NOT_SENT",
        "pickup_promise": f"Same Day · {finish_text} Target",
        "message": (
            f"Good news, {ro.customer_name}: part {part_id} for your {ro.vehicle} ({ro.id}) is "
            f"reserved at {store_name} (est. {eta}m transit once dispatched). Your revised bay plan "
            f"targets {finish_text} today, subject to courier dispatch and arrival."
        ),
        "cta_label": "Simulate Customer Reply: OK",
    }


def _node_stall_detector(state: ResolverState) -> ResolverState:
    t0 = time.perf_counter()
    with _open_workflow_db() as db:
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
    integ_mode = get_integration_mode()

    vin_fitment = verify_vin_fitment(
        part_id=req_part,
        vehicle=state["ro_vehicle"],
        vin=state.get("ro_vin"),
        ro_id=state["ro_id"],
        tenant_id=state.get("tenant_id", "TENANT-DEMO"),
    )
    base_constraints = [
        *state.get("constraints_checked", []),
        f"vin_fitment={vin_fitment['fitment_badge']}",
    ]
    if not (vin_fitment["fitment_verified"] or (integ_mode in ("simulated", "local_simulator", "sandbox") and vin_fitment["demo_match"])):
        step = {
            "node": "02 · SOURCING AGENT",
            "title": "Sourcing & Joint Planner",
            "status": "BLOCKED",
            "inputs": {"part_id": req_part, "vin": vin_fitment["vin"], "vehicle": state["ro_vehicle"]},
            "outputs": {"vin_fitment": vin_fitment},
            "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
            "summary": vin_fitment["fitment_note"],
        }
        return {
            **state,
            "route_to_fallback": True,
            "lifecycle_stage": "ESCALATED",
            "integration_mode": integ_mode,
            "guardrail_triggered": "VIN fitment mismatch -> Hold transfer for advisor verification",
            "vin_fitment": vin_fitment,
            "constraints_checked": base_constraints,
            "ranked_options": [],
            "supplier_plans": [],
            "selected_store": None,
            "rationale": vin_fitment["fitment_note"],
            "steps": [*state.get("steps", []), step],
        }

    with _open_workflow_db() as db:
        try:
            all_sister_options, stores_checked, revalidation_note = arc_client.fetch_sister_options(
                db=db,
                part_id=req_part,
                qty=req_qty,
                scenario=scen,
                custom_courier_fee=state.get("custom_courier_fee"),
                custom_eta_minutes=state.get("custom_eta_minutes"),
                include_out_of_stock=True,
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
                "title": "Sourcing & Joint Planner",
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
                "summary": f"Provider 503 outage via {arc_client.mode}: executed {exc.attempts} retries, wrote DLQ event #{dlq.id}.",
            }
            return {
                **state,
                "route_to_fallback": True,
                "lifecycle_stage": "ESCALATED",
                "integration_mode": integ_mode,
                "guardrail_triggered": "ARC API unavailable -> Exponential retry + dead-letter queue + alert",
                "dlq_event_id": dlq.id,
                "vin_fitment": vin_fitment,
                "constraints_checked": base_constraints,
                "ranked_options": [],
                "supplier_plans": [],
                "selected_store": None,
                "steps": [*state.get("steps", []), step],
            }

        unresolved = (
            db.query(InventoryLock)
            .filter(
                InventoryLock.ro_id == state["ro_id"],
                InventoryLock.part_id == req_part,
                InventoryLock.status.in_(["RECONCILE", "RECONCILED_RESERVED"]),
            )
            .first()
        )
        if unresolved:
            return {
                **state,
                "route_to_fallback": True,
                "lifecycle_stage": "RECONCILE",
                "integration_mode": integ_mode,
                "lock_id": unresolved.id,
                "operation_id": unresolved.id,
                "guardrail_triggered": "Reservation unconfirmed — reconciliation required",
                "rationale": "An existing reservation hold needs reconciliation using the operation/lock ID before another transfer can be attempted.",
            }

        in_stock_options = [opt for opt in all_sister_options if int(opt.get("live_avail", 0)) >= req_qty]
        if not in_stock_options and state.get("allow_circular"):
            circular_opts = get_circular_listings(req_part)
            if circular_opts:
                all_sister_options = circular_opts
                in_stock_options = circular_opts
                revalidation_note = (
                    "Circular Reman Hub match (Theme 4): 0 new OEM sister stock; "
                    "located Certified OEM Remanufactured unit across dealer network."
                )
                base_constraints = [*base_constraints, "circular_reman_rescue=True"]
        if not in_stock_options:
            step = {
                "node": "02 · SOURCING AGENT",
                "title": "Sourcing & Joint Planner",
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
                "lifecycle_stage": "ESCALATED",
                "integration_mode": integ_mode,
                "guardrail_triggered": "No stock in sister stores -> Vendor fallback quote + backorder ETA",
                "vin_fitment": vin_fitment,
                "constraints_checked": base_constraints,
                "ranked_options": [],
                "supplier_plans": [],
                "selected_store": None,
                "steps": [*state.get("steps", []), step],
            }

        # Apply optional replan ETA / courier / stockout overrides (e.g. post-approval disruption)
        eta_overrides = state.get("eta_override_by_store") or {}
        if eta_overrides:
            updated_options = []
            for opt in all_sister_options:
                ov = eta_overrides.get(opt["store_id"])
                if ov:
                    merged = dict(opt)
                    if ov.get("eta_minutes") is not None:
                        merged["eta_minutes"] = int(ov["eta_minutes"])
                    if ov.get("courier_fee") is not None:
                        merged["courier_fee"] = float(ov["courier_fee"])
                    if ov.get("live_avail") is not None:
                        merged["live_avail"] = int(ov["live_avail"])
                        if merged["live_avail"] <= 0:
                            merged["stock_freshness"] = "Live stockout disruption — 0 units left"
                    updated_options.append(merged)
                else:
                    updated_options.append(opt)
            all_sister_options = updated_options
            if not any(int(opt.get("live_avail", 0)) >= req_qty for opt in all_sister_options):
                if state.get("allow_circular"):
                    circular_opts = get_circular_listings(req_part)
                    if circular_opts:
                        all_sister_options = circular_opts
                        revalidation_note = "Circular Reman Hub rescue after sister-store stockout."
                        base_constraints = [*base_constraints, "circular_reman_rescue=True"]
                if not any(int(opt.get("live_avail", 0)) >= req_qty for opt in all_sister_options):
                    return {
                        **state,
                        "route_to_fallback": True,
                        "lifecycle_stage": "ESCALATED",
                        "integration_mode": integ_mode,
                        "guardrail_triggered": "Stockout disruption -> No remaining sister-store stock; vendor fallback opened",
                        "vin_fitment": vin_fitment,
                        "constraints_checked": base_constraints,
                        "ranked_options": [],
                        "supplier_plans": [],
                        "selected_store": None,
                        "decision_evidence": [
                            {
                                "category": "SUPPLIER_REJECTED",
                                "status": "REJECTED",
                                "title": "All New Sister Stock Exhausted",
                                "statement": f"Live stockout left 0 new {req_part} units across sister stores.",
                            }
                        ],
                        "steps": state.get("steps", []),
                    }

        # Jointly evaluate every eligible supplier against the CP-SAT schedule it enables
        sched_inputs = _build_scheduling_inputs(db, state)
        joint = evaluate_supplier_plans(
            candidate_options=all_sister_options,
            vin_fitment=vin_fitment,
            stalled_ro=sched_inputs["stalled_ro"],
            backfill_jobs=sched_inputs["backfill_jobs"],
            bay_label=state["bay_label"],
            bay_tech_certs=state["tech_certs"],
            bay_lift_type=state.get("bay_lift_type") or sched_inputs["primary_lift_type"],
            spillover_bays=sched_inputs["spillover_bays"],
            primary_bay_blocked=bool(state.get("primary_bay_blocked", False)),
            primary_bay_id=state["bay_id"],
            unavailable_intervals=sched_inputs["primary_unavailable"],
            tech_breaks=[tuple(b) for b in state.get("tech_breaks", [])],
            promised_completion_minutes=sched_inputs["promised_minutes"],
            movement_minutes=int(state.get("movement_minutes", 5)),
            eta_uncertainty_minutes=int(state.get("eta_uncertainty_minutes", 15)),
            protect_eta_uncertainty=bool(state.get("protect_eta_uncertainty", False)),
            force_infeasible=(scen == "no_feasible_schedule"),
            vip_locked=(scen == "safety_critical_vip"),
            objective=state.get("objective", "protect_promise_then_earliest_finish"),
            previous_assigned_bay_id=state.get("previous_assigned_bay_id"),
            previous_backfill_ro_ids=state.get("previous_backfill_ro_ids"),
            schedule_change_penalty_usd=float(state.get("schedule_change_penalty_usd", 12.0)),
        )

        if joint.selected_solver is None or not joint.selected_solver.feasible or joint.selected_option is None:
            infeasible_solver = joint.selected_solver
            merged_constraints = [
                *base_constraints,
                *(infeasible_solver.constraints_checked if infeasible_solver else ["no_safe_plan=True"]),
            ]
            step = {
                "node": "02 · SOURCING AGENT",
                "title": "Sourcing & Joint Planner",
                "status": "WARNING",
                "inputs": {"part_id": req_part, "suppliers_evaluated": len(all_sister_options)},
                "outputs": {"feasible": False, "selection_summary": joint.selection_summary},
                "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                "summary": joint.selection_summary,
            }
            return {
                **state,
                "route_to_fallback": True,
                "lifecycle_stage": "ESCALATED",
                "integration_mode": integ_mode,
                "guardrail_triggered": "No feasible schedule -> Human intervention; schedule preserved",
                "vin_fitment": vin_fitment,
                "constraints_checked": merged_constraints,
                "ranked_options": joint.ranked_options,
                "supplier_plans": joint.supplier_plans,
                "alternative_plans": joint.alternative_plans,
                "infeasibility_options": joint.infeasibility_options,
                "decision_priorities": joint.decision_priorities,
                "decision_evidence": joint.decision_evidence,
                "selection_summary": joint.selection_summary,
                "selected_store": joint.selected_option,
                "before_loss_usd": infeasible_solver.before_loss_usd if infeasible_solver else round((state["effective_duration"] / 60.0) * state["effective_rate"]),
                "schedule_after": infeasible_solver.schedule_after if infeasible_solver else state["schedule_before"],
                "timeline": infeasible_solver.timeline if infeasible_solver else [],
                "solver_telemetry": infeasible_solver.solver_telemetry if infeasible_solver else {"engine": "OR-Tools CP-SAT", "status": "INFEASIBLE"},
                "rationale": joint.selection_summary,
                "promised_clock": fmt_clock(sched_inputs["promised_minutes"]),
                "steps": [*state.get("steps", []), step],
            }

        best = joint.selected_option
        best_solver = joint.selected_solver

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
            is_circular_pick = best.get("part_condition") == "OEM_REMAN_CIRCULAR"
            inv_row = None if is_circular_pick else lock_inventory_row(db, best["store_id"], req_part)
            remaining = (
                int(best.get("live_avail", 1))
                if is_circular_pick
                else ((inv_row.live_qty - inv_row.reserved_qty) if inv_row else 0)
            )

            unresolved = (
                db.query(InventoryLock)
                .filter(
                    InventoryLock.ro_id == state["ro_id"],
                    InventoryLock.part_id == req_part,
                    InventoryLock.status.in_(["RECONCILE", "RECONCILED_RESERVED"]),
                )
                .first()
            )
            if unresolved:
                lock_id = unresolved.id
                db.rollback()
                return {
                    **state,
                    "route_to_fallback": True,
                    "lifecycle_stage": "RECONCILE",
                    "integration_mode": integ_mode,
                    "lock_id": lock_id,
                    "operation_id": lock_id,
                    "guardrail_triggered": "Reservation unconfirmed — reconciliation required",
                    "rationale": "A prior reservation is unresolved. Check the DMS using the operation/lock ID before attempting another transfer.",
                }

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
                    "title": "Sourcing & Joint Planner",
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
                    "lifecycle_stage": "PROPOSED",
                    "integration_mode": integ_mode,
                    "guardrail_triggered": "Duplicate reservation -> Atomic inventory lock (10-min TTL hold)",
                    "vin_fitment": vin_fitment,
                    "constraints_checked": base_constraints,
                    "ranked_options": joint.ranked_options,
                    "supplier_plans": joint.supplier_plans,
                    "decision_priorities": joint.decision_priorities,
                    "selection_summary": joint.selection_summary,
                    "selected_store": best,
                    "lock_id": existing_lock_id,
                    "operation_id": existing_lock_id,
                    "lock_ttl_seconds": 600,
                    "requires_manager_approval": False,
                    "steps": [*state.get("steps", []), step],
                }

            if remaining < req_qty:
                db.rollback()
                return {
                    **state,
                    "route_to_fallback": True,
                    "lifecycle_stage": "ESCALATED",
                    "integration_mode": integ_mode,
                    "guardrail_triggered": "Inventory data outdated -> Revalidated live SKU count (0 left)",
                    "vin_fitment": vin_fitment,
                    "constraints_checked": base_constraints,
                    "ranked_options": joint.ranked_options,
                    "supplier_plans": joint.supplier_plans,
                    "selected_store": None,
                    "steps": [
                        *state.get("steps", []),
                        {
                            "node": "02 · SOURCING AGENT",
                            "title": "Sourcing & Joint Planner",
                            "status": "WARNING",
                            "inputs": {"part_id": req_part, "qty": req_qty},
                            "outputs": {"live_remaining": remaining, "vin_fitment": vin_fitment["fitment_badge"]},
                            "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
                            "summary": "Live revalidation showed 0 unreserved units remaining; escalating to Fallback Agent.",
                        },
                    ],
                }

            requires_mgr = (
                best["courier_fee"] > 75.0
                or scen == "transfer_above_75"
                or bool(state.get("require_approval_override", False))
            )
            lock_status = "PENDING_MANAGER" if requires_mgr else "ACTIVE_HOLD"
            lock_id = f"LOCK-{uuid.uuid4().hex[:6].upper()}"
            bf_ids = [s["ro_id"] for s in best_solver.schedule_after if s.get("state") == "BACKFILL_RUN"]
            lock = InventoryLock(
                id=lock_id,
                tenant_id=state.get("tenant_id", "TENANT-DEMO"),
                home_store_id=state.get("store_id", "STORE-01"),
                ro_id=state["ro_id"],
                store_id=best["store_id"],
                part_id=req_part,
                qty=req_qty,
                courier_fee=best["courier_fee"],
                eta_minutes=best["eta_minutes"],
                status=lock_status,
                requires_manager=requires_mgr,
                approver_id=None if requires_mgr else "AUTO-POLICY (<=$75)",
                plan_version=int(state.get("plan_version", 1)),
                state_version=1,
                run_id=state["run_id"],
                assigned_bay_id=best_solver.assigned_bay_id or state["bay_id"],
                backfill_ro_ids_json=json.dumps(bf_ids),
                expires_at=default_ttl_expiry(10),
            )
            if inv_row and not is_circular_pick:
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
    if best.get("part_condition") == "OEM_REMAN_CIRCULAR":
        guardrail = (
            f"Circular Reman Rescue -> {best['certification']} @ {best['store_name']} "
            f"(-${best.get('customer_savings_usd', 0):.0f} customer cost · -{best.get('total_co2_saved_kg', 0):.1f} kg CO2e)"
        )
    elif scen == "outdated_inventory":
        guardrail = "Inventory data outdated -> Revalidated live SKU count before reservation"
    elif requires_mgr:
        guardrail = f"Transfer cost above $75 (${best['courier_fee']:.0f}) -> Hold reservation; require Manager approval"
    elif scen == "safety_critical_vip":
        guardrail = "Safety-critical / VIP repair -> Priority escalation; bay SLA locked"
    elif scen == "custom_shortage":
        guardrail = f"Custom scenario solved on {state['bay_label']} (${state['effective_rate']:.0f}/h · {state['effective_duration']}m)"

    step = {
        "node": "02 · SOURCING AGENT",
        "title": "Sourcing & Joint Planner",
        "status": "ESCALATED" if requires_mgr else "COMPLETED",
        "inputs": {"part_id": req_part, "qty": req_qty, "arc_adapter": arc_client.mode, "suppliers_evaluated": len(all_sister_options)},
        "outputs": {
            "selected_store": best["store_name"],
            "distance_mi": best["distance_miles"],
            "courier_fee": best["courier_fee"],
            "eta_minutes": best["eta_minutes"],
            "lock_id": lock_id,
            "operation_id": lock_id,
            "ttl_seconds": 600,
            "revalidation": revalidation_note,
            "vin_fitment": vin_fitment["fitment_badge"],
            "projected_completion_clock": best_solver.projected_completion_clock,
            "selection_summary": joint.selection_summary,
        },
        "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
        "summary": (
            f"Selected {best['store_name']} ({best['eta_minutes']}m ETA, ${best['courier_fee']:.0f}) "
            f"via joint schedule evaluation (finishes {best_solver.projected_completion_clock}); hold {lock_id}."
        ),
    }
    return {
        **state,
        "route_to_fallback": False,
        "lifecycle_stage": "PENDING_APPROVAL" if requires_mgr else "PROPOSED",
        "integration_mode": integ_mode,
        "guardrail_triggered": guardrail,
        "vin_fitment": vin_fitment,
        "constraints_checked": [*base_constraints, *best_solver.constraints_checked],
        "ranked_options": joint.ranked_options,
        "supplier_plans": joint.supplier_plans,
        "alternative_plans": joint.alternative_plans,
        "infeasibility_options": joint.infeasibility_options,
        "decision_priorities": joint.decision_priorities,
        "decision_evidence": joint.decision_evidence,
        "selection_summary": joint.selection_summary,
        "changed_assignments_count": best_solver.changed_assignments_count,
        "schedule_change_penalty_usd": best_solver.schedule_change_penalty_usd,
        "selected_store": best,
        "lock_id": lock_id,
        "operation_id": lock_id,
        "lock_ttl_seconds": 600,
        "before_loss_usd": best_solver.before_loss_usd,
        "gross_recovered_usd": best_solver.gross_recovered_usd,
        "courier_cost_usd": float(best["courier_fee"]),
        "swap_buffer_usd": best_solver.swap_buffer_usd,
        "net_saved_usd": best_solver.net_saved_usd,
        "projected_completion_clock": best_solver.projected_completion_clock,
        "worst_case_completion_clock": best_solver.worst_case_completion_clock,
        "promised_clock": fmt_clock(best_solver.promised_completion_minutes),
        "promise_preserved": best_solver.promise_preserved,
        "promise_preserved_under_uncertainty": best_solver.promise_preserved_under_uncertainty,
        "backfill_minutes": best_solver.backfill_transit_minutes,
        "backfill_jobs_count": len([s for s in best_solver.schedule_after if s.get("state") == "BACKFILL_RUN"]),
        "schedule_after": best_solver.schedule_after,
        "timeline": best_solver.timeline,
        "solver_telemetry": best_solver.solver_telemetry,
        "cascaded_to_bay": best_solver.cascaded_to_bay,
        "rationale": joint.selection_summary,
        "requires_manager_approval": requires_mgr,
        "approver_id": None if requires_mgr else "AUTO-POLICY (<= $75)",
        "steps": [*state.get("steps", []), step],
    }


def _node_manager_gate(state: ResolverState) -> ResolverState:
    """Stateful LangGraph HITL interrupt node pausing workflow for >$75 manager approval."""
    with _open_workflow_db() as db:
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
            f"Manager {approver_id} approved >$75 transfer; proceeding to provider reservation and CP-SAT schedule finalization."
            if approved
            else f"Manager {approver_id} rejected >$75 transfer; releasing hold and routing to Fallback Agent."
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
        "guardrail_triggered": "Manager rejected transfer (> $75) -> Atomic hold released",
        "steps": [*state.get("steps", []), step],
    }


def _node_cp_sat_solver(state: ResolverState) -> ResolverState:
    t0 = time.perf_counter()
    scen = state["scenario"]
    best = state.get("selected_store") or {"eta_minutes": 45, "courier_fee": 18.0, "store_id": "STORE-03"}

    with _open_workflow_db() as db:
        sched_inputs = _build_scheduling_inputs(db, state)
        solver_out = solve_bay_schedule(
            unavailable_intervals=sched_inputs["primary_unavailable"],
            promised_completion_minutes=sched_inputs["promised_minutes"],
            stalled_ro=sched_inputs["stalled_ro"],
            backfill_jobs=sched_inputs["backfill_jobs"],
            bay_label=state["bay_label"],
            bay_tech_certs=state["tech_certs"],
            bay_lift_type=state.get("bay_lift_type") or sched_inputs["primary_lift_type"],
            part_eta_minutes=int(best["eta_minutes"]),
            courier_cost_usd=float(best["courier_fee"]),
            force_infeasible=(scen == "no_feasible_schedule"),
            vip_locked=(scen == "safety_critical_vip"),
            spillover_bays=sched_inputs["spillover_bays"],
            primary_bay_blocked=bool(state.get("primary_bay_blocked", False)),
            primary_bay_id=state["bay_id"],
            tech_breaks=[tuple(b) for b in state.get("tech_breaks", [])],
            movement_minutes=int(state.get("movement_minutes", 5)),
            eta_uncertainty_minutes=int(state.get("eta_uncertainty_minutes", 15)),
            protect_eta_uncertainty=bool(state.get("protect_eta_uncertainty", False)),
            objective=state.get("objective", "protect_promise_then_earliest_finish"),
            previous_assigned_bay_id=state.get("previous_assigned_bay_id"),
            previous_backfill_ro_ids=state.get("previous_backfill_ro_ids"),
            schedule_change_penalty_usd=float(state.get("schedule_change_penalty_usd", 12.0)),
        )

        merged_constraints = list(dict.fromkeys([*state.get("constraints_checked", []), *solver_out.constraints_checked]))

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
                "lifecycle_stage": "ESCALATED",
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
                "infeasibility_options": solver_out.infeasibility_options,
                "cascaded_to_bay": None,
                "rationale": solver_out.reason,
                "steps": [*state.get("steps", []), step],
            }

        # Persist intent before external I/O. Ambiguous outcomes require reconciliation;
        # never place another reservation automatically after an uncertain result.
        lock = db.get(InventoryLock, state["lock_id"])
        attempt = db.get(ReservationAttempt, state["lock_id"])
        operation_id = state["lock_id"]
        if attempt is None:
            attempt = ReservationAttempt(lock_id=operation_id, status="RESERVATION_PENDING", response_json="{}")
            db.add(attempt)
            lock.status = "RECONCILE"
            lock.state_version += 1
            db.commit()
            try:
                if scen == "uncertain_reservation":
                    raise TimeoutError("Simulated provider timeout after reservation submission — outcome uncertain.")
                confirmation = get_arc_client().reserve_part(
                    best["store_id"],
                    state["part_id"],
                    state["qty"],
                    state["ro_id"],
                    idempotency_key=operation_id,
                )
                if not confirmation.get("reservation_id") or not (
                    confirmation.get("reserved") is True or confirmation.get("status") == "RESERVED"
                ):
                    raise ValueError("DMS did not confirm the reservation")
                attempt.status = "CONFIRMED"
                attempt.response_json = json.dumps(confirmation)
                lock.status = "APPROVED" if lock.requires_manager else "RESERVED"
                lock.assigned_bay_id = solver_out.assigned_bay_id or state["bay_id"]
                lock.backfill_ro_ids_json = json.dumps(
                    [s["ro_id"] for s in solver_out.schedule_after if s.get("state") == "BACKFILL_RUN"]
                )
                lock.plan_version = int(state.get("plan_version", 1))
                lock.state_version += 1
                db.commit()
            except Exception as exc:
                attempt.status = "RECONCILE"
                attempt.response_json = json.dumps({"error": str(exc), "operation_id": operation_id})
                db.add(
                    DeadLetterEvent(
                        run_id=state["run_id"],
                        ro_id=state["ro_id"],
                        endpoint="inventory/reserve",
                        attempts=1,
                        error_message=str(exc),
                        alert_dispatched=False,
                    )
                )
                db.commit()

        if attempt.status != "CONFIRMED":
            return {
                **state,
                "route_to_fallback": True,
                "lifecycle_stage": "RECONCILE",
                "operation_id": operation_id,
                "guardrail_triggered": "Reservation unconfirmed — reconciliation required",
                "rationale": (
                    f"Reservation outcome for {operation_id} is uncertain. Local stock remains held; "
                    "look up provider status or reconcile using this operation/lock ID before retrying."
                ),
                "schedule_after": state["schedule_before"],
            }

        res_payload = json.loads(attempt.response_json)
        provider_ref = res_payload.get("provider_reference") or res_payload.get("reservation_id")
        best = {**best, "reservation": res_payload, "dispatch_status": "NOT_DISPATCHED"}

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
                ro.status = "RESERVED"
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
                ro.status = "RESERVED"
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
            "primary_bay_blocked": bool(state.get("primary_bay_blocked", False)),
        },
        "outputs": {
            "feasible": True,
            "outcome": outcome,
            "lifecycle_stage": "RESERVED",
            "provider_reference": provider_ref,
            "net_saved_usd": solver_out.net_saved_usd,
            "projected_completion_clock": solver_out.projected_completion_clock,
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
        "lifecycle_stage": "RESERVED",
        "operation_id": operation_id,
        "provider_reference": provider_ref,
        "selected_store": best,
        "before_loss_usd": solver_out.before_loss_usd,
        "gross_recovered_usd": solver_out.gross_recovered_usd,
        "courier_cost_usd": float(best["courier_fee"]),
        "swap_buffer_usd": solver_out.swap_buffer_usd,
        "net_saved_usd": solver_out.net_saved_usd,
        "projected_completion_clock": solver_out.projected_completion_clock,
        "worst_case_completion_clock": solver_out.worst_case_completion_clock,
        "promised_clock": fmt_clock(solver_out.promised_completion_minutes),
        "promise_preserved": solver_out.promise_preserved,
        "promise_preserved_under_uncertainty": solver_out.promise_preserved_under_uncertainty,
        "backfill_minutes": solver_out.backfill_transit_minutes,
        "backfill_jobs_count": len([s for s in solver_out.schedule_after if s.get("state") == "BACKFILL_RUN"]),
        "schedule_after": solver_out.schedule_after,
        "timeline": solver_out.timeline,
        "constraints_checked": merged_constraints,
        "solver_telemetry": solver_out.solver_telemetry,
        "decision_priorities": solver_out.decision_priorities,
        "cascaded_to_bay": solver_out.cascaded_to_bay,
        "changed_assignments_count": solver_out.changed_assignments_count,
        "schedule_change_penalty_usd": solver_out.schedule_change_penalty_usd,
        "infeasibility_options": solver_out.infeasibility_options,
        "rationale": state.get("selection_summary") or solver_out.reason,
        "steps": [*state.get("steps", []), step],
    }


def _node_fallback_agent(state: ResolverState) -> ResolverState:
    t0 = time.perf_counter()
    scen = state["scenario"]
    blockage_loss = round((state["effective_duration"] / 60.0) * state["effective_rate"])
    lifecycle = state.get("lifecycle_stage") or "ESCALATED"

    if "Reservation unconfirmed" in state.get("guardrail_triggered", ""):
        outcome = "HUMAN_HANDOFF_PRESERVED"
        lifecycle = "RECONCILE"
        rationale = state["rationale"]
        schedule_after = state["schedule_before"]
        timeline = [
            {
                "badge": "RECONCILE",
                "title": "Reservation not confirmed",
                "detail": "Look up provider status using operation/lock ID; no dispatch claimed",
            }
        ]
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
        rationale = "Provider API unreachable after exponential retries. Event pushed to Dead-Letter Queue; manual sourcing required."
        schedule_after = state["schedule_before"]
        timeline = [
            {"badge": "RETRY + DLQ", "title": "Provider 503", "detail": "3x exponential backoff"},
            {"badge": "DLQ + ALERT", "title": "Dead-Letter Queued", "detail": "Existing schedule preserved"},
        ]
    elif scen == "no_feasible_schedule" or "No feasible schedule" in state.get("guardrail_triggered", ""):
        outcome = "HUMAN_HANDOFF_PRESERVED"
        rationale = state.get("rationale") or "No safe plan satisfies constraints; existing schedule preserved for Service Manager review."
        schedule_after = state.get("schedule_after") or state["schedule_before"]
        timeline = state.get("timeline") or [
            {"badge": "NO SAFE PLAN", "title": "Schedule Preserved", "detail": "Human escalation opened"},
        ]
    else:
        outcome = "VENDOR_BACKORDER_HANDOFF"
        rationale = (
            f"0 stock across all sister stores for {state['part_id']}. "
            "Simulated OEM vendor quote ($268 + next-day 09:00 ETA) & opened human advisor handoff."
        )
        schedule_after = [
            {
                "slot": "10:30–10:45",
                "ro_id": state["ro_id"],
                "vehicle": state["ro_vehicle"],
                "state": "BACKORDER_HOLD",
                "schedule_status": "PROPOSED_HOLD",
                "detail": "Demo Vendor Quote #VQ-904 ($268 · Next-Day 09:00 ETA) queued for customer approval.",
            }
        ]
        timeline = [
            {"badge": "FALLBACK", "title": "Vendor Quote #VQ-904", "detail": "Next-day 09:00 ETA"},
            {"badge": "HUMAN HANDOFF", "title": "Advisor Review", "detail": "Loaner & rescheduling queued"},
        ]

    with _open_workflow_db() as db:
        lock = db.get(InventoryLock, state.get("lock_id")) if state.get("lock_id") else None
        if (
            scen != "duplicate_reservation"
            and lock
            and lock.status in ("ACTIVE_HOLD", "PENDING_MANAGER", "APPROVED")
            and db.get(ReservationAttempt, lock.id) is None
        ):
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
        "outputs": {"outcome": outcome, "lifecycle_stage": lifecycle, "schedule_preserved": True},
        "duration_ms": max(1, int(round((time.perf_counter() - t0) * 1000))),
        "summary": rationale,
    }
    return {
        **state,
        "outcome": outcome,
        "lifecycle_stage": lifecycle,
        "before_loss_usd": float(blockage_loss),
        "gross_recovered_usd": 0.0,
        "courier_cost_usd": 0.0,
        "swap_buffer_usd": 0.0,
        "net_saved_usd": 0.0,
        "promise_preserved": False,
        "promise_preserved_under_uncertainty": False,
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
        projected_clock=final_state.get("projected_completion_clock"),
    )

    return ResolutionResult(
        run_id=final_state["run_id"],
        ro_id=final_state["ro_id"],
        bay_id=final_state["bay_id"],
        part_id=final_state["part_id"],
        scenario=final_state["scenario"],
        outcome=final_state["outcome"],
        lifecycle_stage=final_state.get("lifecycle_stage", "PROPOSED"),
        guardrail_triggered=final_state.get("guardrail_triggered", ""),
        decision_latency_ms=total_ms,
        decision_latency_display=display_str,
        requires_manager_approval=bool(final_state.get("requires_manager_approval", False)),
        lock_id=final_state.get("lock_id"),
        operation_id=final_state.get("operation_id") or final_state.get("lock_id"),
        provider_reference=final_state.get("provider_reference"),
        integration_mode=final_state.get("integration_mode", get_integration_mode()),
        lock_ttl_seconds=final_state.get("lock_ttl_seconds"),
        selected_store=final_state.get("selected_store"),
        ranked_options=final_state.get("ranked_options", []),
        supplier_plans=final_state.get("supplier_plans", []),
        alternative_plans=final_state.get("alternative_plans", []),
        infeasibility_options=final_state.get("infeasibility_options", []),
        decision_priorities=final_state.get("decision_priorities", []),
        selection_summary=final_state.get("selection_summary", ""),
        plan_version=int(final_state.get("plan_version", 1)),
        parent_run_id=final_state.get("parent_run_id"),
        what_changed=final_state.get("what_changed"),
        changed_assignments_count=int(final_state.get("changed_assignments_count", 0)),
        schedule_change_penalty_usd=float(final_state.get("schedule_change_penalty_usd", 0.0)),
        tenant_id=final_state.get("tenant_id", "TENANT-DEMO"),
        store_id=final_state.get("store_id", "STORE-01"),
        store_timezone=final_state.get("store_timezone", "America/Los_Angeles"),
        projected_completion_clock=final_state.get("projected_completion_clock"),
        worst_case_completion_clock=final_state.get("worst_case_completion_clock"),
        promised_clock=final_state.get("promised_clock"),
        promise_preserved=bool(final_state.get("promise_preserved", False)),
        promise_preserved_under_uncertainty=bool(final_state.get("promise_preserved_under_uncertainty", False)),
        backfill_minutes=int(final_state.get("backfill_minutes", 0)),
        backfill_jobs_count=int(final_state.get("backfill_jobs_count", 0)),
        eta_uncertainty_minutes=int(final_state.get("eta_uncertainty_minutes", 0)),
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
        sustainability=build_resolution_sustainability(
            part_id=final_state["part_id"],
            selected_store=final_state.get("selected_store"),
            allow_circular=bool(final_state.get("allow_circular", False)),
        ),
        decision_evidence=final_state.get("decision_evidence", []),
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
    vehicle_movable: bool = True,
    required_lift_type: Optional[str] = None,
    tech_breaks: Optional[List[Any]] = None,
    movement_minutes: int = 5,
    eta_uncertainty_minutes: int = 15,
    protect_eta_uncertainty: bool = False,
    objective: str = "protect_promise_then_earliest_finish",
    allow_circular: bool = False,
    tenant_id: str = "TENANT-DEMO",
    store_id: str = "STORE-01",
    plan_version: int = 1,
    parent_run_id: Optional[str] = None,
    what_changed: Optional[Dict[str, Any]] = None,
    eta_override_by_store: Optional[Dict[str, Dict[str, Any]]] = None,
    previous_assigned_bay_id: Optional[str] = None,
    previous_backfill_ro_ids: Optional[List[str]] = None,
    require_approval_override: bool = False,
) -> ResolutionResult:
    """Execute the stateful constraint-optimization + persisted approval workflow."""
    _expire_stale_locks(db)
    started_at = time.perf_counter()
    run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"

    ro = (
        db.query(RepairOrder)
        .filter(RepairOrder.id == ro_id, RepairOrder.tenant_id == tenant_id)
        .first()
    )
    if not ro:
        raise ValueError(f"Repair order {ro_id} not found for tenant {tenant_id}")

    from .database import Store
    home_store = db.query(Store).filter(Store.id == (store_id or ro.store_id)).first()
    store_tz = home_store.timezone_name if home_store else "America/Los_Angeles"

    target_part = part_id or ro.required_part_id
    effective_bay_id = custom_bay_id or ro.bay_id
    effective_duration = custom_duration_minutes or ro.duration_minutes
    effective_rate = custom_labour_rate or ro.labour_rate

    bay = (
        db.query(ServiceBay)
        .filter(ServiceBay.id == effective_bay_id, ServiceBay.tenant_id == tenant_id)
        .first()
    )
    tech = db.query(Technician).filter(Technician.id == bay.assigned_tech_id).first() if bay else None
    if bay is None:
        raise ValueError(f"Service bay {effective_bay_id} not found for tenant {tenant_id}")
    tech_certs = [cert.strip() for cert in tech.certifications.split(",")] if tech else []

    schedule_before = [
        {
            "slot": ro.scheduled_window,
            "ro_id": ro.id,
            "vehicle": ro.vehicle,
            "state": "STALLED",
            "detail": f"0 local stock for {target_part}; bay stays blocked without sourcing & scheduling.",
        }
    ]

    initial_state: ResolverState = {
        "run_id": run_id,
        "ro_id": ro.id,
        "part_id": target_part,
        "qty": qty,
        "scenario": scenario,
        "started_at": started_at,
        "tenant_id": tenant_id,
        "store_id": store_id or ro.store_id,
        "store_timezone": store_tz,
        "plan_version": plan_version,
        "parent_run_id": parent_run_id,
        "what_changed": what_changed,
        "eta_override_by_store": eta_override_by_store or {},
        "previous_assigned_bay_id": previous_assigned_bay_id,
        "previous_backfill_ro_ids": previous_backfill_ro_ids or [],
        "schedule_change_penalty_usd": 12.0,
        "require_approval_override": require_approval_override,
        "unavailable_intervals": unavailable_intervals or [],
        "tech_breaks": tech_breaks or [],
        "promised_completion_minutes": promised_completion_minutes,
        "bay_id": effective_bay_id,
        "bay_label": bay.label if bay else effective_bay_id,
        "bay_lift_type": bay.lift_type if bay else None,
        "ro_bay_id": ro.bay_id,
        "ro_vehicle": ro.vehicle,
        "ro_vin": vin or (ro.vin or None),
        "ro_required_cert": ro.required_cert,
        "ro_priority": ro.priority,
        "ro_same_day_sla": ro.same_day_sla,
        "primary_bay_blocked": primary_bay_blocked,
        "vehicle_movable": vehicle_movable,
        "required_lift_type": required_lift_type,
        "movement_minutes": movement_minutes,
        "eta_uncertainty_minutes": eta_uncertainty_minutes,
        "protect_eta_uncertainty": protect_eta_uncertainty,
        "objective": objective,
        "allow_circular": allow_circular,
        "effective_duration": effective_duration,
        "effective_rate": effective_rate,
        "custom_courier_fee": custom_courier_fee,
        "custom_eta_minutes": custom_eta_minutes,
        "tech_certs": tech_certs,
        "schedule_before": schedule_before,
        "steps": [],
    }

    config = {"configurable": {"thread_id": run_id}}
    bind = db.get_bind()
    factory = sessionmaker(autocommit=False, autoflush=False, bind=bind, future=True) if bind is not None else SessionLocal
    ctx_tok = _ACTIVE_SESSION_FACTORY.set(factory)
    try:
        with _GRAPH_LOCK:
            raw_out = APP_GRAPH.invoke(initial_state, config=config)
            is_interrupted = "__interrupt__" in raw_out
            if is_interrupted:
                snapshot = APP_GRAPH.get_state(config)
                final_state: ResolverState = dict(snapshot.values)
                exposure = float(round((effective_duration / 60.0) * effective_rate))
                final_state["outcome"] = "PENDING_MANAGER_APPROVAL"
                final_state["lifecycle_stage"] = "PENDING_APPROVAL"
                final_state.setdefault("before_loss_usd", exposure)
                final_state.setdefault(
                    "rationale",
                    f"Workflow {run_id} paused for Manager approval: transfer fee ${final_state.get('courier_cost_usd', 0):.0f} exceeds $75 threshold.",
                )
                final_state["constraints_checked"] = [
                    *final_state.get("constraints_checked", []),
                    "hitl_gate=courier_fee>$75",
                    f"workflow_thread={run_id} (PENDING_APPROVAL)",
                ]
            else:
                final_state = dict(raw_out)
    finally:
        _ACTIVE_SESSION_FACTORY.reset(ctx_tok)

    total_ms = max(1, int(round((time.perf_counter() - started_at) * 1000)))
    result = _state_to_result(db, final_state, ro, total_ms, interrupted=is_interrupted)

    # Unapproved proposals do not count toward cumulative estimated net capacity
    logged_net = 0.0 if is_interrupted else result.net_saved_usd
    logged_gross = 0.0 if is_interrupted else result.gross_recovered_usd
    logged_courier = 0.0 if is_interrupted else result.courier_cost_usd
    logged_swap = 0.0 if is_interrupted else result.swap_buffer_usd

    persisted_inputs = {
        "qty": qty,
        "part_id": part_id,
        "custom_bay_id": custom_bay_id,
        "custom_duration_minutes": custom_duration_minutes,
        "custom_labour_rate": custom_labour_rate,
        "custom_courier_fee": custom_courier_fee,
        "custom_eta_minutes": custom_eta_minutes,
        "vin": vin,
        "primary_bay_blocked": primary_bay_blocked,
        "unavailable_intervals": unavailable_intervals or [],
        "promised_completion_minutes": promised_completion_minutes,
        "vehicle_movable": vehicle_movable,
        "required_lift_type": required_lift_type,
        "tech_breaks": tech_breaks or [],
        "movement_minutes": movement_minutes,
        "eta_uncertainty_minutes": eta_uncertainty_minutes,
        "protect_eta_uncertainty": protect_eta_uncertainty,
        "objective": objective,
        "allow_circular": allow_circular,
    }

    audit = AuditLog(
        run_id=run_id,
        tenant_id=tenant_id,
        home_store_id=store_id or ro.store_id,
        plan_version=plan_version,
        parent_run_id=parent_run_id,
        ro_id=result.ro_id,
        bay_id=result.bay_id,
        part_id=result.part_id,
        scenario_type=scenario,
        outcome=result.outcome,
        decision_latency_ms=total_ms,
        net_savings_usd=logged_net,
        gross_recovered_usd=logged_gross,
        courier_cost_usd=logged_courier,
        swap_buffer_usd=logged_swap,
        approver_id=result.approver_id,
        constraints_checked=json.dumps(result.constraints_checked),
        rationale=result.rationale,
        trace_json=json.dumps([s.model_dump() for s in result.steps]),
        schedule_after_json=json.dumps(result.schedule_after),
        alternative_plans_json=json.dumps(result.alternative_plans),
        infeasibility_options_json=json.dumps(result.infeasibility_options),
        what_changed_json=json.dumps(result.what_changed or {}),
        resolve_params_json=json.dumps(persisted_inputs),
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
            "plan_version": result.plan_version,
            "outcome": result.outcome,
            "lifecycle_stage": result.lifecycle_stage,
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
    bind = db.get_bind()
    factory = sessionmaker(autocommit=False, autoflush=False, bind=bind, future=True) if bind is not None else SessionLocal
    ctx_tok = _ACTIVE_SESSION_FACTORY.set(factory)
    try:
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
    finally:
        _ACTIVE_SESSION_FACTORY.reset(ctx_tok)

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
        audit.schedule_after_json = json.dumps(result.schedule_after)
        audit.alternative_plans_json = json.dumps(result.alternative_plans)
        audit.infeasibility_options_json = json.dumps(result.infeasibility_options)
        db.flush()
        assign_audit_chain_hashes(db, audit)
        db.commit()

    event_bus.publish(
        "MANAGER_DECISION",
        {
            "run_id": result.run_id,
            "ro_id": result.ro_id,
            "tenant_id": result.tenant_id,
            "lock_id": lock_id,
            "plan_version": result.plan_version,
            "outcome": result.outcome,
            "lifecycle_stage": result.lifecycle_stage,
            "approver_id": approver_id,
            "net_saved_usd": result.net_saved_usd,
        },
    )
    return result


def replan_shortage_workflow(
    db: Session,
    run_id: str,
    courier_eta_minutes: Optional[int] = None,
    courier_cost_usd: Optional[float] = None,
    reason: str = "Courier ETA update",
    expected_plan_version: Optional[int] = None,
    objective: Optional[str] = None,
    disruption_type: str = "courier_delay",
    absent_tech_id: Optional[str] = None,
    stockout_store_id: Optional[str] = None,
    allow_circular: Optional[bool] = None,
    tenant_id: str = "TENANT-DEMO",
    store_id: str = "STORE-01",
) -> ResolutionResult:
    """
    Re-evaluate only affected commitments when supplier ETA or cost changes after recommendation/approval.
    Preserves completed work, supersedes stale reservations/approvals when commitments change,
    and returns a structured `what_changed` diff with incremented `plan_version`.
    """
    prior_audit = (
        db.query(AuditLog)
        .filter(AuditLog.run_id == run_id, AuditLog.tenant_id == tenant_id)
        .first()
    )
    if not prior_audit:
        raise ValueError(f"Plan {run_id} not found for tenant {tenant_id}")

    latest_for_ro = (
        db.query(AuditLog)
        .filter(AuditLog.ro_id == prior_audit.ro_id, AuditLog.tenant_id == tenant_id)
        .order_by(AuditLog.id.desc())
        .first()
    )
    current_version = latest_for_ro.plan_version if latest_for_ro else prior_audit.plan_version
    if expected_plan_version is not None and current_version != expected_plan_version:
        raise ValueError(
            f"STALE_PLAN_VERSION: expected v{expected_plan_version}, latest is v{current_version}"
        )

    prior_lock = (
        db.query(InventoryLock)
        .filter(InventoryLock.run_id == prior_audit.run_id, InventoryLock.tenant_id == tenant_id)
        .order_by(InventoryLock.created_at.desc())
        .first()
    )
    prior_schedule = []
    try:
        prior_schedule = json.loads(prior_audit.schedule_after_json or "[]")
    except Exception:
        prior_schedule = []

    prior_backfill_ids = [
        r.get("ro_id")
        for r in prior_schedule
        if r.get("state") in ("BACKFILL_RUN", "SPILLOVER_BAY") and r.get("ro_id")
    ]
    prior_resume = [
        r for r in prior_schedule if r.get("ro_id") == prior_audit.ro_id and r.get("state") in ("PROPOSED_RESUME", "CASCADE_BAY", "PRIORITY_ACTIVE")
    ]
    prior_finish_clock = (prior_resume[0].get("slot", "").split("–")[-1] if prior_resume else None)
    prior_store_id = prior_lock.store_id if prior_lock else "STORE-03"
    prior_cost = prior_lock.courier_fee if prior_lock else prior_audit.courier_cost_usd
    prior_bay_id = (prior_lock.assigned_bay_id if prior_lock else None) or prior_audit.bay_id
    prior_was_approved = bool(
        prior_lock and prior_lock.status in ("APPROVED", "RESERVED", "RECONCILED_RESERVED")
    )
    eff_eta = int(courier_eta_minutes) if courier_eta_minutes is not None else (int(prior_lock.eta_minutes) if prior_lock else 45)
    material_eta_shift = bool(
        disruption_type in ("tech_absence", "stockout")
        or (prior_lock and abs(eff_eta - int(prior_lock.eta_minutes)) >= 10)
    )

    # Safely cancel external provider reservation BEFORE releasing local stock hold.
    # If external cancellation fails or is unconfirmed, move the lock to RECONCILE and keep stock held.
    if prior_lock and prior_lock.status in ("ACTIVE_HOLD", "PENDING_MANAGER", "APPROVED", "RESERVED", "RECONCILED_RESERVED"):
        if prior_lock.status in ("APPROVED", "RESERVED", "RECONCILED_RESERVED"):
            try:
                cancel_res = get_arc_client().cancel_reservation(prior_lock.id)
            except Exception as exc:
                cancel_res = {"status": "ERROR", "error": str(exc)}
            cancel_status = str(cancel_res.get("status") or "").upper()
            cancel_found = cancel_res.get("found")
            if cancel_status not in ("CANCELLED", "NOT_FOUND") and cancel_found is not False:
                prior_lock.status = "RECONCILE"
                prior_lock.state_version += 1
                att = db.get(ReservationAttempt, prior_lock.id)
                if att:
                    att.status = "RECONCILE"
                    try:
                        att_body = json.loads(att.response_json or "{}")
                    except Exception:
                        att_body = {}
                    att.response_json = json.dumps(
                        {**att_body, "cancel_reconcile_reason": f"External cancel unconfirmed: {cancel_res}"}
                    )
                db.add(
                    DeadLetterEvent(
                        run_id=prior_audit.run_id,
                        ro_id=prior_audit.ro_id,
                        endpoint="inventory/cancel",
                        attempts=1,
                        error_message=f"Replan halted: external cancellation unconfirmed ({cancel_res}); local reservation remains held.",
                        alert_dispatched=False,
                    )
                )
                db.commit()
                raise ValueError(
                    f"RECONCILE_REQUIRED: External cancellation for {prior_lock.id} did not confirm; stock kept held."
                )

        inv = lock_inventory_row(db, prior_lock.store_id, prior_lock.part_id)
        if inv:
            inv.reserved_qty = max(0, inv.reserved_qty - prior_lock.qty)
        prior_lock.status = "CANCELLED"
        prior_lock.state_version += 1
        db.commit()

    orig_params: Dict[str, Any] = {}
    try:
        orig_params = json.loads(getattr(prior_audit, "resolve_params_json", "{}") or "{}")
    except Exception:
        orig_params = {}

    spec = get_scenario_spec(prior_audit.scenario_type)
    default_promise = int(spec.get("promised_completion_minutes", 390)) if spec else 390
    preserved_promise = int(orig_params.get("promised_completion_minutes", default_promise))

    eta_overrides: Dict[str, Dict[str, Any]] = {}
    force_primary_blocked = bool(orig_params.get("primary_bay_blocked", False))
    eff_reason = reason
    if disruption_type == "stockout":
        target_out_store = stockout_store_id or prior_store_id
        eta_overrides[target_out_store] = {"live_avail": 0}
        if eff_reason == "Courier ETA update":
            eff_reason = f"Live stockout at {target_out_store} (0 units left)"
    elif disruption_type == "tech_absence":
        force_primary_blocked = True
        if eff_reason == "Courier ETA update":
            eff_reason = f"Technician absence on {prior_bay_id} — cascading to certified spillover bay"
    else:
        eta_overrides[prior_store_id] = {
            "eta_minutes": eff_eta,
            **({"courier_fee": float(courier_cost_usd)} if courier_cost_usd is not None else {}),
        }

    new_version = current_version + 1
    new_res = run_resolver_pipeline(
        db=db,
        ro_id=prior_audit.ro_id,
        part_id=orig_params.get("part_id") or prior_audit.part_id,
        qty=int(orig_params.get("qty", 1)),
        scenario=prior_audit.scenario_type,
        custom_bay_id=orig_params.get("custom_bay_id"),
        custom_duration_minutes=orig_params.get("custom_duration_minutes"),
        custom_labour_rate=orig_params.get("custom_labour_rate"),
        custom_courier_fee=orig_params.get("custom_courier_fee"),
        custom_eta_minutes=orig_params.get("custom_eta_minutes"),
        vin=orig_params.get("vin"),
        primary_bay_blocked=force_primary_blocked,
        unavailable_intervals=orig_params.get("unavailable_intervals") or [],
        promised_completion_minutes=preserved_promise,
        vehicle_movable=bool(orig_params.get("vehicle_movable", True)),
        required_lift_type=orig_params.get("required_lift_type"),
        tech_breaks=orig_params.get("tech_breaks") or [],
        movement_minutes=int(orig_params.get("movement_minutes", 5)),
        eta_uncertainty_minutes=int(orig_params.get("eta_uncertainty_minutes", 15)),
        protect_eta_uncertainty=bool(orig_params.get("protect_eta_uncertainty", False)),
        objective=objective or orig_params.get("objective") or "protect_promise_then_earliest_finish",
        allow_circular=bool(orig_params.get("allow_circular", False) if allow_circular is None else allow_circular),
        tenant_id=tenant_id,
        store_id=store_id,
        plan_version=new_version,
        parent_run_id=prior_audit.run_id,
        eta_override_by_store=eta_overrides,
        previous_assigned_bay_id=prior_bay_id,
        previous_backfill_ro_ids=prior_backfill_ids,
        require_approval_override=bool(prior_was_approved and material_eta_shift),
    )

    new_bf_ids = [
        r.get("ro_id")
        for r in new_res.schedule_after
        if r.get("state") in ("BACKFILL_RUN", "SPILLOVER_BAY") and r.get("ro_id")
    ]
    new_store_id = (new_res.selected_store or {}).get("store_id")
    supplier_changed = bool(new_store_id and new_store_id != prior_store_id)
    cost_delta = round(float(new_res.courier_cost_usd) - float(prior_cost or 0.0), 2)
    preserved_jobs = sorted(set(prior_backfill_ids) & set(new_bf_ids))
    added_jobs = sorted(set(new_bf_ids) - set(prior_backfill_ids))
    dropped_jobs = sorted(set(prior_backfill_ids) - set(new_bf_ids))
    changed_jobs = [
        *[{"ro_id": j, "change": "ADDED"} for j in added_jobs],
        *[{"ro_id": j, "change": "DROPPED"} for j in dropped_jobs],
    ]
    promise_broken = not new_res.promise_preserved
    renewed_approval_required = (
        new_res.requires_manager_approval
        or cost_delta > 10.0
        or supplier_changed
        or promise_broken
        or bool(changed_jobs)
        or disruption_type in ("tech_absence", "stockout")
    )

    diff = {
        "reason": eff_reason,
        "disruption_type": disruption_type,
        "eta_updated_minutes": eff_eta,
        "previous_plan_version": current_version,
        "new_plan_version": new_version,
        "previous_store_id": prior_store_id,
        "new_store_id": new_store_id,
        "supplier_changed": supplier_changed,
        "previous_bay_id": prior_bay_id,
        "new_bay_id": new_res.cascaded_to_bay or new_res.bay_id,
        "previous_finish_clock": prior_finish_clock,
        "new_finish_clock": new_res.projected_completion_clock,
        "previous_courier_cost_usd": round(float(prior_cost or 0.0), 2),
        "new_courier_cost_usd": round(float(new_res.courier_cost_usd), 2),
        "cost_delta_usd": cost_delta,
        "previous_promise_preserved": prior_finish_clock is not None,
        "new_promise_preserved": new_res.promise_preserved,
        "promise_broken_by_delay": promise_broken,
        "preserved_jobs": preserved_jobs,
        "changed_jobs": changed_jobs,
        "renewed_approval_required": renewed_approval_required,
    }
    new_res.what_changed = diff

    # Persist diff onto the newly recorded AuditLog & enforce renewed approval if prior commitments shifted
    new_audit = db.query(AuditLog).filter(AuditLog.run_id == new_res.run_id).first()
    if new_audit:
        new_audit.what_changed_json = json.dumps(diff)
        db.flush()
        assign_audit_chain_hashes(db, new_audit)
        db.commit()

    return new_res
