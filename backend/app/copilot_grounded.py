from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from .copilot_tools import (
    format_minutes,
    match_technician,
    normalize_bay_id,
    normalize_ro_id,
    parse_time_to_minutes,
    resolve_bay_and_ro,
)
from .database import AuditLog, InventoryLock, RepairOrder, Technician
from .domain_fitment import verify_vin_fitment
from .planner import evaluate_supplier_plans
from .solver import JobCandidate, fmt_clock, solve_bay_schedule


def extract_reschedule_constraints(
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

    time_match = re.search(
        r"(?:\b(?:at|from|after|starting|by|until|to)\s+)?\b(\d{1,2}(?::\d{2})?\s*(?:am|pm)|\d{1,2}:\d{2})\b",
        q,
    )
    from_time_raw = time_match.group(1) if time_match else None
    parsed_time = parse_time_to_minutes(from_time_raw)
    from_time = format_minutes(parsed_time) if parsed_time is not None else None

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

    bay_id = normalize_bay_id(question)
    ro_id = normalize_ro_id(question)
    if not bay_id and ro_id:
        _, ro_obj = resolve_bay_and_ro(db, ro_identifier=ro_id)
        if ro_obj:
            bay_id = ro_obj.bay_id
    if not ro_id and bay_id:
        bay_obj, _ = resolve_bay_and_ro(db, bay_identifier=bay_id)
        if bay_obj and bay_obj.current_ro_id:
            ro_id = bay_obj.current_ro_id

    if is_followup_tweak and prior_reschedule:
        bay_id = bay_id or prior_reschedule.get("bay_id")
        ro_id = ro_id or prior_reschedule.get("ro_id")

    if not ro_id:
        ro_id = default_ro_id
    if not bay_id:
        _, ro_obj = resolve_bay_and_ro(db, ro_identifier=ro_id)
        bay_id = ro_obj.bay_id if ro_obj else "BAY-04"

    unavailable_tech: Optional[str] = None
    replacement_tech: Optional[str] = None

    if len(matched_techs) >= 2:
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


def format_reschedule_response(res: Dict[str, Any]) -> Tuple[str, List[str]]:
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
            f"Estimated net capacity: +${res['net_saved_usd']:.0f} (gross ${res['gross_recovered_usd']:.0f} - "
            f"${res['courier_cost_usd']:.0f} courier - ${res['swap_buffer_usd']:.0f} staging). "
            f"Proposed schedule: {slot_summary}."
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
        f"Est. net capacity: {'+$' + format(res['net_saved_usd'], '.0f') if res.get('feasible') else '$0 (Preserved)'}",
    ]
    if res.get("from_time"):
        facts.append(f"Window start: {res['from_time']}")
    return answer, facts


