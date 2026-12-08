"""Reproducible multi-suite, multi-policy benchmark on held-out synthetic scenarios.

Every baseline (`wait_and_resume`, `edf_backfill`, `sjf_backfill`, `ljf_backfill`) is given
the EXACT same spillover bays, lift compatibility, technician certifications, tech breaks,
vehicle movability, backfill deadlines, and supplier stock/ETAs as `cpsat_joint`.

Separately evaluates four clean axes:
  1. Suite A — Scheduling quality (same supplier held constant)
  2. Suite B — Supplier selection (same backfill heuristic held constant)
  3. Suite C — Combined recovery (full suppliers + bays + scheduling, with matched-case costs)
  4. Suite D — Delay/disruption replanning (+25m ETA slip after initial plan)

Synthetic scenarios measure modeled scheduling behavior and local compute latency only.
They do not measure real dealership staff performance or realized shop profit.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
import json
from pathlib import Path
import random
from statistics import median
from time import perf_counter
from typing import Any, Dict, List, Optional, Tuple

from backend.app.domain_fitment import verify_vin_fitment
from backend.app.planner import evaluate_supplier_plans
from backend.app.solver import JobCandidate, SpilloverBayOption, merge_busy_intervals, solve_bay_schedule, warmup_solver


@dataclass
class SyntheticScenario:
    split: str
    case_id: str
    stalled: JobCandidate
    ready_jobs: List[JobCandidate]
    bay_certs: List[str]
    bay_lift: str
    primary_blocked: bool
    busy_intervals: List[Tuple[int, int]]
    tech_breaks: List[Tuple[int, int]]
    promised_minutes: int
    suppliers: List[Dict[str, Any]]
    spillover_bays: List[SpilloverBayOption]


def _next_slot(cursor: int, duration: int, busy: List[Tuple[int, int]]) -> int:
    c = cursor
    for lo, hi in sorted(busy):
        if c < hi and c + duration > lo:
            c = hi
    return c


def _count_conflicts(intervals: List[Tuple[int, int]], busy: List[Tuple[int, int]]) -> int:
    conflicts = 0
    s_iv = sorted(intervals)
    for (_, e1), (s2, _) in zip(s_iv, s_iv[1:]):
        if e1 > s2:
            conflicts += 1
    for s, e in s_iv:
        for lo, hi in busy:
            if s < hi and e > lo:
                conflicts += 1
    return conflicts


def _run_greedy_on_bay_set(
    scen: SyntheticScenario,
    policy: str,
    suppliers: List[Dict[str, Any]],
    objective_rank: str = "fastest_supplier",
    previous_bay_id: Optional[str] = None,
    previous_backfills: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Fair baseline evaluator supporting primary bay AND compatible spillover bays
    under identical lift, cert, movability, break, and deadline constraints.
    """
    t0 = perf_counter()
    available_suppliers = [s for s in suppliers if s["live_avail"] >= 1]
    if objective_rank == "cheapest_supplier":
        available_suppliers.sort(key=lambda s: (s["courier_fee"], s["eta_minutes"]))
    else:
        available_suppliers.sort(key=lambda s: (s["eta_minutes"], s["courier_fee"]))

    primary_busy = merge_busy_intervals([*scen.busy_intervals, *scen.tech_breaks])
    primary_lift_ok = scen.stalled.required_lift_type is None or scen.stalled.required_lift_type == scen.bay_lift
    primary_cert_ok = scen.stalled.required_cert in scen.bay_certs

    candidate_bays: List[Tuple[str, List[str], str, List[Tuple[int, int]], bool, int]] = []
    if not scen.primary_blocked and primary_lift_ok and primary_cert_ok:
        candidate_bays.append(("BAY-04", scen.bay_certs, scen.bay_lift, primary_busy, True, 390))
    if scen.stalled.vehicle_movable and (scen.primary_blocked or not primary_lift_ok or not primary_cert_ok):
        for sb in scen.spillover_bays:
            if (
                scen.stalled.required_cert in sb.tech_certs
                and (scen.stalled.required_lift_type is None or scen.stalled.required_lift_type == sb.lift_type)
                and scen.stalled.duration_minutes <= sb.slack_minutes
            ):
                sb_busy = merge_busy_intervals([*sb.unavailable_intervals, *sb.tech_breaks])
                candidate_bays.append((sb.bay_id, sb.tech_certs, sb.lift_type, sb_busy, False, sb.slack_minutes))

    best_eval: Optional[Dict[str, Any]] = None
    for sup in available_suppliers:
        eta = int(sup["eta_minutes"])
        fee = float(sup["courier_fee"])
        for bay_id, b_certs, b_lift, busy, is_primary, slack_cap in candidate_bays:
            park_dur = 5 if (scen.stalled.vehicle_movable and (policy != "wait_and_resume" or not is_primary)) else 0
            cursor = park_dur
            intervals: List[Tuple[int, int]] = [(0, park_dur)] if (park_dur > 0 and is_primary) else []
            backfills: List[Tuple[JobCandidate, int, int]] = []

            if policy != "wait_and_resume" and scen.stalled.vehicle_movable and is_primary:
                eligible = [
                    j
                    for j in scen.ready_jobs
                    if j.part_ready
                    and j.stock_verified
                    and j.required_cert in b_certs
                    and (j.required_lift_type is None or j.required_lift_type == b_lift)
                ]
                if policy == "edf_backfill":
                    eligible.sort(key=lambda j: (j.promised_completion_minutes, j.duration_minutes))
                elif policy == "sjf_backfill":
                    eligible.sort(key=lambda j: (j.duration_minutes, j.promised_completion_minutes))
                elif policy == "ljf_backfill":
                    eligible.sort(key=lambda j: (-j.duration_minutes, j.promised_completion_minutes))

                cutoff = min(scen.promised_minutes - scen.stalled.duration_minutes, max(eta + 15, 60))
                for job in eligible:
                    st = _next_slot(cursor, job.duration_minutes, busy)
                    en = st + job.duration_minutes
                    job_cap = min(cutoff, job.promised_completion_minutes)
                    if en <= job_cap:
                        resume_st = _next_slot(max(en, eta), scen.stalled.duration_minutes, busy)
                        if resume_st + scen.stalled.duration_minutes <= scen.promised_minutes:
                            backfills.append((job, st, en))
                            intervals.append((st, en))
                            cursor = en

            resume_st = _next_slot(max(cursor, eta), scen.stalled.duration_minutes, busy)
            resume_en = resume_st + scen.stalled.duration_minutes
            if resume_en > scen.promised_minutes:
                continue

            intervals.append((resume_st, resume_en))
            conflicts = _count_conflicts(intervals, busy)
            transit_mins = sum(max(0, min(en, eta) - st) for _, st, en in backfills)
            gross = round(sum(max(0, min(en, eta) - st) / 60 * j.labour_rate for j, st, en in backfills), 2)
            swap = round(park_dur / 60 * scen.stalled.labour_rate, 2) if (backfills or not is_primary) else 0.0
            net = round(gross - fee - swap, 2)
            delay = max(
                0,
                resume_st - _next_slot(eta, scen.stalled.duration_minutes, busy),
            )
            cur_bf_ids = {j.ro_id for j, _, _ in backfills}
            prev_bf = set(previous_backfills or [])
            changed_cnt = (
                ((1 if previous_bay_id and bay_id != previous_bay_id else 0) + len(cur_bf_ids ^ prev_bf))
                if (previous_bay_id is not None or previous_backfills is not None)
                else ((1 if not is_primary else 0) + len(backfills))
            )
            best_eval = {
                "feasible": True,
                "deadline_miss": False,
                "conflicts": conflicts,
                "recovered_idle_minutes": transit_mins,
                "repair_delay_minutes": delay,
                "transfer_cost_usd": fee,
                "net_capacity_usd": net,
                "completion_minutes": resume_en,
                "assigned_bay_id": bay_id,
                "backfill_ro_ids": sorted(cur_bf_ids),
                "changed_assignments": changed_cnt,
                "solver_status": "GREEDY_FEASIBLE",
            }
            break
        if best_eval is not None:
            break

    elapsed_ms = round((perf_counter() - t0) * 1000, 3)
    if best_eval is None:
        return {
            "policy": policy,
            "feasible": False,
            "deadline_miss": True,
            "conflicts": 0,
            "recovered_idle_minutes": 0,
            "repair_delay_minutes": 0,
            "transfer_cost_usd": 0.0,
            "net_capacity_usd": 0.0,
            "completion_minutes": None,
            "assigned_bay_id": None,
            "backfill_ro_ids": [],
            "changed_assignments": 0,
            "solver_status": "GREEDY_INFEASIBLE",
            "decision_ms": elapsed_ms,
        }
    return {"policy": policy, **best_eval, "decision_ms": elapsed_ms}


