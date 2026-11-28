from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import csv
import io
import json
import os
from pathlib import Path
import queue
from typing import Any, Dict, Generator, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from .agents import (
    _build_customer_sms,
    _expire_stale_locks,
    answer_copilot_query,
    resume_manager_gate_workflow,
    run_autopilot_tick,
    run_concurrent_race_test,
    run_resolver_pipeline,
)
from .events import event_bus
from .database import (
    AuditLog,
    DeadLetterEvent,
    InventoryLock,
    PartInventory,
    RepairOrder,
    ServiceBay,
    SessionLocal,
    Store,
    Technician,
    init_db,
    utcnow,
)
from .models import (
    CopilotRequest,
    CopilotResponse,
    CustomerSmsAckRequest,
    EconomicsParams,
    ManagerDecisionRequest,
    ResolutionResult,
    ResolveRequest,
)
from .seed import seed_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        seed_database(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="Service Parts Shortage Resolver",
    description="Agentic AI System for Autonomous Inventory Sourcing & Service Bay Recovery",
    version="1.1.0",
    lifespan=lifespan,
)

DEFAULT_ORIGINS = [
    "http://127.0.0.1:8001",
    "http://localhost:8001",
    "http://127.0.0.1:5173",
    "http://localhost:5173",
]
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv("ALLOWED_ORIGINS", ",".join(DEFAULT_ORIGINS)).split(",")
    if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Role", "X-Approver-Id"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def _csv_safe(value: Any) -> str:
    """Neutralize spreadsheet formula injection in exported CSV cells."""
    text_val = "" if value is None else str(value)
    if text_val and text_val[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text_val
    return text_val


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "service": "service-parts-shortage-resolver"}


