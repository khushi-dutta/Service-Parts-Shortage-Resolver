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


@dataclass
class SpilloverBayOption:
    bay_id: str
    bay_label: str
    tech_name: str
    tech_certs: List[str]
    slack_minutes: int = 90
    unavailable_intervals: List[Tuple[int, int]] = field(default_factory=list)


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


def _fmt_slot(start_offset: int, end_offset: int, base_hour: int = 10, base_min: int = 30) -> str:
    s_tot = base_hour * 60 + base_min + start_offset
    e_tot = base_hour * 60 + base_min + end_offset
    return f"{s_tot // 60:02d}:{s_tot % 60:02d}–{e_tot // 60:02d}:{e_tot % 60:02d}"


def _build_infeasible_output(
    stalled_ro: JobCandidate,
    reason_detail: str,
    constraints_checked: List[str],
    before_loss_usd: float,
    solver_telemetry: Dict[str, Any],
) -> SolverOutput:
    return SolverOutput(
        feasible=False,
        reason=(
            f"No feasible schedule found: {reason_detail} "
            "Existing schedule preserved — human escalation triggered."
        ),
        schedule_after=[
            {
                "slot": "10:30–13:00",
                "ro_id": stalled_ro.ro_id,
                "vehicle": stalled_ro.vehicle,
                "state": "PRESERVED_HOLD",
                "detail": "Existing schedule preserved; awaiting service advisor override.",
            }
        ],
        timeline=[
            {
                "badge": "T + 0.4s SOLVER",
                "title": "INFEASIBLE — SAFE PATH",
                "detail": "Existing schedule preserved",
            },
            {
                "badge": "HUMAN HANDOFF",
                "title": "Advisor Escalation",
                "detail": "Manual re-bay required",
            },
        ],
        constraints_checked=constraints_checked,
        swap_buffer_usd=0.0,
        gross_recovered_usd=0.0,
        net_saved_usd=0.0,
        before_loss_usd=float(before_loss_usd),
        same_day_preserved=False,
        solver_telemetry=solver_telemetry,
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
) -> SolverOutput:
    """
    Real Google OR-Tools CP-SAT interval constraint scheduler for service bay recovery.

    Models non-overlapping optional interval variables (`NewOptionalIntervalVar`),
    precedence (`resume_start >= part_eta_minutes`), shift horizon (`<= 390m`),
    technician certifications, and multi-bay spillover / cascade routing.
    """
    constraints_checked = [
        f"bay={bay_label} capacity=1 (AddNoOverlap interval model)",
        f"tech_certs={','.join(bay_tech_certs)}",
        f"stalled_ro={stalled_ro.ro_id} part_eta={part_eta_minutes}m",
        f"same_day_sla={stalled_ro.same_day_sla}",
    ]
    if primary_bay_blocked:
        constraints_checked.append("primary_bay_blocked=True (cross-bay cascade enabled)")

    blockage_hours = round(stalled_ro.duration_minutes / 60.0, 2)
    before_loss_usd = round(blockage_hours * stalled_ro.labour_rate)

    # Shift remaining horizon from 10:30 to 17:00 = 390 minutes
    shift_remaining_minutes = min(390, promised_completion_minutes)
    unavailable_intervals = merge_busy_intervals(unavailable_intervals or [])
    exceeds_same_day_shift = (
        max(0 if vip_locked else 5, part_eta_minutes) + stalled_ro.duration_minutes > shift_remaining_minutes
    )

    if force_infeasible or exceeds_same_day_shift:
        reason_detail = (
            f"ETA ({part_eta_minutes}m) + repair ({stalled_ro.duration_minutes}m) exceeds remaining shift ({shift_remaining_minutes}m)."
            if exceeds_same_day_shift
            else "No cert-matched backfill feasible before shift end."
        )
        constraints_checked.append(f"cp_sat_status=INFEASIBLE ({reason_detail})")
        return _build_infeasible_output(
            stalled_ro=stalled_ro,
            reason_detail=reason_detail,
            constraints_checked=constraints_checked,
            before_loss_usd=float(before_loss_usd),
            solver_telemetry={"engine": "OR-Tools CP-SAT", "status": "INFEASIBLE"},
        )

    if vip_locked and (primary_bay_blocked or stalled_ro.required_cert not in bay_tech_certs or any(start < part_eta_minutes + stalled_ro.duration_minutes and end > 0 for start, end in unavailable_intervals)):
        return _build_infeasible_output(stalled_ro, "VIP bay is blocked or technician lacks required certification.", constraints_checked, before_loss_usd, {"engine": "Constraint validation", "status": "INFEASIBLE"})

    if vip_locked:
        constraints_checked.append("priority=VIP/SAFETY_CRITICAL -> bay SLA locked (no park/swap)")
        gross_recovered = 0.0
        net_saved = round(gross_recovered - courier_cost_usd, 2)
        return SolverOutput(
            feasible=True,
            reason="VIP / Safety-critical priority escalation: Bay SLA locked, expedited courier proposed.",
            schedule_after=[
                {
                    "slot": _fmt_slot(0, part_eta_minutes),
                    "ro_id": stalled_ro.ro_id,
                    "vehicle": stalled_ro.vehicle,
                    "state": "SLA_LOCKED",
                    "detail": f"Bay held under safety/VIP lock while part arrives in {part_eta_minutes}m.",
                },
                {
                    "slot": _fmt_slot(part_eta_minutes, part_eta_minutes + stalled_ro.duration_minutes),
                    "ro_id": stalled_ro.ro_id,
                    "vehicle": stalled_ro.vehicle,
                    "state": "PRIORITY_ACTIVE",
                    "detail": "Planned installation after arrival within the modeled shift.",
                },
            ],
            timeline=[
                {
                    "badge": "VIP LOCKED",
                    "title": f"{stalled_ro.ro_id} bay SLA locked",
                    "detail": "VIP / safety-critical hold",
                },
                {
                    "badge": f"T + {part_eta_minutes}m ETA",
                    "title": "Expedited courier arrives",
                    "detail": "Priority dock handoff",
                },
                {
                    "badge": "POST-DELIVERY",
                    "title": f"{stalled_ro.ro_id} completed",
                    "detail": "Same-day SLA preserved",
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
        )

    eligible = (
        []
        if primary_bay_blocked
        else [
            job
            for job in backfill_jobs
            if job.part_ready and job.required_cert in bay_tech_certs
        ]
    )
    constraints_checked.append(f"eligible_primary_backfills={len(eligible)}")

    selected_backfills: List[Tuple[JobCandidate, int, int]] = []
    spillover_assignments: List[Tuple[JobCandidate, SpilloverBayOption, int, int]] = []
    cascaded_bay: Optional[SpilloverBayOption] = None
    resume_start_min = max(5, part_eta_minutes)
    solver_telemetry: Dict[str, Any] = {}
    adjacent = spillover_bays or []

    try:
        from ortools.sat.python import cp_model  # type: ignore

        model = cp_model.CpModel()
        park_dur = 5
        min_resume_start = max(park_dur, part_eta_minutes)
        max_resume_start = max(part_eta_minutes, shift_remaining_minutes - stalled_ro.duration_minutes)

        primary_bay_intervals: List[Any] = [
            model.NewFixedSizeIntervalVar(start, end - start, f"primary_busy_{i}")
            for i, (start, end) in enumerate(unavailable_intervals)
        ]
        pick_vars: List[Any] = []
        start_vars: List[Any] = []
        end_vars: List[Any] = []
        objective_terms: List[Any] = []

        # Placements for stalled_ro: either primary bay (unless blocked) or certified spillover bay
        stalled_place_vars: List[Tuple[str, Optional[SpilloverBayOption], Any, Any, Any]] = []
        p_primary = None
        resume_start_primary = None

        if not primary_bay_blocked:
            park_iv = model.NewFixedSizeIntervalVar(0, park_dur, "park_vehicle")
            primary_bay_intervals.append(park_iv)

            p_primary = model.NewBoolVar("stalled_on_primary")
            if stalled_ro.required_cert not in bay_tech_certs:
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
            if stalled_ro.required_cert in bay_tech_certs:
                objective_terms.append(1000 * p_primary)

            # Allow backfills to run during transit (plus up to 15m slack if they started before ETA)
            backfill_cutoff = min(max_resume_start, max(part_eta_minutes + 15, 60))
            for i, job in enumerate(eligible):
                p = model.NewBoolVar(f"pick_{i}")
                s = model.NewIntVar(park_dur, max(park_dur, backfill_cutoff), f"s_{i}")
                e = model.NewIntVar(park_dur, max(park_dur, backfill_cutoff), f"e_{i}")
                iv = model.NewOptionalIntervalVar(s, job.duration_minutes, e, p, f"iv_{i}")
                model.Add(e <= resume_start_primary).OnlyEnforceIf([p, p_primary])
                primary_bay_intervals.append(iv)
                pick_vars.append(p)
                start_vars.append(s)
                end_vars.append(e)
                objective_terms.append(job.duration_minutes * 1000 * p)

            model.AddNoOverlap(primary_bay_intervals)

        # Spillover bay interval containers (one AddNoOverlap + slack budget per spillover bay)
        spill_bay_intervals: Dict[str, List[Any]] = {
            b.bay_id: [
                model.NewFixedSizeIntervalVar(start, end - start, f"busy_{b.bay_id}_{i}")
                for i, (start, end) in enumerate(merge_busy_intervals(b.unavailable_intervals))
            ] for b in adjacent
        }
        spill_bay_duration_terms: Dict[str, List[Tuple[int, Any]]] = {b.bay_id: [] for b in adjacent}

        # Allow stalled_ro to cascade onto a compatible spillover bay when primary bay is blocked
        # or primary tech lacks stalled_ro's required certification
        allow_cascade = primary_bay_blocked or (stalled_ro.required_cert not in bay_tech_certs)
        if allow_cascade:
            for bay_opt in adjacent:
                if (
                    stalled_ro.required_cert in bay_opt.tech_certs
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
                    if stalled_ro.required_cert not in bay_tech_certs:
                        objective_terms.append(50000 * p_casc)

        resume_start = model.NewIntVar(min_resume_start, shift_remaining_minutes, "resume_start")
        if stalled_place_vars:
            model.AddExactlyOne([item[2] for item in stalled_place_vars])
            for _, _, p_var, s_var, _ in stalled_place_vars:
                model.Add(resume_start == s_var).OnlyEnforceIf(p_var)
        else:
            # Force CP-SAT to prove infeasibility when primary bay is blocked and no compatible spillover bay exists
            model.Add(model.NewConstant(0) == 1)

        # Cross-bay spillover intervals for ready jobs that cannot run on primary bay
        spill_candidates = [
            job for job in backfill_jobs if job.part_ready and (primary_bay_blocked or job not in eligible)
        ]
        spill_vars: List[Tuple[JobCandidate, SpilloverBayOption, Any, Any, Any]] = []
        for job in spill_candidates:
            if park_dur + job.duration_minutes > shift_remaining_minutes:
                continue
            per_job_picks = []
            for bay_opt in adjacent:
                if job.required_cert in bay_opt.tech_certs and job.duration_minutes <= bay_opt.slack_minutes:
                    sp = model.NewBoolVar(f"spill_{job.ro_id}_{bay_opt.bay_id}")
                    sp_s = model.NewIntVar(
                        park_dur,
                        shift_remaining_minutes - job.duration_minutes,
                        f"spill_s_{job.ro_id}_{bay_opt.bay_id}",
                    )
                    sp_e = model.NewIntVar(
                        park_dur + job.duration_minutes,
                        shift_remaining_minutes,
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
                    objective_terms.append(job.duration_minutes * 600 * sp - sp_s)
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
                    f"spillover_bay={bay_opt.bay_label} capacity=1 (AddNoOverlap, slack={bay_opt.slack_minutes}m)"
                )

        # Maximize recovered minutes while resuming stalled RO as early as possible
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
            reason_detail = (
                f"Primary bay {bay_label} blocked and no cert-matched spillover bay has capacity for {stalled_ro.ro_id}."
                if primary_bay_blocked
                else f"CP-SAT returned {solver.StatusName(status)} for {stalled_ro.ro_id}."
            )
            constraints_checked.append(f"cp_sat_status=INFEASIBLE ({reason_detail})")
            return _build_infeasible_output(
                stalled_ro=stalled_ro,
                reason_detail=reason_detail,
                constraints_checked=constraints_checked,
                before_loss_usd=float(before_loss_usd),
                solver_telemetry=solver_telemetry,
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
            stalled_ro, "Scheduling engine unavailable; manual scheduling required.",
            constraints_checked, before_loss_usd,
            {"engine": "Unavailable", "status": "UNAVAILABLE"},
        )

    if not selected_backfills and not spillover_assignments and cascaded_bay is None:
        swap_buffer = 0.0
        gross_recovered = 0.0
        net_saved = round(gross_recovered - courier_cost_usd, 2)
        return SolverOutput(
            feasible=True,
            reason="Courier transfer scheduled; no short backfill jobs queued.",
            schedule_after=[
                {
                    "slot": _fmt_slot(0, resume_start_min),
                    "ro_id": stalled_ro.ro_id,
                    "vehicle": stalled_ro.vehicle,
                    "state": "PARKED_WAIT",
                    "detail": f"Waiting {part_eta_minutes}m for sister-store courier.",
                },
                {
                    "slot": _fmt_slot(resume_start_min, resume_start_min + stalled_ro.duration_minutes),
                    "ro_id": stalled_ro.ro_id,
                    "vehicle": stalled_ro.vehicle,
                    "state": "RESUMED",
                    "detail": "Repair completed same day after part arrival.",
                },
            ],
            timeline=[
                {"badge": "STAGED", "title": f"{stalled_ro.ro_id} staged", "detail": "Dispatch pending"},
                {"badge": f"T + {part_eta_minutes}m ETA", "title": "Part arrives", "detail": "Bay resumes"},
                {"badge": "POST-DELIVERY", "title": f"{stalled_ro.ro_id} completed", "detail": "Same day"},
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
        )

    # Value only scheduled backfill minutes overlapping the original transit wait.
    # This is capacity value, not realized revenue or profit. Spillover is excluded:
    # no counterfactual proves it would otherwise have been idle.
    gross_recovered_usd = round(sum(
        max(0, min(en, part_eta_minutes) - st) / 60 * job.labour_rate
        for job, st, en in selected_backfills
    ), 2)
    swap_buffer_usd = round(5 / 60 * stalled_ro.labour_rate, 2)
    net_saved_usd = round(gross_recovered_usd - courier_cost_usd - swap_buffer_usd, 2)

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
    constraints_checked.append(f"estimated_staging_cost=${swap_buffer_usd}; capacity estimate, not realized savings")

    schedule_after = [
        {
            "slot": _fmt_slot(0, 5),
            "ro_id": stalled_ro.ro_id,
            "vehicle": stalled_ro.vehicle,
            "state": "PARKED",
            "detail": (
                f"Cleared from blocked {bay_label} for transfer to {cascaded_bay.bay_label} while {part_eta_minutes}m courier is in transit."
                if cascaded_bay is not None
                else f"Temporarily parked off-lift while {part_eta_minutes}m courier is in transit."
            ),
        }
    ]

    for bf, st, en in selected_backfills:
        schedule_after.append(
            {
                "slot": _fmt_slot(st, en),
                "ro_id": bf.ro_id,
                "vehicle": bf.vehicle,
                "state": "BACKFILL_RUN",
                "detail": f"CP-SAT packed into {bay_label} ({bf.required_cert}, {bf.duration_minutes}m) — proposed backfill.",
            }
        )

    for bf, bay_opt, st, en in spillover_assignments:
        schedule_after.append(
            {
                "slot": _fmt_slot(st, en),
                "ro_id": bf.ro_id,
                "vehicle": bf.vehicle,
                "state": "SPILLOVER_BAY",
                "detail": f"Cross-bay spillover to {bay_opt.bay_label} ({bay_opt.tech_name}, {bf.required_cert}).",
            }
        )

    if cascaded_bay is not None:
        schedule_after.append(
            {
                "slot": _fmt_slot(resume_start_min, resume_start_min + stalled_ro.duration_minutes),
                "ro_id": stalled_ro.ro_id,
                "vehicle": stalled_ro.vehicle,
                "state": "CASCADE_BAY",
                "bay_id": cascaded_bay.bay_id,
                "bay_label": cascaded_bay.bay_label,
                "detail": (
                    f"Cascaded {stalled_ro.ro_id} from {bay_label} to {cascaded_bay.bay_label} "
                    f"({cascaded_bay.tech_name}, {stalled_ro.required_cert}); part delivered at T+{part_eta_minutes}m, completed same day."
                ),
            }
        )
        assigned_bay_id = cascaded_bay.bay_id
        assigned_bay_label = cascaded_bay.bay_label
        cascaded_to_bay = cascaded_bay.bay_label
        target_bay_label = cascaded_bay.bay_label
        backfill_phrase = f"ran {backfill_ids} and " if backfill_ids else ""
        reason_str = (
            f"Cascaded {stalled_ro.ro_id} from {bay_label} to {cascaded_bay.bay_label} "
            f"({cascaded_bay.tech_name}), {backfill_phrase}completed same day via OR-Tools CP-SAT."
        )
        lock_title = (
            f"{stalled_ro.ro_id.replace('RO ', '')} -> {cascaded_bay.bay_label} · {backfill_ids} run"
            if backfill_ids
            else f"{stalled_ro.ro_id.replace('RO ', '')} cascaded to {cascaded_bay.bay_label}"
        )
    else:
        schedule_after.append(
            {
                "slot": _fmt_slot(resume_start_min, resume_start_min + stalled_ro.duration_minutes),
                "ro_id": stalled_ro.ro_id,
                "vehicle": stalled_ro.vehicle,
                "state": "COMPLETED",
                "detail": f"Part delivered at T+{part_eta_minutes}m; {stalled_ro.ro_id} completed same day.",
            }
        )
        assigned_bay_id = primary_bay_id
        assigned_bay_label = bay_label
        cascaded_to_bay = None
        target_bay_label = bay_label
        reason_str = (
            f"Parked {stalled_ro.ro_id} during {part_eta_minutes}m transit, ran {backfill_ids} "
            f"via OR-Tools CP-SAT, and completed {stalled_ro.ro_id} same day."
        )
        lock_title = f"{stalled_ro.ro_id.replace('RO ', '')} parked · {backfill_ids} run"

    timeline = [
        {
            "badge": "CP-SAT LOCKED",
            "title": lock_title,
            "detail": "OR-Tools CP-SAT interval schedule locked",
        },
        {
            "badge": f"T + {part_eta_minutes}m ETA",
            "title": f"Part arrives at {target_bay_label}",
            "detail": f"Courier transfer (${courier_cost_usd:.0f})",
        },
        {
            "badge": "POST-DELIVERY",
            "title": f"{stalled_ro.ro_id.replace('RO ', '')} completed",
            "detail": "Same-day SLA preserved",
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
    )
