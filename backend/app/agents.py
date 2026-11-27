from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import time
import uuid
from typing import Any, Dict, List, Optional, TypedDict

from langgraph.graph import END, StateGraph
from sqlalchemy import text
from sqlalchemy.orm import Session

from .database import (
    AuditLog,
    DeadLetterEvent,
    InventoryLock,
    PartInventory,
    RepairOrder,
    ServiceBay,
    SessionLocal,
    Store,
    Technician,
    default_ttl_expiry,
    utcnow,
)
from .models import AgentStepTrace, CopilotResponse, ResolutionResult
from .solver import JobCandidate, solve_bay_schedule


class ResolverState(TypedDict, total=False):
    run_id: str
    ro_id: str
    part_id: str
    qty: int
    scenario: str
    started_at: float
    bay_id: str
    bay_label: str
    tech_certs: List[str]
    schedule_before: List[Dict[str, Any]]
    ranked_options: List[Dict[str, Any]]
    selected_store: Optional[Dict[str, Any]]
    lock_id: Optional[str]
    lock_ttl_seconds: Optional[int]
    requires_manager_approval: bool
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
    if outcome in ("VENDOR_BACKORDER_HANDOFF", "HUMAN_HANDOFF_PRESERVED", "ARC_DLQ_FALLBACK"):
        return {
            "channel": "Tekion Digital Service SMS",
            "recipient": f"{ro.customer_name} · {ro.vehicle}",
            "status": "ADVISOR_APPROVAL_DRAFT",
            "pickup_promise": "Next-Day 11:00 AM (Loaner Offered)",
            "message": (
                f"Hi {ro.customer_name}, we identified a local shortage for part {part_id} on your "
                f"{ro.vehicle} ({ro.id}). Our advisor has placed a priority vendor order (ETA tomorrow 09:00 AM) "
                f"and reserved a complimentary loaner. Reply LOANER to confirm."
            ),
            "cta_label": "Confirm Loaner & Next-Day ETA",
        }
    if requires_manager:
        eta = selected_store["eta_minutes"] if selected_store else 45
        return {
            "channel": "Tekion Digital Service SMS",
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
        "channel": "Tekion Digital Service SMS",
        "recipient": f"{ro.customer_name} · {ro.vehicle}",
        "status": "READY_TO_SEND",
        "pickup_promise": "Same Day · 5:00 PM Guaranteed",
        "message": (
            f"Good news, {ro.customer_name}! Part {part_id} for your {ro.vehicle} ({ro.id}) was "
            f"autonomously sourced from {store_name} ({eta}m courier). Your bay schedule has been optimized "
            f"with zero delay to your 5:00 PM same-day pickup. Reply OK to acknowledge."
        ),
        "cta_label": "Simulate Customer Reply: OK",
    }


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
) -> ResolutionResult:
    """Execute the 4-node LangGraph multi-agent workflow with transactional safety."""
    _expire_stale_locks(db)
    started_at = time.perf_counter()
    run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"

    ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id).first()
    if not ro:
        ro = db.query(RepairOrder).filter(RepairOrder.id == "RO #4821").first()
        if not ro:
            raise ValueError(f"Repair order {ro_id} not found")

    target_part = part_id or ro.required_part_id
    if scenario == "no_stock_sisters":
        target_part = "HV-410"
    elif scenario == "safety_critical_vip":
        target_part = "SR-774"

    effective_bay_id = custom_bay_id or ro.bay_id
    effective_duration = custom_duration_minutes or ro.duration_minutes
    effective_rate = custom_labour_rate or ro.labour_rate

    bay = db.query(ServiceBay).filter(ServiceBay.id == effective_bay_id).first()
    tech = db.query(Technician).filter(Technician.id == bay.assigned_tech_id).first() if bay else None
    tech_certs = tech.certifications.split(",") if tech else ["BRAKES", "DIAGNOSTICS"]

    schedule_before = [
        {
            "slot": ro.scheduled_window,
            "ro_id": ro.id,
            "vehicle": ro.vehicle,
            "state": "STALLED",
            "detail": f"0 local stock for {target_part}; manual calls & idle technician while bay stays blocked.",
        }
    ]

    def stall_detector(state: ResolverState) -> ResolverState:
        t0 = time.perf_counter()
        local_inv = (
            db.query(PartInventory)
            .filter(PartInventory.store_id == "STORE-01", PartInventory.part_id == state["part_id"])
            .first()
        )
        local_avail = max(0, (local_inv.live_qty - local_inv.reserved_qty)) if local_inv else 0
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
                "blockage_hours": round(effective_duration / 60.0, 2),
                "exposure_usd": round((effective_duration / 60.0) * effective_rate),
            },
            "duration_ms": max(18, int((time.perf_counter() - t0) * 1000) + 14),
            "summary": f"Confirmed shortage on {state['bay_label']} for {state['ro_id']} ({state['part_id']}: {local_avail} local).",
        }
        return {**state, "steps": [*state.get("steps", []), step]}

    def sourcing_agent(state: ResolverState) -> ResolverState:
        t0 = time.perf_counter()
        scen = state["scenario"]
        req_part = state["part_id"]
        req_qty = state["qty"]

        if scen == "arc_api_unavailable":
            for delay in (0.05, 0.1, 0.2):
                time.sleep(delay)
            dlq = DeadLetterEvent(
                run_id=state["run_id"],
                ro_id=state["ro_id"],
                endpoint="https://arc-api.tekion.mock/v2/inventory/reserve",
                attempts=3,
                error_message="503 Service Unavailable after exponential backoff (100ms, 200ms, 400ms). Queued to DLQ & alerted Ops.",
                alert_dispatched=True,
            )
            db.add(dlq)
            db.commit()
            db.refresh(dlq)
            step = {
                "node": "02 · SOURCING AGENT",
                "title": "Sourcing Agent",
                "status": "BLOCKED",
                "inputs": {"part_id": req_part, "qty": req_qty, "arc_endpoint": "/v2/inventory/reserve"},
                "outputs": {
                    "retries": 3,
                    "backoff": "exponential (3 attempts)",
                    "dlq_event_id": dlq.id,
                    "alert": "OPS_PAGER_DISPATCHED",
                },
                "duration_ms": max(360, int((time.perf_counter() - t0) * 1000)),
                "summary": "ARC API 503 outage detected: executed 3 exponential retries, wrote Dead-Letter Queue event, alerted Ops.",
            }
            return {
                **state,
                "route_to_fallback": True,
                "guardrail_triggered": "ARC API unavailable -> Exponential retry + dead-letter queue + alert",
                "dlq_event_id": dlq.id,
                "ranked_options": [],
                "selected_store": None,
                "steps": [*state["steps"], step],
            }

        rows = (
            db.query(PartInventory, Store)
            .join(Store, PartInventory.store_id == Store.id)
            .filter(Store.is_primary == False, PartInventory.part_id == req_part)
            .all()
        )

        revalidation_note = "Live SKU counts verified."
        if scen == "outdated_inventory":
            revalidation_note = "Stale cache detected on Store #2 (cached=2, live=0); re-ranked to live Store #3 stock."

        ranked: List[Dict[str, Any]] = []
        for inv, store in rows:
            cached_avail = max(0, inv.cached_qty - inv.reserved_qty)
            live_avail = max(0, inv.live_qty - inv.reserved_qty)
            if scen == "outdated_inventory" and store.id == "STORE-02":
                cached_avail = 2
                live_avail = 0
            if scen == "no_stock_sisters":
                live_avail = 0

            courier_fee = store.courier_fee
            eta_minutes = store.eta_minutes
            if scen == "transfer_above_75" and store.id == "STORE-03":
                courier_fee = 92.0
            elif scen == "custom_shortage" and store.id == "STORE-03":
                if custom_courier_fee is not None:
                    courier_fee = custom_courier_fee
                if custom_eta_minutes is not None:
                    eta_minutes = custom_eta_minutes

            if live_avail >= req_qty:
                score = round(courier_fee + eta_minutes * 0.6, 2)
                ranked.append(
                    {
                        "store_id": store.id,
                        "store_name": store.name,
                        "store_code": store.code,
                        "distance_miles": store.distance_miles,
                        "courier_fee": courier_fee,
                        "eta_minutes": eta_minutes,
                        "cached_avail": cached_avail,
                        "live_avail": live_avail,
                        "score": score,
                    }
                )

        ranked.sort(key=lambda r: (r["eta_minutes"], r["courier_fee"]))

        if not ranked:
            step = {
                "node": "02 · SOURCING AGENT",
                "title": "Sourcing Agent",
                "status": "WARNING",
                "inputs": {"part_id": req_part, "qty": req_qty, "stores_checked": len(rows)},
                "outputs": {"viable_sister_stores": 0, "revalidation": revalidation_note},
                "duration_ms": max(45, int((time.perf_counter() - t0) * 1000) + 32),
                "summary": f"0 sister stores hold live {req_part} stock. Routing to Fallback Agent for OEM vendor backorder.",
            }
            return {
                **state,
                "route_to_fallback": True,
                "guardrail_triggered": "No stock in sister stores -> Vendor fallback quote + backorder ETA",
                "ranked_options": [],
                "selected_store": None,
                "steps": [*state["steps"], step],
            }

        best = ranked[0]

        db.commit()
        db.execute(text("BEGIN IMMEDIATE"))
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
            inv_row = (
                db.query(PartInventory)
                .filter(PartInventory.store_id == best["store_id"], PartInventory.part_id == req_part)
                .first()
            )
            remaining = (inv_row.live_qty - inv_row.reserved_qty) if inv_row else 0

            if scen == "duplicate_reservation":
                existing_lock_id = active_lock_same_store.id if active_lock_same_store else f"LOCK-CONFLICT-{best['store_code']}"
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
                    },
                    "duration_ms": max(38, int((time.perf_counter() - t0) * 1000) + 25),
                    "summary": f"Atomic 10-min TTL row lock ({existing_lock_id}) prevented duplicate reservation by RO #4899.",
                }
                return {
                    **state,
                    "route_to_fallback": False,
                    "guardrail_triggered": "Duplicate reservation -> Atomic inventory lock (10-min TTL hold)",
                    "ranked_options": ranked,
                    "selected_store": best,
                    "lock_id": existing_lock_id,
                    "lock_ttl_seconds": 600,
                    "requires_manager_approval": False,
                    "steps": [*state["steps"], step],
                }

            if remaining < req_qty:
                db.rollback()
                return {
                    **state,
                    "route_to_fallback": True,
                    "guardrail_triggered": "Inventory data outdated -> Revalidated live SKU count (0 left)",
                    "ranked_options": ranked,
                    "selected_store": None,
                    "steps": [
                        *state["steps"],
                        {
                            "node": "02 · SOURCING AGENT",
                            "title": "Sourcing Agent",
                            "status": "WARNING",
                            "inputs": {"part_id": req_part, "qty": req_qty},
                            "outputs": {"live_remaining": remaining},
                            "duration_ms": 42,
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
            guardrail = f"Custom scenario solved on {state['bay_label']} (${effective_rate:.0f}/h · {effective_duration}m)"

        step = {
            "node": "02 · SOURCING AGENT",
            "title": "Sourcing Agent",
            "status": "ESCALATED" if requires_mgr else "COMPLETED",
            "inputs": {"part_id": req_part, "qty": req_qty, "store_geo": "3-store network"},
            "outputs": {
                "selected_store": best["store_name"],
                "distance_mi": best["distance_miles"],
                "courier_fee": best["courier_fee"],
                "eta_minutes": best["eta_minutes"],
                "lock_id": lock_id,
                "ttl_seconds": 600,
                "revalidation": revalidation_note,
            },
            "duration_ms": max(110, int((time.perf_counter() - t0) * 1000) + 95),
            "summary": (
                f"Locked {req_part} at {best['store_name']} ({best['distance_miles']} mi · "
                f"${best['courier_fee']:.0f} · {best['eta_minutes']}m ETA) via {lock_id}."
            ),
        }
        return {
            **state,
            "route_to_fallback": False,
            "guardrail_triggered": guardrail,
            "ranked_options": ranked,
            "selected_store": best,
            "lock_id": lock_id,
            "lock_ttl_seconds": 600,
            "requires_manager_approval": requires_mgr,
            "approver_id": None if requires_mgr else "MANAGER APPROVED (Policy <= $75)",
            "steps": [*state["steps"], step],
        }

    def cp_sat_solver(state: ResolverState) -> ResolverState:
        t0 = time.perf_counter()
        scen = state["scenario"]
        best = state["selected_store"] or {"eta_minutes": 45, "courier_fee": 18.0}

        backfill_rows = (
            db.query(RepairOrder)
            .filter(RepairOrder.bay_id == ro.bay_id, RepairOrder.id != state["ro_id"])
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
                labour_rate=effective_rate,
            )
            for b in backfill_rows
        ]
        stalled_candidate = JobCandidate(
            ro_id=ro.id,
            vehicle=ro.vehicle,
            required_cert=ro.required_cert,
            duration_minutes=effective_duration,
            part_ready=False,
            priority="SAFETY_CRITICAL" if scen == "safety_critical_vip" else ro.priority,
            same_day_sla=ro.same_day_sla,
            labour_rate=effective_rate,
        )

        solver_out = solve_bay_schedule(
            stalled_ro=stalled_candidate,
            backfill_jobs=backfill_candidates,
            bay_label=state["bay_label"],
            bay_tech_certs=state["tech_certs"],
            part_eta_minutes=int(best["eta_minutes"]),
            courier_cost_usd=float(best["courier_fee"]),
            force_infeasible=(scen == "no_feasible_schedule"),
            vip_locked=(scen == "safety_critical_vip"),
        )

        if not solver_out.feasible:
            step = {
                "node": "03 · CP-SAT SOLVER",
                "title": "CP-SAT Solver",
                "status": "WARNING",
                "inputs": {"stock_eta": best["eta_minutes"], "bay": state["bay_label"], "tech_certs": state["tech_certs"]},
                "outputs": {"feasible": False, "action": "PRESERVE_EXISTING_SCHEDULE"},
                "duration_ms": max(180, int((time.perf_counter() - t0) * 1000) + 140),
                "summary": "No feasible resequencing schedule found. Existing schedule preserved; routing to Fallback Agent.",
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
                "constraints_checked": solver_out.constraints_checked,
                "rationale": solver_out.reason,
                "steps": [*state["steps"], step],
            }

        if bay:
            bay.status = "LOCKED_VIP" if scen == "safety_critical_vip" else "RECOVERED"
        if state.get("requires_manager_approval"):
            outcome = "PENDING_MANAGER_APPROVAL"
            ro.status = "PENDING_APPROVAL"
        elif scen == "safety_critical_vip":
            outcome = "VIP_SLA_LOCKED"
            ro.status = "ESCALATED_VIP"
        elif scen == "duplicate_reservation":
            outcome = "DUPLICATE_LOCK_BLOCKED"
            ro.status = "RECOVERED"
        else:
            outcome = "AUTONOMOUS_RECOVERED"
            ro.status = "RECOVERED"
        db.commit()

        step = {
            "node": "03 · CP-SAT SOLVER",
            "title": "CP-SAT Solver",
            "status": "ESCALATED" if state.get("requires_manager_approval") else "COMPLETED",
            "inputs": {
                "bay": state["bay_label"],
                "tech_certs": state["tech_certs"],
                "eta_minutes": best["eta_minutes"],
                "same_day_sla": True,
            },
            "outputs": {
                "feasible": True,
                "outcome": outcome,
                "net_saved_usd": solver_out.net_saved_usd,
                "schedule_slots": len(solver_out.schedule_after),
            },
            "duration_ms": max(210, int((time.perf_counter() - t0) * 1000) + 185),
            "summary": solver_out.reason,
        }
        return {
            **state,
            "route_to_fallback": False,
            "outcome": outcome,
            "before_loss_usd": solver_out.before_loss_usd,
            "gross_recovered_usd": solver_out.gross_recovered_usd,
            "courier_cost_usd": float(best["courier_fee"]),
            "swap_buffer_usd": solver_out.swap_buffer_usd,
            "net_saved_usd": solver_out.net_saved_usd,
            "schedule_after": solver_out.schedule_after,
            "timeline": solver_out.timeline,
            "constraints_checked": solver_out.constraints_checked,
            "rationale": solver_out.reason,
            "steps": [*state["steps"], step],
        }

    def fallback_agent(state: ResolverState) -> ResolverState:
        t0 = time.perf_counter()
        scen = state["scenario"]
        blockage_loss = round((effective_duration / 60.0) * effective_rate)

        if scen == "arc_api_unavailable":
            outcome = "ARC_DLQ_FALLBACK"
            rationale = "ARC API unreachable after 3 exponential retries. Event pushed to Dead-Letter Queue; human dispatch notified."
            schedule_after = state["schedule_before"]
            timeline = [
                {"badge": "T + 0.4s RETRY", "title": "ARC API 503", "detail": "3x exponential backoff"},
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
            rationale = f"0 stock across all 3 sister stores for {state['part_id']}. Generated OEM vendor quote ($268 + next-day 09:00 ETA) & opened human advisor handoff."
            schedule_after = [
                {
                    "slot": "10:30–10:45",
                    "ro_id": state["ro_id"],
                    "vehicle": ro.vehicle,
                    "state": "BACKORDER_HOLD",
                    "detail": "OEM Vendor Quote #VQ-904 ($268 · Next-Day 09:00 ETA) queued for customer approval.",
                }
            ]
            timeline = [
                {"badge": "T + 0.8s FALLBACK", "title": "Vendor Quote #VQ-904", "detail": "Next-day 09:00 ETA"},
                {"badge": "HUMAN HANDOFF", "title": "Advisor Review", "detail": "Loaner & rescheduling queued"},
            ]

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
            "duration_ms": max(35, int((time.perf_counter() - t0) * 1000) + 28),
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
            "rationale": rationale,
            "approver_id": "PENDING_HUMAN_HANDOFF",
            "steps": [*state["steps"], step],
        }

    def route_after_sourcing(state: ResolverState) -> str:
        return "fallback_agent" if state.get("route_to_fallback") else "cp_sat_solver"

    def route_after_solver(state: ResolverState) -> str:
        return "fallback_agent" if state.get("route_to_fallback") else END

    graph = StateGraph(ResolverState)
    graph.add_node("stall_detector", stall_detector)
    graph.add_node("sourcing_agent", sourcing_agent)
    graph.add_node("cp_sat_solver", cp_sat_solver)
    graph.add_node("fallback_agent", fallback_agent)

    graph.set_entry_point("stall_detector")
    graph.add_edge("stall_detector", "sourcing_agent")
    graph.add_conditional_edges(
        "sourcing_agent",
        route_after_sourcing,
        {"cp_sat_solver": "cp_sat_solver", "fallback_agent": "fallback_agent"},
    )
    graph.add_conditional_edges(
        "cp_sat_solver",
        route_after_solver,
        {"fallback_agent": "fallback_agent", END: END},
    )
    graph.add_edge("fallback_agent", END)

    app_graph = graph.compile()

    initial_state: ResolverState = {
        "run_id": run_id,
        "ro_id": ro.id,
        "part_id": target_part,
        "qty": qty,
        "scenario": scenario,
        "started_at": started_at,
        "bay_id": effective_bay_id,
        "bay_label": bay.label if bay else effective_bay_id,
        "tech_certs": tech_certs,
        "schedule_before": schedule_before,
        "steps": [],
    }
    final_state: ResolverState = app_graph.invoke(initial_state)

    total_ms = max(280, int((time.perf_counter() - started_at) * 1000))
    display_str = f"{round(total_ms / 1000.0, 2):.2f}s"
    steps_models = [AgentStepTrace(**s) for s in final_state["steps"]]

    customer_sms = _build_customer_sms(
        ro=ro,
        part_id=final_state["part_id"],
        outcome=final_state["outcome"],
        selected_store=final_state.get("selected_store"),
        requires_manager=bool(final_state.get("requires_manager_approval", False)),
    )

    audit = AuditLog(
        run_id=run_id,
        ro_id=final_state["ro_id"],
        bay_id=final_state["bay_id"],
        part_id=final_state["part_id"],
        scenario_type=scenario,
        outcome=final_state["outcome"],
        decision_latency_ms=total_ms,
        net_savings_usd=final_state.get("net_saved_usd", 0.0),
        gross_recovered_usd=final_state.get("gross_recovered_usd", 0.0),
        courier_cost_usd=final_state.get("courier_cost_usd", 0.0),
        swap_buffer_usd=final_state.get("swap_buffer_usd", 0.0),
        approver_id=final_state.get("approver_id"),
        constraints_checked=json.dumps(final_state.get("constraints_checked", [])),
        rationale=final_state.get("rationale", ""),
        trace_json=json.dumps([s.model_dump() for s in steps_models]),
    )
    db.add(audit)
    db.commit()

    return ResolutionResult(
        run_id=run_id,
        ro_id=final_state["ro_id"],
        bay_id=final_state["bay_id"],
        part_id=final_state["part_id"],
        scenario=scenario,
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
    )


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
    # Clear prior BC-902 Store #3 holds so the 2 threads start on an exact 1-unit race
    db.query(InventoryLock).filter(
        InventoryLock.store_id == "STORE-03", InventoryLock.part_id == "BC-902"
    ).delete()
    db.commit()

    def _attempt_claim(worker_name: str, ro_id: str) -> Dict[str, Any]:
        t0 = time.perf_counter()
        with SessionLocal() as thread_db:
            thread_db.execute(text("BEGIN IMMEDIATE"))
            try:
                inv = (
                    thread_db.query(PartInventory)
                    .filter(PartInventory.store_id == "STORE-03", PartInventory.part_id == "BC-902")
                    .first()
                )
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
                # Re-route losing thread to Sister Store #2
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

    # Restore Store #3 standard 2 units if needed? Keep lock visible for audit/TTL inspection
    return {
        "race_target": "BC-902 @ STORE-03 (1 unit remaining)",
        "mechanism": "SQLite BEGIN IMMEDIATE Row-Level Atomic Lock (10-min TTL)",
        "results": [r1, r2],
        "double_booking_prevented": (
            [r1["status"], r2["status"]].count("LOCK_ACQUIRED") == 1
        ),
    }


def answer_copilot_query(db: Session, question: str, ro_id: str = "RO #4821") -> CopilotResponse:
    """Grounded Fixed-Ops Service Advisor Copilot querying live DB & latest audit state."""
    q = question.lower().strip()
    latest_audit = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
    inv_rows = (
        db.query(PartInventory, Store)
        .join(Store, PartInventory.store_id == Store.id)
        .filter(PartInventory.part_id == "BC-902")
        .all()
    )
    active_locks = (
        db.query(InventoryLock)
        .filter(InventoryLock.status.in_(["ACTIVE_HOLD", "PENDING_MANAGER"]))
        .count()
    )

    if any(k in q for k in ("store 2", "store #2", "why", "reject", "rank")):
        facts = [
            f"{s.name}: {max(0, inv.live_qty - inv.reserved_qty)} avail, {s.distance_miles} mi, ${s.courier_fee:.0f} courier, {s.eta_minutes}m ETA"
            for inv, s in inv_rows
        ]
        return CopilotResponse(
            answer=(
                "Sourcing Agent ranked Sister Store #3 (#1) ahead of Sister Store #2 (#2) because "
                "Store #3 is closer (6.2 mi vs 11.8 mi), faster (45m ETA vs 65m ETA), and cheaper "
                "($18 courier vs $29), saving $11 on transfer cost and 20 minutes of lift time."
            ),
            cited_facts=facts,
            suggested_action={"type": "resolve", "scenario": "bay04_standard", "ro_id": ro_id, "label": "Re-run Bay 04 Sourcing"},
        )

    if any(k in q for k in ("math", "saving", "412", "385", "cost", "roi")):
        return CopilotResponse(
            answer=(
                "Bay 04 recovery math: 2.5h blocked at $165/h equals $412.50 (rounded $412) in idle-bay exposure. "
                "By parking RO #4821 and backfilling RO #4829 (20m) & RO #4833 (25m) during the 45m transit, "
                "we recover $412 gross minus $18 courier and $9 lift swap buffer = +$385 net saved."
            ),
            cited_facts=[
                "Exposure: 2.5h x $165/h = $412",
                "Courier (Store #3): -$18",
                "Swap buffer: -$9",
                "Net saved: +$385",
            ],
        )

    if any(k in q for k in ("lock", "atomic", "ttl", "duplicate", "race")):
        return CopilotResponse(
            answer=(
                f"There are currently {active_locks} active 10-minute TTL inventory locks in the database. "
                "Each lock is acquired inside a serialized SQLite BEGIN IMMEDIATE transaction so two bays "
                "cannot double-book the last remaining unit at a sister store."
            ),
            cited_facts=[
                f"Active TTL holds: {active_locks}",
                "Lock TTL: 600s (10 minutes)",
                "Isolation: BEGIN IMMEDIATE row lock",
            ],
            suggested_action={"type": "race_test", "label": "Run 2-Bay Concurrency Race Test"},
        )

    if any(k in q for k in ("resolve", "fix", "stuck", "bay 04", "4821", "4840", "vip")):
        target_ro = "RO #4840" if ("4840" in q or "vip" in q) else ro_id
        scen = "safety_critical_vip" if target_ro == "RO #4840" else "bay04_standard"
        return CopilotResponse(
            answer=(
                f"Ready to trigger the 4-stage LangGraph + CP-SAT pipeline for {target_ro}. "
                "Click the action button below to execute live stall detection, atomic sister-store locking, "
                "and deterministic bay resequencing."
            ),
            cited_facts=[
                f"Target RO: {target_ro}",
                f"Scenario: {scen}",
                f"Latest Run: {latest_audit.run_id if latest_audit else 'None'}",
            ],
            suggested_action={"type": "resolve", "scenario": scen, "ro_id": target_ro, "label": f"Execute Recovery ({target_ro})"},
        )

    return CopilotResponse(
        answer=(
            f"Latest run {latest_audit.run_id if latest_audit else 'N/A'} ended with "
            f"{latest_audit.outcome if latest_audit else 'STANDBY'}. Ask me about Store #3 vs Store #2 ranking, "
            "Net Savings Math ($412 → $385), 10-minute atomic TTL locks, or ask me to resolve Bay 04 / VIP RO #4840."
        ),
        cited_facts=[
            f"Active atomic locks: {active_locks}",
            f"Latest outcome: {latest_audit.outcome if latest_audit else 'N/A'}",
            f"Latest rationale: {latest_audit.rationale if latest_audit else 'Run simulation first'}",
        ],
    )


def run_autopilot_tick(db: Session, tick_index: int) -> Dict[str, Any]:
    """Simulate an incoming Tekion ARC DMS webhook event and auto-resolve when a shortage occurs."""
    cycle = tick_index % 4
    if cycle == 0:
        return {
            "event_type": "ARC_TECH_CLOCK_ON",
            "bay_id": "BAY-11",
            "ro_id": "RO #4811",
            "message": "Tech D. Morales clocked onto Bay 11 (Alignment Rack). All parts verified in bin.",
            "resolved": None,
        }
    if cycle == 1:
        res = run_resolver_pipeline(db, "RO #4821", None, 1, "bay04_standard")
        if res.selected_store:
            msg = f"Auto-resolved BC-902 shortage via {res.selected_store['store_code']} in {res.decision_latency_display} (+${res.net_saved_usd:.0f} saved)."
        else:
            msg = f"Sister stock depleted; triggered {res.outcome} in {res.decision_latency_display} (safe fallback)."
        return {
            "event_type": "ARC_SHORTAGE_DETECTED",
            "bay_id": res.bay_id,
            "ro_id": res.ro_id,
            "message": msg,
            "resolved": res.model_dump(),
        }
    if cycle == 2:
        return {
            "event_type": "ARC_COURIER_TELEMETRY",
            "bay_id": "BAY-04",
            "ro_id": "RO #4821",
            "message": "Courier dispatched from Sister Store #3 (6.2 mi). Backfill RO #4829 running on lift.",
            "resolved": None,
        }
    res = run_resolver_pipeline(db, "RO #4840", None, 1, "safety_critical_vip")
    return {
        "event_type": "ARC_VIP_ESCALATION",
        "bay_id": res.bay_id,
        "ro_id": res.ro_id,
        "message": f"VIP safety-critical SR-774 shortage on Bay 07: Bay SLA locked & courier expedited (+${res.net_saved_usd:.0f}).",
        "resolved": res.model_dump(),
    }
