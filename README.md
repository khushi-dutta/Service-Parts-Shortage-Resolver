# Service Parts Shortage Resolver

An agentic AI and deterministic constraint-scheduling system for **autonomous automotive parts sourcing and service bay recovery**. When a required part is missing from local dealership stock mid-repair, the resolver sources inventory across sister stores, locks stock atomically, and deterministically resequences service bays to eliminate idle lift time while protecting same-day customer SLAs.

---

## Key Capabilities

- **Real-Time Stall Detection:** Identifies local part shortages on active repair orders and quantifies idle-bay revenue exposure before technicians stall.
- **Multi-Store Sourcing & Ranking:** Queries sister dealerships across the network, revalidates live SKU counts against stale caches, and ranks transfer options by courier fee and ETA.
- **Deterministic CP-SAT Bay Rescheduling:** Parks stalled repair orders during courier transit, backfills certification-matched express jobs into the open bay, and schedules post-delivery completion within same-day SLAs.
- **Transactional Atomic Inventory Locks:** Uses database-level locking with 10-minute TTL holds to prevent duplicate reservations across concurrent repair orders.
- **Safe Exception & Governance Path:** Enforces manager approval gates for transfers above `$75`, escalates safety-critical/VIP repairs, preserves existing schedules when no feasible solution exists, and logs every decision with ISO/IEC 42001-inspired auditability.

---

## System Architecture

```
  [01 · Stall Detector]
           │  RO ID, ETA, local stock
           ▼
  [02 · Sourcing Agent] ──(0 sister stock / ARC outage)──▶ [04 · Fallback Agent]
           │  Ranked options + 10-min atomic lock              Vendor quote / DLQ /
           ▼                                                   Human handoff
  [03 · CP-SAT Solver] ───(Infeasible schedule)──────────▶ [04 · Fallback Agent]
           │  Feasible revised bay schedule                    Preserves existing plan
           ▼
  [Audit Log & Dispatch]
```

### Guardrails & Failure Handling

| Failure / Edge Scenario | Automated System Response |
| --- | --- |
| **No stock in sister stores** | Vendor fallback quote + backorder ETA |
| **Inventory data outdated** | Live SKU count revalidation prior to reservation |
| **Duplicate reservation** | Atomic inventory lock with 10-minute TTL hold |
| **Transfer cost above $75** | Dispatch held pending Manager approval / rejection |
| **Safety-critical / VIP repair** | Priority escalation with bay SLA lock |
| **No feasible schedule** | Human intervention; existing schedule preserved |
| **External API unavailable** | Exponential retry + dead-letter queue + alert |

---

## Tech Stack

- **Backend:** Python 3.13, FastAPI, LangGraph (`StateGraph`), Deterministic CP-SAT Scheduler, SQLAlchemy, SQLite (WAL mode + `BEGIN IMMEDIATE` atomic transactions)
- **Frontend:** React 18, Vite, Lucide Icons
- **Testing:** `pytest`

---

## Project Structure

```text
.
├── backend/
│   ├── app/
│   │   ├── agents.py      # 4-node LangGraph pipeline & guardrails
│   │   ├── database.py    # SQLAlchemy 3-store, bay, lock & audit schema
│   │   ├── main.py        # FastAPI REST endpoints & static SPA mount
│   │   ├── models.py      # Pydantic v2 request/response schemas
│   │   ├── seed.py        # 3-store, 20-bay & Bay 04 scenario seed data
│   │   └── solver.py      # Deterministic CP-SAT bay recovery scheduler
│   ├── tests/
│   │   └── test_resolver.py
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── App.jsx        # Interactive console, Chaos Trigger & ROI views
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

### 2. Run the Application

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

### 3. Run Tests

```bash
pytest backend/tests/test_resolver.py -v
```

---

## API Reference

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Service health check |
| `GET` | `/api/dashboard` | Full 3-store inventory, 20-bay status, active locks, DLQ & audit logs |
| `POST` | `/api/resolve` | Run the 4-stage LangGraph + CP-SAT pipeline for an RO or chaos scenario |
| `POST` | `/api/locks/{lock_id}/approve` | Approve a pending high-cost (`>$75`) inventory transfer lock |
| `POST` | `/api/locks/{lock_id}/reject` | Reject a pending transfer lock and release reserved stock |
| `POST` | `/api/economics` | Compute monthly idle-bay exposure and recoverable capacity |
| `POST` | `/api/reset` | Reset the database to the default `Bay 04` (`RO #4821`) baseline |
