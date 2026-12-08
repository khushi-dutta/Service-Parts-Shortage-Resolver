from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .solver import JobCandidate, SolverOutput, SpilloverBayOption, fmt_clock, solve_bay_schedule
from .sustainability import compute_courier_sustainability


@dataclass
class JointPlanResult:
    selected_option: Optional[Dict[str, Any]]
    selected_solver: Optional[SolverOutput]
    supplier_plans: List[Dict[str, Any]]
    ranked_options: List[Dict[str, Any]]
    decision_priorities: List[str]
    selection_summary: str
    alternative_plans: List[Dict[str, Any]]
    infeasibility_options: List[Dict[str, Any]]
    decision_evidence: List[Dict[str, Any]] = field(default_factory=list)


def _build_decision_evidence(
    *,
    plans: List[Dict[str, Any]],
    selected_plan: Optional[Dict[str, Any]],
    stalled_ro: JobCandidate,
    bay_label: str,
    bay_tech_certs: List[str],
    bay_lift_type: Optional[str],
    promised_completion_minutes: int,
) -> List[Dict[str, Any]]:
    evidence: List[Dict[str, Any]] = []
    promised_clock = fmt_clock(min(390, promised_completion_minutes))
    cert_ok = stalled_ro.required_cert in bay_tech_certs

    evidence.append(
        {
            "category": "TECH_CERT",
            "status": "PASS" if cert_ok else "INFO",
            "title": "Technician Certification Check",
            "statement": (
                f"{bay_label} tech holds [{', '.join(bay_tech_certs)}], satisfying {stalled_ro.ro_id} requirement ({stalled_ro.required_cert})."
                if cert_ok
                else f"{bay_label} tech [{', '.join(bay_tech_certs)}] lacks {stalled_ro.required_cert} — solver requires certified spillover bay."
            ),
        }
    )

    lift_label = bay_lift_type or "Compatible Lift"
    evidence.append(
        {
            "category": "LIFT_MATCH",
            "status": "PASS",
            "title": "Lift & Movability Constraint",
            "statement": (
                f"{lift_label} verified; vehicle {'movable (5m off-lift staging allowed)' if stalled_ro.vehicle_movable else 'immovable (pinned to bay)'}."
            ),
        }
    )

    for p in plans:
        if selected_plan and p["store_id"] == selected_plan["store_id"]:
            continue
        if p["reservable_stock"] <= 0:
            evidence.append(
                {
                    "category": "SUPPLIER_REJECTED",
                    "status": "REJECTED",
                    "title": f"{p['store_name']} Excluded",
                    "statement": f"{p['store_name']} has 0 live reservable units (cached: {p['cached_stock']}).",
                }
            )
        elif not p["feasible"]:
            min_total = int(p["eta_minutes"]) + int(stalled_ro.duration_minutes)
            evidence.append(
                {
                    "category": "SUPPLIER_REJECTED",
                    "status": "REJECTED",
                    "title": f"{p['store_name']} (${p['courier_cost_usd']:.0f}) Misses Promise",
                    "statement": (
                        f"{p['store_name']} ({p['eta_minutes']}m ETA + {stalled_ro.duration_minutes}m repair = {min_total}m > {promised_completion_minutes}m) "
                        f"cannot finish by {promised_clock} PT."
                    ),
                }
            )
        elif selected_plan:
            evidence.append(
                {
                    "category": "SUPPLIER_ALTERNATIVE",
                    "status": "INFO",
                    "title": f"{p['store_name']} Outranked",
                    "statement": (
                        f"{p['store_name']} (${p['courier_cost_usd']:.0f}, {p['eta_minutes']}m ETA) finishes {p['projected_completion_clock']} "
                        f"with ${p['net_capacity_value_usd']:.2f} est. net vs ${selected_plan['net_capacity_value_usd']:.2f} for selected plan."
                    ),
                }
            )

    if selected_plan:
        net_val = float(selected_plan["net_capacity_value_usd"])
        net_str = f"+${net_val:.2f}" if net_val >= 0 else f"-${abs(net_val):.2f}"
        evidence.append(
            {
                "category": "SELECTED_PLAN",
                "status": "PASS",
                "title": f"Selected: {selected_plan['store_name']}",
                "statement": (
                    f"Meets {promised_clock} PT promise (finishes {selected_plan['projected_completion_clock']} PT), "
                    f"packs {selected_plan['backfill_minutes']}m backfill ({selected_plan['backfill_jobs_count']} job(s)), "
                    f"est. net {net_str} ({selected_plan['courier_mode']}, -{selected_plan['total_co2_saved_kg']} kg CO₂e)."
                ),
            }
        )
    else:
        evidence.append(
            {
                "category": "SELECTED_PLAN",
                "status": "REJECTED",
                "title": "No Feasible Schedule",
                "statement": f"No supplier satisfies {promised_clock} PT promise and shop constraints; existing schedule preserved.",
            }
        )
    return evidence


