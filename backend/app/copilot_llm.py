from __future__ import annotations

import json
import operator
import os
import re
import threading
from typing import Annotated, Any, Callable, Dict, List, Optional, Tuple, TypedDict

import httpx
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from sqlalchemy.orm import Session

from .database import (
    AuditLog,
    DeadLetterEvent,
    InventoryLock,
    PartInventory,
    RepairOrder,
    ServiceBay,
    Store,
    Technician,
)
from .models import CopilotResponse
from .solver import JobCandidate, SpilloverBayOption, solve_bay_schedule

_SHIFT_BASE_MINUTES = 10 * 60 + 30  # 10:30
_SHIFT_END_MINUTES = 17 * 60  # 17:00
_COPILOT_LOCK = threading.Lock()
_COPILOT_CHECKPOINTER = MemorySaver()


class CopilotGraphState(TypedDict, total=False):
    messages: Annotated[List[Dict[str, str]], operator.add]
    ro_id: str
    question: str
    answer: str
    cited_facts: List[str]
    suggested_action: Optional[Dict[str, Any]]
    mode: str
    tools_invoked: List[str]
    last_reschedule: Optional[Dict[str, Any]]
    last_intent: Optional[str]
    last_part_id: Optional[str]
    last_bay_id: Optional[str]
    last_ro_id: Optional[str]


def _normalize_bay_id(identifier: Optional[str]) -> Optional[str]:
    if not identifier:
        return None
    m = re.search(r"bay[\s\-_#]*(\d{1,2})", identifier, re.IGNORECASE)
    if m:
        return f"BAY-{int(m.group(1)):02d}"
    return None


def _normalize_ro_id(identifier: Optional[str]) -> Optional[str]:
    if not identifier:
        return None
    m = re.search(r"(?:ro\s*#?\s*|#)(\d{3,6})", identifier, re.IGNORECASE)
    if m:
        return f"RO #{m.group(1)}"
    stripped = identifier.strip()
    if stripped.isdigit():
        return f"RO #{stripped}"
    return None


def _parse_time_to_minutes(time_str: Optional[str]) -> Optional[int]:
    """Parse strings like '13:00', '1 PM', '1:30 PM', '9:45 am' into minutes since midnight."""
    if not time_str:
        return None
    cleaned = time_str.strip().lower()
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", cleaned)
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    meridiem = m.group(3)
    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0
    elif meridiem is None and 1 <= hour <= 7:
        # Dealership daytime shift context: bare '1'..'7' implies afternoon PM hours
        hour += 12
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour * 60 + minute


def _format_minutes(total_minutes: int) -> str:
    clamped = max(0, min(23 * 60 + 59, total_minutes))
    return f"{clamped // 60:02d}:{clamped % 60:02d}"


def _shift_schedule_slots(schedule: List[Dict[str, Any]], offset_minutes: int) -> List[Dict[str, Any]]:
    """Shift solver 'HH:MM–HH:MM' slot strings by offset_minutes when anchoring at a later from_time."""
    if offset_minutes <= 0:
        return schedule
    shifted: List[Dict[str, Any]] = []
    for entry in schedule:
        item = dict(entry)
        slot = str(item.get("slot", ""))
        m = re.match(r"^(\d{2}):(\d{2})[–-](\d{2}):(\d{2})$", slot)
        if m:
            s_min = int(m.group(1)) * 60 + int(m.group(2)) + offset_minutes
            e_min = int(m.group(3)) * 60 + int(m.group(4)) + offset_minutes
            item["slot"] = f"{_format_minutes(s_min)}–{_format_minutes(e_min)}"
        shifted.append(item)
    return shifted


def _match_technician(db: Session, query: Optional[str]) -> Optional[Technician]:
    if not query:
        return None
    q = query.strip().lower()
    techs = db.query(Technician).all()
    for t in techs:
        if t.id.lower() == q or t.name.lower() == q:
            return t
    for t in techs:
        last_name = t.name.split()[-1].lower()
        if q in t.name.lower() or last_name == q:
            return t
    return None


def _resolve_bay_and_ro(
    db: Session,
    bay_identifier: Optional[str] = None,
    ro_identifier: Optional[str] = None,
) -> Tuple[Optional[ServiceBay], Optional[RepairOrder]]:
    ro: Optional[RepairOrder] = None
    bay: Optional[ServiceBay] = None

    if ro_identifier:
        norm_ro = _normalize_ro_id(ro_identifier) or ro_identifier.strip()
        ro = db.query(RepairOrder).filter(RepairOrder.id == norm_ro).first()
        if not ro:
            ro = db.query(RepairOrder).filter(RepairOrder.id == ro_identifier.strip()).first()

    if bay_identifier:
        norm_bay = _normalize_bay_id(bay_identifier) or bay_identifier.strip().upper()
        bay = db.query(ServiceBay).filter(ServiceBay.id == norm_bay).first()
        if not bay:
            bay = db.query(ServiceBay).filter(ServiceBay.label.ilike(bay_identifier.strip())).first()
        if not bay and not ro:
            # Allow passing an RO id into get_bay_state(identifier)
            norm_ro_from_id = _normalize_ro_id(bay_identifier) or bay_identifier.strip()
            ro = db.query(RepairOrder).filter(RepairOrder.id == norm_ro_from_id).first()

    if ro and not bay:
        bay = db.query(ServiceBay).filter(ServiceBay.id == ro.bay_id).first()
    if bay and not ro and bay.current_ro_id:
        ro = db.query(RepairOrder).filter(RepairOrder.id == bay.current_ro_id).first()

    return bay, ro


