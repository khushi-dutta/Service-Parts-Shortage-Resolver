"""Standalone Local Provider Simulator for end-to-end DMS reservation & courier workflow testing.

Run separately:
    python -m uvicorn backend.app.sandbox_provider:app --host 127.0.0.1 --port 8002
Then connect the main app with:
    POPCORN_INTEGRATION_MODE=sandbox
    ARC_API_BASE_URL=http://127.0.0.1:8002
"""
from __future__ import annotations

from datetime import datetime, timezone
import threading
import time
import uuid
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel

app = FastAPI(
    title="Popcorn Local Provider Simulator (DMS & Courier)",
    version="1.1.0",
)

_LOCK = threading.Lock()
_STOCK: Dict[tuple[str, str], int] = {
    ("STORE-02", "BC-902"): 1,
    ("STORE-03", "BC-902"): 2,
    ("STORE-03", "SR-774"): 1,
}
_STORE_META: Dict[str, Dict[str, Any]] = {
    "STORE-02": {
        "store_id": "STORE-02",
        "store_name": "Sister Store #2 (East Bay)",
        "store_code": "ST-02",
        "distance_miles": 11.8,
        "courier_fee": 29.0,
        "eta_minutes": 65,
    },
    "STORE-03": {
        "store_id": "STORE-03",
        "store_name": "Sister Store #3 (Tri-Valley)",
        "store_code": "ST-03",
        "distance_miles": 6.2,
        "courier_fee": 18.0,
        "eta_minutes": 45,
    },
}
_RESERVATIONS_BY_OP: Dict[str, Dict[str, Any]] = {}
_DISPATCHES_BY_OP: Dict[str, Dict[str, Any]] = {}


class ReservePayload(BaseModel):
    store_id: str
    part_id: str
    qty: int = 1
    ro_id: str
    operation_id: Optional[str] = None


class DispatchPayload(BaseModel):
    store_id: str
    part_id: str
    qty: int = 1
    ro_id: str
    provider_reference: str
    operation_id: Optional[str] = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@app.get("/health")
def sandbox_health() -> Dict[str, str]:
    return {"status": "ok", "mode": "local_provider_simulator"}


@app.post("/sandbox/reset")
def sandbox_reset() -> Dict[str, str]:
    with _LOCK:
        _STOCK.clear()
        _STOCK.update({
            ("STORE-02", "BC-902"): 1,
            ("STORE-03", "BC-902"): 2,
            ("STORE-03", "SR-774"): 1,
        })
        _RESERVATIONS_BY_OP.clear()
        _DISPATCHES_BY_OP.clear()
    return {"status": "reset"}


@app.get("/v2/inventory/search")
def search_inventory(part_id: str = Query(...), qty: int = Query(default=1, ge=1)) -> Dict[str, Any]:
    with _LOCK:
        options = []
        for store_id, meta in _STORE_META.items():
            avail = _STOCK.get((store_id, part_id), 0)
            if avail >= qty:
                options.append({
                    **meta,
                    "cached_avail": avail,
                    "live_avail": avail,
                    "score": round(meta["courier_fee"] + meta["eta_minutes"] * 0.6, 2),
                })
        return {"provider": "local_provider_simulator", "part_id": part_id, "options": options}


