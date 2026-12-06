# Service Parts Shortage Resolver

A dealership planning simulator for parts shortages. It checks a seeded parts catalog, compares sister-store options, requests manager approval above $75, and uses CP-SAT to propose a feasible bay schedule. The optional advisor copilot explains the plan using application data.

For a demo, start with Bay 04 and use **Run Resolver**. Then select **Courier Cost > $75**, sign in with the configured manager PIN, and approve the reservation. The console shows the reservation result, proposed schedule, and unsent SMS draft.

The demo uses seeded data. Catalog matches are not OEM verification. The resolver can call the configured DMS reservation adapter only after fitment, scheduling, and any required approval checks pass. Live mode currently stops at fitment because no OEM verification provider is connected. A reservation is distinct from courier dispatch and SMS delivery, which require separate integrations. Uncertain reservation outcomes hold local stock and require checking the DMS using the lock ID. Verify the provider's idempotency contract before enabling live reservations.

The capacity model values only proposed primary-bay backfill that overlaps the transit wait. It subtracts courier and modeled staging costs and retains negative estimates. Annual projections are hypothetical capacity values, not measured ROI.


## Demo workflow and evaluation

1. Run the resolver on Bay 04. Confirm the fitment label, schedule and reservation.
2. In **Simulated fulfillment**, book the demo courier, queue the customer update and simulate delivery. Reload the page to check the stored receipts.
3. In **Custom Shortage Lab**, enter an unavailable period or promised completion time within the modeled 10:30–17:00 shift. The planner also reads scheduled, running, stalled and parked commitments on the selected bay and technician from the local records. The demo considers one candidate spillover bay per technician. Confirm actual lift compatibility and movement rules with the dealership before relying on a plan.
4. In **Chaos & Guardrails**, a signed-in manager can select an uncertain reservation and record provider evidence. Confirming an existing reservation keeps the stock held for manual schedule review. Confirming that no reservation exists releases the hold for replanning.
5. Run `python -m evaluation.benchmark` for the 30-case synthetic comparison. It writes case results and a summary to `evaluation/`. Use `evaluation/dealership-study.md` and `evaluation/feedback.csv` to collect and verify findings.

Live acceptance requires the inventory and OEM fitment sandbox contracts, courier booking and status contracts, an SMS sandbox with delivery receipt support, and access to authoritative bay bookings and technician rosters. Put credentials in the local environment. Use sandbox recipients and booking addresses. Validate the fitment result against the exact VIN and SKU, preserve an operation identifier through the reservation and booking, and correlate every delivery receipt with its message ID. The simulated fulfillment endpoints remain available only in demo mode.

---

## Key Capabilities

- **Real-Time Stall Detection & DMS Adapter (`ArcDmsClient`):** Plug-and-play adapter protocol (`SimulatedArcClient` with chaos fault injection + `LiveArcHttpClient` for production HTTP endpoints) that identifies local part shortages, revalidates live vs. stale cached SKU counts, and ranks sister stores by transit ETA and courier cost.
- **Stateful LangGraph Pipeline (`SqliteSaver` + HITL `interrupt()`):** Persists workflow threads in SQLite (`popcorn_langgraph.db`). Transfers above `$75` pause execution at `02b · MANAGER GATE` via LangGraph `interrupt()` and resume cleanly via `Command(resume=...)` when an authorized Service Manager approves or rejects dispatch.
- **Google OR-Tools CP-SAT Interval Scheduling:** Models bay capacity (`AddNoOverlap`), optional backfill intervals (`NewOptionalIntervalVar`), courier arrival precedence (`resume_start >= part_eta_minutes`), technician certification constraints, same-day shift horizons (`390m`), and **cross-bay spillover** to adjacent certified bays—returning live solver proof telemetry (`OPTIMAL`, wall time, branches, conflicts).
- **Transactional Atomic Inventory Locks & Concurrency Stress Test:** Uses SQLite WAL mode with `BEGIN IMMEDIATE` write transactions and 10-minute TTL holds to prevent duplicate bookings across concurrent repair orders, verifiable live via the **2-Bay Concurrency Race-Condition Test**.
- **LLM Tool-Calling Service Advisor Copilot:** Supports **Gemini**, **OpenAI**, and **Anthropic** tool-calling loops bound to live SQLite inspection tools (`query_network_inventory`, `inspect_bay_and_ro`, `get_active_locks_and_dlq`, `get_recent_audit_runs`, `propose_recovery_action`) with an automatic **offline grounded fallback** so the console works reliably without external API keys.
- **Real-Time Telemetry, RBAC & Auditability:** Streams live state updates over **Server-Sent Events (`GET /api/events`)**, requires manager credentials on high-cost approvals, records simulated replies to unsent SMS drafts, and exports **local** audit logs in CSV (formula-injection sanitized) and JSON.

