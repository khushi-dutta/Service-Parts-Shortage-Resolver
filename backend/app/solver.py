from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class JobCandidate:
    ro_id: str
    vehicle: str
    required_cert: str
    duration_minutes: int
    part_ready: bool
    priority: str
    same_day_sla: bool
    labour_rate: float
    promised_completion_minutes: int = 390
    vehicle_movable: bool = True
    required_lift_type: Optional[str] = None
    stock_verified: bool = True
    local_stock_qty: int = 1


@dataclass
class SpilloverBayOption:
    bay_id: str
    bay_label: str
    tech_name: str
    tech_certs: List[str]
    slack_minutes: int = 90
    unavailable_intervals: List[Tuple[int, int]] = field(default_factory=list)
    lift_type: str = "Heavy Two-Post Lift"
    tech_breaks: List[Tuple[int, int]] = field(default_factory=list)


@dataclass
class SolverOutput:
    feasible: bool
    reason: str
    schedule_after: List[Dict[str, Any]]
    timeline: List[Dict[str, Any]]
    constraints_checked: List[str]
    swap_buffer_usd: float
    gross_recovered_usd: float
    net_saved_usd: float
    before_loss_usd: float
    same_day_preserved: bool
    solver_telemetry: Dict[str, Any] = field(default_factory=dict)
    assigned_bay_id: Optional[str] = None
    assigned_bay_label: Optional[str] = None
    cascaded_to_bay: Optional[str] = None
    projected_completion_minutes: Optional[int] = None
    projected_completion_clock: Optional[str] = None
    worst_case_completion_minutes: Optional[int] = None
    worst_case_completion_clock: Optional[str] = None
    promised_completion_minutes: int = 390
    promise_preserved: bool = False
    promise_preserved_under_uncertainty: bool = False
    promise_margin_minutes: Optional[int] = None
    backfill_minutes: int = 0
    backfill_transit_minutes: int = 0
    repair_delay_minutes: int = 0
    movement_minutes: int = 5
    eta_uncertainty_minutes: int = 0
    decision_priorities: List[str] = field(default_factory=list)
    changed_assignments_count: int = 0
    preserved_assignments_count: int = 0
    schedule_change_penalty_usd: float = 0.0
    infeasibility_options: List[Dict[str, Any]] = field(default_factory=list)


