# Popcorn · Autonomous Parts & Bay Recovery Agent (Tek-Qubit 2026)

**Opening Line (Lead With This):**
> **"We find the missing part and rebuild the workshop schedule to protect the pickup promise."**

**Why Joint Optimization Beats Choosing the Cheapest or Nearest Supplier:**
- Ordinary parts sourcing ranks stores by price or distance *before* checking bay schedules. On our deadline recovery case (`RO #4821`, `13:45 PT` customer promise), Sister Store #2 (`$29`, `95m` ETA) looks `3.2x` cheaper on a parts quote—but `95m` transit + `120m` repair (`215m > 195m`) **breaks the `13:45 PT` pickup promise**.
- Popcorn jointly evaluates every supplier inside **OR-Tools CP-SAT** (`NoOverlap` bay/tech intervals, certifications, lift types, movability, breaks, and backfill deadlines), proves why `$29` fails, selects Sister Store #3 (`$92`, `75m` ETA), packs `70m` of ready backfill (`RO #4833` + `DEMO-READY-3`), and finishes on time at `13:45 PT` (`$192.50` est. gross / `+$86.75` est. net capacity).

---

## Honest Boundaries & Verified Sources

- **Synthetic Data (Explicitly Labeled):**
  - `100`-case multi-policy benchmark (`40` dev + `60` held-out unseen, `evaluation/synthetic_summary.json`).
  - `500`-RO 30-day multi-store historical dataset (`backend/app/benchmarking.py`) calibrated to NADA's `~16,252 ROs/yr/rooftop` throughput for cross-store benchmarking.
- **Simulated Integrations (Explicitly Labeled):**
  - Seeded SQLite store inventory, simulated reservations (`SIM-RES-*`) and HTTP local sandbox (`SBX-RES-*` via `backend/app/sandbox_provider.py`), simulated courier dispatch, unsent SMS/Companion drafts, and Tekion APC schema previews (`GET /api/apc/contracts`, `evaluation/tekion_integration_map.md`). **No live Tekion production credentials or OEM EPC connections are claimed.**
- **Estimated Capacity Value (Not Realized Profit or ROI):**
  - Values only proposed primary-bay backfill overlapping the transit wait at modeled labor rate minus transfer and staging estimates (`estimate_only: true`).
- **Verified Industry & Engineering Sources:**
  - **NADA Data (2024–2025):** `16,990` US franchised dealerships; `$164.6B` total service & parts sales across `276M+` ROs (`~16,252 ROs/yr` and `~$9.23M` per rooftop); fixed ops is `~13.2%` of sales and `~50%` of total dealership gross profit.
  - **Cox Automotive Fixed Ops Study:** Dealership share of service visits fell `33% → 29%`; top performers achieve `90%+` bay utilization and `58%+` parts-service tech integration; digital MPI photos/videos speed customer approvals by `45–53%`.
  - **Tekion ARC Public Footprint:** `3,000+` live dealership rooftops on a unified cloud data model (Service ROs, Parts Inventory, Accounting).
  - **Sustainability Estimates (`backend/app/sustainability.py`):** Modeled engineering estimates comparing EPA light-duty commercial van baseline (`~0.41 kg CO₂e/mile`) vs EV shuttle (`0 kg` tailpipe) plus modeled remanufactured component embodied carbon savings.

---

## Slide-by-Slide Alignment (`Popcorn_Theme 1.pptx`)

