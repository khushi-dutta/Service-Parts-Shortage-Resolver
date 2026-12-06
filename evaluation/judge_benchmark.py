"""Compare recovery plans against a deterministic, backfill-capable baseline."""
import json
from pathlib import Path
from time import perf_counter

from backend.app.solver import JobCandidate, solve_bay_schedule


def minutes(clock):
    hours, mins = map(int, clock.split(":"))
    return hours * 60 + mins - 630


def interval(slot):
    return tuple(map(minutes, slot.replace("\u2013", "-").split("-")))


def next_slot(start, duration, busy):
    for lo, hi in busy:
        if start < hi and start + duration > lo:
            start = hi
    return start


def baseline(eta, repair, promise, busy, jobs):
    """Take longest ready jobs first if the repair can still finish on time."""
    cursor = 5
    backfills = []
    finish = next_slot(max(cursor, eta), repair, busy) + repair
    if finish > promise:
        return None, []
    cutoff = min(promise - repair, max(eta + 15, 60))
    for _, duration in sorted(jobs, key=lambda job: -job[1]):
        start = next_slot(cursor, duration, busy)
        end = start + duration
        projected_finish = next_slot(max(end, eta), repair, busy) + repair
        if end <= cutoff and projected_finish <= promise:
            backfills.append((start, end))
            cursor, finish = end, projected_finish
    return finish, backfills


def run():
    cases = [
        ("Flagship: two jobs fill the wait", 45, 150, 195, [(195, 225)], [25, 20, 20]),
        ("Same schedule fits both", 45, 150, 195, [], [20, 20]),
        ("Existing commitment during wait", 55, 100, 155, [(20, 35)], [22, 18, 15]),
        ("Protected deadline and occupied bay", 60, 130, 210, [(35, 75)], [25, 15, 10]),
        ("No plan before the promise", 75, 150, 205, [], [25, 20]),
        ("No ready jobs", 30, 90, 135, [], []),
        ("Loose promise with longer backfill", 45, 100, 200, [(145, 160)], [34, 24, 22]),
    ]
    rows = []
    for name, eta, duration, promise, busy, lengths in cases:
        jobs = [(f"Ready {i}", length) for i, length in enumerate(lengths, 1)]
        start = perf_counter()
        baseline_finish, baseline_slots = baseline(eta, duration, promise, busy, jobs)
        baseline_ms = (perf_counter() - start) * 1000
        stalled = JobCandidate("Stalled repair", "Synthetic vehicle", "BRAKES", duration, False, "NORMAL", True, 165)
        ready = [JobCandidate(job, "Synthetic vehicle", "BRAKES", length, True, "NORMAL", True, 165)
                 for job, length in jobs]
        start = perf_counter()
        result = solve_bay_schedule(stalled, ready, "Bay 04", ["BRAKES"], eta, 92,
                                    unavailable_intervals=busy, promised_completion_minutes=promise)
        resolver_ms = (perf_counter() - start) * 1000
        planned = []
        finish = None
        if result.feasible:
            planned = [interval(row["slot"]) for row in result.schedule_after if row["state"] == "BACKFILL_RUN"]
            repair_slot, = [interval(row["slot"]) for row in result.schedule_after
                            if row["ro_id"] == stalled.ro_id and row["state"] in {"COMPLETED", "RESUMED"}]
            finish = repair_slot[1]
            intervals = sorted([repair_slot, *planned])
            assert repair_slot[0] >= eta and finish <= promise
            assert all(end <= next_start for (_, end), (next_start, _) in zip(intervals, intervals[1:]))
            assert all(end <= lo or start >= hi for start, end in intervals for lo, hi in busy)

        def transit(slots):
            return sum(max(0, min(end, eta) - start) for start, end in slots)

        rows.append({
            "case": name, "eta_minutes": eta, "repair_duration_minutes": duration,
            "promised_completion_offset": promise, "busy_intervals": busy, "ready_job_minutes": lengths,
            "baseline_completion_offset": baseline_finish, "resolver_completion_offset": finish,
            "baseline_backfill_slots": baseline_slots, "resolver_backfill_slots": planned,
            "baseline_transit_minutes": transit(baseline_slots), "resolver_transit_minutes": transit(planned),
            "baseline_compute_ms": round(baseline_ms, 3), "resolver_compute_ms": round(resolver_ms, 3),
            "transfer_quote_usd": 92,
        })
    flagship = rows[0]
    assert flagship["baseline_completion_offset"] == flagship["resolver_completion_offset"] == 195
    assert flagship["baseline_transit_minutes"] == 25 and flagship["resolver_transit_minutes"] == 40
    report = {
        "source": "Seven hand-authored synthetic scenarios, including an intentionally discriminating flagship",
        "baseline": "Longest ready job first, with the same fixed bookings, staging, supplier quote, ETA, backfill cutoff and customer promise",
        "clock": "Offsets in minutes from 10:30 local demo time; null completion means no plan",
        "timings": "Local compute time only; human decision time was not measured",
        "cases": rows,
    }
    output = Path(__file__).with_name("judge_results.json")
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for row in rows:
        print(f"{row['case']}: transit minutes {row['baseline_transit_minutes']} -> {row['resolver_transit_minutes']}")


if __name__ == "__main__":
    run()