---

## System Architecture

```text
  [01 · Stall Detector]
           │  RO ID, bay, local stock exposure
           ▼
  [02 · Sourcing Agent] ──(0 sister stock / ARC 503 outage)──▶ [04 · Fallback Agent]
           │  ArcDmsClient + 10-min BEGIN IMMEDIATE lock          Vendor quote / DLQ /
           │                                                      Human handoff
           ├──(courier_fee > $75)──▶ [02b · Manager Gate (LangGraph interrupt)]
           │                                  │
           │                     Approved ────┴──── Rejected ──▶ [04 · Fallback Agent]
           ▼                                  │
  [03 · OR-Tools CP-SAT Solver] ◀─────────────┘
           │  Interval packing + cross-bay spillover (or Infeasible ──▶ [04 · Fallback])
           ▼
  [Audit Log, SSE Event Bus & Digital Customer SMS]
```

### Guardrails & Failure Handling

| Failure / Edge Scenario | Automated System Response |
| --- | --- |
| **No stock in sister stores** | OEM vendor fallback quote + next-day backorder ETA + advisor handoff |
| **Inventory data outdated** | Live SKU count revalidation via `ArcDmsClient` prior to reservation |
| **Duplicate booking race** | `BEGIN IMMEDIATE` atomic inventory lock with 10-minute TTL hold |
| **Transfer cost above `$75`** | LangGraph thread pauses via `interrupt()`; `X-Role: MANAGER` gate required |
| **Safety-critical / VIP repair** | Priority escalation with bay SLA lock (no park/swap) |
| **No feasible schedule** | Safe exception path: existing schedule preserved + human escalation |
| **External ARC API `503` outage** | Exponential backoff retries + Dead-Letter Queue persistence + Ops alert |

---

## Frontend Workspace Views

- **Recovery Console:** Executive decision banner (with inline HITL Approve/Reject controls), Fixed-Ops Margin Waterfall chart, Sister-Store Cost vs. `$75` Approval Gate chart, dynamic CP-SAT schedule Gantt timeline, persistent Customer SMS preview, Live Sourcing Topology SVG, Scenario Simulator + Custom Shortage Lab, and LangGraph node execution trace.
- **LangGraph & Bays:** 4-node pipeline visualizer, 20-bay floor utilization donut chart, Network SKU health breakdown, filterable 20-bay floor matrix (`ALL`, `ACTIVE`, `STALLED`, `RECOVERED`, `LOCKED_VIP`), keyboard-accessible Bay Inspector, and 3-store inventory matrix.
- **Chaos & Guardrails:** Solver decision latency & cumulative margin telemetry charts, 2-Bay Concurrency Race-Condition Stress Test, 8-scenario Chaos Injection matrix, live 10-minute TTL lock countdowns, Dead-Letter Queue alerts, and filterable CSV/JSON audit export.
- **Dealership ROI:** Live 12-month hypothetical capacity chart and interactive store-parameter sliders backed by `POST /api/economics`.
- **Service Advisor Copilot & Role Switcher:** Slide-over dialog with tool-invocation transparency pills (`LLM` vs. `Grounded Tools`), `Auto-Pilot` simulated DMS webhook stream, `SSE LIVE` status indicator, `Service Manager` / `Service Advisor` persona switcher, and Obsidian Dark / Porcelain Light themes.

---

## Tech Stack

- **Backend:** Python 3.13, FastAPI, LangGraph (`StateGraph`, `SqliteSaver`, `interrupt`, `Command`), Google OR-Tools CP-SAT, LangChain Core / OpenAI / Anthropic / Gemini REST, SQLAlchemy, SQLite (WAL mode + `BEGIN IMMEDIATE`), Server-Sent Events (SSE)
- **Frontend:** React 18, Vite, Lucide Icons, custom interactive SVG visualizations
- **Testing:** `pytest`, `httpx.ASGITransport`

---

## Project Structure