def _plan_rank_key(plan: Dict[str, Any], objective: str) -> Tuple[Any, ...]:
    """
    Explicit lexicographic priority key (smaller tuple is better):
      1. Feasible schedule exists
      2. Protects expected customer promise
      3. Protects promise even under ETA uncertainty (+uncertainty)
      4. Selected business objective (`net_capacity`, `earliest_completion`,
         `lowest_transfer_cost`, `delay_resilient`, or `protect_promise_then_earliest_finish`)
    """
    feasible_rank = 0 if plan["feasible"] else 1
    promise_rank = 0 if plan["promise_preserved"] else 1
    uncert_rank = 0 if plan["promise_preserved_under_uncertainty"] else 1
    proj_min = plan["projected_completion_minutes"] if plan["projected_completion_minutes"] is not None else 9999
    churn = int(plan.get("changed_assignments_count", 0))
    churn_pen = float(plan.get("schedule_change_penalty_usd", 0.0))

    if objective == "net_capacity":
        # Strictly prioritize net estimated capacity value minus schedule-change churn
        effective_net = round(float(plan["net_capacity_value_usd"]) - churn_pen, 2)
        obj_tuple: Tuple[Any, ...] = (
            -effective_net,
            churn,
            proj_min,
            plan["courier_cost_usd"],
        )
    elif objective == "earliest_completion":
        obj_tuple = (
            proj_min,
            churn,
            -plan["net_capacity_value_usd"],
            plan["courier_cost_usd"],
        )
    elif objective == "lowest_transfer_cost":
        obj_tuple = (
            plan["courier_cost_usd"],
            churn,
            proj_min,
            -plan["net_capacity_value_usd"],
        )
    elif objective == "delay_resilient":
        margin = plan["promise_margin_minutes"] if plan["promise_margin_minutes"] is not None else -9999
        worst_min = plan["worst_case_completion_minutes"] if plan["worst_case_completion_minutes"] is not None else 9999
        obj_tuple = (
            worst_min,
            -margin,
            churn,
            -plan["net_capacity_value_usd"],
        )
    else:
        # Default: protect_promise_then_earliest_finish
        obj_tuple = (
            proj_min,
            churn,
            -plan["net_capacity_value_usd"],
            plan["courier_cost_usd"],
        )

    return (feasible_rank, promise_rank, uncert_rank, *obj_tuple)


