"""'Beat Popcorn' interactive judge challenge evaluator."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from .arc_client import get_arc_client
from .database import RepairOrder, ServiceBay, Technician
from .domain_fitment import verify_vin_fitment
from .planner import evaluate_supplier_plans
from .scenarios import get_scenario_spec
from .solver import JobCandidate, SpilloverBayOption, fmt_clock, solve_bay_schedule
from .sustainability import compute_courier_sustainability, get_circular_listings


def _window_end_offset(scheduled_window: str) -> Optional[int]:
    try:
        _, end_clk = (scheduled_window or "").replace("–", "-").split("-")
        h, m = map(int, end_clk.strip().split(":"))
        return max(30, min(390, (h * 60 + m) - 630))
    except Exception:
        return None


def run_beat_popcorn_challenge(
    db: Session,
    *,
    ro_id: str,
    scenario: str,
    judge_store_id: str,
    judge_bay_id: str,
    judge_tech_id: str,
    allow_circular: bool = False,
    tenant_id: str = "TENANT-DEMO",
    promised_completion_minutes: Optional[int] = None,
) -> Dict[str, Any]:
    """Compare a manual judge pick (supplier + bay + tech) vs Popcorn's CP-SAT joint solver on identical inputs."""
    ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id, RepairOrder.tenant_id == tenant_id).first()
    if not ro:
        raise ValueError(f"Repair order {ro_id} not found")

    bay = db.query(ServiceBay).filter(ServiceBay.id == judge_bay_id, ServiceBay.tenant_id == tenant_id).first()
    if not bay:
        raise ValueError(f"Service bay {judge_bay_id} not found")

    tech = db.query(Technician).filter(Technician.id == judge_tech_id, Technician.tenant_id == tenant_id).first()
    if not tech:
        raise ValueError(f"Technician {judge_tech_id} not found")

    spec = get_scenario_spec(scenario)
    if spec:
        promised_minutes = int(spec.get("promised_completion_minutes", 390))
        if promised_completion_minutes is not None:
            promised_minutes = min(promised_minutes, int(promised_completion_minutes))
        eff_duration = int(spec.get("repair_duration_minutes", ro.duration_minutes))
        unavailable = [tuple(iv) for iv in (spec.get("unavailable_intervals") or [])]
    else:
        win_end = _window_end_offset(ro.scheduled_window)
        promised_minutes = (
            int(promised_completion_minutes)
            if promised_completion_minutes is not None
            else (win_end if win_end is not None else 390)
        )
        eff_duration = ro.duration_minutes
        unavailable = []

    stalled_ro = JobCandidate(
        ro_id=ro.id,
        vehicle=ro.vehicle,
        required_cert=ro.required_cert,
        duration_minutes=eff_duration,
        part_ready=False,
        priority=ro.priority,
        same_day_sla=ro.same_day_sla,
        labour_rate=ro.labour_rate,
        promised_completion_minutes=promised_minutes,
        required_lift_type=bay.lift_type if bay.id == ro.bay_id else None,
    )

    if spec and spec.get("backfill_overrides"):
        backfill_jobs = [
            JobCandidate(
                ro_id=b["ro_id"],
                vehicle=b["vehicle"],
                required_cert=b["required_cert"],
                duration_minutes=int(b["duration_minutes"]),
                part_ready=True,
                priority="STANDARD",
                same_day_sla=True,
                labour_rate=ro.labour_rate,
                promised_completion_minutes=int(b.get("promised_completion_minutes", 390)),
                stock_verified=True,
            )
            for b in spec["backfill_overrides"]
        ]
    else:
        rows = (
            db.query(RepairOrder)
            .filter(RepairOrder.tenant_id == tenant_id, RepairOrder.status == "QUEUED", RepairOrder.id != ro.id)
            .all()
        )
        backfill_jobs = [
            JobCandidate(
                ro_id=r.id,
                vehicle=r.vehicle,
                required_cert=r.required_cert,
                duration_minutes=r.duration_minutes,
                part_ready=True,
                priority=r.priority,
                same_day_sla=r.same_day_sla,
                labour_rate=r.labour_rate,
                promised_completion_minutes=_window_end_offset(r.scheduled_window) or 390,
            )
            for r in rows
        ]

    options, _, _ = get_arc_client().fetch_sister_options(
        db=db,
        part_id=ro.required_part_id,
        qty=ro.required_qty,
        scenario=scenario,
        include_out_of_stock=True,
    )
    if allow_circular and not any(int(o.get("live_avail", 0)) > 0 for o in options):
        circ = get_circular_listings(ro.required_part_id)
        if circ:
            options = circ

    judge_opt = next((o for o in options if o["store_id"] == judge_store_id), None)
    tech_certs = [c.strip() for c in tech.certifications.split(",") if c.strip()]
    failure_reasons: List[str] = []

    if judge_opt is None or int(judge_opt.get("live_avail", 0)) < ro.required_qty:
        failure_reasons.append(f"{judge_store_id} has 0 live reservable units of {ro.required_part_id}.")

    if ro.required_cert not in tech_certs:
        failure_reasons.append(
            f"{tech.name} ({', '.join(tech_certs)}) lacks required {ro.required_cert} certification."
        )

    primary_bay = db.query(ServiceBay).filter(ServiceBay.id == ro.bay_id, ServiceBay.tenant_id == tenant_id).first()
    required_lift = primary_bay.lift_type if primary_bay else bay.lift_type
    stalled_ro.required_lift_type = required_lift

    bays_by_id = {
        b.id: b for b in db.query(ServiceBay).filter(ServiceBay.tenant_id == tenant_id).all()
    }
    commitments = (
        db.query(RepairOrder)
        .filter(
            RepairOrder.tenant_id == tenant_id,
            RepairOrder.id != ro.id,
            RepairOrder.status.in_(["SCHEDULED", "RUNNING", "STALLED", "PARKED"]),
        )
        .all()
    )

    def _busy_for(target_bay: ServiceBay, tech_id: Optional[str] = None) -> List[tuple[int, int]]:
        effective_tech_id = tech_id if tech_id is not None else target_bay.assigned_tech_id
        ivs: List[tuple[int, int]] = []
        for order in commitments:
            booked = bays_by_id.get(order.bay_id)
            same_bay = order.bay_id == target_bay.id
            same_tech = bool(effective_tech_id and booked and booked.assigned_tech_id == effective_tech_id)
            if same_bay or same_tech:
                try:
                    s_clk, e_clk = order.scheduled_window.replace("–", "-").split("-")
                    def _off(clk: str) -> int:
                        h, m = map(int, clk.strip().split(":"))
                        return h * 60 + m - 630
                    lo, hi = max(0, _off(s_clk)), min(390, _off(e_clk))
                    if lo < hi:
                        ivs.append((lo, hi))
                except ValueError:
                    ivs.append((0, 390))
        return ivs
    if required_lift and bay.lift_type.lower() != required_lift.lower():
        failure_reasons.append(
            f"{bay.label} has {bay.lift_type}, incompatible with {ro.id} ({required_lift})."
        )

    judge_eta = int(judge_opt["eta_minutes"]) if judge_opt else 95
    judge_fee = float(judge_opt["courier_fee"]) if judge_opt else 0.0
    judge_fleet = compute_courier_sustainability(judge_store_id, float(judge_opt.get("distance_miles", 0.0)) if judge_opt else 0.0)
    judge_busy = [*_busy_for(bay, tech_id=judge_tech_id), *(unavailable if bay.id == ro.bay_id else [])]

    judge_solver = None
    if not failure_reasons:
        judge_solver = solve_bay_schedule(
            stalled_ro=stalled_ro,
            backfill_jobs=backfill_jobs,
            bay_label=bay.label,
            bay_tech_certs=tech_certs,
            bay_lift_type=bay.lift_type,
            part_eta_minutes=judge_eta,
            courier_cost_usd=judge_fee,
            unavailable_intervals=judge_busy,
            promised_completion_minutes=promised_minutes,
            primary_bay_id=bay.id,
            movement_minutes=5,
            eta_uncertainty_minutes=15,
        )
        if not judge_solver.feasible:
            failure_reasons.append(judge_solver.reason)

    judge_feasible = bool(not failure_reasons and judge_solver and judge_solver.feasible)
    judge_net = round(judge_solver.net_saved_usd, 2) if judge_feasible and judge_solver else 0.0
    judge_backfill = judge_solver.backfill_transit_minutes if judge_feasible and judge_solver else 0
    judge_finish = judge_solver.projected_completion_clock if judge_feasible and judge_solver else None

    # Now evaluate Popcorn's full CP-SAT Joint Planner on the exact same inputs
    prim_tech = (
        db.query(Technician).filter(Technician.id == primary_bay.assigned_tech_id).first()
        if primary_bay and primary_bay.assigned_tech_id
        else tech
    )
    prim_certs = [c.strip() for c in prim_tech.certifications.split(",")] if prim_tech else tech_certs
    spillovers = []
    for sb in db.query(ServiceBay).filter(ServiceBay.tenant_id == tenant_id, ServiceBay.id != ro.bay_id, ServiceBay.status == "ACTIVE").all():
        st = db.query(Technician).filter(Technician.id == sb.assigned_tech_id).first() if sb.assigned_tech_id else None
        if st:
            spillovers.append(
                SpilloverBayOption(
                    bay_id=sb.id,
                    bay_label=sb.label,
                    tech_name=st.name,
                    tech_certs=[c.strip() for c in st.certifications.split(",") if c.strip()],
                    slack_minutes=390,
                    unavailable_intervals=_busy_for(sb),
                    lift_type=sb.lift_type,
                )
            )

    vin_fit = verify_vin_fitment(ro.required_part_id, ro.vehicle, ro.vin, ro.id, tenant_id=tenant_id)
    joint = evaluate_supplier_plans(
        candidate_options=options,
        vin_fitment=vin_fit,
        stalled_ro=stalled_ro,
        backfill_jobs=backfill_jobs,
        bay_label=primary_bay.label if primary_bay else bay.label,
        bay_tech_certs=prim_certs,
        bay_lift_type=primary_bay.lift_type if primary_bay else bay.lift_type,
        spillover_bays=spillovers,
        primary_bay_id=ro.bay_id,
        unavailable_intervals=[*(_busy_for(primary_bay) if primary_bay else []), *unavailable],
        promised_completion_minutes=promised_minutes,
        movement_minutes=5,
        eta_uncertainty_minutes=15,
    )

    pop_solver = joint.selected_solver
    pop_opt = joint.selected_option
    pop_feasible = bool(pop_solver and pop_solver.feasible and pop_opt)
    pop_net = round(pop_solver.net_saved_usd, 2) if pop_feasible else 0.0
    pop_backfill = pop_solver.backfill_transit_minutes if pop_feasible else 0
    pop_finish = pop_solver.projected_completion_clock if pop_feasible else None
    pop_fleet = compute_courier_sustainability(
        str(pop_opt["store_id"]) if pop_opt else "",
        float(pop_opt.get("distance_miles", 0.0)) if pop_opt else 0.0,
    )

    if pop_feasible and not judge_feasible:
        winner = "POPCORN"
        verdict = f"Popcorn wins: your pick failed ({failure_reasons[0]}), while Popcorn preserved {fmt_clock(promised_minutes)} via {pop_opt['store_name']}."
    elif not pop_feasible and not judge_feasible:
        winner = "TIE"
        verdict = "Both picks are infeasible under current constraints — existing schedule preserved safely."
    elif judge_feasible and (not pop_feasible or judge_net > pop_net):
        winner = "JUDGE"
        verdict = f"You beat Popcorn by +${judge_net - pop_net:.2f} est. net capacity!"
    elif abs(judge_net - pop_net) < 0.01 and judge_backfill == pop_backfill and judge_finish == pop_finish:
        winner = "TIE"
        verdict = "Exact tie! You matched Popcorn's optimal CP-SAT schedule."
    else:
        winner = "POPCORN"
        verdict = (
            f"Popcorn wins by +${pop_net - judge_net:.2f} est. net capacity "
            f"({pop_backfill}m vs {judge_backfill}m backfill, finishes {pop_finish})."
        )

    return {
        "ro_id": ro.id,
        "promised_clock": fmt_clock(promised_minutes),
        "winner": winner,
        "verdict": verdict,
        "judge_pick": {
            "store_id": judge_store_id,
            "store_name": judge_opt["store_name"] if judge_opt else judge_store_id,
            "bay_id": bay.id,
            "bay_label": bay.label,
            "tech_id": tech.id,
            "tech_name": tech.name,
            "feasible": judge_feasible,
            "failure_reasons": failure_reasons,
            "eta_minutes": judge_eta,
            "courier_cost_usd": judge_fee,
            "projected_completion_clock": judge_finish,
            "idle_minutes_recovered": judge_backfill,
            "net_capacity_usd": judge_net,
            "co2_avoided_kg": judge_fleet["co2_avoided_kg"],
        },
        "popcorn_pick": {
            "store_id": pop_opt["store_id"] if pop_opt else None,
            "store_name": pop_opt["store_name"] if pop_opt else "No safe supplier",
            "bay_id": pop_solver.assigned_bay_id if pop_solver else ro.bay_id,
            "bay_label": pop_solver.assigned_bay_label if pop_solver else bay.label,
            "tech_name": prim_tech.name if prim_tech else tech.name,
            "feasible": pop_feasible,
            "eta_minutes": pop_opt["eta_minutes"] if pop_opt else None,
            "courier_cost_usd": pop_opt["courier_fee"] if pop_opt else 0.0,
            "projected_completion_clock": pop_finish,
            "idle_minutes_recovered": pop_backfill,
            "net_capacity_usd": pop_net,
            "co2_avoided_kg": pop_fleet["co2_avoided_kg"],
            "evidence": joint.decision_evidence,
        },
    }
