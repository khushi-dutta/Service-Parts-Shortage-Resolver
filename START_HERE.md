# Popcorn | Hackathon submission

## Run the demo

Prerequisite: Python 3.12 or 3.13. The ZIP includes the built frontend, so Node.js is optional. The first dependency installation needs internet access or an existing package cache. The running demo uses local seeded data and needs no service credentials.

Extract the ZIP and open a terminal in the extracted directory, alongside this file. Use a fresh virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend/requirements.txt
$env:MANAGER_PIN = "popcorn-demo-2026"
.\.venv\Scripts\python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
```

On macOS or Linux, use `.venv/bin/python` for the last two Python commands and `export MANAGER_PIN="popcorn-demo-2026"` to set the demo PIN. Open http://127.0.0.1:8001. Use the PIN above only in the local demo. The app has no built-in default PIN.

## Judge walkthrough

1. Click **Deadline recovery demo** in the scenario simulator. Bay 04 needs a brake part with a 45-minute ETA. The customer has a 13:45 promise, another commitment starts then, and the quoted transfer is $92.
2. Enter the demo manager PIN and click **Sign in**. Approve the pending transfer. The solver proposes two 20-minute jobs during the wait and completes the stalled repair at 13:45. A longest-ready-job-first policy schedules one 25-minute job in the same window. Both preserve the promise and use the same $92 quote.
3. Book the demo courier, queue the demo customer update, and simulate delivery. Reload to see the stored reference and delivery status. Fitment, reservation, courier, and delivery operate on simulated data in this walkthrough.
4. Reset the local demo if you need to repeat it. Try **No Feasible Schedule** to see a safe escalation.

## Evidence

Run `python -m evaluation.judge_benchmark` from this directory with the backend dependencies installed. The checked-in report is `evaluation/judge_results.json`. It includes seven hand-authored scenarios covering wins, ties and infeasibility. The baseline can backfill jobs and uses the same deadlines, booked intervals and transfer quotes. This measures synthetic plans and local compute time. No dealership staff or provider sandbox participated.

On the flagship case, the solver packs 40 backfill minutes compared with 25 for the baseline, a 15-minute difference. The app estimates $110 of capacity value and $4.25 after the simulated $92 courier and five-minute staging charge. These amounts describe a scheduling model. The fixture was selected to illustrate the tradeoff.

The backend suite is `python -m pytest backend/tests -q`. To modify or rebuild the frontend, run `npm ci` and `npm run build` in `frontend/`. See README.md for the workflow, failure handling, and integration scope.
