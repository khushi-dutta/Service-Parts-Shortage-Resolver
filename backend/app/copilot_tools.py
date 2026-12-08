from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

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
from .solver import JobCandidate, SpilloverBayOption, solve_bay_schedule

SHIFT_BASE_MINUTES = 10 * 60 + 30  # 10:30
SHIFT_END_MINUTES = 17 * 60  # 17:00


def normalize_bay_id(identifier: Optional[str]) -> Optional[str]:
    if not identifier:
        return None
    m = re.search(r"bay[\s\-_#]*(\d{1,2})", identifier, re.IGNORECASE)
    if m:
        return f"BAY-{int(m.group(1)):02d}"
    return None


def normalize_ro_id(identifier: Optional[str]) -> Optional[str]:
    if not identifier:
        return None
    m = re.search(r"(?:ro\s*#?\s*|#)(\d{3,6})", identifier, re.IGNORECASE)
    if m:
        return f"RO #{m.group(1)}"
    stripped = identifier.strip()
    if stripped.isdigit():
        return f"RO #{stripped}"
    return None


def parse_time_to_minutes(time_str: Optional[str]) -> Optional[int]:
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
        hour += 12
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour * 60 + minute


def format_minutes(total_minutes: int) -> str:
    clamped = max(0, min(23 * 60 + 59, total_minutes))
    return f"{clamped // 60:02d}:{clamped % 60:02d}"


def shift_schedule_slots(schedule: List[Dict[str, Any]], offset_minutes: int) -> List[Dict[str, Any]]:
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
            item["slot"] = f"{format_minutes(s_min)}–{format_minutes(e_min)}"
        shifted.append(item)
    return shifted


def match_technician(db: Session, query: Optional[str]) -> Optional[Technician]:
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


def resolve_bay_and_ro(
    db: Session,
    bay_identifier: Optional[str] = None,
    ro_identifier: Optional[str] = None,
) -> Tuple[Optional[ServiceBay], Optional[RepairOrder]]:
    ro: Optional[RepairOrder] = None
    bay: Optional[ServiceBay] = None

    if ro_identifier:
        norm_ro = normalize_ro_id(ro_identifier) or ro_identifier.strip()
        ro = db.query(RepairOrder).filter(RepairOrder.id == norm_ro).first()
        if not ro:
            ro = db.query(RepairOrder).filter(RepairOrder.id == ro_identifier.strip()).first()

    if bay_identifier:
        norm_bay = normalize_bay_id(bay_identifier) or bay_identifier.strip().upper()
        bay = db.query(ServiceBay).filter(ServiceBay.id == norm_bay).first()
        if not bay:
            bay = db.query(ServiceBay).filter(ServiceBay.label.ilike(bay_identifier.strip())).first()
        if not bay and not ro:
            norm_ro_from_id = normalize_ro_id(bay_identifier) or bay_identifier.strip()
            ro = db.query(RepairOrder).filter(RepairOrder.id == norm_ro_from_id).first()

    if ro and not bay:
        bay = db.query(ServiceBay).filter(ServiceBay.id == ro.bay_id).first()
    if bay and not ro and bay.current_ro_id:
        ro = db.query(RepairOrder).filter(RepairOrder.id == bay.current_ro_id).first()

    return bay, ro