def merge_busy_intervals(intervals: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    merged: List[Tuple[int, int]] = []
    for start, end in sorted(intervals):
        if start < 0 or end <= start:
            raise ValueError("Availability intervals require 0 <= start < end.")
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def fmt_clock(offset: int, base_hour: int = 10, base_min: int = 30) -> str:
    tot = base_hour * 60 + base_min + offset
    return f"{tot // 60:02d}:{tot % 60:02d}"


def _fmt_slot(start_offset: int, end_offset: int, base_hour: int = 10, base_min: int = 30) -> str:
    return f"{fmt_clock(start_offset, base_hour, base_min)}–{fmt_clock(end_offset, base_hour, base_min)}"


def _next_available_start(earliest: int, duration: int, busy: List[Tuple[int, int]]) -> int:
    cursor = earliest
    for lo, hi in busy:
        if cursor < hi and cursor + duration > lo:
            cursor = hi
    return cursor


def _lift_matches(required_lift: Optional[str], bay_lift: Optional[str]) -> bool:
    if not required_lift or not bay_lift:
        return True
    return required_lift.strip().lower() == bay_lift.strip().lower()


def _build_infeasibility_options(
    stalled_ro: JobCandidate,
    effective_eta: int,
    shift_remaining_minutes: int,
    primary_bay_blocked: bool,
    primary_cert_ok: bool,
    primary_lift_ok: bool,
    bay_lift_type: Optional[str],
    spillover_bays: Optional[List[SpilloverBayOption]],
    eta_uncertainty_minutes: int = 0,
) -> List[Dict[str, Any]]:
    options: List[Dict[str, Any]] = []
    earliest_finish = effective_eta + stalled_ro.duration_minutes
    if earliest_finish > shift_remaining_minutes:
        needed_min = earliest_finish - shift_remaining_minutes
        suggested_promise = fmt_clock(earliest_finish + max(0, eta_uncertainty_minutes))
        options.append(
            {
                "action_key": "EXTEND_PROMISE",
                "title": f"Request revised customer promise (~{suggested_promise})",
                "detail": (
                    f"Fastest arrival ({effective_eta}m) + repair ({stalled_ro.duration_minutes}m) "
                    f"needs {needed_min}m beyond {fmt_clock(shift_remaining_minutes)}."
                ),
            }
        )
    if primary_bay_blocked and not stalled_ro.vehicle_movable:
        options.append(
            {
                "action_key": "CLEAR_MOVABILITY",
                "title": "Keep vehicle on lift or perform manual tow prep",
                "detail": f"{stalled_ro.ro_id} is marked immovable while its primary bay is blocked.",
            }
        )
    if not primary_cert_ok:
        options.append(
            {
                "action_key": "REASSIGN_TECH",
                "title": f"Assign technician with {stalled_ro.required_cert} certification",
                "detail": "Primary technician lacks required certification and compatible spillover bays are full.",
            }
        )
    if not primary_lift_ok:
        options.append(
            {
                "action_key": "REASSIGN_LIFT",
                "title": f"Wait for {stalled_ro.required_lift_type} bay opening",
                "detail": f"Current bay lift ({bay_lift_type or 'untyped'}) cannot accommodate {stalled_ro.required_lift_type}.",
            }
        )
    if not options:
        options.append(
            {
                "action_key": "NEXT_DAY_WAITLIST",
                "title": "Re-promise for next available slot / next-day replenishment",
                "detail": "No cert-matched bay capacity remains before shift end.",
            }
        )
    return options


def _build_infeasible_output(
    stalled_ro: JobCandidate,
    reason_detail: str,
    constraints_checked: List[str],
    before_loss_usd: float,
    solver_telemetry: Dict[str, Any],
    promised_completion_minutes: int = 390,
    movement_minutes: int = 5,
    eta_uncertainty_minutes: int = 0,
    decision_priorities: Optional[List[str]] = None,
    infeasibility_options: Optional[List[Dict[str, Any]]] = None,
) -> SolverOutput:
    return SolverOutput(
        feasible=False,
        reason=(
            f"No safe plan found: {reason_detail} "
            "Existing schedule preserved — human escalation triggered."
        ),
        schedule_after=[
            {
                "slot": "10:30–13:00",
                "ro_id": stalled_ro.ro_id,
                "vehicle": stalled_ro.vehicle,
                "state": "PRESERVED_HOLD",
                "schedule_status": "PROPOSED_HOLD",
                "detail": "Existing schedule preserved; awaiting service advisor decision.",
            }
        ],
        timeline=[
            {
                "badge": "NO SAFE PLAN",
                "title": "Constraint Check — Preserved",
                "detail": reason_detail,
            },
            {
                "badge": "HUMAN HANDOFF",
                "title": "Advisor Escalation",
                "detail": "Manual re-bay or customer re-promise required",
            },
        ],
        constraints_checked=constraints_checked,
        swap_buffer_usd=0.0,
        gross_recovered_usd=0.0,
        net_saved_usd=0.0,
        before_loss_usd=float(before_loss_usd),
        same_day_preserved=False,
        solver_telemetry=solver_telemetry,
        promised_completion_minutes=promised_completion_minutes,
        promise_preserved=False,
        promise_preserved_under_uncertainty=False,
        movement_minutes=movement_minutes,
        eta_uncertainty_minutes=eta_uncertainty_minutes,
        decision_priorities=decision_priorities or [],
        infeasibility_options=infeasibility_options or [],
    )


def solve_bay_schedule(
    stalled_ro: JobCandidate,
    backfill_jobs: List[JobCandidate],
    bay_label: str,
    bay_tech_certs: List[str],
    part_eta_minutes: int,
    courier_cost_usd: float,
    force_infeasible: bool = False,
    vip_locked: bool = False,
    spillover_bays: Optional[List[SpilloverBayOption]] = None,
    primary_bay_blocked: bool = False,
    primary_bay_id: Optional[str] = None,
    unavailable_intervals: Optional[List[Tuple[int, int]]] = None,
    promised_completion_minutes: int = 390,
    bay_lift_type: Optional[str] = None,
    tech_breaks: Optional[List[Tuple[int, int]]] = None,
    movement_minutes: int = 5,
    eta_uncertainty_minutes: int = 0,
    protect_eta_uncertainty: bool = False,
    objective: str = "protect_promise_then_earliest_finish",
    previous_assigned_bay_id: Optional[str] = None,
    previous_backfill_ro_ids: Optional[List[str]] = None,
    schedule_change_penalty_usd: float = 12.0,
) -> SolverOutput:
    """
    Google OR-Tools CP-SAT interval constraint scheduler for service bay recovery.

    Decision priorities (explicit):
      1. Safety, certification, lift compatibility, vehicle movability, and non-overlapping
         bay/technician/break intervals.
      2. Protect customer promised completion time (and backfill job deadlines).
      3. Optimize selected business objective (`protect_promise_then_earliest_finish`,
         `net_capacity`, `earliest_completion`, `lowest_transfer_cost`, or `delay_resilient`),
         applying a schedule-change penalty to avoid unnecessary reassignments.
    """
    decision_priorities = [
        "1. Hard constraints: safety/VIP SLA, tech certs, lift compatibility, movability, breaks & non-overlap",
        "2. Deadlines: primary customer promise and backfill job deadlines",
        f"3. Objective: {objective}",
    ]
    effective_movement_min = 0 if (vip_locked or not stalled_ro.vehicle_movable) else max(0, int(movement_minutes))

    constraints_checked = [
        f"bay={bay_label} capacity=1 (AddNoOverlap interval model)",
        f"tech_certs={','.join(bay_tech_certs)}",
        f"stalled_ro={stalled_ro.ro_id} part_eta={part_eta_minutes}m (uncertainty=+{eta_uncertainty_minutes}m)",
        f"vehicle_movable={stalled_ro.vehicle_movable} movement={effective_movement_min}m",
        f"same_day_sla={stalled_ro.same_day_sla} promise={fmt_clock(min(390, promised_completion_minutes))}",
    ]
    if stalled_ro.required_lift_type or bay_lift_type:
        constraints_checked.append(
            f"lift_compatibility=required:{stalled_ro.required_lift_type or 'ANY'} bay:{bay_lift_type or 'ANY'}"
        )
    if primary_bay_blocked:
        constraints_checked.append("primary_bay_blocked=True (cross-bay cascade enabled)")
    if tech_breaks:
        constraints_checked.append(f"tech_breaks={len(tech_breaks)}")

    blockage_hours = round(stalled_ro.duration_minutes / 60.0, 2)
    before_loss_usd = round(blockage_hours * stalled_ro.labour_rate)

    # Shift remaining horizon from 10:30 to 17:00 = 390 minutes
    shift_remaining_minutes = min(390, promised_completion_minutes)
    merged_primary_busy = merge_busy_intervals([*(unavailable_intervals or []), *(tech_breaks or [])])

    effective_eta = part_eta_minutes + (max(0, eta_uncertainty_minutes) if protect_eta_uncertainty else 0)
    earliest_possible_start = max(effective_movement_min, effective_eta)
    exceeds_same_day_shift = earliest_possible_start + stalled_ro.duration_minutes > shift_remaining_minutes

    primary_lift_ok = _lift_matches(stalled_ro.required_lift_type, bay_lift_type)
    primary_cert_ok = stalled_ro.required_cert in bay_tech_certs
    computed_infeas_options = _build_infeasibility_options(
        stalled_ro=stalled_ro,
        effective_eta=effective_eta,
        shift_remaining_minutes=shift_remaining_minutes,
        primary_bay_blocked=primary_bay_blocked,
        primary_cert_ok=primary_cert_ok,
        primary_lift_ok=primary_lift_ok,
        bay_lift_type=bay_lift_type,
        spillover_bays=spillover_bays,
        eta_uncertainty_minutes=eta_uncertainty_minutes,
    )

    if force_infeasible or exceeds_same_day_shift:
        reason_detail = (
            f"ETA ({effective_eta}m) + repair ({stalled_ro.duration_minutes}m) exceeds promise window ({shift_remaining_minutes}m)."
            if exceeds_same_day_shift
            else "No cert-matched and deadline-safe schedule feasible."
        )
        constraints_checked.append(f"cp_sat_status=INFEASIBLE ({reason_detail})")
        return _build_infeasible_output(
            stalled_ro=stalled_ro,
            reason_detail=reason_detail,
            constraints_checked=constraints_checked,
            before_loss_usd=float(before_loss_usd),
            solver_telemetry={"engine": "OR-Tools CP-SAT", "status": "INFEASIBLE"},
            promised_completion_minutes=shift_remaining_minutes,
            movement_minutes=effective_movement_min,
            eta_uncertainty_minutes=eta_uncertainty_minutes,
            decision_priorities=decision_priorities,
            infeasibility_options=computed_infeas_options,
        )

    if vip_locked and (
        primary_bay_blocked
        or not primary_cert_ok
        or not primary_lift_ok
        or any(start < effective_eta + stalled_ro.duration_minutes and end > 0 for start, end in merged_primary_busy)
    ):
        return _build_infeasible_output(
            stalled_ro,
            "VIP bay is blocked, lift-incompatible, or technician lacks required certification.",
            constraints_checked,
            before_loss_usd,
            {"engine": "Constraint validation", "status": "INFEASIBLE"},
            promised_completion_minutes=shift_remaining_minutes,
            movement_minutes=0,
            eta_uncertainty_minutes=eta_uncertainty_minutes,
            decision_priorities=decision_priorities,
            infeasibility_options=computed_infeas_options,
        )

    if vip_locked:
        constraints_checked.append("priority=VIP/SAFETY_CRITICAL -> bay SLA locked (no park/swap)")
        gross_recovered = 0.0
        net_saved = round(gross_recovered - courier_cost_usd, 2)
        proj_end = effective_eta + stalled_ro.duration_minutes
        worst_eta = part_eta_minutes + max(0, eta_uncertainty_minutes)
        worst_end = _next_available_start(worst_eta, stalled_ro.duration_minutes, merged_primary_busy) + stalled_ro.duration_minutes
        return SolverOutput(
            feasible=True,
            reason=(
                f"VIP / Safety-critical priority escalation: Bay SLA locked, expedited transfer proposed "
                f"(projected finish {fmt_clock(proj_end)})."
            ),
            schedule_after=[
                {
                    "slot": _fmt_slot(0, effective_eta),
                    "ro_id": stalled_ro.ro_id,
                    "vehicle": stalled_ro.vehicle,
                    "state": "SLA_LOCKED",
                    "schedule_status": "PROPOSED",
                    "detail": f"Bay held under safety/VIP lock while part arrives in {effective_eta}m (proposed).",
                },
                {
                    "slot": _fmt_slot(effective_eta, proj_end),
                    "ro_id": stalled_ro.ro_id,
                    "vehicle": stalled_ro.vehicle,
                    "state": "PRIORITY_ACTIVE",
                    "schedule_status": "PROPOSED",
                    "detail": f"Proposed priority installation after arrival; projected finish {fmt_clock(proj_end)}.",
                },
            ],
            timeline=[
                {
                    "badge": "PROPOSED · VIP HOLD",
                    "title": f"{stalled_ro.ro_id} bay SLA locked",
                    "detail": "VIP / safety-critical bay hold",
                },
                {
                    "badge": f"ETA +{effective_eta}m",
                    "title": "Expedited courier window",
                    "detail": "Pending reservation & dispatch",
                },
                {
                    "badge": f"PROJECTED {fmt_clock(proj_end)}",
                    "title": f"{stalled_ro.ro_id} projected finish",
                    "detail": f"Promise {fmt_clock(shift_remaining_minutes)} preserved",
                },
            ],
            constraints_checked=constraints_checked,
            swap_buffer_usd=0.0,
            gross_recovered_usd=gross_recovered,
            net_saved_usd=net_saved,
            before_loss_usd=float(before_loss_usd),
            same_day_preserved=True,
            solver_telemetry={"engine": "Constraint validation", "status": "VIP_SLA_LOCKED"},
            assigned_bay_id=primary_bay_id,
            assigned_bay_label=bay_label,
            cascaded_to_bay=None,
            projected_completion_minutes=proj_end,
            projected_completion_clock=fmt_clock(proj_end),
            worst_case_completion_minutes=worst_end,
            worst_case_completion_clock=fmt_clock(worst_end),
            promised_completion_minutes=shift_remaining_minutes,
            promise_preserved=proj_end <= shift_remaining_minutes,
            promise_preserved_under_uncertainty=worst_end <= shift_remaining_minutes,
            promise_margin_minutes=shift_remaining_minutes - proj_end,
            backfill_minutes=0,
            backfill_transit_minutes=0,
            repair_delay_minutes=0,
            movement_minutes=0,
            eta_uncertainty_minutes=eta_uncertainty_minutes,
            decision_priorities=decision_priorities,
        )

    eligible = (
        []
        if (primary_bay_blocked or not stalled_ro.vehicle_movable or not primary_cert_ok or not primary_lift_ok)
        else [
            job
            for job in backfill_jobs
            if job.part_ready
            and job.stock_verified
            and job.required_cert in bay_tech_certs
            and _lift_matches(job.required_lift_type, bay_lift_type)
        ]
    )
    prev_bf_set = set(previous_backfill_ro_ids or [])
    constraints_checked.append(f"eligible_primary_backfills={len(eligible)}")

    selected_backfills: List[Tuple[JobCandidate, int, int]] = []
    spillover_assignments: List[Tuple[JobCandidate, SpilloverBayOption, int, int]] = []
    cascaded_bay: Optional[SpilloverBayOption] = None
    resume_start_min = earliest_possible_start
    solver_telemetry: Dict[str, Any] = {}
    adjacent = spillover_bays or []

    try:
        from ortools.sat.python import cp_model  # type: ignore

        model = cp_model.CpModel()
        park_dur = effective_movement_min
        min_resume_start = max(park_dur, effective_eta)
        max_resume_start = max(min_resume_start, shift_remaining_minutes - stalled_ro.duration_minutes)

        primary_bay_intervals: List[Any] = [
            model.NewFixedSizeIntervalVar(start, end - start, f"primary_busy_{i}")
            for i, (start, end) in enumerate(merged_primary_busy)
        ]
        pick_vars: List[Any] = []
        start_vars: List[Any] = []
        end_vars: List[Any] = []
        objective_terms: List[Any] = []

        stalled_place_vars: List[Tuple[str, Optional[SpilloverBayOption], Any, Any, Any]] = []
        p_primary = None
        resume_start_primary = None

        if not primary_bay_blocked:
            if park_dur > 0:
                park_iv = model.NewFixedSizeIntervalVar(0, park_dur, "park_vehicle")
                primary_bay_intervals.append(park_iv)

            p_primary = model.NewBoolVar("stalled_on_primary")
            if not primary_cert_ok or not primary_lift_ok or (min_resume_start + stalled_ro.duration_minutes > shift_remaining_minutes):
                model.Add(p_primary == 0)
            resume_start_primary = model.NewIntVar(min_resume_start, max_resume_start, "resume_start_primary")
            resume_end_primary = model.NewIntVar(
                min_resume_start + stalled_ro.duration_minutes,
                shift_remaining_minutes,
                "resume_end_primary",
            )
            resume_iv_primary = model.NewOptionalIntervalVar(
                resume_start_primary,
                stalled_ro.duration_minutes,
                resume_end_primary,
                p_primary,
                "resume_ro_primary",
            )
            primary_bay_intervals.append(resume_iv_primary)
            stalled_place_vars.append(("PRIMARY", None, p_primary, resume_start_primary, resume_end_primary))
            if primary_cert_ok and primary_lift_ok:
                objective_terms.append(10_000_000 * p_primary)

            backfill_cutoff_base = min(max_resume_start, max(effective_eta + 15, 60))
            for i, job in enumerate(eligible):
                job_cutoff = min(backfill_cutoff_base, job.promised_completion_minutes)
                effective_cap = min(job_cutoff, effective_eta) if objective == "earliest_completion" else job_cutoff
                p = model.NewBoolVar(f"pick_{i}")
                if park_dur + job.duration_minutes > effective_cap:
                    model.Add(p == 0)
                    s = model.NewIntVar(park_dur, park_dur, f"s_{i}")
                    e = model.NewIntVar(park_dur, park_dur, f"e_{i}")
                    pick_vars.append(p)
                    start_vars.append(s)
                    end_vars.append(e)
                    continue

                s = model.NewIntVar(park_dur, max(park_dur, effective_cap), f"s_{i}")
                e = model.NewIntVar(park_dur, max(park_dur, effective_cap), f"e_{i}")
                iv = model.NewOptionalIntervalVar(s, job.duration_minutes, e, p, f"iv_{i}")
                model.Add(e <= resume_start_primary).OnlyEnforceIf([p, p_primary])
                primary_bay_intervals.append(iv)
                pick_vars.append(p)
                start_vars.append(s)
                end_vars.append(e)

                # Explicit transit-overlap variable so CP-SAT values actual idle time recovered
                ov = model.NewIntVar(0, job.duration_minutes, f"ov_{i}")
                model.Add(ov == 0).OnlyEnforceIf(p.Not())
                model.Add(ov <= effective_eta - s).OnlyEnforceIf(p)
                if objective == "net_capacity":
                    # Integer cents per minute of transit backfill capacity minus schedule-change bonus
                    cents_per_min = max(1, int(round(job.labour_rate * 100 / 60)))
                    objective_terms.append(cents_per_min * ov)
                else:
                    objective_terms.append(1_000 * ov)

                if prev_bf_set:
                    # Prefer keeping already-promised backfill commitments over churning the queue
                    if job.ro_id in prev_bf_set:
                        objective_terms.append(250 * p)
                    else:
                        objective_terms.append(-250 * p)

            if objective == "net_capacity" and park_dur > 0 and pick_vars:
                any_bf = model.NewBoolVar("any_primary_backfill")
                model.AddMaxEquality(any_bf, pick_vars)
                staging_cents = int(round(park_dur * stalled_ro.labour_rate * 100 / 60))
                objective_terms.append(-staging_cents * any_bf)

            model.AddNoOverlap(primary_bay_intervals)

        spill_bay_intervals: Dict[str, List[Any]] = {}
        for b in adjacent:
            b_busy = merge_busy_intervals([*b.unavailable_intervals, *b.tech_breaks])
            spill_bay_intervals[b.bay_id] = [
                model.NewFixedSizeIntervalVar(start, end - start, f"busy_{b.bay_id}_{i}")
                for i, (start, end) in enumerate(b_busy)
            ]
        spill_bay_duration_terms: Dict[str, List[Tuple[int, Any]]] = {b.bay_id: [] for b in adjacent}

        # Allow stalled_ro to cascade onto a compatible spillover bay ONLY if vehicle is movable
        allow_cascade = stalled_ro.vehicle_movable and (
            primary_bay_blocked or not primary_cert_ok or not primary_lift_ok
        )
        if allow_cascade:
            for bay_opt in adjacent:
                if (
                    stalled_ro.required_cert in bay_opt.tech_certs
                    and _lift_matches(stalled_ro.required_lift_type, bay_opt.lift_type)
                    and stalled_ro.duration_minutes <= bay_opt.slack_minutes
                    and min_resume_start + stalled_ro.duration_minutes <= shift_remaining_minutes
                ):
                    p_casc = model.NewBoolVar(f"cascade_stalled_{bay_opt.bay_id}")
                    s_casc = model.NewIntVar(
                        min_resume_start,
                        shift_remaining_minutes - stalled_ro.duration_minutes,
                        f"casc_s_{bay_opt.bay_id}",
                    )
                    e_casc = model.NewIntVar(
                        min_resume_start + stalled_ro.duration_minutes,
                        shift_remaining_minutes,
                        f"casc_e_{bay_opt.bay_id}",
                    )
                    iv_casc = model.NewOptionalIntervalVar(
                        s_casc,
                        stalled_ro.duration_minutes,
                        e_casc,
                        p_casc,
                        f"casc_iv_{bay_opt.bay_id}",
                    )
                    spill_bay_intervals[bay_opt.bay_id].append(iv_casc)
                    spill_bay_duration_terms[bay_opt.bay_id].append((stalled_ro.duration_minutes, p_casc))
                    stalled_place_vars.append(("SPILLOVER", bay_opt, p_casc, s_casc, e_casc))
                    if not primary_cert_ok or not primary_lift_ok:
                        objective_terms.append(5_000_000 * p_casc)

        resume_start = model.NewIntVar(min_resume_start, shift_remaining_minutes, "resume_start")
        if stalled_place_vars:
            model.AddExactlyOne([item[2] for item in stalled_place_vars])
            for _, _, p_var, s_var, _ in stalled_place_vars:
                model.Add(resume_start == s_var).OnlyEnforceIf(p_var)
        else:
            model.Add(model.NewConstant(0) == 1)

        spill_candidates = [
            job
            for job in backfill_jobs
            if job.part_ready and job.stock_verified and (primary_bay_blocked or job not in eligible)
        ]
        spill_vars: List[Tuple[JobCandidate, SpilloverBayOption, Any, Any, Any]] = []
        for job in spill_candidates:
            job_deadline = min(shift_remaining_minutes, job.promised_completion_minutes)
            if park_dur + job.duration_minutes > job_deadline:
                continue
            per_job_picks = []
            for bay_opt in adjacent:
                if (
                    job.required_cert in bay_opt.tech_certs
                    and _lift_matches(job.required_lift_type, bay_opt.lift_type)
                    and job.duration_minutes <= bay_opt.slack_minutes
                ):
                    sp = model.NewBoolVar(f"spill_{job.ro_id}_{bay_opt.bay_id}")
                    sp_s = model.NewIntVar(
                        park_dur,
                        job_deadline - job.duration_minutes,
                        f"spill_s_{job.ro_id}_{bay_opt.bay_id}",
                    )
                    sp_e = model.NewIntVar(
                        park_dur + job.duration_minutes,
                        job_deadline,
                        f"spill_e_{job.ro_id}_{bay_opt.bay_id}",
                    )
                    sp_iv = model.NewOptionalIntervalVar(
                        sp_s,
                        job.duration_minutes,
                        sp_e,
                        sp,
                        f"spill_iv_{job.ro_id}_{bay_opt.bay_id}",
                    )
                    spill_bay_intervals[bay_opt.bay_id].append(sp_iv)
                    spill_bay_duration_terms[bay_opt.bay_id].append((job.duration_minutes, sp))
                    spill_vars.append((job, bay_opt, sp, sp_s, sp_e))
                    per_job_picks.append(sp)
                    objective_terms.append(job.duration_minutes * 500 * sp - sp_s)
            if per_job_picks:
                model.AddAtMostOne(per_job_picks)

        for bay_opt in adjacent:
            iv_list = spill_bay_intervals[bay_opt.bay_id]
            if iv_list:
                model.AddNoOverlap(iv_list)
                model.Add(
                    sum(dur * var for dur, var in spill_bay_duration_terms[bay_opt.bay_id]) <= bay_opt.slack_minutes
                )
                constraints_checked.append(
                    f"spillover_bay={bay_opt.bay_label} ({bay_opt.lift_type}) capacity=1 (AddNoOverlap, slack={bay_opt.slack_minutes}m)"
                )

        if objective == "earliest_completion":
            model.Maximize(sum(objective_terms) - 5_000 * resume_start)
        elif objective == "net_capacity":
            # Maximize net transit capacity value with tiny earliest-finish tie-breaker
            if previous_assigned_bay_id and p_primary is not None and primary_bay_id == previous_assigned_bay_id:
                objective_terms.append(500 * p_primary)
            model.Maximize(sum(objective_terms) - resume_start)
        else:
            if previous_assigned_bay_id and p_primary is not None and primary_bay_id == previous_assigned_bay_id:
                objective_terms.append(500 * p_primary)
            model.Maximize(sum(objective_terms) - resume_start)

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 1.0
        solver.parameters.num_search_workers = 1
        status = solver.Solve(model)

        solver_telemetry = {
            "engine": "OR-Tools CP-SAT",
            "status": solver.StatusName(status),
            "wall_time_ms": round(solver.WallTime() * 1000, 2),
            "num_branches": solver.NumBranches(),
            "num_conflicts": solver.NumConflicts(),
        }
        constraints_checked.append("engine=OR-Tools CP-SAT (NoOverlap Intervals)")
        constraints_checked.append(
            f"engine=OR-Tools CP-SAT ({solver.StatusName(status)}, {solver_telemetry['wall_time_ms']}ms, branches={solver.NumBranches()})"
        )

        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            if not stalled_ro.vehicle_movable and primary_bay_blocked:
                reason_detail = f"Vehicle is immovable and primary bay {bay_label} is blocked."
            elif not primary_lift_ok and not allow_cascade:
                reason_detail = f"Primary bay lift ({bay_lift_type}) is incompatible with required lift ({stalled_ro.required_lift_type})."
            elif primary_bay_blocked:
                reason_detail = f"Primary bay {bay_label} blocked and no cert/lift-matched spillover bay has capacity for {stalled_ro.ro_id}."
            else:
                reason_detail = f"No schedule fits within promise ({fmt_clock(shift_remaining_minutes)}) given bay/tech/break constraints."
            constraints_checked.append(f"cp_sat_status=INFEASIBLE ({reason_detail})")
            return _build_infeasible_output(
                stalled_ro=stalled_ro,
                reason_detail=reason_detail,
                constraints_checked=constraints_checked,
                before_loss_usd=float(before_loss_usd),
                solver_telemetry=solver_telemetry,
                promised_completion_minutes=shift_remaining_minutes,
                movement_minutes=effective_movement_min,
                eta_uncertainty_minutes=eta_uncertainty_minutes,
                decision_priorities=decision_priorities,
                infeasibility_options=computed_infeas_options,
            )

        resume_start_min = solver.Value(resume_start)
        for kind, bay_opt, p_var, _, _ in stalled_place_vars:
            if kind == "SPILLOVER" and bay_opt is not None and solver.Value(p_var) == 1:
                cascaded_bay = bay_opt
                break

        selected_backfills = [
            (eligible[i], solver.Value(start_vars[i]), solver.Value(end_vars[i]))
            for i in range(len(eligible))
            if solver.Value(pick_vars[i]) == 1
        ]
        selected_backfills.sort(key=lambda item: item[1])

        for job, bay_opt, sp, sp_s, sp_e in spill_vars:
            if solver.Value(sp) == 1:
                spillover_assignments.append((job, bay_opt, solver.Value(sp_s), solver.Value(sp_e)))
        spillover_assignments.sort(key=lambda item: item[2])

    except ImportError:
        return _build_infeasible_output(
            stalled_ro,
            "Scheduling engine unavailable; manual scheduling required.",
            constraints_checked,
            before_loss_usd,
            {"engine": "Unavailable", "status": "UNAVAILABLE"},
            promised_completion_minutes=shift_remaining_minutes,
            movement_minutes=effective_movement_min,
            eta_uncertainty_minutes=eta_uncertainty_minutes,
            decision_priorities=decision_priorities,
        )

    proj_end = resume_start_min + stalled_ro.duration_minutes
    target_busy = (
        merge_busy_intervals([*cascaded_bay.unavailable_intervals, *cascaded_bay.tech_breaks])
        if cascaded_bay is not None
        else merged_primary_busy
    )
    worst_eta = part_eta_minutes + max(0, eta_uncertainty_minutes)
    earliest_no_backfill = _next_available_start(part_eta_minutes, stalled_ro.duration_minutes, target_busy)
    worst_resume_start = _next_available_start(max(resume_start_min, worst_eta), stalled_ro.duration_minutes, target_busy)
    worst_end = worst_resume_start + stalled_ro.duration_minutes
    repair_delay = max(0, resume_start_min - earliest_no_backfill)

    if not selected_backfills and not spillover_assignments and cascaded_bay is None:
        swap_buffer = 0.0
        gross_recovered = 0.0
        net_saved = round(gross_recovered - courier_cost_usd, 2)
        return SolverOutput(
            feasible=True,
            reason=f"Proposed transfer scheduled; no short backfill jobs queued. Projected finish {fmt_clock(proj_end)}.",
            schedule_after=[
                {
                    "slot": _fmt_slot(0, resume_start_min),
                    "ro_id": stalled_ro.ro_id,
                    "vehicle": stalled_ro.vehicle,
                    "state": "PARKED_WAIT",
                    "schedule_status": "PROPOSED",
                    "detail": (
                        f"Vehicle stays on lift (immovable) waiting {part_eta_minutes}m for transfer."
                        if not stalled_ro.vehicle_movable
                        else f"Waiting {part_eta_minutes}m for sister-store courier (proposed)."
                    ),
                },
                {
                    "slot": _fmt_slot(resume_start_min, proj_end),
                    "ro_id": stalled_ro.ro_id,
                    "vehicle": stalled_ro.vehicle,
                    "state": "PROPOSED_RESUME",
                    "schedule_status": "PROPOSED",
                    "detail": f"Proposed repair after arrival; projected finish at {fmt_clock(proj_end)}.",
                },
            ],
            timeline=[
                {"badge": "PROPOSED HOLD", "title": f"{stalled_ro.ro_id} staged", "detail": "Pending reservation & dispatch"},
                {"badge": f"ETA +{part_eta_minutes}m", "title": "Expected arrival window", "detail": "Transfer not yet dispatched"},
                {"badge": f"PROJECTED {fmt_clock(proj_end)}", "title": f"{stalled_ro.ro_id} projected finish", "detail": "Promise preserved"},
            ],
            constraints_checked=constraints_checked,
            swap_buffer_usd=swap_buffer,
            gross_recovered_usd=gross_recovered,
            net_saved_usd=net_saved,
            before_loss_usd=float(before_loss_usd),
            same_day_preserved=True,
            solver_telemetry=solver_telemetry,
            assigned_bay_id=primary_bay_id,
            assigned_bay_label=bay_label,
            cascaded_to_bay=None,
            projected_completion_minutes=proj_end,
            projected_completion_clock=fmt_clock(proj_end),
            worst_case_completion_minutes=worst_end,
            worst_case_completion_clock=fmt_clock(worst_end),
            promised_completion_minutes=shift_remaining_minutes,
            promise_preserved=proj_end <= shift_remaining_minutes,
            promise_preserved_under_uncertainty=worst_end <= shift_remaining_minutes,
            promise_margin_minutes=shift_remaining_minutes - proj_end,
            backfill_minutes=0,
            backfill_transit_minutes=0,
            repair_delay_minutes=repair_delay,
            movement_minutes=0,
            eta_uncertainty_minutes=eta_uncertainty_minutes,
            decision_priorities=decision_priorities,
        )

    backfill_transit_minutes = sum(
        max(0, min(en, part_eta_minutes) - st)
        for _, st, en in selected_backfills
    )
    backfill_total_minutes = sum(en - st for _, st, en in selected_backfills)
    gross_recovered_usd = round(sum(
        max(0, min(en, part_eta_minutes) - st) / 60 * job.labour_rate
        for job, st, en in selected_backfills
    ), 2)
    used_movement = effective_movement_min if (selected_backfills or cascaded_bay is not None) else 0
    swap_buffer_usd = round(used_movement / 60 * stalled_ro.labour_rate, 2)
    net_saved_usd = round(gross_recovered_usd - courier_cost_usd - swap_buffer_usd, 2)

    current_bf_set = {j.ro_id for j, _, _ in selected_backfills} | {
        j.ro_id for j, _, _, _ in spillover_assignments
    }
    resolved_bay_id = cascaded_bay.bay_id if cascaded_bay is not None else primary_bay_id
    if previous_assigned_bay_id is not None or previous_backfill_ro_ids is not None:
        bay_changed = 1 if (previous_assigned_bay_id and resolved_bay_id != previous_assigned_bay_id) else 0
        bf_changed = len(current_bf_set ^ prev_bf_set)
        changed_assignments_count = bay_changed + bf_changed
        preserved_assignments_count = (1 if (previous_assigned_bay_id and resolved_bay_id == previous_assigned_bay_id) else 0) + len(current_bf_set & prev_bf_set)
        plan_change_penalty = round(changed_assignments_count * max(0.0, schedule_change_penalty_usd), 2)
    else:
        changed_assignments_count = (1 if cascaded_bay is not None else 0) + len(selected_backfills) + len(spillover_assignments)
        preserved_assignments_count = 1 if cascaded_bay is None else 0
        plan_change_penalty = 0.0

    all_backfill_labels = [j.ro_id.replace("RO ", "") for j, _, _ in selected_backfills] + [
        f"{j.ro_id.replace('RO ', '')}@{b.bay_label}" for j, b, _, _ in spillover_assignments
    ]
    backfill_ids = " & ".join(all_backfill_labels)
    if backfill_ids:
        constraints_checked.append(f"selected_backfill={backfill_ids}")
    if cascaded_bay is not None:
        constraints_checked.append(
            f"cascade_bay={bay_label}->{cascaded_bay.bay_label} ({cascaded_bay.tech_name}, cert={stalled_ro.required_cert})"
        )
    constraints_checked.append(
        f"estimated_staging_cost=${swap_buffer_usd} ({used_movement}m); capacity estimate, not realized savings"
    )

    schedule_after: List[Dict[str, Any]] = []
    if used_movement > 0:
        schedule_after.append(
            {
                "slot": _fmt_slot(0, used_movement),
                "ro_id": stalled_ro.ro_id,
                "vehicle": stalled_ro.vehicle,
                "state": "PARKED",
                "schedule_status": "PROPOSED",
                "detail": (
                    f"Proposed: clear from blocked {bay_label} for transfer to {cascaded_bay.bay_label} ({used_movement}m move)."
                    if cascaded_bay is not None
                    else f"Proposed: park off-lift ({used_movement}m staging) while {part_eta_minutes}m transfer is in transit."
                ),
            }
        )

    for bf, st, en in selected_backfills:
        schedule_after.append(
            {
                "slot": _fmt_slot(st, en),
                "ro_id": bf.ro_id,
                "vehicle": bf.vehicle,
                "state": "BACKFILL_RUN",
                "schedule_status": "PROPOSED",
                "detail": f"Proposed backfill on {bay_label} ({bf.required_cert}, {bf.duration_minutes}m).",
            }
        )

    for bf, bay_opt, st, en in spillover_assignments:
        schedule_after.append(
            {
                "slot": _fmt_slot(st, en),
                "ro_id": bf.ro_id,
                "vehicle": bf.vehicle,
                "state": "SPILLOVER_BAY",
                "schedule_status": "PROPOSED",
                "detail": f"Proposed spillover to {bay_opt.bay_label} ({bay_opt.tech_name}, {bf.required_cert}).",
            }
        )

    if cascaded_bay is not None:
        schedule_after.append(
            {
                "slot": _fmt_slot(resume_start_min, proj_end),
                "ro_id": stalled_ro.ro_id,
                "vehicle": stalled_ro.vehicle,
                "state": "CASCADE_BAY",
                "schedule_status": "PROPOSED",
                "bay_id": cascaded_bay.bay_id,
                "bay_label": cascaded_bay.bay_label,
                "detail": (
                    f"Proposed cascade from {bay_label} to {cascaded_bay.bay_label} "
                    f"({cascaded_bay.tech_name}, {stalled_ro.required_cert}); projected finish {fmt_clock(proj_end)}."
                ),
            }
        )
        assigned_bay_id = cascaded_bay.bay_id
        assigned_bay_label = cascaded_bay.bay_label
        cascaded_to_bay = cascaded_bay.bay_label
        target_bay_label = cascaded_bay.bay_label
        backfill_phrase = f"proposed backfill {backfill_ids}, " if backfill_ids else ""
        reason_str = (
            f"Proposed cascade of {stalled_ro.ro_id} from {bay_label} to {cascaded_bay.bay_label} "
            f"({cascaded_bay.tech_name}), {backfill_phrase}projected finish {fmt_clock(proj_end)} via CP-SAT."
        )
        lock_title = (
            f"{stalled_ro.ro_id.replace('RO ', '')} -> {cascaded_bay.bay_label} · {backfill_ids} proposed"
            if backfill_ids
            else f"{stalled_ro.ro_id.replace('RO ', '')} proposed cascade to {cascaded_bay.bay_label}"
        )
    else:
        schedule_after.append(
            {
                "slot": _fmt_slot(resume_start_min, proj_end),
                "ro_id": stalled_ro.ro_id,
                "vehicle": stalled_ro.vehicle,
                "state": "PROPOSED_RESUME",
                "schedule_status": "PROPOSED",
                "detail": f"Proposed resume after T+{part_eta_minutes}m ETA; projected finish {fmt_clock(proj_end)}.",
            }
        )
        assigned_bay_id = primary_bay_id
        assigned_bay_label = bay_label
        cascaded_to_bay = None
        target_bay_label = bay_label
        reason_str = (
            f"Proposed plan: stage {stalled_ro.ro_id} ({used_movement}m) during {part_eta_minutes}m transit, "
            f"schedule {backfill_ids}, projected finish {fmt_clock(proj_end)}."
        )
        lock_title = f"{stalled_ro.ro_id.replace('RO ', '')} staged · {backfill_ids} proposed"

    timeline = [
        {
            "badge": "PROPOSED PLAN",
            "title": lock_title,
            "detail": "OR-Tools CP-SAT schedule proposed (not yet executed)",
        },
        {
            "badge": f"ETA +{part_eta_minutes}m",
            "title": f"Expected arrival at {target_bay_label}",
            "detail": f"Transfer quote ${courier_cost_usd:.0f} (pending dispatch)",
        },
        {
            "badge": f"PROJECTED {fmt_clock(proj_end)}",
            "title": f"{stalled_ro.ro_id.replace('RO ', '')} projected finish",
            "detail": f"Customer promise {fmt_clock(shift_remaining_minutes)} preserved",
        },
    ]

    return SolverOutput(
        feasible=True,
        reason=reason_str,
        schedule_after=schedule_after,
        timeline=timeline,
        constraints_checked=constraints_checked,
        swap_buffer_usd=swap_buffer_usd,
        gross_recovered_usd=gross_recovered_usd,
        net_saved_usd=net_saved_usd,
        before_loss_usd=float(before_loss_usd),
        same_day_preserved=True,
        solver_telemetry=solver_telemetry,
        assigned_bay_id=assigned_bay_id,
        assigned_bay_label=assigned_bay_label,
        cascaded_to_bay=cascaded_to_bay,
        projected_completion_minutes=proj_end,
        projected_completion_clock=fmt_clock(proj_end),
        worst_case_completion_minutes=worst_end,
        worst_case_completion_clock=fmt_clock(worst_end),
        promised_completion_minutes=shift_remaining_minutes,
        promise_preserved=proj_end <= shift_remaining_minutes,
        promise_preserved_under_uncertainty=worst_end <= shift_remaining_minutes,
        promise_margin_minutes=shift_remaining_minutes - proj_end,
        backfill_minutes=backfill_total_minutes,
        backfill_transit_minutes=backfill_transit_minutes,
        repair_delay_minutes=repair_delay,
        movement_minutes=used_movement,
        eta_uncertainty_minutes=eta_uncertainty_minutes,
        decision_priorities=decision_priorities,
        changed_assignments_count=changed_assignments_count,
        preserved_assignments_count=preserved_assignments_count,
        schedule_change_penalty_usd=plan_change_penalty,
    )


def warmup_solver() -> None:
    """Pre-warm OR-Tools CP-SAT on server startup to eliminate first-request JIT latency."""
    dummy_stalled = JobCandidate(
        ro_id="WARMUP-RO",
        vehicle="Warmup Vehicle",
        required_cert="BRAKES",
        duration_minutes=60,
        part_ready=False,
        priority="STANDARD",
        same_day_sla=True,
        labour_rate=165.0,
    )
    dummy_ready = [
        JobCandidate(
            ro_id="WARMUP-BACKFILL",
            vehicle="Warmup Ready",
            required_cert="BRAKES",
            duration_minutes=20,
            part_ready=True,
            priority="STANDARD",
            same_day_sla=True,
            labour_rate=165.0,
        )
    ]
    solve_bay_schedule(
        stalled_ro=dummy_stalled,
        backfill_jobs=dummy_ready,
        bay_label="Warmup Bay",
        bay_tech_certs=["BRAKES"],
        part_eta_minutes=30,
        courier_cost_usd=18.0,
    )