1. **Slide 1 — Opening:** *"We find the missing part and rebuild the workshop schedule to protect the pickup promise."* (`2.35ms / 12.20ms` solver, `0.42s / 0.62s` API, `45m–75m` physical transfer ETA).
2. **Slide 2 — Problem & Economics:** NADA `~50%` gross profit + Cox `33% → 29%` service share loss + 20-bay `$19.8K–$31.7K/mo` idle bay exposure model.
3. **Slide 3 — Architecture:** `OR-Tools CP-SAT` + `LangGraph SqliteSaver` + `10m` TTL atomic locks + Theme 1 Ops Suite (Appointment/Dispatch, Document OCR, Voice Lot Walk) + Circular/EV CO₂e + QR Companion + Tekion APC.
4. **Slide 4 — Live Scenario (`RO #4821`):** Routine (`$18 / 45m`, `+$78.25` est. net) vs Deadline (`13:45 PT` promise: rejects `$29` Store #2 at `95m` ETA, picks `$92` Store #3 at `75m` ETA + `#4833` & `DEMO-READY-3` -> `$192.50` gross / `+$86.75` est. net).
5. **Slide 5 — Guardrails & Recovery:** `>$75` Manager Gate, live disruptions (`+25m` delay, `Tech Absent`, `Store Stockout`) with `What changed? (v1 → v2)`, `RECONCILE` idempotent lookup, Beat Popcorn, CSV Lab, Ops Suite, and QR SSE Companion.
6. **Slide 6 — Evidence & Provenance (`05`):** Tekion Stevens Creek VW context + explicit evidence boundary + NHTSA VIN identity/recall provenance, model-level campaign scope, and fallback guardrail.
7. **Slide 7 — Business Impact, Tekion Fit & GTM (`06`):** `+$311` vs `-$17` LJF (`60` held-out cases), `12.20ms / 111.42ms` p95 (`60` cases / `100`-bay), `500-RO` benchmarking, `10`-thread lock test, `3,000+` Tekion ARC rooftops, and `$399/rooftop/mo` APC add-on model.

---

## 3-Minute Live Demo Script

- **0:00–0:35 (Hook + Tekion ARC Fit):** State *"We find the missing part and rebuild the workshop schedule to protect the pickup promise."* Click **Launch Judge Demo**, point to the **Tekion ARC Event** banner (`RO #4821` stalled on `Bay 04`), and click **Tekion APC Contracts**.
- **0:35–1:25 (Joint Optimization + Evidence + Beat Popcorn):** Click **Deadline recovery demo** (`judge_case`). Show the **"Why This Decision?"** evidence panel (`Store #2 misses 13:45 PT` vs `Store #3 holds 13:45 PT`, `+$86.75` est. net + EV Shuttle CO₂e), and open **Beat Popcorn Challenge** to compare a judge's manual pick against CP-SAT.
- **1:25–2:05 (RBAC Gate + Live Disruptions):** Toggle **Role: MANAGER → ADVISOR** to show the server-enforced `>$75` block, switch back to **MANAGER**, click **Approve dispatch ($92)**, then trigger **+25m delay**, **Tech Absent**, or **Store Stockout** to show **`What changed? (v1 → v2)`**.
- **2:05–2:35 (Phone QR Companion + Circular Rescue):** Open **Customer Companion Preview** and scan the **QR code** on a phone (`/companion/RO%20%234821`)—advancing courier steps updates the phone live, and tapping Confirm on the phone updates the desk. Switch to **`RO #4840` + `No sister store stock` (`HV-410`)** and click **Rescue Same-Day via Circular Reman**.
- **2:35–3:00 (CSV Import, Ops Suite & Benchmarking):** Open **Import Custom CSV** to validate and solve custom dealership data live, highlight **Operations Desk** (Appointment/Dispatch, Document OCR, Voice Lot Walk), then flash **Diagnostics** (`500-RO Cross-Store Benchmarking`) and **Capacity Model**.

---

## Judge Q&A Preparation

1. **Why use a constraint solver, and where does the LLM help?**
   - **OR-Tools CP-SAT** handles deterministic, auditable feasibility (`NoOverlap` intervals, technician certifications, lift types, breaks, deadlines, and SLA locks) in `1.3ms` median without hallucinating schedules.
   - **The LLM / Grounded Assistant** (`copilot_llm.py` / `copilot_grounded.py`) sits *above* the solver and database as an advisor interface: answering *"Why this supplier?"*, *"What if the courier is late?"*, or translating voice/natural language like *"Tech M. Vance called in sick at 1 PM—re-solve Bay 04 with R. Patel"* into structured parameters for `trigger_cp_sat_reschedule(...)`.
2. **What happens when no feasible plan exists?**
   - Popcorn **never auto-commits an invalid schedule**. It routes to `_node_fallback_agent` (`HUMAN_HANDOFF_PRESERVED`), preserves the existing shop schedule, keeps any uncertain reservation locked safely, and presents **constructive recovery options** (`Extend customer promise`, `Reassign lift/certification`, or **Theme 4 Circular Reman Rescue** when new sister stock is `0`).
3. **How do you prevent duplicate reservations?**
   - Transactional database row locking (`BEGIN IMMEDIATE` in SQLite / `FOR UPDATE SKIP LOCKED` in PostgreSQL via `db_locking.py`) with a `10`-minute TTL `InventoryLock`, paired with stable `operation_id` / `Idempotency-Key` headers in `arc_client.py` & `sandbox_provider.py`. Ambiguous timeouts transition to `RECONCILE` and verify provider status before any retry.
4. **What requires manager approval?**
   - Any inter-store transfer quote above **`$75`** (`PENDING_MANAGER_APPROVAL` via LangGraph `SqliteSaver` `interrupt()`) AND any post-approval disruption replan (`What changed? v1 → v2`) where supplier, jobs, promise, or transfer cost shifts materially (`>$10` delta). Enforced server-side via JWT (`role == "MANAGER"`).
5. **What is actually integrated with Tekion?**
   - Today, Popcorn runs against a seeded SQLite DMS model and an authentic HTTP Local Provider Simulator (`sandbox_provider.py` with OAuth2/Idempotency-Key patterns) plus documented Tekion APC/ARC JSON contracts (`GET /api/apc/contracts`, `evaluation/tekion_integration_map.md`). **No live Tekion production credentials or endpoints are connected yet**; connecting them requires only Tekion APC partner sandbox credentials via `ARC_API_BASE_URL`.
6. **What would a real dealership pilot measure?**
   - In a 30-day single-store + 3-rooftop pilot, Popcorn would measure: (a) **bay idle minutes recovered** vs baseline wait-and-resume, (b) **same-day customer promise attainment (%)**, (c) **inbound advisor status-check calls deflected** via Phone Companion, (d) **advisor task completion time & override rate**, and (e) **realized net labor & parts margin** net of actual courier spend.


## Evidence slide — From digital service workflows to disruption recovery

**Published customer context:** Tekion’s May 9, 2024 Stevens Creek Volkswagen story describes online scheduling, mobile check-in, and direct technician–advisor communication.

**Popcorn’s proposed extension:** When a missing part threatens pickup, jointly evaluate parts sourcing and workshop schedules, explain the recovery plan, and keep the customer informed.

**Evidence boundary:** The customer story motivates the workflow; it is not a Popcorn pilot, endorsement, or measured Popcorn result. Tekion production integration remains a proposal with local simulator contracts.

Source: [Tekion — Stevens Creek Volkswagen](https://tekion.com/testimonials/scvw-tekion-dealer-management-system-review), published May 9, 2024; reviewed December 8, 2026.

**Speaker note:** “Tekion’s published customer story shows the value of connected service workflows. Our prototype explores recovery when a missing part threatens the pickup promise.” Open Diagnostics to show the sourced connection card.

**NHTSA evidence:** In Custom Scenario, decode a VIN to see identity and recall provenance separately, lookup timestamps, model-level campaign counts, and campaign source links. Model-level campaigns do not establish outstanding recalls for an individual VIN. Demo fallback data is explicitly marked and never reported as a live zero-recall result.

Sources: [NHTSA recall lookup scope](https://www.nhtsa.gov/recalls), [NHTSA datasets and APIs](https://www.nhtsa.gov/nhtsa-datasets-and-apis).