def build_tools(db: Session, tools_invoked: List[str], action_holder: Dict[str, Any]) -> Dict[str, Callable[..., Any]]:
    """Create live SQLite-backed tools for both optional LLM tool-calling and offline retrieval."""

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
        bay, ro = resolve_bay_and_ro(db, bay_identifier=identifier, ro_identifier=identifier)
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
            .filter(InventoryLock.status.in_(["ACTIVE_HOLD", "PENDING_MANAGER", "RECONCILE"]))
            .all()
        )
        dlq = db.query(DeadLetterEvent).order_by(DeadLetterEvent.id.desc()).limit(5).all()
        return {
            "active_lock_count": len(locks),
            "pending_manager_count": sum(1 for lk in locks if lk.status == "PENDING_MANAGER"),
            "reconcile_count": sum(1 for lk in locks if lk.status == "RECONCILE"),
            "locks": [
                {
                    "id": lk.id,
                    "ro_id": lk.ro_id,
                    "store_id": lk.store_id,
                    "part_id": lk.part_id,
                    "courier_fee": lk.courier_fee,
                    "eta_minutes": lk.eta_minutes,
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
        promised_completion_minutes: int = 390,
    ) -> Dict[str, Any]:
        tools_invoked.append(
            "trigger_cp_sat_reschedule("
            f"bay_id='{bay_id}', ro_id='{ro_id}', unavailable_tech={unavailable_tech!r}, "
            f"replacement_tech={replacement_tech!r}, from_time={from_time!r}, part_eta_minutes={part_eta_minutes})"
        )
        bay, ro = resolve_bay_and_ro(db, bay_identifier=bay_id, ro_identifier=ro_id)
        if not bay or not ro:
            resolved_bay = normalize_bay_id(bay_id) or bay_id
            resolved_ro = normalize_ro_id(ro_id) or ro_id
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
        unavail_obj = match_technician(db, unavailable_tech) if unavailable_tech else None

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
            effective_tech = match_technician(db, replacement_tech)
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

        parsed_from_min = parse_time_to_minutes(from_time)
        time_offset = 0
        remaining_window = promised_completion_minutes
        if from_time is not None:
            if parsed_from_min is not None:
                anchored_start = max(SHIFT_BASE_MINUTES, parsed_from_min)
                time_offset = anchored_start - SHIFT_BASE_MINUTES
                remaining_window = max(0, SHIFT_END_MINUTES - anchored_start)
                extra_constraints.append(
                    f"from_time={format_minutes(parsed_from_min)} (remaining_shift={remaining_window}m until 17:00)"
                )
                if ro.same_day_sla and (part_eta_minutes + ro.duration_minutes > remaining_window):
                    force_infeasible = True
                    infeasible_reasons.append(
                        f"Window from {format_minutes(parsed_from_min)} ({remaining_window}m left) cannot fit "
                        f"{part_eta_minutes}m part ETA + {ro.duration_minutes}m repair."
                    )
            else:
                extra_constraints.append(f"from_time={from_time} (unparsed; using shift baseline)")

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
            promised_completion_minutes=promised_completion_minutes,
        )

        excluded_tech_ids = {t.id for t in (unavail_obj, effective_tech) if t is not None}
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
                lift_type=b.lift_type,
            )
            for b in other_bays
            if b.assigned_tech_id not in excluded_tech_ids
        ][:4]

        solver_out = solve_bay_schedule(
            stalled_ro=stalled_candidate,
            backfill_jobs=backfill_candidates,
            bay_label=bay.label,
            bay_tech_certs=tech_certs,
            bay_lift_type=bay.lift_type,
            part_eta_minutes=int(part_eta_minutes),
            courier_cost_usd=courier_cost,
            force_infeasible=force_infeasible,
            vip_locked=(ro.priority == "SAFETY_CRITICAL" and not force_infeasible),
            spillover_bays=spillover_bays,
            promised_completion_minutes=promised_completion_minutes,
        )

        adjusted_schedule = (
            shift_schedule_slots(solver_out.schedule_after, time_offset)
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
            "from_time": format_minutes(parsed_from_min) if parsed_from_min is not None else from_time,
            "feasible": solver_out.feasible,
            "schedule_after": adjusted_schedule,
            "net_saved_usd": solver_out.net_saved_usd,
            "label": (
                f"Inspect Proposed Reschedule ({bay.label} · {replacement_name or ro.id})"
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
            "from_time": format_minutes(parsed_from_min) if parsed_from_min is not None else from_time,
            "part_eta_minutes": part_eta_minutes,
            "courier_cost_usd": courier_cost,
            "schedule_after": adjusted_schedule,
            "projected_completion_clock": solver_out.projected_completion_clock,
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
                "label": f"Plan Recovery ({ro_id})",
            }
        return {"queued_ui_action": action_holder["action"]}

    return {
        "get_bay_state": get_bay_state,
        "get_store_inventory": get_store_inventory,
        "get_latest_audit": get_latest_audit,
        "trigger_cp_sat_reschedule": trigger_cp_sat_reschedule,
        "get_active_locks_and_dlq": get_active_locks_and_dlq,
        "propose_recovery_action": propose_recovery_action,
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
        "description": "Retrieve latest audited recovery runs, estimated capacity math, and session totals.",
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
            "RepairOrder, and Technician certifications from SQLite and running the OR-Tools CP-SAT scheduler."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "bay_id": {"type": "string", "description": "Target bay ID such as 'BAY-04' or 'BAY-07'"},
                "ro_id": {"type": "string", "description": "Target repair order ID such as 'RO #4821'"},
                "unavailable_tech": {"type": "string", "description": "Name of unavailable or sick technician"},
                "replacement_tech": {"type": "string", "description": "Name of replacement technician"},
                "from_time": {"type": "string", "description": "Start time window such as '13:00' or '1 PM'"},
                "part_eta_minutes": {"type": "integer", "description": "Inbound part ETA in minutes (default 45)"},
            },
            "required": ["bay_id", "ro_id"],
        },
    },
    {
        "name": "get_active_locks_and_dlq",
        "description": "Get active 10-min TTL inventory locks, pending manager approvals (> $75), and Dead-Letter Queue alerts.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "propose_recovery_action",
        "description": "Attach a one-click UI action button for the advisor to run a scenario.",
        "parameters": {
            "type": "object",
            "properties": {
                "ro_id": {"type": "string", "description": "Target RO ID, e.g. 'RO #4821' or 'RO #4840'"},
                "scenario": {
                    "type": "string",
                    "description": "Scenario key: bay04_standard, judge_case, safety_critical_vip, no_stock_sisters, transfer_above_75",
                },
            },
            "required": ["ro_id", "scenario"],
        },
    },
]