def _run_cpsat_joint(
    scen: SyntheticScenario,
    suppliers: Optional[List[Dict[str, Any]]] = None,
    objective: str = "net_capacity",
    previous_bay_id: Optional[str] = None,
    previous_backfills: Optional[List[str]] = None,
) -> Dict[str, Any]:
    t0 = perf_counter()
    vin_fit = verify_vin_fitment("BC-902", "2024 Audi Q7 · 3.0T", ro_id=scen.stalled.ro_id)
    joint = evaluate_supplier_plans(
        candidate_options=suppliers if suppliers is not None else scen.suppliers,
        vin_fitment=vin_fit,
        stalled_ro=scen.stalled,
        backfill_jobs=scen.ready_jobs,
        bay_label="Bay 04",
        bay_tech_certs=scen.bay_certs,
        bay_lift_type=scen.bay_lift,
        spillover_bays=scen.spillover_bays,
        primary_bay_blocked=scen.primary_blocked,
        primary_bay_id="BAY-04",
        unavailable_intervals=scen.busy_intervals,
        tech_breaks=scen.tech_breaks,
        promised_completion_minutes=scen.promised_minutes,
        movement_minutes=5,
        eta_uncertainty_minutes=15,
        objective=objective,
        previous_assigned_bay_id=previous_bay_id,
        previous_backfill_ro_ids=previous_backfills,
    )
    elapsed_ms = round((perf_counter() - t0) * 1000, 3)
    sol = joint.selected_solver
    opt = joint.selected_option
    if sol is None or not sol.feasible or opt is None:
        st_name = (sol.solver_telemetry.get("status") if sol else "INFEASIBLE")
        return {
            "policy": "cpsat_joint",
            "feasible": False,
            "deadline_miss": True,
            "conflicts": 0,
            "recovered_idle_minutes": 0,
            "repair_delay_minutes": 0,
            "transfer_cost_usd": 0.0,
            "net_capacity_usd": 0.0,
            "completion_minutes": None,
            "assigned_bay_id": None,
            "backfill_ro_ids": [],
            "changed_assignments": 0,
            "solver_status": st_name,
            "decision_ms": elapsed_ms,
        }

    chosen_busy = merge_busy_intervals(
        [*scen.busy_intervals, *scen.tech_breaks]
        if not sol.cascaded_to_bay
        else next(
            ([*b.unavailable_intervals, *b.tech_breaks] for b in scen.spillover_bays if b.bay_label == sol.cascaded_to_bay),
            [],
        )
    )
    bay_intervals: List[Tuple[int, int]] = []
    active_states = ("BACKFILL_RUN", "CASCADE_BAY") if sol.cascaded_to_bay else ("PARKED", "BACKFILL_RUN", "PROPOSED_RESUME")
    bf_ids: List[str] = []
    for row in sol.schedule_after:
        if row["state"] == "BACKFILL_RUN":
            bf_ids.append(row["ro_id"])
        if row["state"] in active_states:
            s_str, e_str = row["slot"].split("–")
            sh, sm = map(int, s_str.split(":"))
            eh, em = map(int, e_str.split(":"))
            bay_intervals.append((sh * 60 + sm - 630, eh * 60 + em - 630))
    conflicts = _count_conflicts(bay_intervals, chosen_busy)

    return {
        "policy": "cpsat_joint",
        "feasible": True,
        "deadline_miss": not sol.promise_preserved,
        "conflicts": conflicts,
        "recovered_idle_minutes": sol.backfill_transit_minutes,
        "repair_delay_minutes": sol.repair_delay_minutes,
        "transfer_cost_usd": float(opt["courier_fee"]),
        "net_capacity_usd": sol.net_saved_usd,
        "completion_minutes": sol.projected_completion_minutes,
        "assigned_bay_id": sol.assigned_bay_id,
        "backfill_ro_ids": sorted(bf_ids),
        "changed_assignments": sol.changed_assignments_count,
        "solver_status": sol.solver_telemetry.get("status", "OPTIMAL"),
        "decision_ms": elapsed_ms,
    }


