"""Reproducible synthetic comparison against a wait-then-repair baseline."""
import csv
import json
from pathlib import Path
from time import perf_counter
from statistics import median
from backend.app.solver import JobCandidate, solve_bay_schedule

rows = []
for eta in (15, 45, 90, 180, 300):
    for duration in (60, 150, 240):
        for busy in ([], [(60, 120)]):
            job = JobCandidate("BENCH", "Synthetic", "BRAKES", duration, False, "NORMAL", True, 165)
            backfill = JobCandidate("READY", "Synthetic", "BRAKES", 25, True, "NORMAL", True, 165)
            baseline_start = eta
            for start, end in busy:
                if baseline_start < end and baseline_start + duration > start:
                    baseline_start = end
            started = perf_counter()
            result = solve_bay_schedule(job, [backfill], "Bay", ["BRAKES"], eta, 18, unavailable_intervals=busy)
            rows.append({
                "case": len(rows) + 1, "eta_minutes": eta, "repair_minutes": duration,
                "busy_intervals": str(busy), "baseline_feasible": baseline_start + duration <= 390,
                "resolver_feasible": result.feasible,
                "baseline_backfill_minutes": 0,
                "resolver_transit_capacity_minutes": round(result.gross_recovered_usd / 165 * 60, 2),
                "estimated_net_capacity_usd": result.net_saved_usd,
                "proposed_courier_cost_usd": 18 if result.feasible else 0,
                "decision_ms": round((perf_counter() - started) * 1000, 2),
            })
output = Path(__file__).parent
with (output / "synthetic_results.csv").open("w", newline="") as file:
    writer = csv.DictWriter(file, fieldnames=rows[0])
    writer.writeheader()
    writer.writerows(rows)
summary = {
    "dataset": "30 synthetic scenarios; no dealership observations",
    "baseline": "Same supplier and ETA. Wait, then repair around busy periods; no backfill.",
    "limitations": "Baseline is a specified policy, not measured advisor behavior. Capacity is hypothetical. Availability is one bay and technician combined.",
    "cases": len(rows),
    "baseline_infeasible": sum(not row["baseline_feasible"] for row in rows),
    "resolver_infeasible": sum(not row["resolver_feasible"] for row in rows),
    "resolver_median_decision_ms": round(median(row["decision_ms"] for row in rows), 2),
    "resolver_proposed_transfer_cost_usd": sum(row["proposed_courier_cost_usd"] for row in rows),
    "baseline_proposed_transfer_cost_usd": 18 * sum(row["baseline_feasible"] for row in rows),
    "transit_capacity_minutes": sum(row["resolver_transit_capacity_minutes"] for row in rows),
}
(output / "synthetic_summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))