@app.post("/v2/inventory/reserve", status_code=201)
def reserve_inventory(
    payload: ReservePayload,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    x_sandbox_fault: Optional[str] = Header(default=None, alias="X-Sandbox-Fault"),
) -> Dict[str, Any]:
    op_id = (idempotency_key or payload.operation_id or "").strip()
    if not op_id:
        raise HTTPException(status_code=400, detail="Idempotency-Key or operation_id is required")

    fault = (x_sandbox_fault or "").strip().lower()
    if fault == "timeout_after_commit":
        # Simulates the worst real-world distributed failure: provider committed the hold,
        # but the HTTP response timed out before reaching the caller.
        with _LOCK:
            if op_id not in _RESERVATIONS_BY_OP:
                avail = _STOCK.get((payload.store_id, payload.part_id), 0)
                if avail >= payload.qty:
                    _STOCK[(payload.store_id, payload.part_id)] = avail - payload.qty
                    ref = f"SBX-RES-{uuid.uuid4().hex[:8].upper()}"
                    _RESERVATIONS_BY_OP[op_id] = {
                        "status": "RESERVED",
                        "reserved": True,
                        "operation_id": op_id,
                        "provider_reference": ref,
                        "reservation_id": ref,
                        "store_id": payload.store_id,
                        "part_id": payload.part_id,
                        "qty": payload.qty,
                        "ro_id": payload.ro_id,
                        "created_at": _now_iso(),
                        "adapter": "local_provider_simulator",
                    }
        time.sleep(3.5)
        raise HTTPException(status_code=504, detail="Simulated gateway timeout after commit")

    if fault == "timeout_before_commit":
        time.sleep(3.5)
        raise HTTPException(status_code=504, detail="Simulated gateway timeout before commit")

    with _LOCK:
        if op_id in _RESERVATIONS_BY_OP:
            return {**_RESERVATIONS_BY_OP[op_id], "idempotent_replay": True}

        avail = _STOCK.get((payload.store_id, payload.part_id), 0)
        if avail < payload.qty:
            raise HTTPException(status_code=409, detail="Insufficient live stock at sandbox store")

        _STOCK[(payload.store_id, payload.part_id)] = avail - payload.qty
        ref = f"SBX-RES-{uuid.uuid4().hex[:8].upper()}"
        record = {
            "status": "RESERVED",
            "reserved": True,
            "operation_id": op_id,
            "provider_reference": ref,
            "reservation_id": ref,
            "store_id": payload.store_id,
            "part_id": payload.part_id,
            "qty": payload.qty,
            "ro_id": payload.ro_id,
            "created_at": _now_iso(),
            "adapter": "local_provider_simulator",
        }
        _RESERVATIONS_BY_OP[op_id] = record
        return record


@app.get("/v2/inventory/reservations/{operation_id}")
def lookup_reservation(operation_id: str) -> Dict[str, Any]:
    with _LOCK:
        rec = _RESERVATIONS_BY_OP.get(operation_id)
        if not rec:
            return {
                "found": False,
                "status": "NOT_FOUND",
                "operation_id": operation_id,
                "provider_reference": None,
                "adapter": "local_provider_simulator",
            }
        return {
            "found": True,
            **rec,
        }


@app.post("/v2/inventory/reservations/{operation_id}/cancel")
def cancel_reservation(operation_id: str) -> Dict[str, Any]:
    with _LOCK:
        rec = _RESERVATIONS_BY_OP.get(operation_id)
        if not rec:
            return {"found": False, "status": "NOT_FOUND", "operation_id": operation_id, "adapter": "local_provider_simulator"}
        if rec.get("status") != "CANCELLED":
            rec["status"] = "CANCELLED"
            rec["reserved"] = False
            key = (rec["store_id"], rec["part_id"])
            _STOCK[key] = _STOCK.get(key, 0) + int(rec.get("qty", 1))
        return {"found": True, **rec}


@app.post("/v2/courier/dispatch", status_code=201)
def dispatch_courier(
    payload: DispatchPayload,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
) -> Dict[str, Any]:
    op_id = (idempotency_key or payload.operation_id or "").strip()
    if not op_id:
        raise HTTPException(status_code=400, detail="Idempotency-Key or operation_id is required")

    with _LOCK:
        if op_id in _DISPATCHES_BY_OP:
            return {**_DISPATCHES_BY_OP[op_id], "idempotent_replay": True}
        meta = _STORE_META.get(payload.store_id, {})
        courier_ref = f"SBX-COUR-{uuid.uuid4().hex[:8].upper()}"
        rec = {
            "status": "DISPATCHED",
            "operation_id": op_id,
            "courier_reference": courier_ref,
            "courier_id": courier_ref,
            "provider_reference": payload.provider_reference,
            "store_id": payload.store_id,
            "part_id": payload.part_id,
            "qty": payload.qty,
            "ro_id": payload.ro_id,
            "eta_minutes": meta.get("eta_minutes", 45),
            "dispatched_at": _now_iso(),
            "delivered_at": None,
            "adapter": "sandbox_http_provider",
        }
        _DISPATCHES_BY_OP[op_id] = rec
        return rec


@app.get("/v2/courier/dispatches/{operation_id}")
def lookup_dispatch(operation_id: str) -> Dict[str, Any]:
    with _LOCK:
        rec = _DISPATCHES_BY_OP.get(operation_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Dispatch operation not found")
        return rec


@app.post("/v2/courier/dispatches/{operation_id}/deliver")
def mark_delivered(operation_id: str) -> Dict[str, Any]:
    with _LOCK:
        rec = _DISPATCHES_BY_OP.get(operation_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Dispatch operation not found")
        rec["status"] = "DELIVERED"
        rec["delivered_at"] = _now_iso()
        return rec