def _generate_scenarios(split: str, count: int, seed: int) -> List[SyntheticScenario]:
    """Reproducibly generate synthetic flexible-bay recovery scenarios."""
    rng = random.Random(seed)
    scenarios: List[SyntheticScenario] = []
    lift_types = ["Heavy Two-Post Lift", "Alignment Rack"]
    for idx in range(count):
        eta3 = rng.choice([30, 45, 60, 75, 90, 120])
        eta2 = rng.choice([55, 65, 80, 95, 110])
        fee3 = rng.choice([18.0, 45.0, 92.0])
        fee2 = rng.choice([24.0, 29.0, 55.0])
        repair_dur = rng.choice([90, 120, 150, 180])
        promise = rng.choice([180, 210, 240, 300, 390])
        movable = rng.random() > 0.15
        primary_blocked = rng.random() < 0.12
        req_lift = rng.choice([None, None, "Heavy Two-Post Lift", "Alignment Rack"])
        bay_lift = "Heavy Two-Post Lift"

        busy: List[Tuple[int, int]] = []
        if rng.random() < 0.45:
            b_start = rng.choice([15, 25, 160, 220])
            busy.append((b_start, min(390, b_start + rng.choice([15, 25, 35]))))
        breaks = [(90, 110)] if rng.random() < 0.5 else []

        n_jobs = rng.randint(0, 4)
        ready_jobs: List[JobCandidate] = []
        for j in range(n_jobs):
            jdur = rng.choice([15, 20, 25, 30, 35, 45, 55])
            jcert = rng.choice(["BRAKES", "DIAGNOSTICS", "BRAKES"])
            jdeadline = rng.choice([60, 90, 150, 390])
            ready_jobs.append(
                JobCandidate(
                    ro_id=f"BF-{idx}-{j+1}",
                    vehicle="Synthetic Ready",
                    required_cert=jcert,
                    duration_minutes=jdur,
                    part_ready=True,
                    priority="STANDARD",
                    same_day_sla=True,
                    labour_rate=165.0,
                    promised_completion_minutes=jdeadline,
                    stock_verified=True,
                )
            )

        stalled = JobCandidate(
            ro_id=f"SYN-{split[:3].upper()}-{idx+1:02d}",
            vehicle="Synthetic Vehicle",
            required_cert="BRAKES",
            duration_minutes=repair_dur,
            part_ready=False,
            priority="STANDARD",
            same_day_sla=True,
            labour_rate=165.0,
            promised_completion_minutes=promise,
            vehicle_movable=movable,
            required_lift_type=req_lift,
        )
        suppliers = [
            {
                "store_id": "STORE-03",
                "store_name": "Sister Store #3 (Tri-Valley)",
                "store_code": "ST-03",
                "distance_miles": 6.2,
                "courier_fee": fee3,
                "eta_minutes": eta3,
                "cached_avail": 2,
                "live_avail": 2,
            },
            {
                "store_id": "STORE-02",
                "store_name": "Sister Store #2 (East Bay)",
                "store_code": "ST-02",
                "distance_miles": 11.8,
                "courier_fee": fee2,
                "eta_minutes": eta2,
                "cached_avail": 1,
                "live_avail": 1 if rng.random() > 0.1 else 0,
            },
        ]
        spillover = [
            SpilloverBayOption(
                bay_id="BAY-09",
                bay_label="Bay 09",
                tech_name="S. Chen",
                tech_certs=["BRAKES", "DIAGNOSTICS"],
                slack_minutes=390,
                lift_type=rng.choice(lift_types),
                tech_breaks=breaks,
            )
        ]
        scenarios.append(
            SyntheticScenario(
                split=split,
                case_id=stalled.ro_id,
                stalled=stalled,
                ready_jobs=ready_jobs,
                bay_certs=["BRAKES", "DIAGNOSTICS"],
                bay_lift=bay_lift,
                primary_blocked=primary_blocked,
                busy_intervals=busy,
                tech_breaks=breaks,
                promised_minutes=promise,
                suppliers=suppliers,
                spillover_bays=spillover,
            )
        )
    return scenarios


