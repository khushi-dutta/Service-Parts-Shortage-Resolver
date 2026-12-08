# Popcorn · Autonomous Parts & Bay Recovery Agent (Tek-Qubit 2026)

**Architecture:** Joint constraint optimization (`OR-Tools CP-SAT`) with a persisted `LangGraph` approval workflow, live multi-disruption replanning, Circular Parts & EV sustainability scoring, scannable Phone Customer Companion (`QR + SSE`), 500-RO Cross-Store Benchmarking, Custom Dealership CSV Import, and a Voice & Text AI Assistant — designed for **Tekion ARC & APC**.

When a missing part threatens a customer promise, Popcorn jointly evaluates sister-store and certified remanufactured sourcing alongside bay, lift, technician certification, break, and deadline constraints, proves why every alternative won or lost, enforces manager approval above `$75`, preserves reservations across uncertain provider responses, and syncs live status to the customer's phone.

---

## Integration & Mode Honesty

Every screen and API response labels the active integration mode:

- **Simulated Local Data / Local Provider Simulator (default when `ARC_API_BASE_URL` is unset, configured explicitly via `POPCORN_INTEGRATION_MODE`):** Uses seeded SQLite store inventory, simulated catalog fitment (`Demo catalog match — not OEM verified`), simulated reservation references (`SIM-RES-*`), simulated courier dispatch, and unsent customer SMS / Companion previews.
- **Local HTTP Provider Simulator (`POPCORN_INTEGRATION_MODE=sandbox`, `ARC_API_BASE_URL=http://127.0.0.1:8002`):** Connects over real HTTP to `backend/app/sandbox_provider.py` with stable `operation_id` / `Idempotency-Key` headers, provider-issued references (`SBX-RES-*`, `SBX-COUR-*`), status lookup (`GET /v2/inventory/reservations/{operation_id}`), cancellation (`POST .../cancel`), gateway timeout handling, and safe idempotent reconciliation.
- **Live Mode (`POPCORN_INTEGRATION_MODE=live`):** External OEM EPC fitment verification, live DMS inventory, real courier dispatch, and live SMS delivery require production provider credentials and are not connected in this repository. See [Tekion APC Integration Map](evaluation/tekion_integration_map.md) and the live contract inspector (`GET /api/apc/contracts`).

Financial figures labeled **Estimated Capacity Value** / **Estimated Net Capacity** value only proposed primary-bay backfill overlapping the transit wait, minus transfer and modeled staging costs. They are scheduling model estimates, not realized profit or ROI.

---

## System Architecture

```text
+---------------------------------------------------------------------------------------------------+
|                                   CLIENT & CUSTOMER CHANNELS                                      |
|  [React Advisor/Manager Desk]           [Phone Customer Companion (/companion/:roId)]             |
|  - Recovery Console & Gantt             - Scannable ISO-18004 SVG QR Code (LAN/Wi-Fi aware)       |
|  - "Beat Popcorn" Challenge             - Live 4-step repair tracker + Digital MPI inspection     |
|  - Live Disruption Controls             - Customer ETA / Circular Reman confirmation (SSE)        |
|  - CSV Scenario Importer & Voice AI                                                               |
+------------------------------------+-------------------------------------+------------------------+
                                     | REST + JWT RBAC + SSE               | Public Companion REST/SSE
                                     v                                     v
+---------------------------------------------------------------------------------------------------+
|                                   FASTAPI ORCHESTRATION & SECURITY LAYER                          |
|  - JWT RBAC (`ADVISOR` vs `MANAGER`), rate limits, tenant/store scoping (`backend/app/security.py`) |
|  - Tekion APC Contract Previews (`GET /api/apc/contracts`), CSV Validator (`csv_importer.py`)     |
|  - SSE `EventBus` (`RESOLUTION_UPDATE`, `MANAGER_DECISION`, `FULFILLMENT_UPDATE`, `COMPANION_UPDATE`) |
+------------------------------------+--------------------------------------------------------------+
                                     |
                                     v
+---------------------------------------------------------------------------------------------------+
|                              LANGGRAPH STATEFUL WORKFLOW (`workflow.py`)                          |
|  [01 Stall Detector] -> [02 Sourcing + Fitment] -> (>$75?) --yes--> [02b HITL Manager Gate]       |
|                                  |                                          | (SqliteSaver        |
|                                  no                                         |  interrupt/resume)  |
|                                  v                                          v                     |
|                         [03 OR-Tools CP-SAT Solver] <---approved------------+                     |
|                                  |                                                                |
|                   (infeasible / 503 / timeout / rejected)                                         |
|                                  v                                                                |
|                         [04 Safe Fallback & Reconcile Agent]                                      |
+------------------------------------+--------------------------------------------------------------+
                                     |
          +--------------------------+--------------------------+-----------------------------------+
          v                          v                          v                                   v
+--------------------+    +--------------------+    +------------------------+    +-----------------+
| JOINT SOLVER       |    | DOMAIN & DATA      |    | PERSISTENCE & LOCKING  |    | EXTERNAL / SIM  |
| - planner.py       |    | - sustainability.py|    | - SQLite WAL / Postgres|    | - arc_client.py |
| - solver.py        |    | - benchmarking.py  |    | - BEGIN IMMEDIATE /    |    | - sandbox_      |
| - challenge.py     |    | - domain_fitment.py|    |   FOR UPDATE SKIP LOCK |    |   provider.py   |
| - decision_evidence|    | - vpic_client.py   |    | - SHA-256 AuditLog     |    | - NHTSA vPIC +  |
|                    |    |   (vPIC + Recalls) |    |   hash chain           |    |   Recalls API   |
+--------------------+    +--------------------+    +------------------------+    +-----------------+
```