@app.get("/api/dashboard")
def get_dashboard(db: Session = Depends(get_db)) -> Dict[str, Any]:
    _expire_stale_locks(db)
    stores = db.query(Store).order_by(Store.id).all()
    bays = db.query(ServiceBay).order_by(ServiceBay.bay_number).all()
    techs = {t.id: t for t in db.query(Technician).all()}
    inventory = db.query(PartInventory).order_by(PartInventory.part_id, PartInventory.store_id).all()
    ros = db.query(RepairOrder).order_by(RepairOrder.id).all()
    locks = db.query(InventoryLock).order_by(InventoryLock.created_at.desc()).limit(25).all()
    audits = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(20).all()
    dlq = db.query(DeadLetterEvent).order_by(DeadLetterEvent.id.desc()).limit(10).all()

    now = utcnow()
    lock_items = []
    for lk in locks:
        exp = lk.expires_at
        if exp.tzinfo is None:
            from datetime import timezone
            exp = exp.replace(tzinfo=timezone.utc)
        ttl_remaining = max(0, int((exp - now).total_seconds()))
        lock_items.append(
            {
                "id": lk.id,
                "ro_id": lk.ro_id,
                "store_id": lk.store_id,
                "part_id": lk.part_id,
                "qty": lk.qty,
                "courier_fee": lk.courier_fee,
                "eta_minutes": lk.eta_minutes,
                "status": lk.status,
                "requires_manager": lk.requires_manager,
                "approver_id": lk.approver_id,
                "ttl_remaining_seconds": ttl_remaining,
                "created_at": lk.created_at.isoformat(),
            }
        )

    all_audits = db.query(AuditLog).all()
    total_saved = round(sum(a.net_savings_usd for a in all_audits), 2)

    stalled_count = sum(1 for b in bays if b.status == "STALLED")
    recovered_count = sum(1 for b in bays if b.status in ("RECOVERED", "LOCKED_VIP"))
    total_bays = max(1, len(bays))
    bay_utilization_pct = round(((total_bays - stalled_count) / total_bays) * 100, 1)
    tech_efficiency_pct = round(min(99.0, 86.0 + recovered_count * 4.5 - stalled_count * 5.0), 1)
    csi_risk_score = "LOW" if stalled_count == 0 else ("MODERATE" if stalled_count == 1 else "ELEVATED")

    return {
        "stores": [
            {
                "id": s.id,
                "name": s.name,
                "code": s.code,
                "is_primary": s.is_primary,
                "distance_miles": s.distance_miles,
                "courier_fee": s.courier_fee,
                "eta_minutes": s.eta_minutes,
                "city": s.city,
            }
            for s in stores
        ],
        "bays": [
            {
                "id": b.id,
                "bay_number": b.bay_number,
                "label": b.label,
                "lift_type": b.lift_type,
                "status": b.status,
                "current_ro_id": b.current_ro_id,
                "technician": {
                    "id": techs[b.assigned_tech_id].id,
                    "name": techs[b.assigned_tech_id].name,
                    "certifications": techs[b.assigned_tech_id].certifications.split(","),
                }
                if b.assigned_tech_id in techs
                else None,
            }
            for b in bays
        ],
        "inventory": [
            {
                "id": inv.id,
                "store_id": inv.store_id,
                "part_id": inv.part_id,
                "part_name": inv.part_name,
                "cached_qty": inv.cached_qty,
                "live_qty": inv.live_qty,
                "reserved_qty": inv.reserved_qty,
                "available_qty": max(0, inv.live_qty - inv.reserved_qty),
                "unit_cost": inv.unit_cost,
                "safety_critical": inv.safety_critical,
            }
            for inv in inventory
        ],
        "repair_orders": [
            {
                "id": r.id,
                "bay_id": r.bay_id,
                "vehicle": r.vehicle,
                "customer_name": r.customer_name,
                "required_part_id": r.required_part_id,
                "required_qty": r.required_qty,
                "required_cert": r.required_cert,
                "duration_minutes": r.duration_minutes,
                "scheduled_window": r.scheduled_window,
                "priority": r.priority,
                "same_day_sla": r.same_day_sla,
                "status": r.status,
                "labour_rate": r.labour_rate,
                "notes": r.notes,
            }
            for r in ros
        ],
        "locks": lock_items,
        "audit_logs": [
            {
                "id": a.id,
                "run_id": a.run_id,
                "timestamp": a.timestamp.isoformat(),
                "ro_id": a.ro_id,
                "bay_id": a.bay_id,
                "part_id": a.part_id,
                "scenario_type": a.scenario_type,
                "outcome": a.outcome,
                "decision_latency_ms": a.decision_latency_ms,
                "net_savings_usd": a.net_savings_usd,
                "gross_recovered_usd": a.gross_recovered_usd,
                "courier_cost_usd": a.courier_cost_usd,
                "swap_buffer_usd": a.swap_buffer_usd,
                "approver_id": a.approver_id,
                "constraints_checked": json.loads(a.constraints_checked),
                "rationale": a.rationale,
            }
            for a in audits
        ],
        "dead_letter_queue": [
            {
                "id": d.id,
                "run_id": d.run_id,
                "ro_id": d.ro_id,
                "endpoint": d.endpoint,
                "attempts": d.attempts,
                "error_message": d.error_message,
                "alert_dispatched": d.alert_dispatched,
                "created_at": d.created_at.isoformat(),
            }
            for d in dlq
        ],
        "cumulative_net_saved_usd": total_saved,
        "total_audit_runs": len(all_audits),
        "fixed_ops_kpis": {
            "bay_utilization_pct": bay_utilization_pct,
            "tech_efficiency_pct": tech_efficiency_pct,
            "csi_risk_score": csi_risk_score,
        },
    }