def _build_tools(db: Session, tools_invoked: List[str], action_holder: Dict[str, Any]) -> Dict[str, Callable[..., Any]]:
    """Create live SQLite-backed tools for both LLM tool-calling and offline retrieval."""

    def _get_store_inventory_impl(part_id: str, tool_label: str) -> Dict[str, Any]:
        tools_invoked.append(f"{tool_label}('{part_id}')")
        rows = (
            db.query(PartInventory, Store)
            .join(Store, PartInventory.store_id == Store.id)
            .filter(PartInventory.part_id == part_id)
            .order_by(Store.eta_minutes)
            .all()
        )
        return {
            "part_id": part_id,
            "stores": [
                {
                    "store_id": s.id,
                    "store_name": s.name,
                    "store_code": s.code,
                    "distance_miles": s.distance_miles,
                    "courier_fee": s.courier_fee,
                    "eta_minutes": s.eta_minutes,
                    "cached_qty": inv.cached_qty,
                    "live_qty": inv.live_qty,
                    "reserved_qty": inv.reserved_qty,
                    "available_qty": max(0, inv.live_qty - inv.reserved_qty),
                }
                for inv, s in rows
            ],
        }

    def get_store_inventory(part_id: str = "BC-902") -> Dict[str, Any]:
        return _get_store_inventory_impl(part_id, "get_store_inventory")

    def query_network_inventory(part_id: str = "BC-902") -> Dict[str, Any]:
        return _get_store_inventory_impl(part_id, "query_network_inventory")

    def _get_bay_state_impl(identifier: str, tool_label: str) -> Dict[str, Any]:
        tools_invoked.append(f"{tool_label}('{identifier}')")
        bay, ro = _resolve_bay_and_ro(db, bay_identifier=identifier, ro_identifier=identifier)
        all_bays = db.query(ServiceBay).order_by(ServiceBay.bay_number).all()
        techs = {t.id: t for t in db.query(Technician).all()}
        assigned_tech = techs.get(bay.assigned_tech_id) if bay and bay.assigned_tech_id else None
        stalled_bays = [b.label for b in all_bays if b.status == "STALLED"]
        return {
            "repair_order": {
                "id": ro.id,
                "bay_id": ro.bay_id,
                "vehicle": ro.vehicle,
                "required_part_id": ro.required_part_id,
                "required_cert": ro.required_cert,
                "duration_minutes": ro.duration_minutes,
                "scheduled_window": ro.scheduled_window,
                "labour_rate": ro.labour_rate,
                "priority": ro.priority,
                "same_day_sla": ro.same_day_sla,
                "status": ro.status,
            }
            if ro
            else None,
            "bay": {
                "id": bay.id,
                "label": bay.label,
                "status": bay.status,
                "lift_type": bay.lift_type,
                "assigned_tech_id": bay.assigned_tech_id,
                "current_ro_id": bay.current_ro_id,
            }
            if bay
            else None,
            "assigned_tech": {
                "id": assigned_tech.id,
                "name": assigned_tech.name,
                "certifications": [c.strip() for c in assigned_tech.certifications.split(",") if c.strip()],
                "hourly_rate": assigned_tech.hourly_rate,
            }
            if assigned_tech
            else None,
            "stalled_bays": stalled_bays,
            "active_floor_summary": {
                "total_bays": len(all_bays),
                "active_bays": sum(1 for b in all_bays if b.status == "ACTIVE"),
                "stalled_bays_count": len(stalled_bays),
                "stalled_bay_ids": [b.id for b in all_bays if b.status == "STALLED"],
                "recovered_bays_count": sum(1 for b in all_bays if b.status == "RECOVERED"),
                "locked_vip_bays_count": sum(1 for b in all_bays if b.status == "LOCKED_VIP"),
                "technicians": [
                    {
                        "id": t.id,
                        "name": t.name,
                        "certifications": [c.strip() for c in t.certifications.split(",") if c.strip()],
                    }
                    for t in techs.values()
                ],
            },
        }

    def get_bay_state(identifier: str = "RO #4821") -> Dict[str, Any]:
        return _get_bay_state_impl(identifier, "get_bay_state")

    def inspect_bay_and_ro(identifier: str = "RO #4821") -> Dict[str, Any]:
        return _get_bay_state_impl(identifier, "inspect_bay_and_ro")

    def get_active_locks_and_dlq() -> Dict[str, Any]:
        tools_invoked.append("get_active_locks_and_dlq()")
        locks = (
            db.query(InventoryLock)
            .filter(InventoryLock.status.in_(["ACTIVE_HOLD", "PENDING_MANAGER"]))
            .all()
        )
        dlq = db.query(DeadLetterEvent).order_by(DeadLetterEvent.id.desc()).limit(5).all()
        return {
            "active_lock_count": len(locks),
            "pending_manager_count": sum(1 for lk in locks if lk.status == "PENDING_MANAGER"),
            "locks": [
                {
                    "id": lk.id,
                    "ro_id": lk.ro_id,
                    "store_id": lk.store_id,
                    "part_id": lk.part_id,
                    "courier_fee": lk.courier_fee,
                    "status": lk.status,
                }
                for lk in locks
            ],
            "dlq_count": db.query(DeadLetterEvent).count(),
            "recent_dlq": [{"id": d.id, "ro_id": d.ro_id, "error": d.error_message} for d in dlq],
        }

    def _get_latest_audit_impl(limit: int, tool_label: str) -> Dict[str, Any]:
        tools_invoked.append(f"{tool_label}({limit})")
        audits = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()
        all_audits = db.query(AuditLog).all()
        return {
            "total_runs": len(all_audits),
            "cumulative_net_saved_usd": round(sum(a.net_savings_usd for a in all_audits), 2),
            "recent_runs": [
                {
                    "run_id": a.run_id,
                    "ro_id": a.ro_id,
                    "bay_id": a.bay_id,
                    "part_id": a.part_id,
                    "scenario": a.scenario_type,
                    "outcome": a.outcome,
                    "gross_usd": a.gross_recovered_usd,
                    "courier_usd": a.courier_cost_usd,
                    "swap_usd": a.swap_buffer_usd,
                    "net_usd": a.net_savings_usd,
                    "latency_ms": a.decision_latency_ms,
                }
                for a in audits
            ],
        }

    def get_latest_audit(limit: int = 5) -> Dict[str, Any]:
        return _get_latest_audit_impl(limit, "get_latest_audit")

    def get_recent_audit_runs(limit: int = 5) -> Dict[str, Any]:
        return _get_latest_audit_impl(limit, "get_recent_audit_runs")

    def trigger_cp_sat_reschedule(
        bay_id: str = "BAY-04",
        ro_id: str = "RO #4821",
        unavailable_tech: Optional[str] = None,
        replacement_tech: Optional[str] = None,
        from_time: Optional[str] = None,
        part_eta_minutes: int = 45,
    ) -> Dict[str, Any]:
        tools_invoked.append(
            "trigger_cp_sat_reschedule("
            f"bay_id='{bay_id}', ro_id='{ro_id}', unavailable_tech={unavailable_tech!r}, "
            f"replacement_tech={replacement_tech!r}, from_time={from_time!r}, part_eta_minutes={part_eta_minutes})"
        )
        bay, ro = _resolve_bay_and_ro(db, bay_identifier=bay_id, ro_identifier=ro_id)
        if not bay or not ro:
            resolved_bay = _normalize_bay_id(bay_id) or bay_id
            resolved_ro = _normalize_ro_id(ro_id) or ro_id
            return {
                "feasible": False,
                "bay_id": resolved_bay,
                "ro_id": resolved_ro,
                "replacement_tech": replacement_tech,
                "tech_certs": [],
                "schedule_after": [],
                "constraints_checked": ["lookup=FAILED (bay or RO missing in SQLite)"],
                "solver_telemetry": {"engine": "OR-Tools CP-SAT", "status": "NOT_FOUND"},
                "net_saved_usd": 0.0,
                "reason": f"Could not resolve bay '{bay_id}' or repair order '{ro_id}' in database.",
            }

        all_techs = db.query(Technician).all()
        techs_by_id = {t.id: t for t in all_techs}
        assigned_tech = techs_by_id.get(bay.assigned_tech_id) if bay.assigned_tech_id else None
        unavail_obj = _match_technician(db, unavailable_tech) if unavailable_tech else None

        extra_constraints: List[str] = []
        force_infeasible = False
        infeasible_reasons: List[str] = []

        if unavailable_tech:
            extra_constraints.append(
                f"unavailable_tech={unavail_obj.name if unavail_obj else unavailable_tech}"
            )

        effective_tech: Optional[Technician] = None
        replacement_name: Optional[str] = None
        if replacement_tech:
            effective_tech = _match_technician(db, replacement_tech)
            if effective_tech:
                replacement_name = effective_tech.name
                tech_certs = [c.strip() for c in effective_tech.certifications.split(",") if c.strip()]
            else:
                replacement_name = replacement_tech
                tech_certs = []
                force_infeasible = True
                infeasible_reasons.append(f"Replacement technician '{replacement_tech}' not found in roster.")
        else:
            if unavail_obj and assigned_tech and unavail_obj.id == assigned_tech.id:
                # Auto-pick an eligible standby technician when only unavailable_tech is given
                standby = next(
                    (
                        t
                        for t in all_techs
                        if t.id != unavail_obj.id
                        and ro.required_cert in [c.strip() for c in t.certifications.split(",")]
                    ),
                    None,
                )
                effective_tech = standby
            else:
                effective_tech = assigned_tech
            replacement_name = effective_tech.name if effective_tech else None
            tech_certs = (
                [c.strip() for c in effective_tech.certifications.split(",") if c.strip()]
                if effective_tech
                else []
            )

        cert_ok = ro.required_cert in tech_certs
        extra_constraints.append(
            f"assigned_tech={replacement_name or 'UNASSIGNED'} certs=[{','.join(tech_certs) or 'NONE'}]"
        )
        extra_constraints.append(
            f"primary_ro_cert={ro.required_cert} check={'PASS' if cert_ok else 'FAIL'}"
        )
        if not cert_ok and not infeasible_reasons:
            force_infeasible = True
            infeasible_reasons.append(
                f"{replacement_name or 'Assigned tech'} lacks required cert {ro.required_cert} "
                f"(holds: {', '.join(tech_certs) or 'none'})."
            )

        parsed_from_min = _parse_time_to_minutes(from_time)
        time_offset = 0
        remaining_window = _SHIFT_END_MINUTES - _SHIFT_BASE_MINUTES
        if from_time is not None:
            if parsed_from_min is not None:
                anchored_start = max(_SHIFT_BASE_MINUTES, parsed_from_min)
                time_offset = anchored_start - _SHIFT_BASE_MINUTES
                remaining_window = max(0, _SHIFT_END_MINUTES - anchored_start)
                extra_constraints.append(
                    f"from_time={_format_minutes(parsed_from_min)} (remaining_shift={remaining_window}m until 17:00)"
                )
                if ro.same_day_sla and (part_eta_minutes + ro.duration_minutes > remaining_window):
                    force_infeasible = True
                    infeasible_reasons.append(
                        f"Window from {_format_minutes(parsed_from_min)} ({remaining_window}m left) cannot fit "
                        f"{part_eta_minutes}m part ETA + {ro.duration_minutes}m repair."
                    )
            else:
                extra_constraints.append(f"from_time={from_time} (unparsed; using shift baseline)")

        # Lookup best sister-store courier fee for the RO's required part
        inv_rows = (
            db.query(PartInventory, Store)
            .join(Store, PartInventory.store_id == Store.id)
            .filter(PartInventory.part_id == ro.required_part_id)
            .order_by(Store.eta_minutes, Store.courier_fee)
            .all()
        )
        local_avail = any(
            s.is_primary and (inv.live_qty - inv.reserved_qty) >= ro.required_qty
            for inv, s in inv_rows
        )
        sister_match = next(
            (
                (inv, s)
                for inv, s in inv_rows
                if not s.is_primary and (inv.live_qty - inv.reserved_qty) >= ro.required_qty
            ),
            None,
        )
        courier_cost = 0.0 if local_avail else (float(sister_match[1].courier_fee) if sister_match else 18.0)

        backfill_rows = (
            db.query(RepairOrder)
            .filter(RepairOrder.bay_id == bay.id, RepairOrder.id != ro.id)
            .all()
        )
        if not backfill_rows:
            backfill_rows = (
                db.query(RepairOrder)
                .filter(RepairOrder.status == "QUEUED", RepairOrder.id != ro.id)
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
                labour_rate=ro.labour_rate,
            )
            for b in backfill_rows
        ]
        stalled_candidate = JobCandidate(
            ro_id=ro.id,
            vehicle=ro.vehicle,
            required_cert=ro.required_cert,
            duration_minutes=ro.duration_minutes,
            part_ready=False,
            priority=ro.priority,
            same_day_sla=ro.same_day_sla,
            labour_rate=ro.labour_rate,
        )

        excluded_tech_ids = {
            t.id for t in (unavail_obj, effective_tech) if t is not None
        }
        other_bays = (
            db.query(ServiceBay)
            .filter(ServiceBay.id != bay.id, ServiceBay.status == "ACTIVE")
            .limit(6)
            .all()
        )
        spillover_bays = [
            SpilloverBayOption(
                bay_id=b.id,
                bay_label=b.label,
                tech_name=techs_by_id[b.assigned_tech_id].name if b.assigned_tech_id in techs_by_id else "Tech",
                tech_certs=[
                    c.strip()
                    for c in techs_by_id[b.assigned_tech_id].certifications.split(",")
                    if c.strip()
                ]
                if b.assigned_tech_id in techs_by_id
                else [],
                slack_minutes=min(60, remaining_window) if remaining_window > 0 else 0,
            )
            for b in other_bays
            if b.assigned_tech_id not in excluded_tech_ids
        ][:4]

        solver_out = solve_bay_schedule(
            stalled_ro=stalled_candidate,
            backfill_jobs=backfill_candidates,
            bay_label=bay.label,
            bay_tech_certs=tech_certs,
            part_eta_minutes=int(part_eta_minutes),
            courier_cost_usd=courier_cost,
            force_infeasible=force_infeasible,
            vip_locked=(ro.priority == "SAFETY_CRITICAL" and not force_infeasible),
            spillover_bays=spillover_bays,
        )

        adjusted_schedule = (
            _shift_schedule_slots(solver_out.schedule_after, time_offset)
            if solver_out.feasible and time_offset > 0
            else solver_out.schedule_after
        )
        combined_constraints = [*extra_constraints, *solver_out.constraints_checked]
        reason = "; ".join(infeasible_reasons) if infeasible_reasons and not solver_out.feasible else solver_out.reason

        action_holder["action"] = {
            "type": "reschedule",
            "bay_id": bay.id,
            "ro_id": ro.id,
            "replacement_tech": replacement_name,
            "from_time": _format_minutes(parsed_from_min) if parsed_from_min is not None else from_time,
            "feasible": solver_out.feasible,
            "schedule_after": adjusted_schedule,
            "net_saved_usd": solver_out.net_saved_usd,
            "label": (
                f"Inspect CP-SAT Reschedule ({bay.label} · {replacement_name or ro.id})"
                if solver_out.feasible
                else f"Review Infeasible Escalation ({bay.label})"
            ),
        }

        return {
            "feasible": solver_out.feasible,
            "bay_id": bay.id,
            "ro_id": ro.id,
            "unavailable_tech": unavail_obj.name if unavail_obj else unavailable_tech,
            "replacement_tech": replacement_name,
            "tech_certs": tech_certs,
            "from_time": _format_minutes(parsed_from_min) if parsed_from_min is not None else from_time,
            "part_eta_minutes": part_eta_minutes,
            "courier_cost_usd": courier_cost,
            "schedule_after": adjusted_schedule,
            "constraints_checked": combined_constraints,
            "solver_telemetry": solver_out.solver_telemetry,
            "gross_recovered_usd": solver_out.gross_recovered_usd,
            "swap_buffer_usd": solver_out.swap_buffer_usd,
            "before_loss_usd": solver_out.before_loss_usd,
            "net_saved_usd": solver_out.net_saved_usd,
            "same_day_preserved": solver_out.same_day_preserved,
            "reason": reason,
        }

    def propose_recovery_action(ro_id: str = "RO #4821", scenario: str = "bay04_standard") -> Dict[str, Any]:
        tools_invoked.append(f"propose_recovery_action('{ro_id}', '{scenario}')")
        if scenario == "race_test":
            action_holder["action"] = {"type": "race_test", "label": "Run 2-Bay Concurrency Race Test"}
        else:
            action_holder["action"] = {
                "type": "resolve",
                "scenario": scenario,
                "ro_id": ro_id,
                "label": f"Execute Recovery ({ro_id})",
            }
        return {"queued_ui_action": action_holder["action"]}

    return {
        "get_bay_state": get_bay_state,
        "get_store_inventory": get_store_inventory,
        "get_latest_audit": get_latest_audit,
        "trigger_cp_sat_reschedule": trigger_cp_sat_reschedule,
        "get_active_locks_and_dlq": get_active_locks_and_dlq,
        "propose_recovery_action": propose_recovery_action,
        # Backwards-compatible aliases
        "inspect_bay_and_ro": inspect_bay_and_ro,
        "query_network_inventory": query_network_inventory,
        "get_recent_audit_runs": get_recent_audit_runs,
    }


