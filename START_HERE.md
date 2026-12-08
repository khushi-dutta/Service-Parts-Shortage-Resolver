# Popcorn | Service Parts Shortage Resolver

Architecture: **constraint optimization with a persisted approval workflow and an optional AI assistant**.

## Run the demo

Prerequisite: Python 3.12 or 3.13. The repository includes the built frontend (`frontend/dist`), so Node.js is optional unless rebuilding the UI. Use a fresh virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend/requirements.txt
$env:MANAGER_PIN = "popcorn-demo-2026"
$env:ADVISOR_PIN = "advisor-demo-2026"
.\.venv\Scripts\python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
```

On macOS or Linux, use `.venv/bin/python` and `export MANAGER_PIN="popcorn-demo-2026"`. Open http://127.0.0.1:8001.

*(Optional: to test the authentic HTTP Sandbox Provider end to end, start `.\.venv\Scripts\python -m uvicorn backend.app.sandbox_provider:app --host 127.0.0.1 --port 8002` in a second terminal and set `$env:ARC_API_BASE_URL = "http://127.0.0.1:8002"` before starting the main app.)*

## Walkthrough

1. Sign in on the workspace screen as **Service Manager** using the configured PIN (or **Demo PIN** in local demo mode).
2. Click **Deadline recovery demo** (scenario inputs live in `shared/scenarios.json`). Bay 04 needs `BC-902` with a 75-minute ETA from Sister Store #3 ($92 transfer) vs. 95-minute ETA from Sister Store #2 ($29 transfer). The customer has a `13:45` promise and another booking starts at `13:45`.
3. Click **Compare alternatives** to see why Store #2 ($29) is rejected by the joint planner (95m ETA misses `13:45`) while Store #3 ($92) finishes at `13:45`.
4. Click **Approve dispatch ($92)**. The solver packs two 35-minute jobs (`70` minutes during transit) and projects completion at `13:45`. On this fixture:
   - Estimated capacity value: `$192.50` (`70m / 60 * $165/h`)
   - Transfer quote: `-$92.00`
   - 5-minute staging estimate: `-$13.75`
   - Estimated net capacity: `+$86.75` (capacity estimate only, not realized profit)
   *(By comparison, **Routine shortage (Bay 04)** with 45m ETA packs 40m transit backfill = `$110.00` gross capacity value, `-$18.00` courier, `-$13.75` staging = `+$78.25` estimated net capacity.)*
5. Step through **Reservation & Dispatch Lifecycle**: `Book demo courier` → `Queue demo customer update` → `Simulate delivery receipt` → `Mark part delivered` → `Complete repair`. Reload the page to confirm the persisted references and receipts survive reload.
6. Try **Uncertain reservation** (hold stock and check/reconcile in **Diagnostics**) and **Infeasible schedule** (preserves existing schedule).

## Evidence & Tests

- **Multi-policy benchmark:** `python -m evaluation.benchmark` evaluates 100 reproducibly generated scenarios (40 dev + 60 unseen held-out) across `wait_and_resume`, `edf_backfill`, `sjf_backfill`, `ljf_backfill`, and `cpsat_joint` under identical constraints, saving results to `evaluation/synthetic_summary.json` and `evaluation/synthetic_results.csv`.
- **Demo case comparison:** `python -m evaluation.judge_benchmark` writes `evaluation/judge_results.json`.
- **Dealership validation protocol:** `evaluation/dealership-study.md` and `evaluation/feedback.csv` (currently `awaiting participants`; no staff observations have been collected yet).
- **Backend suite:** `python -m pytest backend/tests -q`
- **Frontend tests & E2E:** `cd frontend && npm test && npm run build && npx playwright test`
