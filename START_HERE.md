# Popcorn | Autonomous Parts & Bay Recovery Agent (Tek-Qubit 2026)

Architecture: **OR-Tools CP-SAT constraint optimization with a persisted LangGraph approval workflow, Circular Parts & EV CO₂e scoring, Proactive Customer Companion, 500-RO Cross-Store Benchmarking, and a Voice & Text AI Assistant** — designed for **Tekion ARC & APC**.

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

## Walkthrough (3-Minute Hackathon Flow)

1. Click **Launch Judge Demo** on the sign-in screen (signs in as **Service Manager** via server JWT).
2. Click **Tekion APC Contracts** in the live ARC event bar to show the exact ARC webhook & idempotent reservation schemas.
3. Click **Deadline recovery demo** (`judge_case`). Bay 04 needs `BC-902` with a 75-minute ETA from Sister Store #3 (`$92` transfer, **EV Parts Shuttle**) vs. 95-minute ETA from Sister Store #2 (`$29` transfer). Click **Compare alternatives** to show why `$29` Store #2 is rejected and `$92` Store #3 finishes by `13:45 PT` (`+$86.75` est. net capacity).
4. Toggle **Role: MANAGER → ADVISOR** in the topbar to demonstrate the server-enforced `>$75` RBAC gate, toggle back to **MANAGER**, and click **Approve dispatch ($92)**.
5. Click **Report +25m delay & replan** (or `+10m` / `+45m`, or use the **Voice Command** mic in **Assistant**) to inspect **`What changed? (v1 → v2)`**.
6. Toggle **Customer Companion Preview** to show the 4-stage live mobile tracker & digital MPI inspection card.
7. Switch RO to **`RO #4840`**, click **No sister store stock**, and click **Rescue Same-Day via Circular Reman** (`-$115` customer savings, `-18.5+ kg CO₂e`).
8. Open **Beat Popcorn Challenge** (let judges pick supplier/bay/tech vs CP-SAT), **Live Disruption Controls** (`Tech Absent`, `Store Stockout`, `+25m Delay`), **Customer Companion QR** (scan on phone at `/companion/RO%20%234821`), **Import Custom CSV**, **Diagnostics** (`500-RO Cross-Store Benchmarking`), and **Capacity Model** (NADA / Cox / Tekion GTM benchmarks).

## Evidence & Tests

- **Multi-policy benchmark:** `python -m evaluation.benchmark` evaluates 100 reproducibly generated scenarios (40 dev + 60 unseen held-out) across `wait_and_resume`, `edf_backfill`, `sjf_backfill`, `ljf_backfill`, and `cpsat_joint` under identical constraints, saving results to `evaluation/synthetic_summary.json` and `evaluation/synthetic_results.csv`.
- **Demo case comparison:** `python -m evaluation.judge_benchmark` writes `evaluation/judge_results.json`.
- **Backend suite:** `python -m pytest backend/tests -q`
- **Frontend tests & E2E:** `cd frontend && npm test && npm run build && npx playwright test`