def _compare_outcome(a: Dict[str, Any], b: Dict[str, Any]) -> str:
    if a["feasible"] and not b["feasible"]:
        return "wins"
    if not a["feasible"] and b["feasible"]:
        return "losses"
    if not a["feasible"] and not b["feasible"]:
        return "ties"
    if a["net_capacity_usd"] > b["net_capacity_usd"] + 1e-6:
        return "wins"
    if b["net_capacity_usd"] > a["net_capacity_usd"] + 1e-6:
        return "losses"
    if a["completion_minutes"] < b["completion_minutes"]:
        return "wins"
    if a["completion_minutes"] > b["completion_minutes"]:
        return "losses"
    return "ties"


def _summarize_suite(recs_by_policy: Dict[str, List[Dict[str, Any]]], policies: List[str]) -> Dict[str, Any]:
    cpsat_recs = recs_by_policy.get("cpsat_joint", [])
    any_feasible = [
        any(recs_by_policy[p][idx]["feasible"] for p in policies)
        for idx in range(len(cpsat_recs or next(iter(recs_by_policy.values()))))
    ]

    policy_stats: Dict[str, Any] = {}
    for pol in policies:
        items = recs_by_policy[pol]
        latencies = sorted(r["decision_ms"] for r in items)
        p95_idx = min(len(latencies) - 1, int(0.95 * len(latencies)))
        feasible_items = [r for r in items if r["feasible"]]
        timeouts = sum(1 for r in items if r.get("solver_status") in ("UNKNOWN", "MODEL_INVALID"))
        policy_failed_feasible = sum(
            1 for idx, r in enumerate(items) if not r["feasible"] and any_feasible[idx]
        )
        inherently_impossible = sum(
            1 for idx, r in enumerate(items) if not r["feasible"] and not any_feasible[idx]
        )
        policy_stats[pol] = {
            "cases": len(items),
            "feasible_cases": len(feasible_items),
            "deadline_misses": sum(1 for r in items if r["deadline_miss"]),
            "failure_breakdown": {
                "inherently_impossible": inherently_impossible,
                "policy_failed_feasible_case": policy_failed_feasible,
                "solver_timeouts": timeouts,
            },
            "resource_conflicts": sum(r["conflicts"] for r in items),
            "recovered_idle_minutes": sum(r["recovered_idle_minutes"] for r in items),
            "repair_delay_minutes": sum(r["repair_delay_minutes"] for r in items),
            "avg_changed_assignments": round(sum(r.get("changed_assignments", 0) for r in items) / max(1, len(items)), 2),
            "total_transfer_cost_usd": round(sum(r["transfer_cost_usd"] for r in items), 2),
            "avg_transfer_cost_feasible_usd": round(
                sum(r["transfer_cost_usd"] for r in feasible_items) / max(1, len(feasible_items)), 2
            ),
            "total_net_capacity_usd": round(sum(r["net_capacity_usd"] for r in items), 2),
            "median_decision_ms": round(median(latencies), 3),
            "p95_decision_ms": round(latencies[p95_idx], 3),
        }

    head_to_head: Dict[str, Dict[str, Any]] = {}
    if "cpsat_joint" in recs_by_policy:
        for base in policies:
            if base == "cpsat_joint":
                continue
            tally = {"wins": 0, "ties": 0, "losses": 0}
            matched_cpsat_cost = []
            matched_base_cost = []
            for a, b in zip(recs_by_policy["cpsat_joint"], recs_by_policy[base]):
                tally[_compare_outcome(a, b)] += 1
                if a["feasible"] and b["feasible"]:
                    matched_cpsat_cost.append(a["transfer_cost_usd"])
                    matched_base_cost.append(b["transfer_cost_usd"])
            head_to_head[base] = {
                **tally,
                "matched_feasible_cases": len(matched_cpsat_cost),
                "matched_avg_transfer_cost_cpsat_usd": round(
                    sum(matched_cpsat_cost) / max(1, len(matched_cpsat_cost)), 2
                ),
                "matched_avg_transfer_cost_baseline_usd": round(
                    sum(matched_base_cost) / max(1, len(matched_base_cost)), 2
                ),
            }
    return {"policies": policy_stats, "cpsat_joint_vs_baselines": head_to_head}