TOOL_SCHEMAS = [
    {
        "name": "get_bay_state",
        "description": "Inspect bay and RO state, assigned technician, certifications, stalled bays, and active floor summary.",
        "parameters": {
            "type": "object",
            "properties": {
                "identifier": {"type": "string", "description": "RO ID or Bay ID such as 'RO #4821' or 'BAY-04'"}
            },
            "required": ["identifier"],
        },
    },
    {
        "name": "get_store_inventory",
        "description": "Inspect live, cached, and reserved inventory counts plus courier fee and ETA across all 3 stores.",
        "parameters": {
            "type": "object",
            "properties": {
                "part_id": {"type": "string", "description": "Part SKU identifier such as BC-902, HV-410, or SR-774"}
            },
            "required": ["part_id"],
        },
    },
    {
        "name": "get_latest_audit",
        "description": "Retrieve latest ISO/IEC 42001 audited recovery runs, net savings math, and session cumulative savings.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Number of recent runs to inspect"}
            },
        },
    },
    {
        "name": "trigger_cp_sat_reschedule",
        "description": (
            "Resolve unstructured staffing, technician call-out, or shift-window requests by querying ServiceBay, "
            "RepairOrder, and Technician certifications from SQLite and running the real OR-Tools CP-SAT scheduler."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "bay_id": {"type": "string", "description": "Target bay ID such as 'BAY-04' or 'BAY-07'"},
                "ro_id": {"type": "string", "description": "Target repair order ID such as 'RO #4821'"},
                "unavailable_tech": {"type": "string", "description": "Name of unavailable or sick technician, e.g. 'M. Vance'"},
                "replacement_tech": {"type": "string", "description": "Name of replacement technician, e.g. 'R. Patel'"},
                "from_time": {"type": "string", "description": "Start time window such as '13:00' or '1 PM'"},
                "part_eta_minutes": {"type": "integer", "description": "Inbound part ETA in minutes (default 45)"},
            },
            "required": ["bay_id", "ro_id"],
        },
    },
    {
        "name": "get_active_locks_and_dlq",
        "description": "Get active 10-min TTL inventory locks, pending manager approvals (> $75), and Dead-Letter Queue API alerts.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "propose_recovery_action",
        "description": "Attach a one-click UI action button for the advisor to execute a recovery scenario or concurrency race test.",
        "parameters": {
            "type": "object",
            "properties": {
                "ro_id": {"type": "string", "description": "Target RO ID, e.g. 'RO #4821' or 'RO #4840'"},
                "scenario": {
                    "type": "string",
                    "description": "Scenario key: bay04_standard, safety_critical_vip, no_stock_sisters, transfer_above_75, or race_test",
                },
            },
            "required": ["ro_id", "scenario"],
        },
    },
    # Backwards-compatible schema aliases
    {
        "name": "query_network_inventory",
        "description": "Alias for get_store_inventory: query live, cached, and reserved inventory across all 3 stores.",
        "parameters": {
            "type": "object",
            "properties": {
                "part_id": {"type": "string", "description": "Part SKU identifier such as BC-902, HV-410, or SR-774"}
            },
            "required": ["part_id"],
        },
    },
    {
        "name": "inspect_bay_and_ro",
        "description": "Alias for get_bay_state: inspect a repair order or bay and list currently stalled bays.",
        "parameters": {
            "type": "object",
            "properties": {
                "identifier": {"type": "string", "description": "RO ID or Bay ID"}
            },
            "required": ["identifier"],
        },
    },
    {
        "name": "get_recent_audit_runs",
        "description": "Alias for get_latest_audit: retrieve recent ISO/IEC 42001 audited recovery runs.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Number of recent runs to inspect"}
            },
        },
    },
]