---

## Data Pipeline & Execution Flow

1. **Ingestion & Trigger (Seeded Store, Tekion ARC Webhook Shape, or Custom CSV):**
   - Loads active 3-store network, 20 bays, 4 technicians, parts inventory, and repair orders from SQLite (`backend/app/seed.py`) or validates & imports user-uploaded `TECH` / `INVENTORY` / `RO` rows via `POST /api/scenarios/import-csv` (`backend/app/csv_importer.py`).
   - Validates 17-character VINs (`domain_fitment.py`) and optionally queries **NHTSA vPIC + Safety Recalls API** (`vpic_client.py`) with deterministic offline fallback.
2. **Live Inventory Revalidation & Sustainability Scoring (`arc_client.py`, `sustainability.py`):**
   - Filters out stale cached inventory (`cached_qty` vs `live_qty - reserved_qty`).
   - Computes fleet emissions per route (`EV Parts Shuttle` vs `Hybrid Courier Van`, `kg CO₂e` avoided) and surfaces **Certified OEM Remanufactured / Circular** network stock when new OEM sister stock is `0` (or when `allow_circular=true`).
3. **Joint Sourcing + CP-SAT Optimization (`planner.py`, `solver.py`):**
   - Evaluates **every** eligible store against the full **OR-Tools CP-SAT** bay schedule it enables (`NoOverlap` intervals, lift compatibility, tech certifications, tech breaks, vehicle movability, ETA uncertainty, and customer/backfill deadlines).
   - Produces:
     - **Recommended Plan** + **3 Strategy Alternatives** (`Lowest-cost feasible`, `Earliest feasible completion`, `Delay-resilient (+15m buffer)`)
     - **"Why This Decision?" Evidence (`decision_evidence`)** linking every accepted/rejected supplier and tech/lift check directly to solver arithmetic
     - **Constructive Infeasibility Options** when no safe schedule exists
4. **Atomic Locking & Persisted HITL Gate (`db_locking.py`, `workflow.py`):**
   - Acquires a `10`-minute TTL transactional lock (`BEGIN IMMEDIATE` / row locking).
   - Pauses transfers `>$75` in LangGraph `SqliteSaver` (`PENDING_APPROVAL`) until a server-verified `MANAGER` approves (`POST /api/locks/{id}/approve`) with `plan_version` concurrency protection.
5. **Live Disruption Replanning & 8-State Lifecycle (`workflow.py`, `main.py`):**
   - Supports mid-flight disruptions via `POST /api/plans/{run_id}/replan` and `/disrupt` for **Courier Delay** (`+10m / +25m / +45m`), **Technician Absence** (cascades to a certified spillover bay), and **Live Stockout** (reroutes to next viable store or Circular Reman rescue), outputting structured **`What changed? (v1 → v2)`** diffs and invalidating stale approvals when commitments shift.
   - Advances through **Proposed → Awaiting approval → Reservation pending → Reserved → Dispatch pending → Dispatched → Part received → Repair completed** (plus `RECONCILE`, `Cancelled`, `Rejected`, `Expired`), broadcasting live updates to both the desk and the **Phone Companion (`/companion/:roId`)** via SSE.
6. **Analytics, Benchmarking & Tamper-Evident Audit (`benchmarking.py`, `security.py`):**
   - Appends every run and approval to a **SHA-256 hash-chained `AuditLog`** (`GET /api/audit-logs/verify`, CSV/JSON export with formula-injection neutralization).
   - Computes **Cross-Store Benchmarking** across a reproducible `500`-RO 30-day multi-store dataset calibrated to NADA throughput (`~16,252 ROs/yr/rooftop`).