def run_benchmark() -> Dict[str, Any]:
    warmup_solver()
    dev_cases = _generate_scenarios("dev", 40, seed=202604)
    heldout_cases = _generate_scenarios("heldout", 60, seed=202699)
    all_cases = [*dev_cases, *heldout_cases]

    policies = ["wait_and_resume", "edf_backfill", "sjf_backfill", "ljf_backfill", "cpsat_joint"]
    csv_rows: List[Dict[str, Any]] = []
    split_records: Dict[str, Dict[str, List[Dict[str, Any]]]] = {
        "dev": {p: [] for p in policies},
        "heldout": {p: [] for p in policies},
    }

    # Suite A (Scheduling quality with fixed fastest live supplier) & Suite B (Supplier selection with LJF scheduler) & Suite D (+25m delay replanning) on held-out
    suite_a_sched: Dict[str, List[Dict[str, Any]]] = {p: [] for p in policies}
    suite_b_sourcing: Dict[str, List[Dict[str, Any]]] = {"cheapest_first_ljf": [], "fastest_first_ljf": [], "cpsat_joint": []}
    suite_d_replan: Dict[str, List[Dict[str, Any]]] = {"ljf_replan": [], "cpsat_replan": []}

    for scen in all_cases:
        for pol in policies:
            res = _run_cpsat_joint(scen) if pol == "cpsat_joint" else _run_greedy_on_bay_set(scen, pol, scen.suppliers)
            split_records[scen.split][pol].append(res)
            csv_rows.append(
                {
                    "split": scen.split,
                    "case_id": scen.case_id,
                    "policy": pol,
                    "feasible": res["feasible"],
                    "deadline_miss": res["deadline_miss"],
                    "conflicts": res["conflicts"],
                    "recovered_idle_minutes": res["recovered_idle_minutes"],
                    "repair_delay_minutes": res["repair_delay_minutes"],
                    "transfer_cost_usd": res["transfer_cost_usd"],
                    "net_capacity_usd": res["net_capacity_usd"],
                    "changed_assignments": res["changed_assignments"],
                    "decision_ms": res["decision_ms"],
                }
            )

        if scen.split == "heldout":
            live_sups = sorted([s for s in scen.suppliers if s["live_avail"] >= 1], key=lambda s: (s["eta_minutes"], s["courier_fee"]))
            fixed_sups = [live_sups[0]] if live_sups else scen.suppliers[:1]
            for pol in policies:
                suite_a_sched[pol].append(
                    _run_cpsat_joint(scen, suppliers=fixed_sups)
                    if pol == "cpsat_joint"
                    else _run_greedy_on_bay_set(scen, pol, fixed_sups)
                )

            suite_b_sourcing["cheapest_first_ljf"].append(
                _run_greedy_on_bay_set(scen, "ljf_backfill", scen.suppliers, objective_rank="cheapest_supplier")
            )
            suite_b_sourcing["fastest_first_ljf"].append(
                _run_greedy_on_bay_set(scen, "ljf_backfill", scen.suppliers, objective_rank="fastest_supplier")
            )
            suite_b_sourcing["cpsat_joint"].append(_run_cpsat_joint(scen))

            # Suite D: Initial feasible plan -> inject +25m courier ETA delay on all stores -> replan with stability preservation
            init_cp = split_records["heldout"]["cpsat_joint"][-1]
            init_ljf = split_records["heldout"]["ljf_backfill"][-1]
            delayed_sups = [
                {**s, "eta_minutes": int(s["eta_minutes"]) + 25} for s in scen.suppliers
            ]
            suite_d_replan["cpsat_replan"].append(
                _run_cpsat_joint(
                    scen,
                    suppliers=delayed_sups,
                    previous_bay_id=init_cp.get("assigned_bay_id"),
                    previous_backfills=init_cp.get("backfill_ro_ids"),
                )
            )
            suite_d_replan["ljf_replan"].append(
                _run_greedy_on_bay_set(
                    scen,
                    "ljf_backfill",
                    delayed_sups,
                    previous_bay_id=init_ljf.get("assigned_bay_id"),
                    previous_backfills=init_ljf.get("backfill_ro_ids"),
                )
            )

    summary = {
        "dataset": "100 reproducibly generated synthetic flexible-bay scenarios (40 dev seed=202604, 60 held-out unseen seed=202699); no external benchmark imports or dealership observations",
        "limitations": (
            "Synthetic benchmark measures modeled schedule feasibility, capacity value, and local compute latency under identical constraints "
            "(all baselines share identical spillover bays, lifts, certs, breaks, movability, and deadlines). "
            "It does not measure real dealership staff performance or realized shop revenue."
        ),
        "dev": _summarize_suite(split_records["dev"], policies),
        "heldout": _summarize_suite(split_records["heldout"], policies),
        "heldout_suites": {
            "scheduling_only_fixed_supplier": _summarize_suite(suite_a_sched, policies),
            "sourcing_comparison_fixed_ljf": _summarize_suite(
                suite_b_sourcing, ["cheapest_first_ljf", "fastest_first_ljf", "cpsat_joint"]
            ),
            "disruption_replan_plus_25m_eta": {
                k: {
                    "cases": len(v),
                    "feasible_after_delay": sum(1 for r in v if r["feasible"]),
                    "deadline_misses": sum(1 for r in v if r["deadline_miss"]),
                    "avg_changed_assignments": round(sum(r["changed_assignments"] for r in v) / max(1, len(v)), 2),
                    "total_net_capacity_usd": round(sum(r["net_capacity_usd"] for r in v), 2),
                }
                for k, v in suite_d_replan.items()
            },
        },
    }

    output = Path(__file__).parent
    with (output / "synthetic_results.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(csv_rows[0].keys()))
        writer.writeheader()
        writer.writerows(csv_rows)
    (output / "synthetic_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2))