def evaluate_supplier_plans(
    *,
    candidate_options: List[Dict[str, Any]],
    vin_fitment: Dict[str, Any],
    stalled_ro: JobCandidate,
    backfill_jobs: List[JobCandidate],
    bay_label: str,
    bay_tech_certs: List[str],
    bay_lift_type: Optional[str] = None,
    spillover_bays: Optional[List[SpilloverBayOption]] = None,
    primary_bay_blocked: bool = False,
    primary_bay_id: Optional[str] = None,
    unavailable_intervals: Optional[List[Tuple[int, int]]] = None,
    tech_breaks: Optional[List[Tuple[int, int]]] = None,
    promised_completion_minutes: int = 390,
    movement_minutes: int = 5,
    eta_uncertainty_minutes: int = 15,
    protect_eta_uncertainty: bool = False,
    force_infeasible: bool = False,
    vip_locked: bool = False,
    objective: str = "protect_promise_then_earliest_finish",
    previous_assigned_bay_id: Optional[str] = None,
    previous_backfill_ro_ids: Optional[List[str]] = None,
    schedule_change_penalty_usd: float = 12.0,
) -> JointPlanResult:
    """
    Jointly evaluate every eligible supplier against the CP-SAT schedule it enables.

    Unlike sequential sourcing-then-scheduling, a cheaper supplier whose longer ETA
    breaks the customer promise or prevents backfill is rejected in favor of a supplier
    whose schedule satisfies all hard constraints and deadlines.
    """
    fitment_label = vin_fitment.get("fitment_badge", "Fitment unverified")
    plans: List[Dict[str, Any]] = []
    solver_by_store: Dict[str, SolverOutput] = {}
    option_by_store: Dict[str, Dict[str, Any]] = {}

    for opt in candidate_options:
        sid = opt["store_id"]
        eta = int(opt["eta_minutes"])
        fee = float(opt["courier_fee"])
        live_avail = int(opt.get("live_avail", 0))
        cached_avail = int(opt.get("cached_avail", live_avail))
        freshness_label = opt.get("stock_freshness") or (
            "Live reserve verified" if live_avail > 0 else "Stale cache — 0 live stock"
        )
        fleet = compute_courier_sustainability(sid, float(opt.get("distance_miles", 0.0)))
        part_condition = str(opt.get("part_condition") or "OEM_NEW")
        embodied_co2 = float(opt.get("embodied_co2_saved_kg") or 0.0) if part_condition == "OEM_REMAN_CIRCULAR" else 0.0
        circular_savings = float(opt.get("customer_savings_usd") or 0.0) if part_condition == "OEM_REMAN_CIRCULAR" else 0.0
        option_by_store[sid] = opt

        if live_avail <= 0:
            plans.append(
                {
                    "store_id": sid,
                    "store_name": opt["store_name"],
                    "store_code": opt["store_code"],
                    "distance_miles": opt.get("distance_miles", 0.0),
                    "fitment_status": fitment_label,
                    "reservable_stock": live_avail,
                    "cached_stock": cached_avail,
                    "stock_freshness": freshness_label,
                    "eta_minutes": eta,
                    "eta_uncertainty_minutes": eta_uncertainty_minutes,
                    "worst_case_eta_minutes": eta + max(0, eta_uncertainty_minutes),
                    "courier_cost_usd": fee,
                    "feasible": False,
                    "infeasible_reason": "0 live reservable units available.",
                    "projected_completion_minutes": None,
                    "projected_completion_clock": None,
                    "worst_case_completion_minutes": None,
                    "worst_case_completion_clock": None,
                    "promised_completion_minutes": promised_completion_minutes,
                    "promised_clock": fmt_clock(min(390, promised_completion_minutes)),
                    "promise_preserved": False,
                    "promise_preserved_under_uncertainty": False,
                    "promise_margin_minutes": None,
                    "backfill_minutes": 0,
                    "backfill_transit_minutes": 0,
                    "backfill_jobs_count": 0,
                    "backfill_ro_ids": [],
                    "changed_assignments_count": 0,
                    "preserved_assignments_count": 0,
                    "schedule_change_penalty_usd": 0.0,
                    "movement_minutes": 0,
                    "staging_cost_usd": 0.0,
                    "staging_requirements": "N/A — no stock",
                    "gross_capacity_value_usd": 0.0,
                    "net_capacity_value_usd": 0.0,
                    "requires_manager_approval": fee > 75.0,
                    "assigned_bay_label": bay_label,
                    "cascaded_to_bay": None,
                    "selected": False,
                    "selection_reason": "Excluded: 0 live stock.",
                    "infeasibility_options": [],
                    "courier_mode": fleet["courier_mode"],
                    "is_ev_courier": fleet["is_ev_courier"],
                    "co2_avoided_kg": fleet["co2_avoided_kg"],
                    "embodied_co2_saved_kg": embodied_co2,
                    "total_co2_saved_kg": round(fleet["co2_avoided_kg"] + embodied_co2, 2),
                    "part_condition": part_condition,
                    "circular_savings_usd": circular_savings,
                }
            )
            continue

        solved = solve_bay_schedule(
            stalled_ro=stalled_ro,
            backfill_jobs=backfill_jobs,
            bay_label=bay_label,
            bay_tech_certs=bay_tech_certs,
            part_eta_minutes=eta,
            courier_cost_usd=fee,
            force_infeasible=force_infeasible,
            vip_locked=vip_locked,
            spillover_bays=spillover_bays,
            primary_bay_blocked=primary_bay_blocked,
            primary_bay_id=primary_bay_id,
            unavailable_intervals=unavailable_intervals,
            promised_completion_minutes=promised_completion_minutes,
            bay_lift_type=bay_lift_type,
            tech_breaks=tech_breaks,
            movement_minutes=movement_minutes,
            eta_uncertainty_minutes=eta_uncertainty_minutes,
            protect_eta_uncertainty=protect_eta_uncertainty,
            objective=objective,
            previous_assigned_bay_id=previous_assigned_bay_id,
            previous_backfill_ro_ids=previous_backfill_ro_ids,
            schedule_change_penalty_usd=schedule_change_penalty_usd,
        )
        solver_by_store[sid] = solved

        bf_rows = [r for r in solved.schedule_after if r.get("state") == "BACKFILL_RUN"]
        bf_ro_ids = [r["ro_id"] for r in bf_rows]
        if not stalled_ro.vehicle_movable:
            staging_req = "Vehicle immovable — remains on lift (0m staging)"
        elif solved.cascaded_to_bay:
            staging_req = f"Move {stalled_ro.ro_id} from {bay_label} to {solved.cascaded_to_bay} ({solved.movement_minutes}m)"
        elif bf_rows:
            staging_req = f"Stage {stalled_ro.ro_id} off-lift for {solved.movement_minutes}m during backfill"
        else:
            staging_req = "Hold in bay (no vehicle movement)"

        plans.append(
            {
                "store_id": sid,
                "store_name": opt["store_name"],
                "store_code": opt["store_code"],
                "distance_miles": opt.get("distance_miles", 0.0),
                "fitment_status": fitment_label,
                "reservable_stock": live_avail,
                "cached_stock": cached_avail,
                "stock_freshness": freshness_label,
                "eta_minutes": eta,
                "eta_uncertainty_minutes": eta_uncertainty_minutes,
                "worst_case_eta_minutes": eta + max(0, eta_uncertainty_minutes),
                "courier_cost_usd": fee,
                "feasible": solved.feasible,
                "infeasible_reason": None if solved.feasible else solved.reason,
                "projected_completion_minutes": solved.projected_completion_minutes,
                "projected_completion_clock": solved.projected_completion_clock,
                "worst_case_completion_minutes": solved.worst_case_completion_minutes,
                "worst_case_completion_clock": solved.worst_case_completion_clock,
                "promised_completion_minutes": solved.promised_completion_minutes,
                "promised_clock": fmt_clock(solved.promised_completion_minutes),
                "promise_preserved": solved.promise_preserved,
                "promise_preserved_under_uncertainty": solved.promise_preserved_under_uncertainty,
                "promise_margin_minutes": solved.promise_margin_minutes,
                "backfill_minutes": solved.backfill_transit_minutes,
                "backfill_transit_minutes": solved.backfill_transit_minutes,
                "backfill_jobs_count": len(bf_rows),
                "backfill_ro_ids": bf_ro_ids,
                "changed_assignments_count": solved.changed_assignments_count,
                "preserved_assignments_count": solved.preserved_assignments_count,
                "schedule_change_penalty_usd": solved.schedule_change_penalty_usd,
                "movement_minutes": solved.movement_minutes,
                "staging_cost_usd": solved.swap_buffer_usd,
                "staging_requirements": staging_req,
                "gross_capacity_value_usd": solved.gross_recovered_usd,
                "net_capacity_value_usd": solved.net_saved_usd,
                "requires_manager_approval": fee > 75.0,
                "assigned_bay_label": solved.assigned_bay_label or bay_label,
                "cascaded_to_bay": solved.cascaded_to_bay,
                "selected": False,
                "selection_reason": "",
                "infeasibility_options": solved.infeasibility_options,
                "courier_mode": fleet["courier_mode"],
                "is_ev_courier": fleet["is_ev_courier"],
                "co2_avoided_kg": fleet["co2_avoided_kg"],
                "embodied_co2_saved_kg": embodied_co2,
                "total_co2_saved_kg": round(fleet["co2_avoided_kg"] + embodied_co2, 2),
                "part_condition": part_condition,
                "circular_savings_usd": circular_savings,
                "certification": opt.get("certification"),
            }
        )

    feasible_plans = [p for p in plans if p["feasible"]]
    feasible_plans.sort(key=lambda p: _plan_rank_key(p, objective))

    def _build_strategy_alternatives() -> List[Dict[str, Any]]:
        strategies = [
            ("lowest_cost_feasible", "Lowest-cost feasible recovery", "lowest_transfer_cost"),
            ("earliest_feasible_completion", "Earliest feasible completion", "earliest_completion"),
            (
                "delay_resilient_feasible",
                f"Delay-resilient (+{eta_uncertainty_minutes}m buffer)",
                "delay_resilient",
            ),
        ]
        rejected_notes = [
            f"{p['store_name']} (${p['courier_cost_usd']:.0f}, {p['eta_minutes']}m ETA): {p['infeasible_reason'] or 'Infeasible'}"
            for p in plans
            if not p["feasible"]
        ]
        alts: List[Dict[str, Any]] = []
        for s_key, s_label, s_obj in strategies:
            if s_obj == "delay_resilient":
                pool = [p for p in feasible_plans if p["promise_preserved_under_uncertainty"]]
            else:
                pool = list(feasible_plans)
            if not pool:
                alts.append(
                    {
                        "strategy_key": s_key,
                        "strategy_label": s_label,
                        "feasible": False,
                        "store_id": None,
                        "store_name": "No feasible supplier",
                        "selection_reason": f"No supplier preserves customer promise for '{s_label}'.",
                        "rejected_reasons": rejected_notes,
                    }
                )
                continue
            pool_sorted = sorted(pool, key=lambda p: _plan_rank_key(p, s_obj))
            top = dict(pool_sorted[0])
            top["strategy_key"] = s_key
            top["strategy_label"] = s_label
            top["rejected_reasons"] = rejected_notes
            alts.append(top)
        return alts

    selected_plan = feasible_plans[0] if feasible_plans else None
    if selected_plan is None:
        # Pick the closest store option only as context for reporting why no safe plan exists
        plans.sort(key=lambda p: (0 if p["reservable_stock"] > 0 else 1, p["eta_minutes"], p["courier_cost_usd"]))
        fallback_solver = solver_by_store.get(plans[0]["store_id"]) if plans else None
        fallback_opt = option_by_store.get(plans[0]["store_id"]) if plans and plans[0]["reservable_stock"] > 0 else None
        summary = (
            plans[0]["infeasible_reason"]
            if plans and plans[0].get("infeasible_reason")
            else "No safe plan satisfies fitment, resource, and customer-promise constraints."
        )
        infeas_opts = (
            fallback_solver.infeasibility_options
            if fallback_solver and fallback_solver.infeasibility_options
            else (plans[0].get("infeasibility_options", []) if plans else [])
        )
        ev_list = _build_decision_evidence(
            plans=plans,
            selected_plan=None,
            stalled_ro=stalled_ro,
            bay_label=bay_label,
            bay_tech_certs=bay_tech_certs,
            bay_lift_type=bay_lift_type,
            promised_completion_minutes=promised_completion_minutes,
        )
        return JointPlanResult(
            selected_option=fallback_opt,
            selected_solver=fallback_solver,
            supplier_plans=plans,
            ranked_options=[opt for opt in candidate_options if int(opt.get("live_avail", 0)) > 0],
            decision_priorities=fallback_solver.decision_priorities if fallback_solver else [],
            selection_summary=summary,
            alternative_plans=_build_strategy_alternatives(),
            infeasibility_options=infeas_opts,
            decision_evidence=ev_list,
        )

    selected_plan["selected"] = True
    winner_id = selected_plan["store_id"]
    winner_solver = solver_by_store[winner_id]
    winner_opt = option_by_store[winner_id]

    others = [p for p in plans if p["store_id"] != winner_id]
    comparison_notes: List[str] = []
    for alt in others:
        if alt["reservable_stock"] <= 0:
            alt["selection_reason"] = "0 live stock available."
            comparison_notes.append(f"{alt['store_name']} has 0 live stock")
        elif not alt["feasible"]:
            alt["selection_reason"] = f"Misses promise ({alt['promised_clock']}) or fails bay/tech constraints."
            comparison_notes.append(f"{alt['store_name']} ({alt['eta_minutes']}m ETA, ${alt['courier_cost_usd']:.0f}) cannot meet {alt['promised_clock']} promise")
        else:
            diff_net = selected_plan["net_capacity_value_usd"] - alt["net_capacity_value_usd"]
            alt["selection_reason"] = (
                f"Feasible (finishes {alt['projected_completion_clock']}), "
                f"est. net capacity ${alt['net_capacity_value_usd']:.2f} vs ${selected_plan['net_capacity_value_usd']:.2f}."
            )
            comparison_notes.append(
                f"{alt['store_name']} (${alt['courier_cost_usd']:.0f}, {alt['eta_minutes']}m ETA, finishes {alt['projected_completion_clock']})"
            )

    winner_note = (
        f"Recommended {selected_plan['store_name']}: {selected_plan['eta_minutes']}m ETA, "
        f"${selected_plan['courier_cost_usd']:.0f} transfer, finishes by {selected_plan['projected_completion_clock']} "
        f"({selected_plan['backfill_minutes']}m backfill, est. net ${selected_plan['net_capacity_value_usd']:.2f})"
    )
    if comparison_notes:
        winner_note += f" — beats {'; '.join(comparison_notes)}."
    selected_plan["selection_reason"] = winner_note

    # Order plans cleanly with winner first, then feasible, then infeasible
    plans.sort(key=lambda p: (0 if p["selected"] else (1 if p["feasible"] else 2), p["eta_minutes"], p["courier_cost_usd"]))

    ranked_with_schedule = []
    for p in plans:
        if p["reservable_stock"] > 0:
            base = dict(option_by_store[p["store_id"]])
            base["feasible"] = p["feasible"]
            base["projected_completion_clock"] = p["projected_completion_clock"]
            base["net_capacity_value_usd"] = p["net_capacity_value_usd"]
            base["promise_preserved"] = p["promise_preserved"]
            ranked_with_schedule.append(base)

    ev_list = _build_decision_evidence(
        plans=plans,
        selected_plan=selected_plan,
        stalled_ro=stalled_ro,
        bay_label=bay_label,
        bay_tech_certs=bay_tech_certs,
        bay_lift_type=bay_lift_type,
        promised_completion_minutes=promised_completion_minutes,
    )
    return JointPlanResult(
        selected_option=winner_opt,
        selected_solver=winner_solver,
        supplier_plans=plans,
        ranked_options=ranked_with_schedule,
        decision_priorities=winner_solver.decision_priorities,
        selection_summary=winner_note,
        alternative_plans=_build_strategy_alternatives(),
        infeasibility_options=[],
        decision_evidence=ev_list,
    )