---

## Core & Cross-Theme Features

1. **Theme 1 · Joint CP-SAT Recovery + “Why This Decision?” Evidence Panel (`planner.py`, `RecommendationCard.jsx`):**
   - `1.3ms` median / `5.8ms` p95 solver latency across 60 held-out cases (`evaluation/synthetic_summary.json`).
   - Explicit solver evidence cards proving why cheaper/slower stores miss promises, which technician certifications/lifts passed, and how transit backfill is packed.
2. **“Beat Popcorn” Interactive Judge Challenge (`challenge.py`, `BeatPopcornChallenge.jsx`):**
   - Judges pick their own **Supplier**, **Bay**, and **Technician** for the active RO; Popcorn runs the exact same CP-SAT constraints and scores feasibility, completion clock, idle minutes recovered, and estimated net capacity side-by-side.
3. **Live Disruption Controls (`workflow.py`, `RecommendationCard.jsx`):**
   - Inject **Courier Delay (`+10m / +25m / +45m`)**, **Tech Absent**, or **Store Stockout** at any stage and inspect minimal-disruption recovery + `What changed? (v1 → v2)`.
4. **Theme 3 · Scannable Phone Customer Companion (`qr_svg.py`, `PhoneCompanionView.jsx`, `FulfillmentPanel.jsx`):**
   - Generates a self-contained ISO-18004 SVG **QR code** (with automatic LAN IP detection for same-Wi-Fi phones) opening `/companion/:roId`.
   - Live 4-stage progress tracker, technician digital MPI card, and interactive customer confirmation buttons (`Confirm Pickup Window`, `Opt-in Certified Circular Part`, `Request Callback`) synced back to the dealership screen via SSE.
5. **Custom Dealership CSV Importer (`csv_importer.py`, `CsvImportModal.jsx`):**
   - Upload or paste custom `TECH`, `INVENTORY`, and `RO` CSV rows (or load the built-in EV fleet sample), validate schema/constraints with line-numbered errors, import into SQLite, and solve immediately with OR-Tools CP-SAT.
6. **Theme 4 · Circular Parts Marketplace & EV Sustainability (`sustainability.py`):**
   - Rescues zero-stock `no_stock_sisters` shortages (`HV-410` on `RO #4840`) via **Certified OEM Remanufactured** network stock (`-$115` customer savings, `23.69 kg CO₂e` avoided) and tracks EV Parts Shuttle emissions.
7. **Theme 2 · 500-RO Cross-Store Benchmarking & Industry Grounding (`benchmarking.py`, `DiagnosticsView.jsx`, `EconomicsView.jsx`):**
   - Grounded in **NADA Data 2024–2025** (`16,990` US franchised dealers, `$164.6B` service & parts, `~50%` of gross profit), **Cox Automotive** (`33% → 29%` service share shift, `45–53%` faster approvals with digital MPI), and **Tekion ARC** (`3,000+` live rooftops, `$399/mo` APC GTM).
   - Flags Store #1 first-time fill-rate outliers, chronic stockout SKUs, and proactive min-bin rebalancing recommendations.
8. **Voice-First Grounded AI Assistant & RBAC (`copilot_llm.py`, `copilot_grounded.py`, `CopilotDrawer.jsx`, `AuthGate.jsx`):**
   - Web Speech API microphone input + deterministic SQLite/CP-SAT grounded Q&A + optional Gemini/OpenAI/Anthropic tool calling, plus 1-click **Launch Judge Demo** and topbar **Manager ↔ Advisor Role Switcher**.

---

## Key API Endpoints

| Group | Endpoints |
|---|---|
| **Auth & Session** | `POST /api/auth/session`, `POST /api/auth/manager-session` |
| **Workspace & Solve** | `GET /api/dashboard`, `GET /api/scenarios`, `POST /api/resolve`, `GET /api/vin/{vin}` |
| **Disruptions & Replan** | `POST /api/plans/{run_id}/replan`, `POST /api/plans/{run_id}/disrupt` |
| **Judge Challenge & CSV** | `POST /api/challenge/compare`, `GET /api/scenarios/sample-csv`, `POST /api/scenarios/import-csv` |
| **HITL Locks & Lifecycle** | `POST /api/locks/{lock_id}/approve`, `/reject`, `/cancel`, `/reconcile`, `/retry-reserve`, `GET .../provider-status`, `POST /api/locks/{lock_id}/fulfillment/{action}` |
| **Phone Companion (Public)** | `GET /api/companion/{ro_id}`, `GET /api/companion/{ro_id}/qr`, `POST /api/companion/{ro_id}/confirm`, `GET /api/companion/{ro_id}/events` |
| **Tekion APC, Analytics & Audit** | `GET /api/apc/contracts`, `GET /api/benchmarking`, `POST /api/economics`, `GET /api/audit-logs`, `/verify`, `/export`, `POST /api/stress/race-condition` |

