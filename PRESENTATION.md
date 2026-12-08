# Popcorn 6-Slide Narrative & 3-Minute Demo Script

**Positioning:**
> *"When a missing part threatens a customer promise, Popcorn compares recovery options across stores, bays, and technicians, proposes the least disruptive feasible plan, and safely manages approval and execution."*

---

## Slide-by-Slide Alignment (`Popcorn_Theme 1.pptx`)

1. **Slide 1 — Customer Promise at Risk:** Specialized parts-shortage recovery (not a generic DMS replacement). Designed for Tekion APC integration; measured local CP-SAT solver latency: `1.3ms` median / `5.8ms` p95 (60 held-out cases).
2. **Slide 2 — Why Ordinary Sourcing Is Insufficient:** Manual phone/queue triage separates supplier pricing from bay schedules. Cheaper/farther stores silently break same-day customer promises unless evaluated jointly with lifts, certs, breaks, movability, and backfill deadlines.
3. **Slide 3 — Architecture:** Constraint optimization (`OR-Tools CP-SAT`) with a persisted `LangGraph` `SqliteSaver` approval gate, 8-state execution lifecycle, multi-tenant/store scoping, and an optional grounded AI assistant. SQLite tested locally; PostgreSQL adapter included.
4. **Slide 4 — Live Recovery Scenario (`RO #4821`):**
   - Baseline idle exposure: `2.5h × $165/h = $412`.
   - Routine scenario (`bay04_standard`): Store #3 (`45m ETA, $18`) enables `40m` backfill → `$110.00` est. capacity value (`+$78.25` est. net).
   - Deadline scenario (`judge_case`, `13:45` promise): Rejects Store #2 (`95m ETA, $29` misses `13:45`) and selects Store #3 (`75m ETA, $92`), recovering `70m` (`$192.50` est. capacity, `+$86.75` est. net).
5. **Slide 5 — Difficult Moments & Guardrails:**
   - Transfers `>$75` pause in `AWAITING_APPROVAL` before any reservation call.
   - **Delay-triggered replanning:** Courier ETA slip (`+25m`) recomputes affected commitments cleanly, renders **"What changed? (v1 -> v2)"**, preserves existing work where safe, and invalidates stale approvals when cost/commitments shift.
   - Ambiguous timeouts transition to `RECONCILE` with idempotent status lookup; infeasible scenarios present constructive options (`Request revised promise`, `Reassign lift/cert`).
6. **Slide 6 — Evidence, Limitations & Tekion APC Fit:**
   - Fair 60-case held-out synthetic benchmark (all baselines given identical spillover/lift/break/deadline rules): `cpsat_joint` achieves `+$311.00` modeled net capacity vs `-$17.00` (`LJF`) and `-$1,144.50` (`Wait-and-Resume`), `0` conflicts.
   - Local OS subprocess & concurrency checks: `34.36ms` (`20 bays`) → `55.44ms` median (`100 bays`); 10-thread inventory lock contention (`1` winner, `9` blocked); `10/10` concurrent HTTP `200` within stock bounds; approval survives full uvicorn subprocess kill + restart (single-process SQLite tested; `psycopg` not bundled; in-memory EventBus is single-process only).
   - Clear gap / next step: Dealership participant study awaiting live advisor trials; Tekion APC requires organizer sandbox schemas.

---

## 3-Minute Live Demo Script

- **0:00–0:35 (Problem & Workspace):** Sign in as `MANAGER`. Point out `RO #4821` stalled on `Bay 04` waiting on `BC-902` (`$412` idle exposure, `America/Los_Angeles PT`).
- **0:35–1:25 (Joint Optimization & Tradeoffs):** Click **Deadline recovery demo** (`judge_case`). Show `Bay 04 can finish by 13:45 PT`, click **Compare alternatives (3 strategies + supplier table)** to prove why Store #2 (`$29`) was rejected and `$92` Store #3 holds `13:45` with `$192.50` gross / `+$86.75` net estimate.
- **1:25–2:15 (Approval Gate + Delay Replan):** Click **Approve dispatch ($92)** → lock transitions `Awaiting approval -> Reserved` with `SIM-RES-*` / `SBX-RES-*` reference. Next click **Report +25m delay & replan** → show **What changed? (`v1 -> v2`)** diff panel preserving unaffected work and flagging renewed approval / promise impact.
- **2:15–2:45 (8-State Execution & Assistant):** Advance **Book demo courier → Part received → Repair completed** (or **Cancel reservation**), and ask the Assistant **"What changed since approval?"** and **"What evidence is missing before we can reserve?"**.
- **2:45–3:00 (Diagnostics & Proof):** Briefly open **Evidence & Diagnostics** to show **Shortage Analytics**, SHA-256 versioned audit trail (`v1`, `v2`), and reconciliation / concurrency lock protection.