def run_offline_grounded(
    db: Session,
    question: str,
    ro_id: str,
    tools: Dict[str, Callable[..., Any]],
    action_holder: Dict[str, Any],
    prior_state: Dict[str, Any],
) -> Dict[str, Any]:
    q = question.lower().strip()
    prior_messages = prior_state.get("messages") or []
    prior_reschedule = prior_state.get("last_reschedule")
    prior_intent = prior_state.get("last_intent")

    # 1. NL-to-CP-SAT structured constraint resolution
    constraints = extract_reschedule_constraints(db, question, ro_id, prior_reschedule)
    if constraints:
        res = tools["trigger_cp_sat_reschedule"](**constraints)
        answer, facts = format_reschedule_response(res)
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
        and not any(k in q for k in ("store", "late", "delay", "courier", "promise", "risk", "dlq", "hv-410", "lock", "ttl"))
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
            f"with +${prior_reschedule.get('net_saved_usd', 0):.0f} estimated net capacity. "
            f"Proposed schedule: {slots_str}. Constraints checked: {constraints_str}."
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

    # 2b. "What changed since approval?" -> inspect latest replan diff & version chain
    if any(k in q for k in ("changed", "replan", "since approval", "what diff", "version")):
        latest_audit = (
            db.query(AuditLog)
            .filter(AuditLog.ro_id == ro_id)
            .order_by(AuditLog.id.desc())
            .first()
        )
        diff = {}
        if latest_audit and getattr(latest_audit, "what_changed_json", None):
            try:
                diff = json.loads(latest_audit.what_changed_json or "{}")
            except Exception:
                diff = {}
        if diff and diff.get("new_plan_version"):
            changed_str = (
                ", ".join(f"{c['ro_id']} ({c['change']})" for c in (diff.get("changed_jobs") or []))
                or "None"
            )
            answer = (
                f"Plan updated from v{diff['previous_plan_version']} to v{diff['new_plan_version']} "
                f"({diff.get('reason', 'ETA update')}): projected finish {diff.get('previous_finish_clock') or '—'} → "
                f"{diff.get('new_finish_clock') or 'Infeasible'}, cost delta {diff.get('cost_delta_usd', 0):+.2f} USD. "
                f"Changed jobs: {changed_str}. "
                f"{'Renewed manager approval is required before dispatch.' if diff.get('renewed_approval_required') else 'Original approval threshold remains valid.'}"
            )
            facts = [
                f"Version: v{diff['previous_plan_version']} -> v{diff['new_plan_version']}",
                f"Supplier changed: {'YES' if diff.get('supplier_changed') else 'NO'}",
                f"Promise holds: {'YES' if diff.get('new_promise_preserved') else 'NO'}",
                f"Renewed approval required: {'YES' if diff.get('renewed_approval_required') else 'NO'}",
            ]
        else:
            ver = latest_audit.plan_version if latest_audit else 1
            answer = (
                f"No post-approval replan changes recorded yet for {ro_id} (currently on v{ver}). "
                "Use 'Simulate +25m delay & replan' in Recovery Plan to test a courier slip diff."
            )
            facts = [f"Current version: v{ver}", f"Target RO: {ro_id}"]
        return {
            "answer": answer,
            "cited_facts": facts,
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "what_changed",
        }

    # 2c. "What evidence is missing before we can reserve?" -> pre-reservation evidence audit
    if any(k in q for k in ("evidence", "missing", "before we can reserve", "prerequisite")):
        bay_state = tools["get_bay_state"](ro_id)
        ro_info = bay_state.get("repair_order") or {}
        part_chk = ro_info.get("required_part_id", active_part)
        vin_fit = verify_vin_fitment(part_chk, ro_info.get("vehicle", "2024 Audi Q7 · 3.0T"), ro_id=ro_id)
        inv_data = tools["get_store_inventory"](part_chk)
        pending_reconciles = db.query(InventoryLock).filter(InventoryLock.ro_id == ro_id, InventoryLock.status == "RECONCILE").count()
        pending_mgr = db.query(InventoryLock).filter(InventoryLock.ro_id == ro_id, InventoryLock.status == "PENDING_MANAGER").count()
        gaps: List[str] = []
        if not vin_fit.get("fitment_verified"):
            gaps.append(f"VIN fitment is demo-matched/unverified ({vin_fit.get('fitment_badge')})")
        if pending_reconciles > 0:
            gaps.append(f"{pending_reconciles} ambiguous reservation hold(s) must be reconciled first")
        if pending_mgr > 0:
            gaps.append(f"{pending_mgr} transfer hold(s) >$75 awaiting Manager approval")
        live_total = sum(int(s.get("available_qty", 0)) for s in inv_data["stores"] if s["store_id"] != "STORE-01")
        if live_total <= 0:
            gaps.append(f"0 live sister-store stock for {part_chk}")
        answer = (
            f"Pre-reservation checks for {ro_id} ({part_chk}): {'; '.join(gaps)}."
            if gaps
            else f"All local pre-reservation checks passed for {ro_id} ({part_chk}); {live_total} live unit(s) available."
        )
        return {
            "answer": answer,
            "cited_facts": [
                f"Fitment status: {vin_fit.get('fitment_badge')}",
                f"Live sister units: {live_total}",
                f"Pending reconcile holds: {pending_reconciles}",
                f"Awaiting manager approval: {pending_mgr}",
            ],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "missing_evidence",
        }

    # 3. "What if the courier is late?" / "Which commitment becomes impossible if delivery slips?"
    if any(k in q for k in ("late", "delay", "behind", "uncertainty", "slip", "buffer")):
        bay_state = tools["get_bay_state"](ro_id)
        ro_info = bay_state.get("repair_order") or {}
        inv_data = tools["get_store_inventory"](ro_info.get("required_part_id", active_part))
        sisters = [s for s in inv_data["stores"] if s["store_id"] != "STORE-01" and s["available_qty"] > 0]
        base_eta = sisters[0]["eta_minutes"] if sisters else 45
        base_fee = sisters[0]["courier_fee"] if sisters else 18.0
        if latest and latest.get("scenario") == "judge_case":
            base_eta = 75
            base_fee = 92.0
            duration = 120
            promise_min = 195
        else:
            duration = int(ro_info.get("duration_minutes", 150))
            promise_min = 390

        delayed_15 = solve_bay_schedule(
            stalled_ro=JobCandidate(
                ro_id=ro_info.get("id", ro_id),
                vehicle=ro_info.get("vehicle", "2024 Audi Q7 · 3.0T"),
                required_cert=ro_info.get("required_cert", "BRAKES"),
                duration_minutes=duration,
                part_ready=False,
                priority=ro_info.get("priority", "STANDARD"),
                same_day_sla=True,
                labour_rate=float(ro_info.get("labour_rate", 165.0)),
                promised_completion_minutes=promise_min,
            ),
            backfill_jobs=[],
            bay_label=(bay_state.get("bay") or {}).get("label", "Bay 04"),
            bay_tech_certs=(bay_state.get("assigned_tech") or {}).get("certifications", ["BRAKES", "DIAGNOSTICS"]),
            part_eta_minutes=base_eta + 15,
            courier_cost_usd=base_fee,
            promised_completion_minutes=promise_min,
        )
        promise_clock = fmt_clock(promise_min)
        on_time_finish = fmt_clock(base_eta + duration)
        if delayed_15.feasible:
            answer = (
                f"If the courier is 15 minutes late (ETA {base_eta}m → {base_eta + 15}m), "
                f"{ro_id} finishes at {delayed_15.projected_completion_clock} vs. the {promise_clock} promise "
                f"(margin: {delayed_15.promise_margin_minutes}m). Backfill would stop before {delayed_15.projected_completion_clock} so the repair can still start on arrival."
            )
        else:
            answer = (
                f"If the courier is 15 minutes late (ETA {base_eta}m → {base_eta + 15}m), "
                f"{ro_id} misses the {promise_clock} promise (on-time finish is {on_time_finish}, leaving 0m slip margin). "
                "Recommend warning the customer now or skipping primary backfill past arrival."
            )
        return {
            "answer": answer,
            "cited_facts": [
                f"Expected ETA: {base_eta}m (finishes {on_time_finish})",
                f"+15m late ETA: {base_eta + 15}m",
                f"Promise cutoff: {promise_clock}",
                f"Promise holds if +15m late: {'YES' if delayed_15.feasible else 'NO — AT RISK'}",
            ],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "eta_sensitivity",
        }

    # 4. "Which promise is at risk?" -> inspect active ROs, stalled bays, and reconciliation holds
    if any(k in q for k in ("promise", "risk", "sla", "deadline", "missed", "urgent", "priority")):
        bay_state = tools["get_bay_state"](ro_id)
        all_ros = db.query(RepairOrder).filter(RepairOrder.status.in_(["STALLED", "PENDING_APPROVAL", "SCHEDULED"])).all()
        at_risk_lines = []
        for r in all_ros:
            if r.status == "STALLED" or r.priority == "SAFETY_CRITICAL":
                at_risk_lines.append(f"{r.id} ({r.bay_id}, {r.vehicle}, status={r.status}, window={r.scheduled_window})")
        reconcile_note = (
            f" {lock_data['reconcile_count']} reservation(s) also need provider status reconciliation."
            if lock_data.get("reconcile_count", 0) > 0
            else ""
        )
        answer = (
            f"Stalled/priority orders at risk: {'; '.join(at_risk_lines) or 'None currently stalled'}.{reconcile_note} "
            f"Latest run: {latest['run_id']} ({latest['outcome']}) on {latest['bay_id']}."
            if latest
            else f"Promises currently at risk: {'; '.join(at_risk_lines) or 'Bay 04 (RO #4821) stalled waiting on BC-902'}."
        )
        return {
            "answer": answer,
            "cited_facts": [
                f"Stalled bays: {', '.join(bay_state['stalled_bays']) or 'None'}",
                f"Pending manager approvals: {lock_data['pending_manager_count']}",
                f"Uncertain holds needing reconciliation: {lock_data.get('reconcile_count', 0)}",
            ],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "promise_risk",
        }

    # 5. "Why this store?" / "Why this supplier?" -> joint comparison
    if any(k in q for k in ("store", "supplier", "why", "reject", "rank", "sourcing", "alternative", "compare")):
        inv_data = tools["get_store_inventory"](active_part)
        bay_state = tools["get_bay_state"](ro_id)
        ro_info = bay_state.get("repair_order") or {}
        vin_fit = verify_vin_fitment(active_part, ro_info.get("vehicle", "2024 Audi Q7 · 3.0T"), ro_id=ro_id)
        joint = evaluate_supplier_plans(
            candidate_options=[
                {
                    "store_id": s["store_id"],
                    "store_name": s["store_name"],
                    "store_code": s["store_code"],
                    "distance_miles": s["distance_miles"],
                    "courier_fee": s["courier_fee"],
                    "eta_minutes": s["eta_minutes"],
                    "cached_avail": s["cached_qty"],
                    "live_avail": s["available_qty"],
                }
                for s in inv_data["stores"]
                if s["store_id"] != "STORE-01"
            ],
            vin_fitment=vin_fit,
            stalled_ro=JobCandidate(
                ro_id=ro_info.get("id", ro_id),
                vehicle=ro_info.get("vehicle", "2024 Audi Q7 · 3.0T"),
                required_cert=ro_info.get("required_cert", "BRAKES"),
                duration_minutes=int(ro_info.get("duration_minutes", 150)),
                part_ready=False,
                priority="STANDARD",
                same_day_sla=True,
                labour_rate=float(ro_info.get("labour_rate", 165.0)),
            ),
            backfill_jobs=[],
            bay_label=(bay_state.get("bay") or {}).get("label", "Bay 04"),
            bay_tech_certs=(bay_state.get("assigned_tech") or {}).get("certifications", ["BRAKES", "DIAGNOSTICS"]),
        )
        facts = [
            f"{s['store_name']}: {s['available_qty']} avail, {s['distance_miles']} mi, ${s['courier_fee']:.0f} courier, {s['eta_minutes']}m ETA"
            for s in inv_data["stores"]
        ]
        answer = joint.selection_summary or f"Evaluated sister-store options for {active_part}."
        tools["propose_recovery_action"](ro_id, "bay04_standard")
        return {
            "answer": answer,
            "cited_facts": facts or [f"Part checked: {active_part}"],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "sourcing",
            "last_part_id": active_part,
        }

    # 6. Estimated capacity value / financial math
    if any(k in q for k in ("math", "saving", "capacity", "412", "192", "110", "cost", "roi", "net", "margin", "value")):
        if prior_reschedule and (prior_intent in ("cp_sat_reschedule", "cp_sat_reschedule_followup") or "reschedule" in q):
            return {
                "answer": (
                    f"For the {prior_reschedule['bay_id']} ({prior_reschedule['ro_id']}) CP-SAT re-solve with "
                    f"{prior_reschedule.get('replacement_tech') or 'assigned tech'}, estimated gross capacity value is "
                    f"${prior_reschedule.get('gross_recovered_usd', 0):.2f} minus ${prior_reschedule.get('courier_cost_usd', 0):.2f} "
                    f"courier and ${prior_reschedule.get('swap_buffer_usd', 0):.2f} staging = "
                    f"+${prior_reschedule.get('net_saved_usd', 0):.2f} estimated net capacity."
                ),
                "cited_facts": [
                    f"Est. capacity value: ${prior_reschedule.get('gross_recovered_usd', 0):.2f}",
                    f"Courier fee: -${prior_reschedule.get('courier_cost_usd', 0):.2f}",
                    f"Staging estimate: -${prior_reschedule.get('swap_buffer_usd', 0):.2f}",
                    f"Est. net capacity: +${prior_reschedule.get('net_saved_usd', 0):.2f}",
                ],
                "suggested_action": action_holder.get("action"),
                "mode": "offline_grounded",
                "last_intent": "savings_math",
            }
        if latest:
            return {
                "answer": (
                    f"Latest run ({latest['run_id']} · {latest['ro_id']} on {latest['bay_id']}) estimates "
                    f"${latest['gross_usd']:.2f} capacity value from transit backfill minus ${latest['courier_usd']:.2f} courier and "
                    f"${latest['swap_usd']:.2f} staging = ${latest['net_usd']:.2f} estimated net capacity "
                    f"(not realized profit; session total: ${audit_data['cumulative_net_saved_usd']:.2f} across {audit_data['total_runs']} runs)."
                ),
                "cited_facts": [
                    f"Run: {latest['run_id']} ({latest['outcome']})",
                    f"Est. capacity value: ${latest['gross_usd']:.2f}",
                    f"Courier fee: -${latest['courier_usd']:.2f}",
                    f"Staging estimate: -${latest['swap_usd']:.2f}",
                    f"Est. net capacity: ${latest['net_usd']:.2f}",
                ],
                "suggested_action": None,
                "mode": "offline_grounded",
                "last_intent": "savings_math",
            }
        bay_info = tools["get_bay_state"](ro_id)
        tools["propose_recovery_action"]("RO #4821", "bay04_standard")
        return {
            "answer": (
                "Baseline idle exposure for RO #4821 on Bay 04 is 2.5h × $165/h = $412.50 (rounded $412). "
                "Plan a recovery to compute estimated capacity value from transit backfill minus courier and staging estimates."
            ),
            "cited_facts": [
                "Baseline exposure: 2.5h × $165/h = $412",
                f"Stalled bays: {', '.join(bay_info['stalled_bays']) or 'None'}",
            ],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "savings_math",
        }

    # 7. Fallback / outage / DLQ
    if any(k in q for k in ("dlq", "dead", "outage", "503", "api", "fallback", "hv-410", "backorder")):
        bay_info = tools["get_bay_state"](ro_id)
        tools["propose_recovery_action"]("RO #4821", "no_stock_sisters")
        return {
            "answer": (
                f"There are {lock_data['dlq_count']} dead-letter queue events logged. When sister stores have 0 stock "
                f"(e.g., HV-410) or the provider returns 503, the Fallback Agent executes exponential backoff, writes a DLQ alert "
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

    # 8. Locks / reconciliation / approval threshold
    if any(k in q for k in ("lock", "atomic", "ttl", "duplicate", "race", "hold", "manager", "75", "reconcile")):
        tools["propose_recovery_action"](ro_id, "race_test")
        return {
            "answer": (
                f"There are currently {lock_data['active_lock_count']} active inventory holds "
                f"({lock_data['pending_manager_count']} pending manager approval, {lock_data.get('reconcile_count', 0)} needing reconciliation). "
                "Transfers above $75 pause for Service Manager approval before reserving with the provider."
            ),
            "cited_facts": [
                f"Active holds: {lock_data['active_lock_count']}",
                f"Pending manager (> $75): {lock_data['pending_manager_count']}",
                f"Needing reconciliation: {lock_data.get('reconcile_count', 0)}",
            ],
            "suggested_action": action_holder.get("action"),
            "mode": "offline_grounded",
            "last_intent": "locks",
        }

    # 9. Resolve / bay status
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
                f"Ready to evaluate joint sourcing and CP-SAT scheduling for {target_ro}. "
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
            f"Session estimated net capacity: ${audit_data['cumulative_net_saved_usd']:.2f} across {audit_data['total_runs']} runs.{prior_note}"
            "Ask: 'Why this store?', 'What if the courier is late?', 'Which promise is at risk?', or a staffing reschedule question."
        ),
        "cited_facts": [
            f"Active holds: {lock_data['active_lock_count']}",
            f"Stalled bays: {len(bay_info['stalled_bays'])}",
            f"DLQ alerts: {lock_data['dlq_count']}",
            f"Total audit runs: {audit_data['total_runs']}",
        ],
        "suggested_action": None,
        "mode": "offline_grounded",
        "last_intent": "summary",
    }