---

## Project Structure

```text
.
├── shared/scenarios.json                 # Canonical scenario inputs
├── backend/
│   ├── app/
│   │   ├── main.py                       # FastAPI routes, auth, companion, challenge, CSV & APC APIs
│   │   ├── scenarios.py                  # Dynamic scenario catalog & solver-derived metrics
│   │   ├── planner.py                    # Joint supplier + schedule + evidence + sustainability
│   │   ├── solver.py                     # OR-Tools CP-SAT model with practical constraints
│   │   ├── workflow.py                   # LangGraph SqliteSaver workflow, HITL gate & disruptions
│   │   ├── challenge.py                  # "Beat Popcorn" manual-vs-CP-SAT comparison engine
│   │   ├── csv_importer.py               # Custom dealership CSV validator & importer
│   │   ├── qr_svg.py                     # Pure-Python ISO-18004 QR SVG encoder & LAN IP helper
│   │   ├── sustainability.py             # Theme 4 circular reman hub & EV shuttle CO2e engine
│   │   ├── benchmarking.py               # Theme 2 500-RO historical dataset & NADA/Cox benchmarks
│   │   ├── apc_contracts.py              # Tekion APC / ARC webhook & reservation schema previews
│   │   ├── simulation.py                 # Concurrency race test & autopilot webhook simulator
│   │   ├── arc_client.py                 # Simulated & HTTP Sandbox DMS/courier adapter
│   │   ├── sandbox_provider.py           # Standalone HTTP Sandbox Provider (idempotent + timeouts)
│   │   ├── copilot_tools.py              # Grounded DB & CP-SAT what-if tools
│   │   ├── copilot_grounded.py           # Deterministic offline advisor Q&A
│   │   ├── copilot_llm.py                # Optional Gemini/OpenAI/Anthropic tool-calling loop
│   │   ├── security.py                   # Advisor/Manager JWT RBAC, rate limits & audit hash chain
│   │   ├── database.py                   # SQLAlchemy schema & WAL/Postgres setup
│   │   ├── db_locking.py                 # BEGIN IMMEDIATE / FOR UPDATE SKIP LOCKED helpers
│   │   ├── domain_fitment.py             # Seeded & imported catalog fitment checks
│   │   ├── vpic_client.py                # NHTSA vPIC + Safety Recalls helper
│   │   ├── events.py                     # SSE EventBus
│   │   ├── models.py                     # Pydantic v2 schemas
│   │   └── seed.py                       # 3-store, 20-bay baseline seed data
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_hackathon_upgrades.py    # Circular, benchmarking, APC, 5 judge additions & recalls
│   │   ├── test_http_api.py              # Auth, RBAC, validation & rate limits
│   │   ├── test_joint_and_sandbox.py     # Joint planning, constraints, sandbox HTTP & assistant
│   │   ├── test_regressions.py           # Safety, fitment, reconciliation & idempotency
│   │   └── test_resolver.py              # Core solver, workflow, DB locking & hash chain
│   └── requirements.txt                  # Pinned tested Python dependencies
├── evaluation/
│   ├── benchmark.py                      # 100-case (40 dev + 60 held-out) 5-policy benchmark
│   ├── judge_benchmark.py                # 8-case demo & spillover benchmark
│   ├── dealership-study.md               # Uncoached advisor/manager validation protocol
│   ├── feedback.csv                      # Observation log (awaiting participants)
│   └── tekion_integration_map.md         # Tekion APC integration contract map
├── frontend/
│   ├── e2e/smoke.spec.js                 # Playwright E2E
│   └── src/
│       ├── App.jsx
│       └── components/                   # AuthGate, ConsoleView, BeatPopcornChallenge, CsvImportModal,
│                                         # PhoneCompanionView, RecommendationCard, FulfillmentPanel, etc.
├── PRESENTATION.md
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

Use `--host 0.0.0.0` if scanning the Customer Companion QR code from a phone on the same Wi-Fi:

```powershell
$env:MANAGER_PIN = "popcorn-demo-2026"
$env:ADVISOR_PIN = "advisor-demo-2026"
python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8001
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
