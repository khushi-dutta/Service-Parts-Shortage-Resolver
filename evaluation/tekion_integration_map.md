# Tekion Automotive Partner Cloud (APC) Integration Contract Map

**Scope & Honesty Note:** This table defines the **required integration contracts** to connect Popcorn as a specialized parts-shortage recovery capability alongside Tekion Service AI / Auto Dispatch. No live Tekion APC credentials, partner schemas, or production endpoints are present or claimed in this repository.

| Needed Information or Action | Proposed Integration Responsibility | Local Implementation Today |
|---|---|---|
| Repair-order status & promised completion time | Read authoritative service records (`RepairOrder`, bay assignment, SLA window) via Tekion APC read API | Seeded SQLite RO table (`backend/app/database.py`); optional read-only NHTSA vPIC identity lookup (`backend/app/vpic_client.py`) |
| Available multi-store stock & reservations | Query live cross-rooftop bin quantities and submit idempotent reserve/cancel calls through authorized parts APIs | Local Provider Simulator (`backend/app/sandbox_provider.py` `/v2/inventory/search`, `/v2/inventory/reserve`, `/cancel`) |
| Technician roster & bay commitments | Read certified technicians, breaks, lift types, and scheduled bay blocks from authoritative scheduler | Seeded SQLite bays/techs + OR-Tools CP-SAT constraint checks (`backend/app/solver.py`) |
| Approved recovery plan | Submit a versioned schedule mutation (`plan_version`, `state_version`) through a verified write interface only after HITL gate | LangGraph `SqliteSaver` gate (`backend/app/workflow.py`) + version-checked approval (`POST /api/locks/{id}/approve`) |
| Courier dispatch & customer updates | Separate fulfillment & messaging webhooks (courier booking/ETA delays + advisor-approved customer status update) | Explicit 8-stage execution endpoints (`queue-dispatch`, `book-courier`, `mark-delivered`, `complete-repair`, `POST /api/plans/{run_id}/replan`) |
| Results, timeouts & audit exceptions | Record correlated `operation_id`, `provider_reference`, and tamper-evident audit logs | `ReservationAttempt` reconciliation + SHA-256 chain (`AuditLog`) + Dead-Letter Queue |
