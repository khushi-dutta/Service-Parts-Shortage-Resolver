<!-- HEADER -->
<div align="center">

<img src="assets/header_banner.png" alt="Popcorn · Autonomous Service Parts Shortage Resolver" width="100%"/>

<br/>

![Theme 1 AI & Automation](https://img.shields.io/badge/Theme_1-AI_%26_Automation-00B386?style=for-the-badge)
![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Orchestration-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![OR-Tools](https://img.shields.io/badge/Solver-OR--Tools_CP--SAT-0F172A?style=for-the-badge)
![LangGraph](https://img.shields.io/badge/Workflow-LangGraph_SqliteSaver-1E293B?style=for-the-badge)
![React](https://img.shields.io/badge/UI-React_18_%2B_Vite-61DAFB?style=for-the-badge&logo=react&logoColor=black)
![Tests](https://img.shields.io/badge/Tests-Pytest_%2B_Vitest_%2B_Playwright-0A9EDC?style=for-the-badge)

<br/>

### *"We find the missing part and rebuild the workshop schedule to protect the pickup promise."*

<table>
<tr>
<td align="center" width="210">
<h2><b>2.35ms</b></h2>
<sub>CP-SAT Median Solve<br/>12.20ms p95 (60 held-out cases)</sub>
</td>
<td align="center" width="210">
<h2><b>530m / +$311</b></h2>
<sub>Idle Recovery & Est. Net<br/>vs 470m / -$17 LJF (60 cases)</sub>
</td>
<td align="center" width="210">
<h2><b>100-Bay</b></h2>
<sub>97.29ms Median Scaling<br/>10-Thread Lock: 0 Double-Books</sub>
</td>
<td align="center" width="210">
<h2><b>-5.08 kg</b></h2>
<sub>EV Shuttle CO₂e Saved<br/>23.69 kg via Circular Reman</sub>
</td>
</tr>
</table>

**Run locally:** `uvicorn backend.app.main:app --host 0.0.0.0 --port 8001` · **Pitch Deck:** [Popcorn_Theme 1.pdf](Popcorn_Theme%201.pdf) · **Demo Script:** [PRESENTATION.md](PRESENTATION.md)

<br/>

![Popcorn Autonomous Recovery Pipeline Preview](assets/pipeline_preview.gif)

</div>

---

## The Problem & Core Insight

When a required part is missing mid-repair, **a single stockout stalls the service bay (`-$412` idle exposure), idles a certified technician, and threatens the customer's pickup promise.**

Ordinary parts sourcing ranks suppliers by price or distance *before* checking the workshop schedule. On our deadline recovery case (`RO #4821`, `13:45 PT` customer promise), Sister Store #2 (`$29`, `95m` ETA) looks `3.2x` cheaper on a parts quote—but `95m` transit + `120m` repair (`215m > 195m`) **breaks the `13:45 PT` pickup promise.**

**Popcorn** solves four operational failure modes in one deterministic, auditable loop designed for **Tekion Automotive Retail Cloud (ARC) & APC**:

- **Joint Sourcing + CP-SAT Rescheduling**: Evaluates every sister store and certified remanufactured hub *inside* **OR-Tools CP-SAT** (`NoOverlap` bay/tech intervals, lift compatibility, certifications, breaks, movability, and deadlines), proving why `$29` fails and selecting Store #3 (`$92`, `75m` ETA) + `70m` ready backfill (`#4833` + `DEMO-READY-3`) to finish on time at `13:45 PT` (`+$86.75` est. net capacity).
- **Atomic Locking & Persisted HITL Gate**: Enforces transactional row locks (`BEGIN IMMEDIATE` / `FOR UPDATE SKIP LOCKED`, `10m` TTL) and pauses transfers `>$75` in **LangGraph `SqliteSaver`** until a server-verified `MANAGER` approves.
- **Live Mid-Flight Disruption Replanning**: Handles `+10m / +25m / +45m` courier delays, technician absences, and live store stockouts with structured **`What changed? (v1 → v2)`** diffs and idempotent `RECONCILE` timeout recovery.
- **Customer Companion, Circular Rescue & Evidence Provenance**: Streams live 4-stage repair updates via scannable **ISO-18004 QR + SSE** (`/companion/:roId`), rescues zero-stock shortages via **Circular Remanufactured** stock, and separates **NHTSA vPIC/Recall** provenance from demo fallbacks.

> **Core Innovation:** Jointly optimizing supplier ETA and workshop bay backfill inside a deterministic constraint solver—backed by persisted human-in-the-loop governance and tamper-evident `SHA-256` audit logs—recovers **530 idle minutes** (`+$311.00` est. net capacity) across 60 unseen held-out cases where greedy LJF backfill loses `-$17.00`.

---

## Benchmark Proof (60 Held-Out Unseen Cases & Load Scaling)

Evaluated across `100` reproducibly generated flexible-bay scenarios (`40` dev + `60` held-out unseen, [evaluation/synthetic_summary.json](evaluation/synthetic_summary.json)) where all baselines share identical spillover bays, lifts, certifications, breaks, movability, and deadline constraints:

| Policy (60 Held-Out Unseen Cases) | Recovered Idle (min) | Est. Net Capacity | Avg Feasible Transfer | Resource Conflicts | Median / p95 Latency |
|---|---:|---:|---:|---:|---:|
| **CP-SAT Joint (Popcorn)** | **530m** | **+$311.00** | **$34.58** | **0** | `2.35ms / 12.20ms` |
| Longest Job First (`LJF` Backfill) | 470m | -$17.00 | $40.85 | 0 | `0.007ms / 0.021ms` |
| Earliest Deadline First (`EDF` Backfill) | 425m | -$140.75 | $40.85 | 0 | `0.011ms / 0.042ms` |
| Shortest Job First (`SJF` Backfill) | 415m | -$168.25 | $40.85 | 0 | `0.008ms / 0.029ms` |
| Wait & Resume (Baseline) | 0m | -$1,144.50 | $40.85 | 0 | `0.011ms / 0.022ms` |

**Local Scale, Concurrency & Restart Recovery ([evaluation/load_results.json](evaluation/load_results.json)):**
- **Bay Scaling:** `20` bays (`41.49ms` median / `58.90ms` p95) · `50` bays (`50.53ms` / `107.28ms`) · `100` bays (`97.29ms` / `111.42ms`) — `10/10` feasible.
- **Concurrency & Locking:** `10`-thread inventory contention (`1` winner, `9` blocked, `0` double-bookings); `10` concurrent HTTP `/api/resolve` calls (`10/10` HTTP 200, `0` 5xx).
- **Isolation & Durability:** Cross-tenant lock/resolve returns `404`; LangGraph `SqliteSaver` approval succeeds after full OS process restart.

---

## Dashboard & Key Views

<table>
<tr>
<td width="50%" align="center">
  <img src="assets/screenshots/dashboard_console.png" alt="Recovery Workspace & Gantt Schedule Impact" width="100%"/><br/>
  <sub><b>Recovery Workspace</b> — Joint CP-SAT recommendation, live Gantt impact (<code>+$86.75</code> est. net), customer draft & disruption controls</sub>
</td>
<td width="50%" align="center">
  <img src="assets/screenshots/dashboard_floor.png" alt="Shop Floor & 3-Store Inventory Matrix" width="100%"/><br/>
  <sub><b>Shop Floor & Stock</b> — 20-bay utilization donut, live vs. atomic-locked units & 3-store network inventory matrix</sub>
</td>
</tr>
<tr>
<td width="50%" align="center">
  <img src="assets/screenshots/dashboard_economics.png" alt="Capacity Model & Monthly Fixed-Ops Impact" width="100%"/><br/>
  <sub><b>Capacity Model</b> — 12-month recoverable capacity projection & interactive 20-bay fixed-ops ROI sliders</sub>
</td>
<td width="50%" align="center">
  <img src="assets/screenshots/dashboard_diagnostics.png" alt="Diagnostics & 500-RO Cross-Store Benchmarking" width="100%"/><br/>
  <sub><b>Diagnostics & Benchmarking</b> — Decision explainability, 500-RO cross-store fill-rate outlier detection & audit trail</sub>
</td>
</tr>
</table>

---

## System Architecture

```mermaid
flowchart LR
    classDef input fill:#FFFFFF,stroke:#CBD5E1,stroke-width:1.5px,color:#0F172A
    classDef core fill:#ECFDF5,stroke:#00B386,stroke-width:1.5px,color:#065F46
    classDef gate fill:#FFFBEB,stroke:#F59E0B,stroke-width:1.5px,color:#92400E
    classDef out fill:#EFF6FF,stroke:#3B82F6,stroke-width:1.5px,color:#1E40AF

    subgraph CHANNELS["1. Client & Customer Channels"]
        direction TB
        UI["React Advisor/Manager Desk\nConsole · Beat Popcorn · CSV · Voice AI"]:::input
        QR["Phone Customer Companion\nISO-18004 QR · Live SSE · Confirm"]:::input
    end

    subgraph API["2. FastAPI + Security & Workflow"]
        direction TB
        SEC["JWT RBAC (ADVISOR / MANAGER)\nRate Limits · Tenant Scoping · APC Contracts"]:::core
        LG["LangGraph SqliteSaver (workflow.py)\nStall -> Sourcing -> CP-SAT -> Fallback"]:::core
        HITL["HITL Manager Gate (>$75)\n10m TTL Row Lock · RECONCILE"]:::gate
        SEC --> LG --> HITL
    end

    subgraph SOLVER["3. Joint Solver & Domain Engines"]
        direction TB
        CPSAT["OR-Tools CP-SAT (planner.py / solver.py)\nNoOverlap · Lifts · Certs · Deadlines"]:::core
        DOM["Domain & Sustainability\nCircular Reman · EV CO2e · NHTSA vPIC"]:::core
        CPSAT --> DOM
    end

    subgraph DATA["4. Persistence, Audit & Benchmark"]
        direction TB
        DB["SQLite WAL / Postgres Adapter\nSHA-256 AuditLog · 500-RO Benchmarking"]:::out
        SBX["Arc Client & Sandbox Provider\nSIM-RES-* / SBX-RES-* (Idempotent)"]:::out
    end

    UI -->|REST + JWT + SSE| SEC
    QR -->|Public Companion SSE| SEC
    LG --> CPSAT
    HITL -->|Approved| DB
    DOM --> DB
    HITL --> SBX
```

## Data Pipeline & End-to-End Data Flow

```mermaid
flowchart LR
    classDef stage fill:#FFFFFF,stroke:#CBD5E1,stroke-width:1.5px,color:#0F172A
    classDef solver fill:#ECFDF5,stroke:#00B386,stroke-width:1.5px,color:#065F46
    classDef gate fill:#FFFBEB,stroke:#F59E0B,stroke-width:1.5px,color:#92400E
    classDef audit fill:#EFF6FF,stroke:#3B82F6,stroke-width:1.5px,color:#1E40AF

    S1["1. Ingestion & VIN\nseed.py · csv_importer.py\nNHTSA vPIC + Recalls"]:::stage
    S2["2. Live Stock & ESG\narc_client.py · sustainability.py\nlive - reserved · EV CO2e · Reman"]:::stage
    S3["3. Joint CP-SAT Solve\nplanner.py · solver.py\n2.35ms · 3 Plans · Why Evidence"]:::solver
    S4["4. Lock & HITL Gate\ndb_locking.py · workflow.py\n10m TTL · SqliteSaver (>$75)"]:::gate
    S5["5. Disruptions & SSE\n/disrupt · /replan · qr_svg.py\nv1->v2 Diffs · Phone Companion"]:::solver
    S6["6. Audit & Analytics\nsecurity.py · benchmarking.py\nSHA-256 Chain · 500-RO Stats"]:::audit

    S1 --> S2 --> S3 --> S4 --> S5 --> S6
```

---

## How It Works (Deep Dives)

<details>
<summary><strong>Data Pipeline & Execution Flow (6-Stage End-to-End Orchestration)</strong></summary>

1. **Ingestion & Trigger (`seed.py`, `csv_importer.py`, `vpic_client.py`):** Loads the 3-store network, 20 bays, 4 technicians, parts inventory, and ROs from SQLite—or validates & imports custom `TECH` / `INVENTORY` / `RO` CSV rows via `POST /api/scenarios/import-csv`. Decodes 17-character VINs with separated **NHTSA vPIC + Safety Recalls** provenance and explicit demo fallback labeling.
2. **Live Inventory Revalidation & Sustainability Scoring (`arc_client.py`, `sustainability.py`):** Filters out stale cached inventory (`cached_qty` vs `live_qty - reserved_qty`), scores `EV Parts Shuttle` vs `Hybrid Courier Van` route emissions (`-5.08 kg CO₂e`), and surfaces **Certified OEM Remanufactured** network stock when new sister stock is `0`.
3. **Joint Sourcing + CP-SAT Optimization (`planner.py`, `solver.py`):** Evaluates every eligible store against the full **OR-Tools CP-SAT** schedule (`NoOverlap`, lifts, certs, breaks, movability, ETA uncertainty, deadlines), returning the **Recommended Plan**, **3 Strategy Alternatives** (`Lowest-cost`, `Earliest`, `Delay-resilient`), **"Why This Decision?"** arithmetic evidence, and constructive infeasibility options.
4. **Atomic Locking & Persisted HITL Gate (`db_locking.py`, `workflow.py`):** Acquires a `10`-minute TTL transactional lock (`BEGIN IMMEDIATE` / `FOR UPDATE SKIP LOCKED`) and pauses transfers `>$75` in LangGraph `SqliteSaver` (`PENDING_APPROVAL`) until a server-verified `MANAGER` approves (`POST /api/locks/{id}/approve`) with `plan_version` concurrency protection.
5. **Live Disruption Replanning & 8-State Lifecycle (`workflow.py`, `main.py`):** Injects **Courier Delay (`+10m / +25m / +45m`)**, **Technician Absence**, or **Live Stockout** via `/disrupt` and `/replan`, generating **`What changed? (v1 → v2)`** diffs and streaming updates across **Proposed → Awaiting approval → Reserved → Dispatched → Part received → Repair completed** (plus `RECONCILE`) over SSE.
6. **Analytics, Benchmarking & Tamper-Evident Audit (`benchmarking.py`, `security.py`):** Appends every run and approval to a **SHA-256 hash-chained `AuditLog`** (`GET /api/audit-logs/verify`, formula-safe CSV/JSON export) and computes **500-RO Cross-Store Benchmarking** calibrated to NADA throughput (`~16,252 ROs/yr/rooftop`).

</details>

<details>
<summary><strong>Core & Cross-Theme Hackathon Capabilities</strong></summary>

- **Theme 1 · Service Parts Shortage Resolver (`planner.py`, `RecommendationCard.jsx`, `DecisionInspector.jsx`):** Joint CP-SAT recovery with transparent supplier rejection evidence and 4-column schedule impact.
- **Theme 1 · Operations Suite Desks (`operations.py`, `OperationsDesk.jsx`, `AppointmentDesk.jsx`, `DocumentDesk.jsx`, `LotWalkDesk.jsx`):** Extends the fixed-ops command desk with Autonomous Appointment & Dispatch, Smart Document Extraction validation, and Voice-First Lot Walk workflows.
- **“Beat Popcorn” Judge Challenge (`challenge.py`, `BeatPopcornChallenge.jsx`):** Judges pick their own **Supplier**, **Bay**, and **Technician**; Popcorn runs identical CP-SAT constraints and compares feasibility, completion clock, idle recovery, and net capacity side-by-side.
- **Theme 3 · Scannable Phone Customer Companion (`qr_svg.py`, `PhoneCompanionView.jsx`):** Pure-Python ISO-18004 SVG QR code (LAN-IP aware) opening `/companion/:roId` with live 4-stage tracker, digital MPI, and interactive customer confirmations synced via SSE.
- **Theme 4 · Circular Parts & EV Sustainability (`sustainability.py`):** Rescues `RO #4840` (`HV-410`, `0` sister stock) via **Certified OEM Remanufactured** stock (`-$115` customer savings, `23.69 kg CO₂e` avoided) and tracks EV shuttle emissions.
- **Theme 2 · 500-RO Benchmarking & Economics (`benchmarking.py`, `DiagnosticsView.jsx`, `EconomicsView.jsx`):** Grounded in NADA Data 2024–2025 (`16,990` dealers, `$164.6B` service & parts, `~50%` gross profit), Cox Automotive (`33% → 29%` service share, `45–53%` faster digital MPI approvals), and Tekion ARC (`3,000+` rooftops).
- **Voice-First Grounded AI Assistant (`copilot_llm.py`, `copilot_grounded.py`, `CopilotDrawer.jsx`):** Web Speech API voice input + deterministic SQLite/CP-SAT Q&A + optional Gemini/OpenAI/Anthropic tool calling.

</details>

<details>
<summary><strong>Integration & Mode Honesty + Key API Endpoints</strong></summary>

Every screen and API response labels the active integration mode:
- **Simulated Local Data (default):** Seeded SQLite inventory, simulated catalog fitment (`Demo catalog match — not OEM verified`), `SIM-RES-*` references, simulated courier dispatch, and unsent SMS/Companion drafts.
- **Local HTTP Sandbox (`POPCORN_INTEGRATION_MODE=sandbox`, `ARC_API_BASE_URL=http://127.0.0.1:8002`):** Connects over real HTTP to `backend/app/sandbox_provider.py` with `Idempotency-Key` headers, `SBX-RES-*` references, gateway timeouts, and `RECONCILE` status lookup.
- **Live Tekion APC Mode (`POPCORN_INTEGRATION_MODE=live`):** Documented in [evaluation/tekion_integration_map.md](evaluation/tekion_integration_map.md) and `GET /api/apc/contracts`; **no live Tekion production credentials are claimed.** Financial figures labeled **Estimated Capacity Value** are scheduling model estimates, not realized profit.

| Group | Endpoints |
|---|---|
| **Auth & Session** | `POST /api/auth/session`, `POST /api/auth/manager-session` |
| **Workspace & Solve** | `GET /api/dashboard`, `GET /api/scenarios`, `POST /api/resolve`, `GET /api/vin/{vin}` |
| **Disruptions & Replan** | `POST /api/plans/{run_id}/replan`, `POST /api/plans/{run_id}/disrupt` |
| **Judge Challenge & CSV** | `POST /api/challenge/compare`, `GET /api/scenarios/sample-csv`, `POST /api/scenarios/import-csv` |
| **HITL Locks & Lifecycle** | `POST /api/locks/{lock_id}/approve`, `/reject`, `/cancel`, `/reconcile`, `/retry-reserve`, `POST .../fulfillment/{action}` |
| **Phone Companion (Public)** | `GET /api/companion/{ro_id}`, `/qr`, `POST /api/companion/{ro_id}/confirm`, `GET .../events` |
| **Tekion APC, Analytics & Audit** | `GET /api/apc/contracts`, `GET /api/benchmarking`, `POST /api/economics`, `GET /api/audit-logs`, `/verify`, `/export` |

</details>

---

## Quick Start & Tech Stack

```bash
# 1. Backend & Frontend Setup
python -m venv .venv
.venv\Scripts\pip install -r backend/requirements.txt   # macOS/Linux: .venv/bin/pip install -r backend/requirements.txt
cd frontend && npm ci && npm run build && cd ..

# 2. Run Application (use --host 0.0.0.0 for mobile QR scanning on same Wi-Fi)
$env:MANAGER_PIN = "popcorn-demo-2026"; $env:ADVISOR_PIN = "advisor-demo-2026"
python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8001

# 3. Verify Tests & Benchmarks
python -m pytest backend/tests -q
cd frontend && npm test && npx playwright test && cd ..
python -m evaluation.benchmark && python -m evaluation.judge_benchmark && python -m evaluation.load_test
```

| Layer | Technology | Role |
|---|---|---|
| **Orchestration API** | ![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white) | REST endpoints, JWT RBAC, SSE `EventBus`, Tekion APC contract previews |
| **Constraint Solver** | ![OR-Tools](https://img.shields.io/badge/OR--Tools_CP--SAT-0F172A?style=flat-square) | Joint supplier + bay/tech/lift/deadline scheduling in `2.35ms` median |
| **Stateful Workflow** | ![LangGraph](https://img.shields.io/badge/LangGraph_SqliteSaver-1E293B?style=flat-square) | Persisted HITL `>$75` manager gate, crash recovery, `RECONCILE` & disruptions |
| **Frontend Desk** | ![React](https://img.shields.io/badge/React_18_%2B_Vite-61DAFB?style=flat-square&logo=react&logoColor=black) | Porcelain Light SaaS UI, Gantt comparison, Beat Popcorn, CSV Lab & QR Companion |
| **Verification** | ![Pytest](https://img.shields.io/badge/Pytest_%2B_Vitest_%2B_Playwright-0A9EDC?style=flat-square) | Unit, HTTP RBAC, NHTSA/Tekion provenance, E2E browser & 100-bay load tests |

## Project Structure

```text
Popcorn/
├── backend/
│   ├── app/
│   │   ├── main.py                       # FastAPI routes, auth, companion, challenge, CSV & APC APIs
│   │   ├── planner.py / solver.py        # Joint supplier + OR-Tools CP-SAT schedule & evidence
│   │   ├── workflow.py                   # LangGraph SqliteSaver HITL gate & live disruptions
│   │   ├── operations.py                 # Theme 1 multi-agent operations desk endpoints
│   │   ├── challenge.py                  # "Beat Popcorn" manual-vs-CP-SAT judge challenge
│   │   ├── csv_importer.py               # Custom dealership CSV validator & SQLite importer
│   │   ├── qr_svg.py                     # Pure-Python ISO-18004 QR SVG encoder & LAN IP helper
│   │   ├── sustainability.py             # Circular Reman hub & EV shuttle CO2e scoring
│   │   ├── benchmarking.py               # 500-RO historical dataset & NADA/Cox benchmarks
│   │   ├── vpic_client.py / showcase.py  # NHTSA vPIC + Recalls provenance & Tekion evidence
│   │   ├── apc_contracts.py / arc_client.py / sandbox_provider.py
│   │   ├── copilot_tools.py / copilot_grounded.py / copilot_llm.py
│   │   └── security.py / database.py / db_locking.py / domain_fitment.py / events.py
│   └── tests/                            # Pytest suite (solver, RBAC, NHTSA/Tekion, regressions)
├── evaluation/
│   ├── benchmark.py                      # 100-case (40 dev + 60 held-out) 5-policy benchmark
│   ├── judge_benchmark.py                # 8-case demo & spillover benchmark
│   ├── load_test.py                      # 20–100 bay scaling, 10-thread lock & restart tests
│   └── tekion_integration_map.md         # Tekion APC integration contract map
├── frontend/
│   ├── e2e/smoke.spec.js                 # Playwright E2E browser suite
│   └── src/components/                   # ConsoleView, RecommendationCard, FulfillmentPanel,
│                                         # BeatPopcornChallenge, PhoneCompanionView, NhtsaEvidence, etc.
├── assets/
│   └── pipeline_preview.gif              # Animated 4-step recovery & CP-SAT pipeline preview (light theme)
├── assets/screenshots/                   # Live Playwright-captured dashboard screenshots
├── shared/scenarios.json                 # Canonical scenario catalog
├── Popcorn_Theme 1.pptx / .pdf           # 7-slide pitch deck
└── PRESENTATION.md                       # Narrative, 3-min demo script & Judge Q&A
```

---

<div align="center">

### Team Popcorn · Autonomous Service Parts Shortage Resolver

*"Missing Part Detected. Joint CP-SAT Schedule Rebuilt. Pickup Promise Protected."*

[![Footer](https://capsule-render.vercel.app/api?type=rect&color=0:0B0F14,55:1E293B,100:065F46&height=110&section=footer&animation=fadeIn)](https://github.com/khushi-dutta/Service-Parts-Shortage-Resolver)

</div>