```text
.
├── backend/
│   ├── app/
│   │   ├── agents.py      # Stateful LangGraph pipeline, SqliteSaver, HITL interrupt & race test
│   │   ├── arc_client.py  # ArcDmsClient protocol (SimulatedArcClient & LiveArcHttpClient)
│   │   ├── copilot_llm.py # Gemini/OpenAI/Anthropic tool-calling Copilot + offline fallback
│   │   ├── database.py    # SQLAlchemy 3-store, 20-bay, lock, DLQ, audit & thread schema
│   │   ├── events.py      # Thread-safe EventBus for Server-Sent Events (/api/events)
│   │   ├── main.py        # FastAPI REST/SSE endpoints, RBAC manager gate & SPA mount
│   │   ├── models.py      # Pydantic v2 request/response schemas
│   │   ├── seed.py        # 3-store, 20-bay & Bay 04 / Bay 07 baseline seed data
│   │   └── solver.py      # Google OR-Tools CP-SAT interval & cross-bay spillover scheduler
│   ├── tests/
│   │   └── test_resolver.py
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── Charts.jsx            # Interactive SVG waterfall, tradeoff, donut & ROI charts
│   │   │   ├── ConsoleView.jsx       # Recovery console, dynamic Gantt, topology & custom lab
│   │   │   ├── CopilotDrawer.jsx     # Accessible AI copilot drawer with tool badges
│   │   │   ├── EconomicsView.jsx     # 12-month ROI projection & interactive cost sliders
│   │   │   ├── GuardrailsView.jsx    # Concurrency race test, TTL locks, DLQ & audit export
│   │   │   └── OrchestrationView.jsx # LangGraph pipeline, 20-bay floor & inventory matrix
│   │   ├── App.jsx
│   │   ├── main.jsx
│   │   └── styles.css
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
└── README.md
```

---

## Getting Started

### 1. Install Dependencies

**Backend:**
```bash
pip install -r backend/requirements.txt
```

**Frontend:**
```bash
cd frontend
npm install
npm run build
cd ..
```

### 2. Optional Environment Variables

| Variable | Description |
| --- | --- |
| `GEMINI_API_KEY` | Enables live Gemini tool-calling in Service Advisor Copilot |
| `OPENAI_API_KEY` | Enables live OpenAI tool-calling in Service Advisor Copilot |
| `ANTHROPIC_API_KEY` | Enables live Anthropic tool-calling in Service Advisor Copilot |
| `ARC_API_BASE_URL` / `ARC_API_KEY` | Switches `ArcDmsClient` from simulated SQLite mode to live HTTP DMS calls |
| `MANAGER_PIN` | Set a private PIN before approvals or resets; the app ships without a default |
| `AUTH_SECRET_KEY` | Random signing key shared across workers; omit for a process-local key in development |
| `ALLOWED_ORIGINS` | Comma-separated CORS origins (defaults to local ports `8001` & `5173`) |

*(If no LLM or ARC API keys are set, the system runs seamlessly in offline grounded mode.)*

### 3. Run the Application

Set `MANAGER_PIN` in the server environment to use manager approval and reset. For example on PowerShell, set `$env:MANAGER_PIN = Read-Host "Private demo PIN" -MaskInput`. Enter the same PIN in the console and click **Sign in**.

Start the FastAPI server (which also serves the production React build from `frontend/dist`):

```bash
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
```

Open **http://127.0.0.1:8001** in your browser.

*(Optional for frontend hot-reload during development)*:
```bash
cd frontend
npm run dev
```

### 4. Run Tests

```bash
python -m pytest backend/tests -q
```

---

## API Reference

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Service health check |
| `GET` | `/api/dashboard` | Full 3-store inventory, 20-bay floor, active locks, DLQ, KPIs & audit logs |
| `GET` | `/api/events` | Real-time Server-Sent Events (SSE) stream for live updates |
| `POST` | `/api/resolve` | Run the stateful LangGraph + OR-Tools CP-SAT pipeline for an RO or scenario |
| `POST` | `/api/locks/{lock_id}/approve` | Approve `>$75` transfer lock & resume LangGraph thread (`X-Role: MANAGER`) |
| `POST` | `/api/locks/{lock_id}/reject` | Reject transfer lock, release stock & resume fallback (`X-Role: MANAGER`) |
| `POST` | `/api/customer-sms/acknowledge` | Persist customer digital SMS approval to RO notes & audit trail |
| `POST` | `/api/copilot` | Query the LLM tool-calling Service Advisor Copilot (with offline fallback) |
| `POST` | `/api/autopilot/tick` | Emit a simulated ARC DMS webhook event & auto-resolve shortages |
| `POST` | `/api/stress/race-condition` | Run 2-thread `BEGIN IMMEDIATE` concurrency race test on Store #3 |
| `GET` | `/api/audit-logs/export` | Export ISO/IEC 42001 audit trail (`?format=csv` or `?format=json`) |
| `POST` | `/api/economics` | Compute monthly idle-bay exposure and recoverable capacity |
| `POST` | `/api/reset` | Reset the database to the default `Bay 04` (`RO #4821`) stalled baseline |