SYSTEM_PROMPT = (
    "You are the Fixed-Ops Service Advisor Copilot for an automotive dealership network. "
    "Always inspect live database state with your tools (get_bay_state, get_store_inventory, get_latest_audit, "
    "get_active_locks_and_dlq) before quoting numbers, store availability, lock counts, or savings math. "
    "When the user asks to re-solve, reschedule, or handle a technician call-out/replacement or time shift, "
    "translate the request into structured parameters and call trigger_cp_sat_reschedule(...), then summarize "
    "the verified OR-Tools CP-SAT feasibility, technician certifications, schedule slots, and net savings. "
    "Use conversation history for multi-turn follow-ups and keep answers concise, factual, and grounded in tool output."
)


def _run_openai_tool_loop(
    question: str,
    ro_id: str,
    tools: Dict[str, Callable[..., Any]],
    history: List[Dict[str, str]],
) -> Optional[str]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
    from langchain_openai import ChatOpenAI

    model_name = os.getenv("COPILOT_OPENAI_MODEL", "gpt-4o-mini")
    llm = ChatOpenAI(model=model_name, api_key=api_key, temperature=0.1, timeout=12)
    openai_tools = [{"type": "function", "function": s} for s in TOOL_SCHEMAS]
    bound = llm.bind_tools(openai_tools)

    messages: List[Any] = [SystemMessage(content=SYSTEM_PROMPT)]
    for turn in history[-8:]:
        if turn.get("role") == "assistant":
            messages.append(AIMessage(content=turn.get("content", "")))
        elif turn.get("role") == "user":
            messages.append(HumanMessage(content=turn.get("content", "")))
    messages.append(HumanMessage(content=f"Active RO context: {ro_id}. User question: {question}"))

    for _ in range(5):
        ai_msg = bound.invoke(messages)
        messages.append(ai_msg)
        if not getattr(ai_msg, "tool_calls", None):
            return str(ai_msg.content)
        for tc in ai_msg.tool_calls:
            fn = tools.get(tc["name"])
            result = fn(**(tc.get("args") or {})) if fn else {"error": f"Unknown tool {tc['name']}"}
            messages.append(ToolMessage(content=json.dumps(result), tool_call_id=tc["id"]))
    return None


