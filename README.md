# Service Parts Shortage Resolver

**Architecture:** Constraint optimization with a persisted approval workflow and an optional AI assistant.

The application helps dealership service advisors and managers resolve mid-repair parts shortages by jointly evaluating sister-store sourcing and OR-Tools CP-SAT bay schedules, enforcing transfer approval above `$75`, preserving reservations across uncertain provider responses, and surfacing a simple before-and-after decision workspace.

---

## Integration & Mode Honesty

Every screen and API response labels the active integration mode:

- **Simulated Local Data / Local Provider Simulator (default when `ARC_API_BASE_URL` is unset, configured explicitly via `POPCORN_INTEGRATION_MODE`):** Uses seeded SQLite store inventory, simulated catalog fitment (`Demo catalog match — not OEM verified`), simulated reservation references (`SIM-RES-*`), simulated courier dispatch, and unsent customer SMS draft previews.
- **Local HTTP Provider Simulator (`POPCORN_INTEGRATION_MODE=sandbox`, `ARC_API_BASE_URL=http://127.0.0.1:8002`):** Connects over real HTTP to `backend/app/sandbox_provider.py` with stable `operation_id` / `Idempotency-Key` headers, provider-issued references (`SBX-RES-*`, `SBX-COUR-*`), status lookup (`GET /v2/inventory/reservations/{operation_id}`), cancellation (`POST .../cancel`), gateway timeout handling, and safe idempotent reconciliation. Deployment mode uses explicit `POPCORN_INTEGRATION_MODE` configuration rather than inferring mode from URL substrings.
- **Live Mode (`POPCORN_INTEGRATION_MODE=live`):** External OEM EPC fitment verification, live DMS inventory, real courier dispatch, and live SMS delivery require production provider credentials and are not connected in this repository. See [Tekion APC Integration Map](evaluation/tekion_integration_map.md).

Financial figures labeled **Estimated Capacity Value** / **Estimated Net Capacity** value only proposed primary-bay backfill overlapping the transit wait, minus transfer and modeled staging costs. They are scheduling model estimates, not realized profit or ROI.

---

## Core Capabilities

1. **Single-Source Scenario Definitions (`shared/scenarios.json` + `backend/app/scenarios.py`):**
   - Headline descriptions and figures for every scenario are computed directly from shared scenario inputs and the CP-SAT solver (served via `GET /api/scenarios`), eliminating discrepancies between UI, docs, and tests.
   - Example reconciled figures:
     - **Deadline recovery demo (`judge_case`):** 75m ETA, $92 transfer, 13:45 promise, 70m transit backfill (`RO #4833` + `DEMO-READY-3`) → `$192.50` est. capacity value − `$92.00` courier − `$13.75` staging = `+$86.75` est. net capacity.
     - **Routine shortage (`bay04_standard`):** 45m ETA, $18 transfer, 40m transit backfill overlap (`RO #4829` + `RO #4833`) → `$110.00` est. capacity value − `$18.00` courier − `$13.75` staging = `+$78.25` est. net capacity.
2. **Joint Sourcing + CP-SAT Scheduling (`backend/app/planner.py` & `backend/app/solver.py`):**
   - Evaluates **every** eligible sister store against the CP-SAT schedule it enables, rather than ranking stores independently of deadlines.
   - Explicit decision priorities:
     1. Hard constraints: safety/VIP SLA, VIN/catalog fitment, technician certifications, lift compatibility, vehicle movability, technician breaks, and non-overlapping bay/tech intervals.
     2. Deadlines: customer promise and individual backfill job deadlines.
     3. Configurable objective matching stated math: `protect_promise_then_earliest_finish` (default), `net_capacity` (strictly maximizes net capacity value minus schedule-change churn), `earliest_completion`, `lowest_transfer_cost`, or `delay_resilient`.
   - Surfaces **3 meaningful strategy alternatives** (`Lowest-cost feasible`, `Earliest feasible completion`, `Delay-resilient (+15m buffer)`) plus **constructive infeasibility recovery options** when no safe schedule exists.
3. **Persisted Approval Workflow, Delay Replanning & 8-State Lifecycle (`backend/app/workflow.py`):**
   - Uses LangGraph (`SqliteSaver`) with `interrupt()` / `Command(resume=...)` to pause transfers above `$75` before any provider reservation is placed, scoped per tenant/store with `plan_version` & `state_version` concurrency checks.
   - Explicitly tracks **Proposed → Awaiting approval → Reservation pending → Reserved → Dispatch pending → Dispatched → Part received → Repair completed** (plus **Cancelled**, **Rejected**, **Expired**, and **Reconcile**).
   - **Delay-triggered replanning (`POST /api/plans/{run_id}/replan`):** Detects ETA slips after recommendation/approval, preserves unaffected commitments, shows structured **`What changed?`** diffs, and requires renewed approval on material changes.