@app.post("/api/resolve", response_model=ResolutionResult)
def resolve_shortage(req: ResolveRequest, db: Session = Depends(get_db)) -> ResolutionResult:
    try:
        return run_resolver_pipeline(
            db=db,
            ro_id=req.ro_id,
            part_id=req.part_id,
            qty=req.qty,
            scenario=req.scenario,
            custom_bay_id=req.custom_bay_id,
            custom_duration_minutes=req.custom_duration_minutes,
            custom_labour_rate=req.custom_labour_rate,
            custom_courier_fee=req.custom_courier_fee,
            custom_eta_minutes=req.custom_eta_minutes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/copilot", response_model=CopilotResponse)
def copilot_chat(req: CopilotRequest, db: Session = Depends(get_db)) -> CopilotResponse:
    return answer_copilot_query(db=db, question=req.question, ro_id=req.ro_id)


@app.post("/api/autopilot/tick")
def autopilot_tick(tick_index: int = Query(default=0, ge=0), db: Session = Depends(get_db)) -> Dict[str, Any]:
    return run_autopilot_tick(db=db, tick_index=tick_index)


@app.post("/api/stress/race-condition")
def stress_race_condition(db: Session = Depends(get_db)) -> Dict[str, Any]:
    return run_concurrent_race_test(db=db)


@app.get("/api/audit-logs/export")
def export_audit_logs(format: Literal["csv", "json"] = Query(default="csv"), db: Session = Depends(get_db)):
    audits = db.query(AuditLog).order_by(AuditLog.id.desc()).all()
    if format.lower() == "json":
        payload = [
            {
                "run_id": a.run_id,
                "timestamp": a.timestamp.isoformat(),
                "ro_id": a.ro_id,
                "bay_id": a.bay_id,
                "part_id": a.part_id,
                "scenario_type": a.scenario_type,
                "outcome": a.outcome,
                "decision_latency_ms": a.decision_latency_ms,
                "net_savings_usd": a.net_savings_usd,
                "approver_id": a.approver_id,
                "constraints_checked": json.loads(a.constraints_checked),
                "rationale": a.rationale,
            }
            for a in audits
        ]
        return JSONResponse(
            content=payload,
            headers={"Content-Disposition": "attachment; filename=iso42001_audit_log.json"},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "run_id",
            "timestamp",
            "ro_id",
            "bay_id",
            "part_id",
            "scenario_type",
            "outcome",
            "decision_latency_ms",
            "net_savings_usd",
            "approver_id",
            "rationale",
        ]
    )
    for a in audits:
        writer.writerow(
            [
                _csv_safe(a.run_id),
                _csv_safe(a.timestamp.isoformat()),
                _csv_safe(a.ro_id),
                _csv_safe(a.bay_id),
                _csv_safe(a.part_id),
                _csv_safe(a.scenario_type),
                _csv_safe(a.outcome),
                a.decision_latency_ms,
                a.net_savings_usd,
                _csv_safe(a.approver_id or ""),
                _csv_safe(a.rationale),
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=iso42001_audit_log.csv"},
    )


def _require_manager_role(x_role: str = Header(default="MANAGER", alias="X-Role")) -> str:
    role = x_role.strip().upper()
    if role != "MANAGER":
        raise HTTPException(
            status_code=403,
            detail="Service Manager role required to authorize or reject transfers above $75.",
        )
    return role


def _decide_lock(
    db: Session,
    lock_id: str,
    decision: ManagerDecisionRequest,
    approve: bool,
) -> Dict[str, Any]:
    """Idempotently transition an active or pending inventory lock and resume LangGraph HITL."""
    lock = db.query(InventoryLock).filter(InventoryLock.id == lock_id).first()
    if not lock:
        raise HTTPException(status_code=404, detail=f"Lock {lock_id} not found")
    if lock.status not in ("PENDING_MANAGER", "ACTIVE_HOLD"):
        raise HTTPException(
            status_code=409,
            detail=f"Lock {lock_id} already transitioned ({lock.status})",
        )

    if not approve:
        inv = (
            db.query(PartInventory)
            .filter(PartInventory.store_id == lock.store_id, PartInventory.part_id == lock.part_id)
            .first()
        )
        if inv:
            inv.reserved_qty = max(0, inv.reserved_qty - lock.qty)

    lock.status = "APPROVED" if approve else "REJECTED"
    lock.approver_id = decision.approver_id
    db.commit()

    resumed = resume_manager_gate_workflow(
        db=db,
        lock_id=lock_id,
        approve=approve,
        approver_id=decision.approver_id,
    )
    if resumed is not None:
        return {
            "status": lock.status,
            "lock_id": lock_id,
            "outcome": resumed.outcome,
            "approver_id": resumed.approver_id or decision.approver_id,
            "customer_sms": resumed.customer_sms,
            "resolution": resumed.model_dump(),
        }

    ro = db.query(RepairOrder).filter(RepairOrder.id == lock.ro_id).first()
    if ro:
        ro.status = "RECOVERED" if approve else "ESCALATED"

    bay = db.query(ServiceBay).filter(ServiceBay.id == ro.bay_id).first() if ro else None
    if bay:
        bay.status = "RECOVERED" if approve else "STALLED"

    latest_audit = (
        db.query(AuditLog)
        .filter(AuditLog.ro_id == lock.ro_id)
        .order_by(AuditLog.id.desc())
        .first()
    )
    if latest_audit:
        latest_audit.approver_id = (
            decision.approver_id if approve else f"REJECTED BY {decision.approver_id}"
        )
        latest_audit.outcome = (
            "MANAGER_APPROVED_DISPATCH" if approve else "MANAGER_REJECTED_HOLD"
        )
        if not approve:
            latest_audit.net_savings_usd = 0.0

    db.commit()

    store = db.query(Store).filter(Store.id == lock.store_id).first()
    outcome_str = "MANAGER_APPROVED_DISPATCH" if approve else "MANAGER_REJECTED_HOLD"
    customer_sms = (
        _build_customer_sms(
            ro=ro,
            part_id=lock.part_id,
            outcome=outcome_str if approve else "HUMAN_HANDOFF_PRESERVED",
            selected_store={
                "store_name": store.name if store else lock.store_id,
                "eta_minutes": lock.eta_minutes,
            },
            requires_manager=False,
        )
        if ro
        else {}
    )
    return {
        "status": lock.status,
        "lock_id": lock_id,
        "outcome": outcome_str,
        "approver_id": decision.approver_id if approve else f"REJECTED BY {decision.approver_id}",
        "customer_sms": customer_sms,
    }


@app.post("/api/customer-sms/acknowledge")
def acknowledge_customer_sms(
    req: CustomerSmsAckRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    ro = db.query(RepairOrder).filter(RepairOrder.id == req.ro_id).first()
    if not ro:
        raise HTTPException(status_code=404, detail=f"Repair order {req.ro_id} not found")
    if "Customer SMS acknowledged" not in ro.notes:
        ro.notes = f"{ro.notes} [Customer SMS acknowledged]"
    audit = (
        db.query(AuditLog)
        .filter(AuditLog.run_id == req.run_id)
        .first()
        if req.run_id
        else db.query(AuditLog).filter(AuditLog.ro_id == req.ro_id).order_by(AuditLog.id.desc()).first()
    )
    if audit and "[Customer SMS Confirmed]" not in audit.rationale:
        audit.rationale = f"{audit.rationale} [Customer SMS Confirmed]"
    db.commit()
    return {"status": "CUSTOMER_CONFIRMED", "ro_id": req.ro_id}


@app.post("/api/locks/{lock_id}/approve")
def approve_lock(
    lock_id: str,
    decision: ManagerDecisionRequest,
    db: Session = Depends(get_db),
    _role: str = Depends(_require_manager_role),
) -> Dict[str, Any]:
    return _decide_lock(db=db, lock_id=lock_id, decision=decision, approve=True)


@app.post("/api/locks/{lock_id}/reject")
def reject_lock(
    lock_id: str,
    decision: ManagerDecisionRequest,
    db: Session = Depends(get_db),
    _role: str = Depends(_require_manager_role),
) -> Dict[str, Any]:
    return _decide_lock(db=db, lock_id=lock_id, decision=decision, approve=False)


@app.get("/api/events")
async def stream_events(request: Request):
    """Server-Sent Events endpoint pushing live Fixed-Ops state updates."""
    sub_queue = event_bus.subscribe()

    async def _event_generator():
        try:
            yield f"data: {json.dumps({'event_type': 'SSE_CONNECTED'})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = sub_queue.get_nowait()
                    yield f"data: {payload}\n\n"
                except queue.Empty:
                    await asyncio.sleep(0.5)
                    yield ": keepalive\n\n"
        finally:
            event_bus.unsubscribe(sub_queue)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/reset")
def reset_simulation(db: Session = Depends(get_db)) -> Dict[str, str]:
    seed_database(db, reset=True)
    event_bus.publish("SIMULATION_RESET", {"status": "reset"})
    return {"status": "reset", "message": "Dealership 3-store state reset to Bay 04 RO #4821 baseline."}


@app.post("/api/economics")
def calculate_economics(params: EconomicsParams) -> Dict[str, Any]:
    exposure_min = round(
        params.active_bays * params.events_per_bay_min * params.avg_idle_hours * params.labour_rate
    )
    exposure_max = round(
        params.active_bays * params.events_per_bay_max * params.avg_idle_hours * params.labour_rate
    )
    recoverable_min = round(exposure_min * params.recovery_rate_min)
    recoverable_max = round(exposure_max * params.recovery_rate_max)
    recoverable_mid = round((recoverable_min + recoverable_max) / 2.0)
    return {
        "exposure_min_usd": exposure_min,
        "exposure_max_usd": exposure_max,
        "recoverable_min_usd": recoverable_min,
        "recoverable_max_usd": recoverable_max,
        "recoverable_mid_usd": recoverable_mid,
        "formula": (
            f"{params.active_bays} bays x ({params.events_per_bay_min:.1f}-{params.events_per_bay_max:.1f}) "
            f"x {params.avg_idle_hours:.1f}h x ${params.labour_rate:.0f} = "
            f"${exposure_min/1000:.1f}K-${exposure_max/1000:.1f}K"
        ),
    }


FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    resolved_dist = FRONTEND_DIST.resolve()
    assets_dir = resolved_dist / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found")
        target = (resolved_dist / full_path).resolve()
        if (
            full_path
            and target.is_relative_to(resolved_dist)
            and target.exists()
            and target.is_file()
        ):
            return FileResponse(str(target))
        return FileResponse(str(resolved_dist / "index.html"))