def _run_anthropic_tool_loop(
    question: str,
    ro_id: str,
    tools: Dict[str, Callable[..., Any]],
    history: List[Dict[str, str]],
) -> Optional[str]:
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        return None
    import anthropic

    client = anthropic.Anthropic(api_key=api_key, timeout=12.0)
    anth_tools = [
        {
            "name": s["name"],
            "description": s["description"],
            "input_schema": s["parameters"],
        }
        for s in TOOL_SCHEMAS
    ]
    messages: List[Dict[str, Any]] = []
    for turn in history[-8:]:
        role = turn.get("role")
        if role in ("user", "assistant"):
            messages.append({"role": role, "content": turn.get("content", "")})
    messages.append({"role": "user", "content": f"Active RO context: {ro_id}. User question: {question}"})

    model_name = os.getenv("COPILOT_ANTHROPIC_MODEL", "claude-3-5-haiku-latest")
    for _ in range(5):
        resp = client.messages.create(
            model=model_name,
            max_tokens=512,
            system=SYSTEM_PROMPT,
            tools=anth_tools,
            messages=messages,
        )
        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        if not tool_uses:
            text_parts = [b.text for b in resp.content if b.type == "text"]
            return "\n".join(text_parts).strip() or None
        messages.append({"role": "assistant", "content": resp.content})
        tool_results = []
        for tu in tool_uses:
            fn = tools.get(tu.name)
            result = fn(**(tu.input or {})) if fn else {"error": f"Unknown tool {tu.name}"}
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": json.dumps(result),
                }
            )
        messages.append({"role": "user", "content": tool_results})
    return None


def _run_gemini_tool_loop(
    question: str,
    ro_id: str,
    tools: Dict[str, Callable[..., Any]],
    history: List[Dict[str, str]],
) -> Optional[str]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model_name = os.getenv("COPILOT_GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
    contents: List[Dict[str, Any]] = []
    for turn in history[-8:]:
        role = "model" if turn.get("role") == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": turn.get("content", "")}]})
    contents.append(
        {"role": "user", "parts": [{"text": f"Active RO context: {ro_id}. User question: {question}"}]}
    )
    payload_base = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "tools": [{"functionDeclarations": TOOL_SCHEMAS}],
    }
    for _ in range(5):
        resp = httpx.post(
            url,
            params={"key": api_key},
            json={**payload_base, "contents": contents},
            timeout=12.0,
        )
        resp.raise_for_status()
        data = resp.json()
        cand = (data.get("candidates") or [{}])[0]
        parts = (cand.get("content") or {}).get("parts") or []
        fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]
        if not fn_calls:
            texts = [p.get("text", "") for p in parts if "text" in p]
            return "\n".join(texts).strip() or None
        contents.append({"role": "model", "parts": parts})
        fn_responses = []
        for fc in fn_calls:
            fn = tools.get(fc["name"])
            result = fn(**(fc.get("args") or {})) if fn else {"error": f"Unknown tool {fc['name']}"}
            fn_responses.append(
                {
                    "functionResponse": {
                        "name": fc["name"],
                        "response": result,
                    }
                }
            )
        contents.append({"role": "user", "parts": fn_responses})
    return None


