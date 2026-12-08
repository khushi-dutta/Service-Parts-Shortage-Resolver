"""Tekion Automotive Partner Cloud (APC) contract & webhook schema previews.

Provides concrete ARC/APC entity payloads mapped to the active dealership state so
Tekion engineers can inspect exact integration shapes without claiming live production access.
"""
from __future__ import annotations

from typing import Any, Dict, Optional


def build_apc_contract_preview(
    ro_id: str = "RO #4821",
    bay_id: str = "BAY-04",
    part_id: str = "BC-902",
    store_id: str = "STORE-03",
    vin: str = "WA1VAAF77RD018421",
    lock_id: Optional[str] = None,
    eta_minutes: int = 45,
) -> Dict[str, Any]:
    return {
        "scope_note": "Integration contract definitions for Tekion Automotive Partner Cloud (APC) / ARC. No live production credentials or endpoints are claimed.",
        "platform_fit": {
            "platform": "Tekion ARC + T1 Orchestration",
            "data_model": "Unified real-time RO, Parts Bin, Technician Roster, and Accounting ledger",
            "auth_protocol": "OAuth2 Client Credentials + HMAC Webhook Verification + Idempotency-Key",
        },
        "contracts": [
            {
                "name": "1. Inbound Shortage Event (ARC Webhook)",
                "direction": "Tekion ARC → Popcorn",
                "endpoint": "POST /apc/v2/webhooks/ro-parts-shortage",
                "payload": {
                    "eventType": "repair_order.parts_shortage_detected",
                    "dealerId": "DEALER-SAN-RAMON-01",
                    "roNumber": ro_id,
                    "bayId": bay_id,
                    "vin": vin,
                    "opCode": "46-BRK-CALIPER",
                    "partNumber": part_id,
                    "requiredQty": 1,
                    "localBinAvailable": 0,
                    "promisedAtLocal": "13:45:00-07:00",
                },
            },
            {
                "name": "2. Cross-Rooftop Inventory Search (APC Read)",
                "direction": "Popcorn → Tekion APC",
                "endpoint": "GET /apc/v2/parts/network-availability",
                "payload": {
                    "dealerGroupId": "GRP-NORCAL-01",
                    "partNumber": part_id,
                    "includeCircularReman": True,
                    "excludeStaleCache": True,
                },
            },
            {
                "name": "3. Idempotent Parts Hold & Dispatch (APC Write)",
                "direction": "Popcorn → Tekion APC (Post-HITL Gate)",
                "endpoint": "POST /apc/v2/parts/reservations",
                "headers": {"Idempotency-Key": lock_id or "LOCK-DEMO-01"},
                "payload": {
                    "operationId": lock_id or "LOCK-DEMO-01",
                    "sourceDealerId": store_id,
                    "targetDealerId": "STORE-01",
                    "roNumber": ro_id,
                    "partNumber": part_id,
                    "qty": 1,
                    "ttlSeconds": 600,
                    "estimatedTransitMinutes": eta_minutes,
                },
            },
            {
                "name": "4. Customer Status Companion Event (Theme 3)",
                "direction": "Popcorn → Tekion Service Companion",
                "endpoint": "POST /apc/v2/service/customer-companion-updates",
                "payload": {
                    "roNumber": ro_id,
                    "lifecycleStage": "DISPATCHED",
                    "promisedCompletionLocal": "13:45 PT",
                    "mpiMediaAttached": True,
                    "advisorApproved": True,
                },
            },
        ],
    }