4. **Server-Enforced Authentication, Tenant Scoping & RBAC (`backend/app/security.py`):**
   - All `/api/*` endpoints (except `/api/health` and `/api/auth/*`) require a signed Bearer JWT (`ADVISOR` or `MANAGER`).
   - Account identity, role, `tenant_id`, and `store_id` are assigned strictly from server-controlled account records (`MANAGER_PIN`, `ADVISOR_PIN`, `ALT_TENANT_MANAGER_PIN`), never trusted from client sign-in payloads.
   - Manager-only actions (`/approve`, `/reject`, `/reconcile`, `/reset`) enforce `role == "MANAGER"` on the server (`403` for `ADVISOR`).
   - **Infrastructure notes:** SQLite is the locally tested database driver (`backend/requirements.txt`). Connecting PostgreSQL additionally requires installing `psycopg`. The included `EventBus` is single-process in-memory only; multi-worker deployments require an external pub/sub broker (e.g., Redis).
   - **VIN identity helper (`GET /api/vin/{vin}`):** Optional NHTSA vPIC decoder returns vehicle identity metadata only (`vehicle_identity_only: true`); it does not verify part fitment or dealer inventory.
5. **Advisor Decision Workspace (`frontend/src/`):**
   - Organized cleanly around `Recovery queue`, `Recovery plan` (headline answer, store-local `PT` timestamps, `What changed?`, 3 strategy alternatives, infeasible guidance), `Execution tracking` (8-state fulfillment + cancellation + customer update draft), and `Evidence & Diagnostics` (`Shortage Analytics`, versioned audit trail, race test, LangGraph trace).
   - Optional AI assistant answers `"Why this supplier?"`, `"Which commitment becomes impossible if delivery slips?"`, `"What changed since approval?"`, and `"What evidence is missing before we can reserve?"`.

---

## Project Structure

```text
.
├── shared/scenarios.json              # Canonical scenario inputs
├── backend/
│   ├── app/
│   │   ├── main.py                    # FastAPI routes, server auth & fulfillment lifecycle
│   │   ├── scenarios.py               # Dynamic scenario catalog & solver-derived metrics
│   │   ├── planner.py                 # Joint supplier + schedule evaluation
│   │   ├── solver.py                  # OR-Tools CP-SAT model with practical constraints
│   │   ├── workflow.py                # LangGraph SqliteSaver workflow & HITL approval gate
│   │   ├── simulation.py              # Concurrency race test & autopilot webhook simulator
│   │   ├── arc_client.py              # Simulated & HTTP Sandbox DMS/courier adapter
│   │   ├── sandbox_provider.py        # Standalone HTTP Sandbox Provider (idempotent + timeouts)
│   │   ├── copilot_tools.py           # Grounded DB & CP-SAT what-if tools
│   │   ├── copilot_grounded.py        # Deterministic offline advisor Q&A
│   │   ├── copilot_llm.py             # Optional Gemini/OpenAI/Anthropic tool-calling loop
│   │   ├── security.py                # Advisor/Manager JWT RBAC, rate limits & audit hash chain
│   │   ├── database.py                # SQLAlchemy schema & WAL/Postgres setup
│   │   ├── db_locking.py              # BEGIN IMMEDIATE / FOR UPDATE SKIP LOCKED helpers
│   │   ├── domain_fitment.py          # Seeded catalog fitment checks
│   │   ├── events.py                  # SSE EventBus
│   │   ├── models.py                  # Pydantic v2 schemas
│   │   └── seed.py                    # 3-store, 20-bay baseline seed data
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_http_api.py           # Auth, RBAC, validation & rate limits
│   │   ├── test_joint_and_sandbox.py  # Joint planning, constraints, sandbox HTTP & assistant
│   │   ├── test_regressions.py        # Safety, fitment, reconciliation & idempotency
│   │   └── test_resolver.py           # Core solver, workflow, DB locking & hash chain
│   └── requirements.txt               # Pinned tested Python dependencies
├── evaluation/
│   ├── benchmark.py                   # 100-case (40 dev + 60 held-out) 5-policy benchmark
│   ├── judge_benchmark.py             # 8-case demo & spillover benchmark
│   ├── dealership-study.md            # Uncoached advisor/manager validation protocol
│   └── feedback.csv                   # Observation log (awaiting participants)
├── frontend/
│   ├── e2e/smoke.spec.js              # Playwright E2E (flagship, reject, reconcile, race, RBAC)
│   └── src/                           # Modular React UI (AuthGate, RecommendationCard, etc.)
├── START_HERE.md
└── README.md
```

---

## Setup & Verification

### 1. Install Dependencies

```bash
python -m venv .venv
# Windows: .venv\Scripts\pip install -r backend/requirements.txt
# macOS/Linux: .venv/bin/pip install -r backend/requirements.txt

cd frontend
npm ci
npm run build
cd ..
```

### 2. Run Application

```powershell
$env:MANAGER_PIN = "popcorn-demo-2026"
$env:ADVISOR_PIN = "advisor-demo-2026"
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
```

Optional Sandbox Provider (separate terminal):

```powershell
python -m uvicorn backend.app.sandbox_provider:app --host 127.0.0.1 --port 8002
# Then set $env:ARC_API_BASE_URL = "http://127.0.0.1:8002" on the main app
```

### 3. Run Tests & Benchmarks

```bash
python -m pytest backend/tests -q
cd frontend && npm test && npx playwright test && cd ..
python -m evaluation.benchmark
python -m evaluation.judge_benchmark
python -m evaluation.load_test
```

Measured local artifacts:
- [Fair 4-Suite Benchmark Summary](evaluation/synthetic_summary.json) (60 held-out unseen scenarios with identical spillover/lift/break/deadline rules across all baselines)
- [Local Load & Restart Measurements](evaluation/load_results.json) (20/50/100-bay scaling, atomic lock contention, 10 concurrent API calls, checkpoint restart recovery)
- [Presentation Narrative & Demo Script](PRESENTATION.md)
