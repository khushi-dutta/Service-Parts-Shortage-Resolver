# Popcorn · Autonomous Parts & Bay Recovery Agent (Tek-Qubit 2026)

**Positioning:**
> *"Built for Tekion ARC & APC: when a missing part threatens a customer promise, Popcorn jointly optimizes sister-store and circular parts sourcing with OR-Tools CP-SAT bay schedules, enforces a persisted LangGraph manager gate above $75, updates the customer via a Proactive Service Companion, and prevents repeat stockouts via cross-store benchmarking."*

---

## Cross-Theme Alignment (Theme 1 Core + Themes 2, 3 & 4)

- **Theme 1 (Core — AI & Automation):** Joint Sister-Store Sourcing + OR-Tools CP-SAT Bay Scheduler (`1.3ms` median / `5.8ms` p95 across 60 held-out cases), persisted `LangGraph` `SqliteSaver` approval gate (`>$75`), 8-state lifecycle, delay-triggered replanning (`What changed? v1 -> v2`), Voice-First Shop Floor Assistant (Web Speech API), and NHTSA vPIC + Safety Recalls lookup.
- **Theme 4 (Sustainability):** **Circular Parts Marketplace Rescue** (rescues zero-stock `HV-410` overnight backorders via Certified OEM Remanufactured network stock, saving `$115` & `18.5+ kg CO2e`) + **EV Parts Shuttle CO2e tracking** across supplier routes.
- **Theme 3 (Customer Experience):** **Proactive Service Status Companion** (mobile preview with 4-stage live progress tracker + technician digital MPI inspection card + customer confirmation, aligned with Cox Automotive's 45–53% faster approval benchmark).
- **Theme 2 (Data Analytics):** **Cross-Store Parts Fill-Rate & Stockout Benchmarking** powered by a 500-RO 30-day historical dataset calibrated to NADA throughput (`~16,252 ROs/yr/rooftop`), flagging Store #1 fill-rate outliers and recommending min-bin rebalancing.

---

## Real Industry Benchmarks & Tekion Fit

- **NADA Data (2024–2025):** `16,990` US franchised dealerships · `$164.6B` annual service & parts sales (`276M+` ROs) · fixed ops is `~13.2%` of sales but generates **`~50%` of total dealership gross profit**.
- **Cox Automotive:** Dealer service visit share declined `33% -> 29%` due to capacity & turnaround friction; top rooftops maintain `90%+` bay utilization, `58%+` parts-service integration, and see `45–53%` faster approvals with digital MPI photos/videos.
- **Tekion ARC / APC Ecosystem:** Tekion powers `3,000+` live rooftops on a unified cloud data model connecting Service ROs, Parts Inventory, and Accounting—making Popcorn a turnkey `$399/rooftop/mo` Tekion APC Marketplace add-on (`45x` modeled value-to-price vs `~$18K/mo` recoverable idle bay exposure).

---

## Slide-by-Slide Alignment (`Popcorn_Theme 1.pptx`)

1. **Slide 1 — Popcorn for Tekion ARC & APC:** Joint sourcing, CP-SAT scheduling, persisted HITL approval, Circular rescue & Customer Companion (`1.3ms / 5.8ms` solver, `~0.30s / 0.48s` API).
2. **Slide 2 — Industry-Backed Fixed-Ops Economics:** NADA `$164.6B` / `~50%` gross profit + Cox `33% -> 29%` service share leak + 20-bay `$19.8K–$31.7K/mo` idle exposure model.
3. **Slide 3 — Architecture:** `OR-Tools CP-SAT` + `LangGraph SqliteSaver` 8-state gate + SHA-256 audit chain + Tekion APC Contracts (`GET /api/apc/contracts`) + Circular/EV sustainability layer.
4. **Slide 4 — Live Recovery Scenario (`RO #4821`):** Routine (`+$78.25` est. net) vs. Deadline (`judge_case`, `13:45 PT` promise: rejects `$29` Store #2 95m ETA, picks `$92` Store #3 75m ETA, packs `70m` backfill -> `$192.50` gross / `+$86.75` est. net + EV shuttle CO2e avoided).
5. **Slide 5 — Guardrails, Delay Replanning & Circular Fallback:** `>$75` Manager Gate, `What changed? (v1 -> v2)` diff, `RECONCILE` idempotent status lookup, and Theme 4 Circular Reman rescue when new OEM stock is `0`.
6. **Slide 6 — Benchmark Evidence, Tekion GTM & Scale:** `+$311` vs `-$17` LJF (`60` held-out cases), `500-RO` cross-store benchmarking, `10`-thread lock contention (`1` winner, `9` blocked), and `$399/mo` GTM across `3,000+` Tekion ARC rooftops.

---

## 3-Minute Live Demo Script

- **0:00–0:35 (Problem & Tekion ARC Fit):** Click **Launch Judge Demo** (instant Manager sign-in). Point out the **Tekion ARC Event** banner (`RO #4821` stalled on `Bay 04` waiting on `BC-902`, `$412` idle exposure) and click **Tekion APC Contracts** to show the exact APC webhook/reservation JSON schemas.
- **0:35–1:25 (Joint Optimization + "Why This Decision?" + Beat Popcorn):** Click **Deadline recovery demo** (`judge_case`). Point to the **"Why This Decision?"** solver evidence panel (`Store #2 misses 13:45 PT` vs `Store #3 holds 13:45 PT`, `+$86.75` est. net + EV Shuttle CO₂e), and optionally open **Beat Popcorn Challenge** to let a judge test their own supplier/bay/tech pick head-to-head against CP-SAT.
- **1:25–2:05 (RBAC Gate + Live Disruption Controls):** Use the topbar **Role: MANAGER → ADVISOR** toggle to show the server-enforced `>$75` Manager Gate, switch back to **MANAGER**, click **Approve dispatch ($92)**, then inject **+25m delay**, **Tech Absent**, or **Store Stockout** via the Live Disruption Controls to show **`What changed? (v1 → v2)`**.
- **2:05–2:35 (Phone QR Companion + Circular Rescue):** Open **Customer Companion Preview** and scan the live **QR code** on an actual phone (`/companion/RO%20%234821`)—advancing courier steps updates the phone live, and tapping Confirm on the phone updates the desk. Then switch to **`RO #4840` + `No sister store stock` (`HV-410`)** and click **Rescue Same-Day via Circular Reman** (`-$115` customer cost, `-18.5+ kg CO₂e`).
- **2:35–3:00 (Custom CSV Import + Benchmarking & Scale):** Open **Import Custom CSV** to prove Popcorn validates and solves arbitrary dealership CSVs live, then flash **Diagnostics** (`500-RO Cross-Store Benchmarking`) and **Capacity Model** (NADA/Cox/Tekion `$399/mo` SaaS economics).