def _extract_reschedule_constraints(
    db: Session,
    question: str,
    default_ro_id: str,
    prior_reschedule: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Extract structured CP-SAT staffing/window constraints from unstructured advisor text."""
    q = question.lower()
    staffing_triggers = (
        "sick",
        "unavailable",
        "called in",
        "called out",
        "absent",
        "pto",
        "re-solve",
        "reschedule",
        "re-schedule",
        "reassign",
        "re-assign",
        "replace",
        "substitute",
        "take over",
        "cover ",
        "cp-sat",
        "cpsat",
    )

    techs = db.query(Technician).all()
    matched_techs: List[Tuple[int, Technician]] = []
    for t in techs:
        full_pat = re.escape(t.name.lower())
        last_name = t.name.split()[-1].lower()
        m_full = re.search(rf"\b{full_pat}", q)
        m_last = re.search(rf"\b{re.escape(last_name)}\b", q)
        hit = m_full or m_last
        if hit:
            matched_techs.append((hit.start(), t))
    matched_techs.sort(key=lambda item: item[0])

    # Extract time mention such as '1 PM', '13:00', '2:30 pm'
    time_match = re.search(
        r"(?:\b(?:at|from|after|starting|by|until|to)\s+)?\b(\d{1,2}(?::\d{2})?\s*(?:am|pm)|\d{1,2}:\d{2})\b",
        q,
    )
    from_time_raw = time_match.group(1) if time_match else None
    parsed_time = _parse_time_to_minutes(from_time_raw)
    from_time = _format_minutes(parsed_time) if parsed_time is not None else None

    is_followup_tweak = bool(
        prior_reschedule
        and (matched_techs or from_time)
        and any(k in q for k in ("instead", "what if", "push", "move", "try", "switch", "change", "delay"))
    )
    has_tech_assignment = bool(
        matched_techs and (from_time or any(k in q for k in ("with ", "assign ", "use ", "bay")))
    )
    if not (any(t in q for t in staffing_triggers) or is_followup_tweak or has_tech_assignment):
        return None

    bay_id = _normalize_bay_id(question)
    ro_id = _normalize_ro_id(question)
    if not bay_id and ro_id:
        _, ro_obj = _resolve_bay_and_ro(db, ro_identifier=ro_id)
        if ro_obj:
            bay_id = ro_obj.bay_id
    if not ro_id and bay_id:
        bay_obj, _ = _resolve_bay_and_ro(db, bay_identifier=bay_id)
        if bay_obj and bay_obj.current_ro_id:
            ro_id = bay_obj.current_ro_id

    if is_followup_tweak and prior_reschedule:
        bay_id = bay_id or prior_reschedule.get("bay_id")
        ro_id = ro_id or prior_reschedule.get("ro_id")

    if not ro_id:
        ro_id = default_ro_id
    if not bay_id:
        _, ro_obj = _resolve_bay_and_ro(db, ro_identifier=ro_id)
        bay_id = ro_obj.bay_id if ro_obj else "BAY-04"

    unavailable_tech: Optional[str] = None
    replacement_tech: Optional[str] = None

    if len(matched_techs) >= 2:
        # Check explicit 'with <tech>' / 'assign <tech>' clue first
        with_match = re.search(r"\b(?:with|assign|use|to)\s+([a-z.\s]{2,25})", q)
        second_is_replacement = True
        if with_match:
            tail = with_match.group(1)
            first_last = matched_techs[0][1].name.split()[-1].lower()
            second_last = matched_techs[1][1].name.split()[-1].lower()
            if first_last in tail and second_last not in tail:
                second_is_replacement = False
        if second_is_replacement:
            unavailable_tech = matched_techs[0][1].name
            replacement_tech = matched_techs[1][1].name
        else:
            unavailable_tech = matched_techs[1][1].name
            replacement_tech = matched_techs[0][1].name
    elif len(matched_techs) == 1:
        pos, tech_obj = matched_techs[0]
        prefix = q[max(0, pos - 18) : pos]
        suffix = q[pos : min(len(q), pos + 32)]
        if any(k in suffix for k in ("sick", "unavailable", "out", "absent", "called", "pto")) or "without" in prefix:
            unavailable_tech = tech_obj.name
        else:
            replacement_tech = tech_obj.name

    if is_followup_tweak and prior_reschedule:
        if not matched_techs:
            unavailable_tech = prior_reschedule.get("unavailable_tech")
            replacement_tech = prior_reschedule.get("replacement_tech")
        elif not unavailable_tech:
            unavailable_tech = prior_reschedule.get("unavailable_tech")
        if not from_time:
            from_time = prior_reschedule.get("from_time")

    eta_match = re.search(r"(?:eta\s*(?:of\s*)?|in\s+)(\d{1,3})\s*(?:m|min|mins|minutes)\b", q)
    part_eta = int(eta_match.group(1)) if eta_match else 45

    return {
        "bay_id": bay_id,
        "ro_id": ro_id,
        "unavailable_tech": unavailable_tech,
        "replacement_tech": replacement_tech,
        "from_time": from_time,
        "part_eta_minutes": part_eta,
    }


def _format_reschedule_response(res: Dict[str, Any]) -> Tuple[str, List[str]]:
    slot_summary = ", ".join(
        f"{s['slot']} {s['ro_id']} ({s['state']})" for s in (res.get("schedule_after") or [])
    )
    certs_str = ", ".join(res.get("tech_certs") or []) or "NONE"
    engine = (res.get("solver_telemetry") or {}).get("engine", "OR-Tools CP-SAT")
    status = (res.get("solver_telemetry") or {}).get("status", "UNKNOWN")
    window_note = f" from {res['from_time']}" if res.get("from_time") else ""
    unavail_note = f" (replacing {res['unavailable_tech']})" if res.get("unavailable_tech") else ""
    tech_label = res.get("replacement_tech") or "assigned tech"

    if res.get("feasible"):
        answer = (
            f"CP-SAT re-solve FEASIBLE for {res['bay_id']} ({res['ro_id']}){window_note} with {tech_label}{unavail_note} "
            f"[certs: {certs_str}]. {res['reason']} "
            f"Net recovered: +${res['net_saved_usd']:.0f} (gross ${res['gross_recovered_usd']:.0f} - "
            f"${res['courier_cost_usd']:.0f} courier - ${res['swap_buffer_usd']:.0f} swap buffer). "
            f"Schedule: {slot_summary}."
        )
    else:
        answer = (
            f"CP-SAT re-solve INFEASIBLE for {res['bay_id']} ({res['ro_id']}){window_note} with {tech_label}{unavail_note} "
            f"[certs: {certs_str}]. {res['reason']}"
        )

    facts = [
        f"Solver: {engine} ({status})",
        f"Bay/RO: {res['bay_id']} · {res['ro_id']}",
        f"Tech: {tech_label} ({certs_str})",
        f"Net saved: {'+$' + format(res['net_saved_usd'], '.0f') if res.get('feasible') else '$0 (Preserved)'}",
    ]
    if res.get("from_time"):
        facts.append(f"Window start: {res['from_time']}")
    return answer, facts


def _run_offline_grounded(
    db: Session,
    question: str,
    ro_id: str,
    tools: Dict[str, Callable[..., Any]],
    action_holder: Dict[str, Any],
    prior_state: CopilotGraphState,
) -> Dict[str, Any]:
    q = question.lower().strip()
    prior_messages = prior_state.get("messages") or []
    prior_reschedule = prior_state.get("last_reschedule")
    prior_intent = prior_state.get("last_intent")

    # 1. NL-to-CP-SAT structured constraint resolution
    constraints = _extract_reschedule_constraints(db, question, ro_id, prior_reschedule)
    if constraints:
        res = tools["trigger_cp_sat_reschedule"](**constraints)
        answer, facts = _format_reschedule_response(res)
        return {
            "answer": answer,
            "cited_facts": facts,
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_reschedule": res,
            "last_intent": "cp_sat_reschedule",
            "last_bay_id": res.get("bay_id"),
            "last_ro_id": res.get("ro_id"),
        }

    # 2. Multi-turn follow-up referencing a prior CP-SAT reschedule turn in MemorySaver
    followup_reschedule_keys = (
        "cert",
        "schedule",
        "slot",
        "timeline",
        "constraint",
        "telemetry",
        "solver",
        "why",
        "explain",
        "detail",
        "that",
        "him",
        "her",
        "prior",
        "previous",
        "earlier",
        "last",
        "spillover",
        "summary",
    )
    if (
        prior_reschedule
        and len(prior_messages) >= 2
        and any(k in q for k in followup_reschedule_keys)
        and not any(k in q for k in ("store 2", "store #2", "store 3", "store #3", "dlq", "hv-410", "lock", "ttl"))
    ):
        bay_state = tools["get_bay_state"](prior_reschedule.get("bay_id") or ro_id)
        certs_str = ", ".join(prior_reschedule.get("tech_certs") or []) or "NONE"
        constraints_str = "; ".join(prior_reschedule.get("constraints_checked") or [])
        slots_str = ", ".join(
            f"{s['slot']} {s['ro_id']} ({s['state']})"
            for s in (prior_reschedule.get("schedule_after") or [])
        )
        turn_count = len([m for m in prior_messages if m.get("role") == "user"]) + 1
        answer = (
            f"From our earlier {prior_reschedule['bay_id']} ({prior_reschedule['ro_id']}) CP-SAT re-solve "
            f"(turn {turn_count} on this thread): {prior_reschedule.get('replacement_tech') or 'assigned tech'} "
            f"holds [{certs_str}], verified {'FEASIBLE' if prior_reschedule.get('feasible') else 'INFEASIBLE'} "
            f"with +${prior_reschedule.get('net_saved_usd', 0):.0f} net saved. "
            f"Schedule: {slots_str}. Constraints checked: {constraints_str}."
        )
        return {
            "answer": answer,
            "cited_facts": [
                f"Thread turn: {turn_count}",
                f"Tech certs: {certs_str}",
                f"Constraints verified: {len(prior_reschedule.get('constraints_checked') or [])}",
                f"Live bay status: {(bay_state.get('bay') or {}).get('status', 'UNKNOWN')}",
            ],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "cp_sat_reschedule_followup",
        }

    audit_data = tools["get_latest_audit"](5)
    lock_data = tools["get_active_locks_and_dlq"]()
    recent = audit_data["recent_runs"]
    latest = recent[0] if recent else None
    active_part = (
        "HV-410"
        if "hv-410" in q
        else (
            "SR-774"
            if ("sr-774" in q or "4840" in q or "vip" in q)
            else (prior_state.get("last_part_id") or (latest["part_id"] if latest else "BC-902"))
        )
    )

    if any(k in q for k in ("store 2", "store #2", "store 3", "store #3", "why", "reject", "rank", "sourcing")):
        inv_data = tools["get_store_inventory"](active_part)
        facts = [
            f"{s['store_name']}: {s['available_qty']} avail, {s['distance_miles']} mi, ${s['courier_fee']:.0f} courier, {s['eta_minutes']}m ETA"
            for s in inv_data["stores"]
        ]
        sisters = [s for s in inv_data["stores"] if s["store_id"] != "STORE-01"]
        if len(sisters) >= 2:
            s_best, s_alt = sisters[0], sisters[1]
            answer = (
                f"Sourcing Agent ranked {s_best['store_name']} (#1) ahead of {s_alt['store_name']} (#2) for {active_part} "
                f"because {s_best['store_code']} is closer ({s_best['distance_miles']} mi vs {s_alt['distance_miles']} mi), "
                f"faster ({s_best['eta_minutes']}m vs {s_alt['eta_minutes']}m ETA), and cheaper "
                f"(${s_best['courier_fee']:.0f} vs ${s_alt['courier_fee']:.0f})."
            )
        else:
            answer = f"Live network inventory for {active_part} across connected rooftops is listed below."
        tools["propose_recovery_action"](ro_id, "bay04_standard")
        return {
            "answer": answer,
            "cited_facts": facts or [f"Part checked: {active_part}"],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "sourcing",
            "last_part_id": active_part,
        }

    if any(k in q for k in ("math", "saving", "412", "385", "cost", "roi", "net", "margin")):
        if prior_reschedule and (prior_intent in ("cp_sat_reschedule", "cp_sat_reschedule_followup") or "reschedule" in q):
            return {
                "answer": (
                    f"For the {prior_reschedule['bay_id']} ({prior_reschedule['ro_id']}) CP-SAT re-solve with "
                    f"{prior_reschedule.get('replacement_tech') or 'assigned tech'}, gross recovered labor is "
                    f"${prior_reschedule.get('gross_recovered_usd', 0):.0f} minus ${prior_reschedule.get('courier_cost_usd', 0):.0f} "
                    f"courier and ${prior_reschedule.get('swap_buffer_usd', 0):.0f} swap buffer = "
                    f"+${prior_reschedule.get('net_saved_usd', 0):.0f} net saved."
                ),
                "cited_facts": [
                    f"Gross recovered: ${prior_reschedule.get('gross_recovered_usd', 0):.0f}",
                    f"Courier fee: -${prior_reschedule.get('courier_cost_usd', 0):.0f}",
                    f"Swap buffer: -${prior_reschedule.get('swap_buffer_usd', 0):.0f}",
                    f"Net saved: +${prior_reschedule.get('net_saved_usd', 0):.0f}",
                ],
                "suggested_action": action_holder.get("action"),
                "mode": "offline_grounded",
                "last_intent": "savings_math",
            }
        if latest:
            return {
                "answer": (
                    f"Latest run ({latest['run_id']} · {latest['ro_id']} on {latest['bay_id']}) recovered "
                    f"${latest['gross_usd']:.0f} gross labor minus ${latest['courier_usd']:.0f} courier and "
                    f"${latest['swap_usd']:.0f} swap buffer = +${latest['net_usd']:.0f} net saved "
                    f"(session cumulative: +${audit_data['cumulative_net_saved_usd']:.0f} across {audit_data['total_runs']} runs)."
                ),
                "cited_facts": [
                    f"Run: {latest['run_id']} ({latest['outcome']})",
                    f"Gross recovered: ${latest['gross_usd']:.0f}",
                    f"Courier fee: -${latest['courier_usd']:.0f}",
                    f"Swap buffer: -${latest['swap_usd']:.0f}",
                    f"Net saved: +${latest['net_usd']:.0f}",
                ],
                "suggested_action": None,
                "mode": "offline_grounded",
                "last_intent": "savings_math",
            }
        bay_info = tools["get_bay_state"](ro_id)
        tools["propose_recovery_action"]("RO #4821", "bay04_standard")
        return {
            "answer": (
                "Baseline exposure for RO #4821 on Bay 04 is 2.5h × $165/h = $412.50 (rounded $412). "
                "Run Resolver to execute OR-Tools CP-SAT backfill and compute exact net savings."
            ),
            "cited_facts": [
                "Baseline exposure: 2.5h × $165/h = $412",
                f"Stalled bays: {', '.join(bay_info['stalled_bays']) or 'None'}",
            ],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "savings_math",
        }

    if any(k in q for k in ("dlq", "dead", "outage", "503", "api", "fallback", "hv-410", "backorder")):
        bay_info = tools["get_bay_state"](ro_id)
        tools["propose_recovery_action"]("RO #4821", "no_stock_sisters")
        return {
            "answer": (
                f"There are {lock_data['dlq_count']} dead-letter queue events logged. When sister stores have 0 stock "
                f"(e.g., HV-410) or ARC returns 503, the Fallback Agent executes exponential backoff, writes a DLQ alert "
                f"or OEM vendor quote, and preserves the existing bay schedule."
            ),
            "cited_facts": [
                f"DLQ events logged: {lock_data['dlq_count']}",
                f"Stalled bays right now: {len(bay_info['stalled_bays'])}",
                f"Latest outcome: {latest['outcome'] if latest else 'BASELINE_STALLED'}",
            ],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "dlq_fallback",
        }

    if any(k in q for k in ("lock", "atomic", "ttl", "duplicate", "race", "hold", "manager", "75")):
        tools["propose_recovery_action"](ro_id, "race_test")
        return {
            "answer": (
                f"There are currently {lock_data['active_lock_count']} active 10-minute TTL inventory locks "
                f"({lock_data['pending_manager_count']} pending manager approval). Each lock uses SQLite BEGIN IMMEDIATE "
                "to prevent double-booking, and transfers above $75 pause the LangGraph thread at the Manager Gate."
            ),
            "cited_facts": [
                f"Active TTL holds: {lock_data['active_lock_count']}",
                f"Pending manager (> $75): {lock_data['pending_manager_count']}",
                "Isolation: BEGIN IMMEDIATE row lock",
            ],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "locks",
        }

    if any(k in q for k in ("resolve", "fix", "stuck", "bay", "4821", "4840", "vip", "sr-774", "status")):
        target_ro = "RO #4840" if ("4840" in q or "vip" in q or "bay 07" in q or "sr-774" in q) else ro_id
        scen = "safety_critical_vip" if target_ro == "RO #4840" else "bay04_standard"
        bay_info = tools["get_bay_state"](target_ro)
        tools["propose_recovery_action"](target_ro, scen)
        stalled_str = ", ".join(bay_info["stalled_bays"]) if bay_info["stalled_bays"] else "None"
        tech_info = bay_info.get("assigned_tech")
        tech_str = (
            f" Assigned tech: {tech_info['name']} ({', '.join(tech_info['certifications'])})."
            if tech_info
            else ""
        )
        return {
            "answer": (
                f"Ready to trigger the stateful LangGraph + OR-Tools CP-SAT pipeline for {target_ro}. "
                f"Currently stalled bays: {stalled_str}.{tech_str}"
            ),
            "cited_facts": [
                f"Target RO: {target_ro}",
                f"Scenario: {scen}",
                f"Stalled bays: {stalled_str}",
            ],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "bay_status",
        }

    bay_info = tools["get_bay_state"](ro_id)
    prior_note = (
        f" (Thread turn {len([m for m in prior_messages if m.get('role') == 'user']) + 1}; "
        f"prior topic: {prior_intent or 'general'}). "
        if prior_messages
        else ""
    )
    return {
        "answer": (
            f"Latest state: {latest['run_id'] + ' (' + latest['outcome'] + ')' if latest else 'Baseline (Bay 04 STALLED)'}. "
            f"Session savings: +${audit_data['cumulative_net_saved_usd']:.0f} across {audit_data['total_runs']} runs.{prior_note}"
            "Ask about Store #3 vs #2 ranking, net savings math, atomic TTL locks, DLQ/HV-410 fallback, or technician/bay CP-SAT rescheduling."
        ),
        "cited_facts": [
            f"Active atomic locks: {lock_data['active_lock_count']}",
            f"Stalled bays: {len(bay_info['stalled_bays'])}",
            f"DLQ alerts: {lock_data['dlq_count']}",
            f"Total audit runs: {audit_data['total_runs']}",
        ],
        "suggested_action": None,
        "mode": "offline_grounded",
        "last_intent": "summary",
    }


def _reason_node(state: CopilotGraphState, config: RunnableConfig) -> Dict[str, Any]:
    configurable = config.get("configurable") or {}
    db: Session = configurable["db"]
    tools: Dict[str, Callable[..., Any]] = configurable["tools"]
    tools_invoked: List[str] = configurable["tools_invoked"]
    action_holder: Dict[str, Any] = configurable["action_holder"]

    question = state.get("question", "")
    ro_id = state.get("ro_id", "RO #4821")
    all_messages = state.get("messages") or []
    # Exclude the just-appended user message when passing prior multi-turn history to LLM
    prior_history = all_messages[:-1] if all_messages else []

    for provider_name, runner in (
        ("live_llm_gemini", _run_gemini_tool_loop),
        ("live_llm_openai", _run_openai_tool_loop),
        ("live_llm_anthropic", _run_anthropic_tool_loop),
    ):
        try:
            answer = runner(question, ro_id, tools, prior_history)
            if answer:
                return {
                    "messages": [{"role": "assistant", "content": answer}],
                    "answer": answer,
                    "cited_facts": tools_invoked or ["Live LLM grounded session"],
                    "suggested_action": action_holder.get("action"),
                    "mode": provider_name,
                    "tools_invoked": list(tools_invoked),
                }
        except Exception:
            continue

    offline = _run_offline_grounded(
        db=db,
        question=question,
        ro_id=ro_id,
        tools=tools,
        action_holder=action_holder,
        prior_state={**state, "messages": prior_history},
    )
    return {
        "messages": [{"role": "assistant", "content": offline["answer"]}],
        "answer": offline["answer"],
        "cited_facts": offline["cited_facts"],
        "suggested_action": offline.get("suggested_action"),
        "mode": offline["mode"],
        "tools_invoked": list(tools_invoked),
        "last_reschedule": offline.get("last_reschedule", state.get("last_reschedule")),
        "last_intent": offline.get("last_intent", state.get("last_intent")),
        "last_part_id": offline.get("last_part_id", state.get("last_part_id")),
        "last_bay_id": offline.get("last_bay_id", state.get("last_bay_id")),
        "last_ro_id": offline.get("last_ro_id", state.get("last_ro_id")),
    }


def _build_copilot_graph():
    graph = StateGraph(CopilotGraphState)
    graph.add_node("reason_node", _reason_node)
    graph.set_entry_point("reason_node")
    graph.add_edge("reason_node", END)
    return graph.compile(checkpointer=_COPILOT_CHECKPOINTER)


COPILOT_GRAPH = _build_copilot_graph()


def run_copilot_agent(
    db: Session,
    question: str,
    ro_id: str = "RO #4821",
    thread_id: Optional[str] = None,
) -> CopilotResponse:
    """
    Execute the multi-turn LangGraph Copilot (compiled with MemorySaver) with live LLM
    tool-calling when an API key is configured and deterministic SQLite + OR-Tools
    CP-SAT fallback for offline reliability.
    """
    resolved_thread_id = thread_id or f"copilot-{ro_id}"
    tools_invoked: List[str] = []
    action_holder: Dict[str, Any] = {}
    tools = _build_tools(db, tools_invoked, action_holder)

    config: RunnableConfig = {
        "configurable": {
            "thread_id": resolved_thread_id,
            "db": db,
            "tools": tools,
            "tools_invoked": tools_invoked,
            "action_holder": action_holder,
        }
    }
    input_state: CopilotGraphState = {
        "messages": [{"role": "user", "content": question}],
        "ro_id": ro_id,
        "question": question,
    }
    with _COPILOT_LOCK:
        final_state = COPILOT_GRAPH.invoke(input_state, config=config)

    return CopilotResponse(
        answer=final_state.get("answer", ""),
        cited_facts=final_state.get("cited_facts", []),
        suggested_action=final_state.get("suggested_action"),
        mode=final_state.get("mode", "offline_grounded"),
        tools_invoked=final_state.get("tools_invoked", tools_invoked),
    )
