from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from .solver import JobCandidate, solve_bay_schedule

SCENARIOS_JSON_PATH = Path(__file__).resolve().parent.parent.parent / "shared" / "scenarios.json"


@lru_cache(maxsize=1)
def load_shared_config() -> Dict[str, Any]:
    with SCENARIOS_JSON_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def get_scenario_spec(scenario_id: str) -> Dict[str, Any]:
    cfg = load_shared_config()
    for item in cfg.get("scenarios", []):
        if item.get("scenario") == scenario_id:
            return item
    return {}


def _format_money(val: float) -> str:
    sign = "-" if val < 0 else ("+" if val > 0 else "")
    rounded = f"{abs(val):.2f}".rstrip("0").rstrip(".")
    return f"{sign}${rounded}"


def build_scenario_catalog() -> Dict[str, Any]:
    """
    Build scenario cards and headline summaries dynamically from shared/scenarios.json
    and the CP-SAT solver so frontend, backend, tests, and docs share identical numbers.
    """
    cfg = load_shared_config()
    rate = 165.0
    cards: List[Dict[str, Any]] = []

    for spec in cfg.get("scenarios", []):
        scen = spec["scenario"]
        store_overrides = spec.get("store_overrides") or {}
        store3 = store_overrides.get("STORE-03") or {"courier_fee": 18.0, "eta_minutes": 45}
        courier_fee = float(store3.get("courier_fee", 18.0))
        eta_min = int(store3.get("eta_minutes", 45))
        promise_min = int(spec.get("promised_completion_minutes", cfg.get("shift_minutes", 390)))
        promised_clock = spec.get("promised_clock", cfg.get("shift_end_clock", "17:00"))

        computed: Dict[str, Any] = {
            "courier_fee_usd": courier_fee,
            "eta_minutes": eta_min,
            "promised_clock": promised_clock,
            "promised_completion_minutes": promise_min,
        }

        if scen in ("judge_case", "bay04_standard"):
            repair_dur = int(spec.get("repair_duration_minutes", 150))
            unavail = [tuple(iv) for iv in (spec.get("unavailable_intervals") or [])]
            if spec.get("backfill_overrides"):
                backfills = [
                    JobCandidate(
                        ro_id=b["ro_id"],
                        vehicle=b["vehicle"],
                        required_cert=b["required_cert"],
                        duration_minutes=int(b["duration_minutes"]),
                        part_ready=True,
                        priority="STANDARD",
                        same_day_sla=True,
                        labour_rate=rate,
                        promised_completion_minutes=int(b.get("promised_completion_minutes", 390)),
                    )
                    for b in spec["backfill_overrides"]
                ]
            else:
                backfills = [
                    JobCandidate("RO #4829", "2023 BMW X3 · xDrive30i", "DIAGNOSTICS", 20, True, "STANDARD", True, rate),
                    JobCandidate("RO #4833", "2024 Volvo XC60 · Recharge", "BRAKES", 25, True, "STANDARD", True, rate),
                ]
            stalled = JobCandidate(
                ro_id=spec.get("ro_id", "RO #4821"),
                vehicle="2024 Audi Q7 · 3.0T",
                required_cert="BRAKES",
                duration_minutes=repair_dur,
                part_ready=False,
                priority="STANDARD",
                same_day_sla=True,
                labour_rate=rate,
                promised_completion_minutes=promise_min,
            )
            solved = solve_bay_schedule(
                stalled_ro=stalled,
                backfill_jobs=backfills,
                bay_label="Bay 04",
                bay_tech_certs=["POWERTRAIN", "EV_HV", "DIAGNOSTICS", "BRAKES"],
                part_eta_minutes=eta_min,
                courier_cost_usd=courier_fee,
                unavailable_intervals=unavail,
                promised_completion_minutes=promise_min,
                movement_minutes=int(cfg.get("default_movement_minutes", 5)),
                eta_uncertainty_minutes=int(cfg.get("default_eta_uncertainty_minutes", 15)),
            )
            bf_slots = [s for s in solved.schedule_after if s.get("state") == "BACKFILL_RUN"]
            computed.update(
                {
                    "gross_capacity_value_usd": solved.gross_recovered_usd,
                    "swap_buffer_usd": solved.swap_buffer_usd,
                    "net_capacity_value_usd": solved.net_saved_usd,
                    "backfill_count": len(bf_slots),
                    "backfill_minutes": solved.backfill_transit_minutes,
                    "projected_clock": solved.projected_completion_clock or promised_clock,
                }
            )
        else:
            computed.update(
                {
                    "gross_capacity_value_usd": 0.0,
                    "swap_buffer_usd": 0.0,
                    "net_capacity_value_usd": 0.0,
                    "backfill_count": 0,
                    "backfill_minutes": 0,
                    "projected_clock": promised_clock,
                }
            )

        fmt_ctx = {
            "promised_clock": promised_clock,
            "courier_fee": f"{courier_fee:.0f}",
            "eta_minutes": eta_min,
            "backfill_count": computed["backfill_count"],
            "backfill_minutes": computed["backfill_minutes"],
            "net_capacity_display": _format_money(computed["net_capacity_value_usd"]),
            "gross_capacity_display": _format_money(computed["gross_capacity_value_usd"]),
            "projected_clock": computed["projected_clock"],
        }

        cards.append(
            {
                "scenario": scen,
                "roId": spec.get("ro_id", "RO #4821"),
                "label": spec["label"],
                "badge": spec["badge"],
                "tone": spec["tone"],
                "category": spec.get("category", "general"),
                "short": spec.get("short_template", "").format(**fmt_ctx),
                "response": spec.get("response_template", "").format(**fmt_ctx),
                "computed": computed,
            }
        )

    return {
        "shift_start_clock": cfg.get("shift_start_clock", "10:30"),
        "shift_end_clock": cfg.get("shift_end_clock", "17:00"),
        "manager_approval_threshold_usd": float(cfg.get("manager_approval_threshold_usd", 75.0)),
        "scenarios": cards,
    }
