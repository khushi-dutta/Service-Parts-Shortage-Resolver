from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, contextmanager
import csv
import io
import json
import os
from pathlib import Path
import queue
import time
from typing import Any, Dict, Generator, Literal, Optional
import uuid
from urllib.parse import quote

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import httpx
from sqlalchemy.orm import Session

from .agents import (
    _expire_stale_locks,
    answer_copilot_query,
    replan_shortage_workflow,
    resume_manager_gate_workflow,
    run_autopilot_tick,
    run_concurrent_race_test,
    run_resolver_pipeline,
)
from .apc_contracts import build_apc_contract_preview
from .arc_client import get_arc_client, get_integration_mode
from .benchmarking import INDUSTRY_BENCHMARKS, compute_cross_store_benchmarking
from .challenge import run_beat_popcorn_challenge
from .csv_importer import (
    SAMPLE_DEALERSHIP_CSV,
    clear_csv_sandboxes,
    find_csv_sandbox_for_lock,
    find_csv_sandbox_for_ro,
    find_csv_sandbox_for_run,
    get_csv_sandbox,
    validate_and_import_dealership_csv,
)
from .database import (
    AuditLog,
    DeadLetterEvent,
    InventoryLock,
    PartInventory,
    RepairOrder,
    ReservationAttempt,
    ServiceBay,
    SessionLocal,
    Store,
    Technician,
    init_db,
    utcnow,
)
from .db_locking import begin_atomic_tx, lock_inventory_row
from .domain_fitment import clear_imported_fitments
from .events import event_bus
from .models import (
    AuthSessionRequest,
    ChallengeRequest,
    CompanionConfirmRequest,
    CopilotRequest,
    CopilotResponse,
    CsvImportRequest,
    CustomerSmsAckRequest,
    EconomicsParams,
    ManagerAuthRequest,
    ManagerDecisionRequest,
    ReconcileRequest,
    ReplanRequest,
    ResolutionResult,
    ResolveRequest,
)
from .qr_svg import get_lan_ip, render_qr_data_uri
from .scenarios import build_scenario_catalog
from .security import (
    assign_audit_chain_hashes,
    enforce_auth_rate_limit,
    enforce_race_rate_limit,
    enforce_resolve_rate_limit,
    issue_companion_token,
    issue_manager_token,
    issue_session_token,
    log_structured_event,
    verify_audit_chain,
    verify_authenticated_session,
    verify_companion_token,
    verify_manager_auth,
)
from .seed import seed_database
from .showcase import load_showcase
from .solver import warmup_solver
from .vpic_client import decode_vin_nhtsa


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        seed_database(db)
    finally:
        db.close()
    warmup_solver()
    yield


app = FastAPI(
    title="Service Parts Shortage Resolver",
    description="Constraint optimization with a persisted approval workflow and an optional AI assistant.",
    version="1.2.0",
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
    allow_headers=[
        "Content-Type",
        "X-Role",
        "X-Approver-Id",
        "Authorization",
        "X-Manager-Auth",
        "X-Request-ID",
    ],
)

_PUBLIC_API_PATHS = {
    "/api/health",
    "/api/auth/session",
    "/api/auth/manager-session",
}


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    request_id = (request.headers.get("X-Request-ID") or "").strip() or uuid.uuid4().hex[:12]
    request.state.request_id = request_id
    t0 = time.perf_counter()

    _is_customer_companion_endpoint = (
        request.url.path.startswith("/api/companion/")
        and not request.url.path.endswith("/qr")
    )

    if (
        request.url.path.startswith("/api/")
        and request.url.path not in _PUBLIC_API_PATHS
        and not _is_customer_companion_endpoint
        and request.method != "OPTIONS"
    ):
        try:
            request.state.session = verify_authenticated_session(
                authorization=request.headers.get("Authorization"),
                query_token=request.query_params.get("token"),
                x_role=request.headers.get("X-Role"),
            )
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    else:
        request.state.session = None

    response = await call_next(request)
    duration_ms = round((time.perf_counter() - t0) * 1000, 2)

    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"

    log_structured_event(
        "http_request",
        request_id=request_id,
        method=request.method,
        path=request.url.path,
        status_code=response.status_code,
        duration_ms=duration_ms,
    )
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
    return {
        "status": "ok",
        "service": "service-parts-shortage-resolver",
        "integration_mode": get_integration_mode(),
    }


def _scope_from_request(request: Optional[Request]) -> tuple[str, str]:
    sess = getattr(getattr(request, "state", None), "session", None) if request else None
    if isinstance(sess, dict):
        return (
            str(sess.get("tenant_id") or "TENANT-DEMO"),
            str(sess.get("store_id") or "STORE-01"),
        )
    return ("TENANT-DEMO", "STORE-01")


def _require_manager_role(
    x_role: Optional[str] = Header(default=None, alias="X-Role"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    x_manager_auth: Optional[str] = Header(default=None, alias="X-Manager-Auth"),
) -> str:
    if not isinstance(authorization, (str, type(None))) and not isinstance(x_manager_auth, (str, type(None))):
        role = (x_role or "MANAGER").strip().upper()
        if role != "MANAGER":
            raise HTTPException(
                status_code=403,
                detail="Service Manager role required to authorize, reject, import, or reset.",
            )
        return role

    return verify_manager_auth(
        authorization=authorization,
        x_manager_auth=x_manager_auth,
        x_role=x_role,
    )


@app.post("/api/auth/session")
def create_auth_session(
    req: AuthSessionRequest,
    _: None = Depends(enforce_auth_rate_limit),
) -> Dict[str, Any]:
    return issue_session_token(
        pin=req.pin,
        role=req.role,
        account_id=req.account_id,
    )


@app.post("/api/auth/manager-session")
def create_manager_session(
    req: ManagerAuthRequest,
    _: None = Depends(enforce_auth_rate_limit),
) -> Dict[str, Any]:
    return issue_manager_token(pin=req.pin, approver_id=req.approver_id)


@app.get("/api/scenarios")
def get_scenarios() -> Dict[str, Any]:
    return build_scenario_catalog()


@app.get("/api/vin/{vin}")
def lookup_vin_identity(vin: str) -> Dict[str, Any]:
    """Decode vehicle metadata via NHTSA vPIC (identity only; does not verify part fitment or stock)."""
    return decode_vin_nhtsa(vin)


_LIFECYCLE_LABELS = {
    "PROPOSED": "Proposed",
    "PENDING_APPROVAL": "Awaiting approval",
    "RESERVATION_PENDING": "Reservation pending",
    "RESERVED": "Reserved",
    "DISPATCH_PENDING": "Dispatch pending",
    "DISPATCHED": "Dispatched",
    "DELIVERED": "Part received",
    "COMPLETED": "Repair completed",
    "REJECTED": "Rejected",
    "CANCELLED": "Cancelled",
    "RELEASED": "Released",
    "EXPIRED": "Expired",
    "RECONCILE": "Reconcile",
}


def _lock_lifecycle_stage(lock: InventoryLock, attempt: Optional[ReservationAttempt]) -> str:
    if lock.status == "PENDING_MANAGER":
        return "PENDING_APPROVAL"
    if lock.status == "RECONCILE":
        return "RECONCILE"
    if lock.status in ("REJECTED", "CANCELLED", "RELEASED", "EXPIRED"):
        return lock.status
    if attempt and attempt.status == "RESERVATION_PENDING":
        return "RESERVATION_PENDING"
    if attempt and attempt.response_json:
        try:
            payload = json.loads(attempt.response_json)
            fulfill = payload.get("demo_fulfillment") or {}
            if fulfill.get("repair_completed"):
                return "COMPLETED"
            if fulfill.get("part_delivered"):
                return "DELIVERED"
            if fulfill.get("courier_status") == "DISPATCH_PENDING":
                return "DISPATCH_PENDING"
            if fulfill.get("courier_id"):
                return "DISPATCHED"
        except Exception:
            pass
    if lock.status in ("RESERVED", "APPROVED", "RECONCILED_RESERVED"):
        return "RESERVED"
    return "PROPOSED"


@app.get("/api/dashboard")
def get_dashboard(
    db: Session = Depends(get_db),
    request: Request = None,
    locks_limit: int = Query(default=25, ge=1, le=100),
    audits_limit: int = Query(default=20, ge=1, le=100),
    audits_offset: int = Query(default=0, ge=0),
) -> Dict[str, Any]:
    _expire_stale_locks(db)
    tenant_id, store_id = _scope_from_request(request)
    eff_locks_limit = locks_limit if isinstance(locks_limit, int) else 25
    eff_audits_limit = audits_limit if isinstance(audits_limit, int) else 20
    eff_audits_offset = audits_offset if isinstance(audits_offset, int) else 0
    stores = db.query(Store).filter(Store.tenant_id == tenant_id).order_by(Store.id).all()
    bays = (
        db.query(ServiceBay)
        .filter(ServiceBay.tenant_id == tenant_id)
        .order_by(ServiceBay.bay_number)
        .all()
    )
    techs = {
        t.id: t for t in db.query(Technician).filter(Technician.tenant_id == tenant_id).all()
    }
    store_ids = [s.id for s in stores]
    inventory = (
        db.query(PartInventory)
        .filter(PartInventory.store_id.in_(store_ids) if store_ids else True)
        .order_by(PartInventory.part_id, PartInventory.store_id)
        .all()
    )
    ros = (
        db.query(RepairOrder)
        .filter(RepairOrder.tenant_id == tenant_id)
        .order_by(RepairOrder.id)
        .all()
    )
    locks = (
        db.query(InventoryLock)
        .filter(InventoryLock.tenant_id == tenant_id)
        .order_by(InventoryLock.created_at.desc())
        .limit(eff_locks_limit)
        .all()
    )
    audits = (
        db.query(AuditLog)
        .filter(AuditLog.tenant_id == tenant_id)
        .order_by(AuditLog.id.desc())
        .offset(eff_audits_offset)
        .limit(eff_audits_limit)
        .all()
    )
    dlq = db.query(DeadLetterEvent).order_by(DeadLetterEvent.id.desc()).limit(10).all()

    now = utcnow()
    lock_items = []
    attempts = {
        a.lock_id: a
        for a in db.query(ReservationAttempt)
        .filter(ReservationAttempt.lock_id.in_([lk.id for lk in locks]))
        .all()
    }
    for lk in locks:
        exp = lk.expires_at
        if exp.tzinfo is None:
            from datetime import timezone
            exp = exp.replace(tzinfo=timezone.utc)
        ttl_remaining = max(0, int((exp - now).total_seconds()))
        att = attempts.get(lk.id)
        att_payload = {}
        if att and att.response_json:
            try:
                att_payload = json.loads(att.response_json)
            except Exception:
                att_payload = {}
        stage_code = _lock_lifecycle_stage(lk, att)
        lock_items.append(
            {
                "id": lk.id,
                "operation_id": lk.id,
                "run_id": lk.run_id,
                "provider_reference": att_payload.get("provider_reference") or att_payload.get("reservation_id"),
                "attempt_status": att.status if att else None,
                "lifecycle_stage": stage_code,
                "lifecycle_label": _LIFECYCLE_LABELS.get(stage_code, stage_code),
                "demo_fulfillment": att_payload.get("demo_fulfillment"),
                "ro_id": lk.ro_id,
                "store_id": lk.store_id,
                "part_id": lk.part_id,
                "qty": lk.qty,
                "courier_fee": lk.courier_fee,
                "eta_minutes": lk.eta_minutes,
                "status": lk.status,
                "plan_version": lk.plan_version,
                "state_version": lk.state_version,
                "assigned_bay_id": lk.assigned_bay_id,
                "requires_manager": lk.requires_manager,
                "approver_id": lk.approver_id,
                "ttl_remaining_seconds": ttl_remaining,
                "created_at": lk.created_at.isoformat(),
            }
        )

    all_audits = db.query(AuditLog).filter(AuditLog.tenant_id == tenant_id).all()
    total_saved = round(sum(a.net_savings_usd for a in all_audits), 2)
    audit_verification = verify_audit_chain(db)

    stalled_count = sum(1 for b in bays if b.status == "STALLED")
    recovered_count = sum(1 for b in bays if b.status in ("RECOVERED", "LOCKED_VIP"))
    total_bays = max(1, len(bays))
    bay_utilization_pct = round(((total_bays - stalled_count) / total_bays) * 100, 1)
    tech_efficiency_pct = round(min(99.0, 86.0 + recovered_count * 4.5 - stalled_count * 5.0), 1)
    csi_risk_score = "LOW" if stalled_count == 0 else ("MODERATE" if stalled_count == 1 else "ELEVATED")

    home_store = next((s for s in stores if s.id == store_id), stores[0] if stores else None)
    store_tz = home_store.timezone_name if home_store else "America/Los_Angeles"

    part_counts: Dict[str, int] = {}
    replan_runs = 0
    feasible_runs = 0
    for a in all_audits:
        part_counts[a.part_id] = part_counts.get(a.part_id, 0) + 1
        if a.parent_run_id:
            replan_runs += 1
        if a.outcome in ("AUTONOMOUS_RECOVERED", "MANAGER_APPROVED_DISPATCH", "VIP_SLA_LOCKED", "DUPLICATE_LOCK_BLOCKED"):
            feasible_runs += 1
    top_shortage_part = max(part_counts.items(), key=lambda kv: kv[1])[0] if part_counts else "BC-902"

    store_payloads = [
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
    ]

    return {
        "integration_mode": get_integration_mode(),
        "demo_showcase_loaded": any(a.scenario_type == "synthetic_showcase_history" for a in all_audits),
        "tenant_id": tenant_id,
        "store_id": store_id,
        "store_timezone": store_tz,
        "shortage_analytics": {
            "total_runs": len(all_audits),
            "feasible_rate_pct": round((feasible_runs / max(1, len(all_audits))) * 100, 1),
            "replanned_runs": replan_runs,
            "reconcile_locks": sum(1 for l in locks if l.status == "RECONCILE"),
            "top_shortage_part": top_shortage_part,
        },
        "cross_store_benchmarking": compute_cross_store_benchmarking(store_payloads),
        "industry_benchmarks": INDUSTRY_BENCHMARKS,
        "companion_confirmations": {
            rid: rec
            for (tid, rid), rec in _COMPANION_CONFIRMATIONS.items()
            if tid == tenant_id
        },
        "technicians": [
            {
                "id": t.id,
                "name": t.name,
                "certifications": [c.strip() for c in t.certifications.split(",") if c.strip()],
                "hourly_rate": t.hourly_rate,
            }
            for t in techs.values()
        ],
        "stores": store_payloads,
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
                "core_charge_usd": inv.core_charge_usd,
                "hazmat_class": inv.hazmat_class,
            }
            for inv in inventory
        ],
        "repair_orders": [
            {
                "id": r.id,
                "bay_id": r.bay_id,
                "vehicle": r.vehicle,
                "vin": r.vin,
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
                "prev_hash": a.prev_hash,
                "record_hash": a.record_hash,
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
        "audit_chain_valid": audit_verification["valid"],
        "fixed_ops_kpis": {
            "bay_utilization_pct": bay_utilization_pct,
            "tech_efficiency_pct": tech_efficiency_pct,
            "csi_risk_score": csi_risk_score,
        },
    }


@app.post("/api/resolve", response_model=ResolutionResult)
def resolve_shortage(
    req: ResolveRequest,
    db: Session = Depends(get_db),
    request: Request = None,
    _: None = Depends(enforce_resolve_rate_limit),
) -> ResolutionResult:
    if get_integration_mode() == "live" and (
        req.scenario != "bay04_standard"
        or req.custom_bay_id
        or req.custom_duration_minutes
        or req.custom_labour_rate
        or req.custom_courier_fee is not None
        or req.custom_eta_minutes
    ):
        raise HTTPException(status_code=403, detail="Simulation overrides are disabled in live mode.")
    tenant_id, store_id = _scope_from_request(request)
    if req.tenant_id and req.tenant_id != tenant_id and request is not None:
        raise HTTPException(status_code=403, detail="Cross-tenant override denied.")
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
            vin=req.vin,
            primary_bay_blocked=req.primary_bay_blocked,
            unavailable_intervals=[(item.start_minutes, item.end_minutes) for item in req.unavailable_intervals],
            promised_completion_minutes=req.promised_completion_minutes,
            vehicle_movable=req.vehicle_movable,
            required_lift_type=req.required_lift_type,
            tech_breaks=[(item.start_minutes, item.end_minutes) for item in req.tech_breaks],
            movement_minutes=req.movement_minutes,
            eta_uncertainty_minutes=req.eta_uncertainty_minutes,
            protect_eta_uncertainty=req.protect_eta_uncertainty,
            objective=req.objective,
            allow_circular=req.allow_circular,
            tenant_id=tenant_id,
            store_id=store_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/plans/{run_id}/replan", response_model=ResolutionResult)
def replan_shortage(
    run_id: str,
    req: ReplanRequest,
    request: Request,
    db: Session = Depends(get_db),
    _: None = Depends(enforce_resolve_rate_limit),
) -> ResolutionResult:
    tenant_id, store_id = _scope_from_request(request)
    sandbox = find_csv_sandbox_for_run(tenant_id, run_id)
    try:
        if sandbox:
            with sandbox.SessionLocal() as sdb:
                res = replan_shortage_workflow(
                    db=sdb,
                    run_id=run_id,
                    courier_eta_minutes=req.courier_eta_minutes,
                    courier_cost_usd=req.courier_cost_usd,
                    reason=req.reason,
                    expected_plan_version=req.expected_plan_version,
                    objective=req.objective,
                    disruption_type=req.disruption_type,
                    absent_tech_id=req.absent_tech_id,
                    stockout_store_id=req.stockout_store_id,
                    allow_circular=req.allow_circular,
                    tenant_id=tenant_id,
                    store_id=store_id,
                )
                sandbox.run_ids.add(res.run_id)
                if res.lock_id:
                    sandbox.lock_ids.add(res.lock_id)
                return res
        return replan_shortage_workflow(
            db=db,
            run_id=run_id,
            courier_eta_minutes=req.courier_eta_minutes,
            courier_cost_usd=req.courier_cost_usd,
            reason=req.reason,
            expected_plan_version=req.expected_plan_version,
            objective=req.objective,
            disruption_type=req.disruption_type,
            absent_tech_id=req.absent_tech_id,
            stockout_store_id=req.stockout_store_id,
            allow_circular=req.allow_circular,
            tenant_id=tenant_id,
            store_id=store_id,
        )
    except ValueError as exc:
        msg = str(exc)
        if msg.startswith("STALE_PLAN_VERSION") or msg.startswith("RECONCILE_REQUIRED"):
            raise HTTPException(status_code=409, detail=msg) from exc
        raise HTTPException(status_code=404, detail=msg) from exc


@app.post("/api/plans/{run_id}/disrupt", response_model=ResolutionResult)
def disrupt_plan(
    run_id: str,
    req: ReplanRequest,
    request: Request,
    db: Session = Depends(get_db),
    _: None = Depends(enforce_resolve_rate_limit),
) -> ResolutionResult:
    return replan_shortage(run_id=run_id, req=req, request=request, db=db)


@app.post("/api/challenge/compare")
def compare_challenge(
    req: ChallengeRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    try:
        if req.sandbox_id:
            sandbox = get_csv_sandbox(tenant_id, req.sandbox_id)
            if not sandbox:
                raise HTTPException(status_code=404, detail=f"Imported sandbox {req.sandbox_id} not found or reset.")
            with sandbox.SessionLocal() as sdb:
                return run_beat_popcorn_challenge(
                    db=sdb,
                    ro_id=req.ro_id,
                    scenario=req.scenario,
                    judge_store_id=req.judge_store_id,
                    judge_bay_id=req.judge_bay_id,
                    judge_tech_id=req.judge_tech_id,
                    allow_circular=req.allow_circular,
                    tenant_id=tenant_id,
                    promised_completion_minutes=req.promised_completion_minutes,
                )

        if req.scenario == "custom_shortage":
            active_ro = (
                db.query(RepairOrder)
                .filter(RepairOrder.id == req.ro_id, RepairOrder.tenant_id == tenant_id)
                .first()
            )
            if not active_ro:
                sandbox = find_csv_sandbox_for_ro(tenant_id, req.ro_id)
                if sandbox:
                    with sandbox.SessionLocal() as sdb:
                        return run_beat_popcorn_challenge(
                            db=sdb,
                            ro_id=req.ro_id,
                            scenario=req.scenario,
                            judge_store_id=req.judge_store_id,
                            judge_bay_id=req.judge_bay_id,
                            judge_tech_id=req.judge_tech_id,
                            allow_circular=req.allow_circular,
                            tenant_id=tenant_id,
                            promised_completion_minutes=req.promised_completion_minutes,
                        )

        return run_beat_popcorn_challenge(
            db=db,
            ro_id=req.ro_id,
            scenario=req.scenario,
            judge_store_id=req.judge_store_id,
            judge_bay_id=req.judge_bay_id,
            judge_tech_id=req.judge_tech_id,
            allow_circular=req.allow_circular,
            tenant_id=tenant_id,
            promised_completion_minutes=req.promised_completion_minutes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/scenarios/sample-csv")
def get_sample_dealership_csv() -> Dict[str, str]:
    return {
        "filename": "sample_dealership_scenario.csv",
        "csv_text": SAMPLE_DEALERSHIP_CSV,
    }


@app.post("/api/scenarios/import-csv")
def import_dealership_csv(
    req: CsvImportRequest,
    request: Request,
    _: str = Depends(_require_manager_role),
) -> Dict[str, Any]:
    tenant_id, store_id = _scope_from_request(request)
    try:
        imported = validate_and_import_dealership_csv(db=None, csv_text=req.csv_text, tenant_id=tenant_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    resolution = None
    if req.auto_solve:
        sandbox = get_csv_sandbox(tenant_id, imported["sandbox_id"])
        if sandbox:
            with sandbox.SessionLocal() as sdb:
                res = run_resolver_pipeline(
                    db=sdb,
                    ro_id=imported["primary_stalled_ro_id"],
                    part_id=imported["part_id"],
                    qty=1,
                    scenario="custom_shortage",
                    custom_bay_id=imported["bay_id"],
                    promised_completion_minutes=imported["promised_completion_minutes"],
                    tenant_id=tenant_id,
                    store_id=store_id,
                )
                sandbox.run_ids.add(res.run_id)
                if res.lock_id:
                    sandbox.lock_ids.add(res.lock_id)
                resolution = res.model_dump()

    return {
        **imported,
        "resolution": resolution,
    }


_COMPANION_CONFIRMATIONS: Dict[tuple[str, str], Dict[str, Any]] = {}


def _require_companion_token(
    ro_id: str,
    token: Optional[str] = Query(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, str]:
    return verify_companion_token(
        expected_ro_id=ro_id,
        authorization=authorization,
        query_token=token,
    )


def _build_companion_state(db: Session, ro_id: str, tenant_id: str = "TENANT-DEMO") -> Dict[str, Any]:
    ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id, RepairOrder.tenant_id == tenant_id).first()
    if not ro:
        raise HTTPException(status_code=404, detail=f"Repair order {ro_id} not found")
    latest_audit = (
        db.query(AuditLog)
        .filter(AuditLog.ro_id == ro_id, AuditLog.tenant_id == tenant_id)
        .order_by(AuditLog.id.desc())
        .first()
    )
    latest_lock = (
        db.query(InventoryLock)
        .filter(InventoryLock.ro_id == ro_id, InventoryLock.tenant_id == tenant_id)
        .order_by(InventoryLock.created_at.desc())
        .first()
    )
    attempt = db.get(ReservationAttempt, latest_lock.id) if latest_lock else None
    stage_code = _lock_lifecycle_stage(latest_lock, attempt) if latest_lock else ("COMPLETED" if ro.status == "COMPLETED" else "PROPOSED")

    fulfill: Dict[str, Any] = {}
    if attempt and attempt.response_json:
        try:
            fulfill = (json.loads(attempt.response_json) or {}).get("demo_fulfillment") or {}
        except Exception:
            fulfill = {}

    step_num = 0
    if stage_code in ("RESERVED", "DISPATCH_PENDING"):
        step_num = 1
    elif stage_code == "DISPATCHED":
        step_num = 2
    elif stage_code == "DELIVERED":
        step_num = 3
    elif stage_code == "COMPLETED" or fulfill.get("repair_completed") or ro.status == "COMPLETED":
        step_num = 4
    elif latest_audit and latest_audit.net_savings_usd > 0:
        step_num = 1

    finish_clock = None
    if latest_audit and latest_audit.schedule_after_json:
        try:
            sched = json.loads(latest_audit.schedule_after_json)
            resume_row = next((s for s in sched if s.get("ro_id") == ro_id and s.get("state") in ("PROPOSED_RESUME", "CASCADE_BAY", "PRIORITY_ACTIVE")), None)
            if resume_row and resume_row.get("slot"):
                finish_clock = str(resume_row["slot"]).split("–")[-1]
        except Exception:
            pass

    from .sustainability import compute_courier_sustainability, get_circular_listings
    store_obj = db.query(Store).filter(Store.id == latest_lock.store_id).first() if latest_lock else None
    fleet = compute_courier_sustainability(
        latest_lock.store_id if latest_lock else "STORE-03",
        store_obj.distance_miles if store_obj else 6.2,
    )
    circular = get_circular_listings(ro.required_part_id)

    return {
        "ro_id": ro.id,
        "vehicle": ro.vehicle,
        "customer_name": ro.customer_name,
        "bay_id": ro.bay_id,
        "part_id": ro.required_part_id,
        "lifecycle_stage": stage_code,
        "lifecycle_label": _LIFECYCLE_LABELS.get(stage_code, stage_code),
        "step_number": step_num,
        "promised_clock": finish_clock or (ro.scheduled_window.split("–")[-1] if "–" in ro.scheduled_window else "17:00"),
        "eta_minutes": latest_lock.eta_minutes if latest_lock else 45,
        "courier_mode": fleet["courier_mode"],
        "co2_avoided_kg": fleet["co2_avoided_kg"],
        "courier_reference": fulfill.get("courier_id"),
        "mpi_note": f"Technician inspection confirmed {ro.required_part_id} replacement on {ro.bay_id}.",
        "circular_offer": circular[0] if circular else None,
        "customer_confirmation": _COMPANION_CONFIRMATIONS.get((tenant_id, ro.id)),
        "updated_at": utcnow().isoformat(),
    }


@app.get("/api/companion/{ro_id}")
def get_companion_status(
    ro_id: str,
    claims: Dict[str, str] = Depends(_require_companion_token),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    tenant_id = claims["tenant_id"]
    sandbox_id = claims.get("sandbox_id") or ""
    if sandbox_id:
        sandbox = get_csv_sandbox(tenant_id, sandbox_id)
        if not sandbox:
            raise HTTPException(status_code=404, detail=f"Repair order {ro_id} scenario not found or reset")
        with sandbox.SessionLocal() as sdb:
            return _build_companion_state(sdb, ro_id, tenant_id=tenant_id)
    return _build_companion_state(db, ro_id, tenant_id=tenant_id)


@app.get("/api/companion/{ro_id}/qr")
def get_companion_qr(
    ro_id: str,
    request: Request,
    origin: Optional[str] = Query(default=None),
    sandbox_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    used_sandbox_id: Optional[str] = None
    ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id, RepairOrder.tenant_id == tenant_id).first()
    if sandbox_id:
        sb = get_csv_sandbox(tenant_id, sandbox_id)
        if not sb or ro_id not in sb.ro_ids:
            raise HTTPException(status_code=404, detail=f"Repair order {ro_id} not found in imported scenario")
        used_sandbox_id = sb.sandbox_id
    elif not ro:
        sb = find_csv_sandbox_for_ro(tenant_id, ro_id)
        if not sb:
            raise HTTPException(status_code=404, detail=f"Repair order {ro_id} not found")
        used_sandbox_id = sb.sandbox_id

    tok_info = issue_companion_token(ro_id=ro_id, tenant_id=tenant_id, sandbox_id=used_sandbox_id)
    companion_token = tok_info["token"]

    lan_ip = get_lan_ip()
    req_port = request.url.port or 8001
    scheme = request.url.scheme or "http"
    encoded_ro = quote(ro_id, safe="")
    encoded_tok = quote(companion_token, safe="")
    companion_path = f"/companion/{encoded_ro}?token={encoded_tok}"
    lan_url = f"{scheme}://{lan_ip}:{req_port}{companion_path}"
    base = (origin or "").strip().rstrip("/")
    if not base or "127.0.0.1" in base or "localhost" in base:
        target_url = lan_url
    else:
        target_url = f"{base}{companion_path}"
    return {
        "ro_id": ro_id,
        "companion_token": companion_token,
        "expires_in": tok_info["expires_in"],
        "companion_path": companion_path,
        "lan_ip": lan_ip,
        "lan_url": lan_url,
        "qr_url": target_url,
        "svg_data_uri": render_qr_data_uri(target_url),
    }


@app.post("/api/companion/{ro_id}/confirm")
def confirm_from_companion(
    ro_id: str,
    req: CompanionConfirmRequest,
    claims: Dict[str, str] = Depends(_require_companion_token),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    tenant_id = claims["tenant_id"]
    sandbox_id = claims.get("sandbox_id") or ""

    def _apply(target_db: Session) -> Dict[str, Any]:
        ro = target_db.query(RepairOrder).filter(RepairOrder.id == ro_id, RepairOrder.tenant_id == tenant_id).first()
        if not ro:
            raise HTTPException(status_code=404, detail=f"Repair order {ro_id} not found")
        record = {
            "action": req.action,
            "note": req.note or "Confirmed via Customer Mobile Companion",
            "confirmed_at": utcnow().isoformat(),
        }
        _COMPANION_CONFIRMATIONS[(tenant_id, ro_id)] = record
        if f"[Companion:{req.action}]" not in (ro.notes or ""):
            ro.notes = f"{ro.notes} [Companion:{req.action}]".strip()
            target_db.commit()
        event_bus.publish("COMPANION_UPDATE", {"ro_id": ro_id, "tenant_id": tenant_id, **record})
        return {"status": "CONFIRMED", "ro_id": ro_id, **record}

    if sandbox_id:
        sb = get_csv_sandbox(tenant_id, sandbox_id)
        if not sb:
            raise HTTPException(status_code=404, detail=f"Repair order {ro_id} scenario not found or reset")
        with sb.SessionLocal() as sdb:
            return _apply(sdb)
    return _apply(db)


@app.get("/api/companion/{ro_id}/events")
async def stream_companion_events(
    ro_id: str,
    request: Request,
    claims: Dict[str, str] = Depends(_require_companion_token),
):
    tenant_id = claims["tenant_id"]
    sub_queue = event_bus.subscribe()

    async def _gen():
        try:
            yield f"data: {json.dumps({'event_type': 'COMPANION_CONNECTED', 'ro_id': ro_id})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    raw_payload = sub_queue.get_nowait()
                    try:
                        parsed = json.loads(raw_payload)
                    except Exception:
                        continue
                    evt_type = parsed.get("event_type")
                    data = parsed.get("data") if isinstance(parsed.get("data"), dict) else parsed
                    evt_ro = data.get("ro_id") or parsed.get("ro_id")
                    evt_tenant = data.get("tenant_id") if "tenant_id" in data else parsed.get("tenant_id")
                    if evt_ro != ro_id:
                        continue
                    if evt_tenant is not None and evt_tenant != tenant_id:
                        continue
                    scoped_evt = {
                        "event_type": evt_type,
                        "ro_id": ro_id,
                        "timestamp": parsed.get("timestamp"),
                    }
                    for field in ("lifecycle_stage", "action"):
                        val = data.get(field) if field in data else parsed.get(field)
                        if val is not None:
                            scoped_evt[field] = val
                    yield f"data: {json.dumps(scoped_evt)}\n\n"
                except queue.Empty:
                    await asyncio.sleep(0.5)
                    yield ": keepalive\n\n"
        finally:
            event_bus.unsubscribe(sub_queue)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/audit-logs")
def list_audit_logs(
    request: Request,
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ro_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    q = db.query(AuditLog).filter(AuditLog.tenant_id == tenant_id)
    if ro_id:
        q = q.filter(AuditLog.ro_id == ro_id)
    total = q.count()
    rows = q.order_by(AuditLog.id.desc()).offset(offset).limit(limit).all()
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": a.id,
                "run_id": a.run_id,
                "plan_version": a.plan_version,
                "parent_run_id": a.parent_run_id,
                "timestamp": a.timestamp.isoformat(),
                "ro_id": a.ro_id,
                "bay_id": a.bay_id,
                "part_id": a.part_id,
                "scenario_type": a.scenario_type,
                "outcome": a.outcome,
                "decision_latency_ms": a.decision_latency_ms,
                "net_savings_usd": a.net_savings_usd,
                "approver_id": a.approver_id,
                "rationale": a.rationale,
                "what_changed": json.loads(a.what_changed_json or "{}"),
            }
            for a in rows
        ],
    }


@app.post("/api/copilot", response_model=CopilotResponse)
def copilot_chat(req: CopilotRequest, db: Session = Depends(get_db)) -> CopilotResponse:
    return answer_copilot_query(
        db=db,
        question=req.question,
        ro_id=req.ro_id,
        thread_id=req.thread_id,
    )


@app.post("/api/autopilot/tick")
def autopilot_tick(tick_index: int = Query(default=0, ge=0), db: Session = Depends(get_db)) -> Dict[str, Any]:
    if get_integration_mode() == "live":
        raise HTTPException(status_code=403, detail="This simulation endpoint is disabled in live mode.")
    return run_autopilot_tick(db=db, tick_index=tick_index)


@app.post("/api/stress/race-condition")
def stress_race_condition(
    db: Session = Depends(get_db),
    _: None = Depends(enforce_race_rate_limit),
) -> Dict[str, Any]:
    if get_integration_mode() == "live":
        raise HTTPException(status_code=403, detail="This simulation endpoint is disabled in live mode.")
    return run_concurrent_race_test(db=db)


@app.get("/api/audit-logs/verify")
def verify_audit_logs(db: Session = Depends(get_db)) -> Dict[str, Any]:
    return verify_audit_chain(db)


@app.get("/api/audit-logs/export")
def export_audit_logs(
    format: Literal["csv", "json"] = Query(default="csv"),
    db: Session = Depends(get_db),
    request: Request = None,
):
    tenant_id, _ = _scope_from_request(request)
    audits = db.query(AuditLog).filter(AuditLog.tenant_id == tenant_id).order_by(AuditLog.id.desc()).all()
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
                "prev_hash": a.prev_hash,
                "record_hash": a.record_hash,
            }
            for a in audits
        ]
        return JSONResponse(
            content=payload,
            headers={"Content-Disposition": "attachment; filename=audit_log.json"},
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
            "prev_hash",
            "record_hash",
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
                _csv_safe(a.prev_hash),
                _csv_safe(a.record_hash),
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=audit_log.csv"},
    )


def _decide_lock(
    db: Session,
    lock_id: str,
    decision: ManagerDecisionRequest,
    approve: bool,
    tenant_id: str = "TENANT-DEMO",
) -> Dict[str, Any]:
    """Idempotently transition an active or pending inventory lock and resume workflow."""
    _expire_stale_locks(db)
    try:
        begin_atomic_tx(db, advisory_key=f"manager-decision:{lock_id}")
        lock = (
            db.query(InventoryLock)
            .filter(InventoryLock.id == lock_id, InventoryLock.tenant_id == tenant_id)
            .with_for_update()
            .first()
        )
        if not lock:
            raise HTTPException(status_code=404, detail=f"Lock {lock_id} not found")
        if decision.expected_plan_version is not None and lock.plan_version != decision.expected_plan_version:
            raise HTTPException(
                status_code=409,
                detail=f"Stale plan version (expected v{decision.expected_plan_version}, active is v{lock.plan_version}). Reload the latest recommendation.",
            )
        if lock.status != "PENDING_MANAGER":
            raise HTTPException(
                status_code=409,
                detail=f"Lock {lock_id} already transitioned ({lock.status})",
            )

        if not approve:
            inv = lock_inventory_row(db, lock.store_id, lock.part_id)
            if inv:
                inv.reserved_qty = max(0, inv.reserved_qty - lock.qty)

        lock.status = "APPROVED" if approve else "REJECTED"
        lock.approver_id = decision.approver_id
        lock.state_version += 1
        db.commit()
    except Exception:
        db.rollback()
        raise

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

    if approve:
        lock.status = "RECONCILE"
        db.commit()
    raise HTTPException(status_code=409, detail="Workflow checkpoint is missing. Review the reservation before continuing.")


@contextmanager
def _session_for_lock(db: Session, tenant_id: str, lock_id: str) -> Generator[Session, None, None]:
    sandbox = find_csv_sandbox_for_lock(tenant_id, lock_id)
    if sandbox:
        with sandbox.SessionLocal() as sdb:
            yield sdb
    else:
        yield db


@app.post("/api/customer-sms/acknowledge")
def acknowledge_customer_sms(
    req: CustomerSmsAckRequest,
    db: Session = Depends(get_db),
    request: Request = None,
) -> Dict[str, Any]:
    if get_integration_mode() == "live":
        raise HTTPException(status_code=403, detail="This simulation endpoint is disabled in live mode.")
    tenant_id, _ = _scope_from_request(request)

    def _apply_ack(target_db: Session) -> Dict[str, Any]:
        ro = target_db.query(RepairOrder).filter(RepairOrder.id == req.ro_id, RepairOrder.tenant_id == tenant_id).first()
        if not ro:
            raise HTTPException(status_code=404, detail=f"Repair order {req.ro_id} not found")
        if "Simulated customer reply recorded" not in ro.notes:
            ro.notes = f"{ro.notes} [Simulated customer reply recorded]"
        audit = (
            target_db.query(AuditLog)
            .filter(AuditLog.run_id == req.run_id, AuditLog.tenant_id == tenant_id)
            .first()
            if req.run_id
            else target_db.query(AuditLog)
            .filter(AuditLog.ro_id == req.ro_id, AuditLog.tenant_id == tenant_id)
            .order_by(AuditLog.id.desc())
            .first()
        )
        if audit and "[Simulated SMS Reply]" not in audit.rationale:
            audit.rationale = f"{audit.rationale} [Simulated SMS Reply]"
            target_db.flush()
            assign_audit_chain_hashes(target_db, audit)
        target_db.commit()
        return {"status": "SIMULATED_REPLY_RECORDED", "ro_id": req.ro_id}

    sb = find_csv_sandbox_for_run(tenant_id, req.run_id) if req.run_id else None
    if not sb:
        active_ro = db.query(RepairOrder).filter(RepairOrder.id == req.ro_id, RepairOrder.tenant_id == tenant_id).first()
        if not active_ro:
            sb = find_csv_sandbox_for_ro(tenant_id, req.ro_id)
    if sb:
        with sb.SessionLocal() as sdb:
            return _apply_ack(sdb)
    return _apply_ack(db)


@app.post("/api/locks/{lock_id}/approve")
def approve_lock(
    lock_id: str,
    decision: ManagerDecisionRequest,
    db: Session = Depends(get_db),
    verified_approver: str = Depends(_require_manager_role),
    request: Request = None,
) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    effective_decision = decision
    if isinstance(verified_approver, str) and verified_approver.strip() and verified_approver != "MANAGER":
        effective_decision = ManagerDecisionRequest(
            approver_id=verified_approver,
            comment=decision.comment,
            expected_plan_version=decision.expected_plan_version,
        )
    with _session_for_lock(db, tenant_id, lock_id) as target_db:
        return _decide_lock(db=target_db, lock_id=lock_id, decision=effective_decision, approve=True, tenant_id=tenant_id)


@app.post("/api/locks/{lock_id}/reject")
def reject_lock(
    lock_id: str,
    decision: ManagerDecisionRequest,
    db: Session = Depends(get_db),
    verified_approver: str = Depends(_require_manager_role),
    request: Request = None,
) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    effective_decision = decision
    if isinstance(verified_approver, str) and verified_approver.strip() and verified_approver != "MANAGER":
        effective_decision = ManagerDecisionRequest(
            approver_id=verified_approver,
            comment=decision.comment,
            expected_plan_version=decision.expected_plan_version,
        )
    with _session_for_lock(db, tenant_id, lock_id) as target_db:
        return _decide_lock(db=target_db, lock_id=lock_id, decision=effective_decision, approve=False, tenant_id=tenant_id)


@app.post("/api/locks/{lock_id}/cancel")
def cancel_lock(
    lock_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    with _session_for_lock(db, tenant_id, lock_id) as target_db:
        return _cancel_lock_in_db(target_db, lock_id, tenant_id)


def _cancel_lock_in_db(db: Session, lock_id: str, tenant_id: str) -> Dict[str, Any]:
    begin_atomic_tx(db, advisory_key=f"manager-decision:{lock_id}")
    try:
        lock = (
            db.query(InventoryLock)
            .filter(InventoryLock.id == lock_id, InventoryLock.tenant_id == tenant_id)
            .with_for_update()
            .first()
        )
        if not lock:
            raise HTTPException(status_code=404, detail="Reservation lock not found")
        if lock.status in ("CANCELLED", "REJECTED", "RELEASED", "EXPIRED"):
            return {
                "lock_id": lock_id,
                "status": lock.status,
                "lifecycle_stage": _lock_lifecycle_stage(lock, db.get(ReservationAttempt, lock_id)),
                "lifecycle_label": _LIFECYCLE_LABELS.get(lock.status, lock.status),
            }
        attempt = db.get(ReservationAttempt, lock_id)
        if attempt and attempt.response_json:
            try:
                rec = json.loads(attempt.response_json)
                if (rec.get("demo_fulfillment") or {}).get("repair_completed"):
                    raise HTTPException(status_code=409, detail="Cannot cancel a completed repair.")
            except HTTPException:
                raise
            except Exception:
                pass
        if lock.status in ("APPROVED", "RESERVED", "RECONCILED_RESERVED"):
            try:
                cancel_res = get_arc_client().cancel_reservation(lock_id)
            except Exception as exc:
                cancel_res = {"status": "ERROR", "error": str(exc)}
            cancel_status = str(cancel_res.get("status") or "").upper()
            cancel_found = cancel_res.get("found")
            if cancel_status not in ("CANCELLED", "NOT_FOUND") and cancel_found is not False:
                lock.status = "RECONCILE"
                lock.state_version += 1
                if attempt:
                    attempt.status = "RECONCILE"
                db.add(
                    DeadLetterEvent(
                        run_id=lock.run_id or lock_id,
                        ro_id=lock.ro_id,
                        endpoint="inventory/cancel",
                        attempts=1,
                        error_message=f"Manual cancellation unconfirmed ({cancel_res}); local stock remains held.",
                        alert_dispatched=False,
                    )
                )
                db.commit()
                raise HTTPException(
                    status_code=409,
                    detail=f"External cancellation for {lock_id} did not confirm; lock moved to RECONCILE with stock kept held.",
                )

        inv = lock_inventory_row(db, lock.store_id, lock.part_id)
        if inv:
            inv.reserved_qty = max(0, inv.reserved_qty - lock.qty)
        lock.status = "CANCELLED"
        lock.state_version += 1
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    return {
        "lock_id": lock_id,
        "status": "CANCELLED",
        "lifecycle_stage": "CANCELLED",
        "lifecycle_label": _LIFECYCLE_LABELS["CANCELLED"],
    }


@app.get("/api/locks/{lock_id}/provider-status")
def lookup_lock_provider_status(
    lock_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    with _session_for_lock(db, tenant_id, lock_id) as target_db:
        lock = target_db.query(InventoryLock).filter(InventoryLock.id == lock_id, InventoryLock.tenant_id == tenant_id).first()
        attempt = target_db.get(ReservationAttempt, lock_id)
        if not lock:
            raise HTTPException(status_code=404, detail="Reservation lock not found")
        client = get_arc_client()
        provider_status = client.lookup_reservation_status(lock_id)
        return {
            "lock_id": lock_id,
            "operation_id": lock_id,
            "local_lock_status": lock.status,
            "local_attempt_status": attempt.status if attempt else "NONE",
            "integration_mode": get_integration_mode(),
            "provider_lookup": provider_status,
        }


@app.post("/api/locks/{lock_id}/retry-reserve")
def safe_retry_reserve(
    lock_id: str,
    db: Session = Depends(get_db),
    manager: str = Depends(_require_manager_role),
    request: Request = None,
) -> Dict[str, Any]:
    """Reconcile via status lookup first; only submit idempotent reserve if provider has no record."""
    tenant_id, _ = _scope_from_request(request)
    with _session_for_lock(db, tenant_id, lock_id) as target_db:
        return _safe_retry_in_db(target_db, lock_id, manager, tenant_id)


def _safe_retry_in_db(db: Session, lock_id: str, manager: str, tenant_id: str) -> Dict[str, Any]:
    begin_atomic_tx(db, advisory_key=f"manager-decision:{lock_id}")
    try:
        lock = (
            db.query(InventoryLock)
            .filter(InventoryLock.id == lock_id, InventoryLock.tenant_id == tenant_id)
            .with_for_update()
            .first()
        )
        attempt = db.get(ReservationAttempt, lock_id)
        if not lock:
            raise HTTPException(status_code=404, detail="Reservation lock not found")
        if lock.status not in ("RECONCILE", "PENDING_MANAGER"):
            raise HTTPException(status_code=409, detail=f"Lock {lock_id} is in {lock.status}; retry not applicable.")
        if attempt is None:
            attempt = ReservationAttempt(lock_id=lock_id, status="RECONCILE", response_json="{}")
            db.add(attempt)

        client = get_arc_client()
        lookup = client.lookup_reservation_status(lock_id)
        if lookup.get("found") and (lookup.get("reserved") or lookup.get("status") == "RESERVED"):
            confirmation = lookup
            reconciled_via = "provider_status_lookup"
        else:
            confirmation = client.reserve_part(
                lock.store_id,
                lock.part_id,
                lock.qty,
                lock.ro_id,
                idempotency_key=lock_id,
            )
            reconciled_via = "idempotent_retry"

        attempt.status = "CONFIRMED"
        attempt.response_json = json.dumps({**confirmation, "reconciled_via": reconciled_via, "verified_by": manager})
        lock.status = "APPROVED" if lock.requires_manager else "RESERVED"
        lock.approver_id = lock.approver_id or manager
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=502, detail=f"Provider retry failed: {exc}") from exc

    return {
        "lock_id": lock_id,
        "operation_id": lock_id,
        "status": lock.status,
        "reconciled_via": reconciled_via,
        "provider_reference": confirmation.get("provider_reference") or confirmation.get("reservation_id"),
    }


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


@app.post("/api/demo/showcase")
def load_demo_showcase(request: Request, db: Session = Depends(get_db), _: str = Depends(_require_manager_role)) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    if get_integration_mode() == "live" or tenant_id != "TENANT-DEMO":
        raise HTTPException(status_code=403, detail="Showcase fixtures are only available in the demo tenant outside live mode.")
    result = load_showcase(db)
    event_bus.publish("SHOWCASE_LOADED", result)
    return result


@app.post("/api/reset")
def reset_simulation(db: Session = Depends(get_db), _: str = Depends(_require_manager_role)) -> Dict[str, str]:
    if get_integration_mode() == "live":
        raise HTTPException(status_code=403, detail="Simulation reset is disabled in live mode.")
    seed_database(db, reset=True)
    _COMPANION_CONFIRMATIONS.clear()
    clear_imported_fitments()
    clear_csv_sandboxes()
    event_bus.publish("SIMULATION_RESET", {"status": "reset"})
    return {"status": "reset", "message": "Dealership 3-store state reset to Bay 04 RO #4821 baseline."}


@app.get("/api/benchmarking")
def get_benchmarking(db: Session = Depends(get_db), request: Request = None) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    stores = db.query(Store).filter(Store.tenant_id == tenant_id).order_by(Store.id).all()
    store_payloads = [{"id": s.id, "name": s.name} for s in stores]
    return {
        "cross_store_benchmarking": compute_cross_store_benchmarking(store_payloads),
        "industry_benchmarks": INDUSTRY_BENCHMARKS,
    }


@app.get("/api/apc/contracts")
def get_apc_contracts(
    ro_id: str = Query(default="RO #4821"),
    part_id: str = Query(default="BC-902"),
    store_id: str = Query(default="STORE-03"),
    bay_id: str = Query(default="BAY-04"),
    vin: str = Query(default="WA1VAAF77RD018421"),
    lock_id: Optional[str] = Query(default=None),
    eta_minutes: int = Query(default=45),
) -> Dict[str, Any]:
    return build_apc_contract_preview(
        ro_id=ro_id,
        bay_id=bay_id,
        part_id=part_id,
        store_id=store_id,
        vin=vin,
        lock_id=lock_id,
        eta_minutes=eta_minutes,
    )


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
        "estimate_only": True,
        "assumptions": "Hypothetical capacity value, not ROI or realized revenue. Excludes software, implementation, labor margin and transfer costs.",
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


@app.post("/api/locks/{lock_id}/reconcile")
def reconcile_reservation(
    lock_id: str,
    decision: ReconcileRequest,
    db: Session = Depends(get_db),
    manager: str = Depends(_require_manager_role),
    request: Request = None,
) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    with _session_for_lock(db, tenant_id, lock_id) as target_db:
        return _reconcile_in_db(target_db, lock_id, decision, manager, tenant_id)


def _reconcile_in_db(db: Session, lock_id: str, decision: ReconcileRequest, manager: str, tenant_id: str) -> Dict[str, Any]:
    begin_atomic_tx(db, advisory_key=f"manager-decision:{lock_id}")
    try:
        lock = (
            db.query(InventoryLock)
            .filter(InventoryLock.id == lock_id, InventoryLock.tenant_id == tenant_id)
            .with_for_update()
            .first()
        )
        attempt = db.get(ReservationAttempt, lock_id)
        if not lock:
            raise HTTPException(status_code=404, detail="Reservation lock not found")
        if lock.status != "RECONCILE":
            raise HTTPException(status_code=409, detail="Reservation has already been reconciled")
        if attempt is None:
            attempt = ReservationAttempt(lock_id=lock_id, response_json="{}")
            db.add(attempt)
        evidence = {
            "provider_reference": decision.provider_reference,
            "evidence": decision.evidence,
            "verified_by": manager,
            "verified_at": utcnow().isoformat(),
            "previous_response": json.loads(attempt.response_json),
        }
        if decision.outcome == "NOT_RESERVED":
            inventory = lock_inventory_row(db, lock.store_id, lock.part_id)
            if inventory:
                inventory.reserved_qty = max(0, inventory.reserved_qty - lock.qty)
            lock.status = "RELEASED"
        else:
            lock.status = "RECONCILED_RESERVED"
        attempt.status = decision.outcome
        attempt.response_json = json.dumps(evidence)
        lock.approver_id = manager
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "lock_id": lock_id,
        "status": lock.status,
        "evidence": evidence,
        "next_action": "Review current schedule before dispatch" if decision.outcome == "CONFIRMED" else "Run a new recovery plan",
    }


def _handle_fulfillment_action(
    lock_id: str,
    action: Literal[
        "queue-dispatch",
        "book-courier",
        "mark-delivered",
        "complete-repair",
        "send-update",
        "deliver-update",
    ],
    db: Session,
    tenant_id: str = "TENANT-DEMO",
) -> Dict[str, Any]:
    if get_integration_mode() == "live":
        raise HTTPException(status_code=403, detail="Simulated fulfillment is only available in demo/sandbox mode.")
    begin_atomic_tx(db, advisory_key=f"manager-decision:{lock_id}")
    try:
        lock = (
            db.query(InventoryLock)
            .filter(InventoryLock.id == lock_id, InventoryLock.tenant_id == tenant_id)
            .with_for_update()
            .first()
        )
        attempt = db.get(ReservationAttempt, lock_id)
        if not lock or not attempt or attempt.status not in ("CONFIRMED",):
            raise HTTPException(status_code=409, detail="A confirmed reservation is required.")
        receipt = json.loads(attempt.response_json)
        if not (receipt.get("reservation_id") or receipt.get("provider_reference")) or lock.status not in (
            "RESERVED",
            "APPROVED",
            "RECONCILED_RESERVED",
        ):
            raise HTTPException(status_code=409, detail="A confirmed reservation is required.")

        fulfillment = receipt.setdefault("demo_fulfillment", {})
        provider_ref = receipt.get("provider_reference") or receipt.get("reservation_id")
        client = get_arc_client()

        if action == "queue-dispatch":
            if not fulfillment.get("courier_id"):
                fulfillment["courier_status"] = "DISPATCH_PENDING"
                fulfillment["dispatch_requested_at"] = utcnow().isoformat()
        elif action == "book-courier":
            if not fulfillment.get("courier_id"):
                if hasattr(client, "dispatch_courier"):
                    dispatch_res = client.dispatch_courier(
                        lock.store_id,
                        lock.part_id,
                        lock.qty,
                        lock.ro_id,
                        provider_ref,
                        operation_id=f"COUR-{lock_id}",
                    )
                    fulfillment["courier_id"] = dispatch_res.get("courier_reference") or dispatch_res.get("courier_id")
                    fulfillment["courier_status"] = "DISPATCHED"
                else:
                    fulfillment["courier_id"] = f"SIM-COURIER-{lock_id}"
                    fulfillment["courier_status"] = "DISPATCHED"
                lock.courier_reference = fulfillment["courier_id"]
        elif action == "mark-delivered":
            if not fulfillment.get("courier_id"):
                raise HTTPException(status_code=409, detail="Dispatch the courier first.")
            base_url = os.getenv("ARC_API_BASE_URL", "").strip()
            if base_url:
                try:
                    httpx.post(f"{base_url.rstrip('/')}/v2/courier/dispatches/COUR-{lock_id}/deliver", timeout=3.0)
                except Exception:
                    pass
            fulfillment["part_delivered"] = True
            fulfillment["courier_status"] = "DELIVERED"
        elif action == "complete-repair":
            if not fulfillment.get("part_delivered"):
                raise HTTPException(status_code=409, detail="Confirm part delivery first.")
            fulfillment["repair_completed"] = True
            ro = db.query(RepairOrder).filter(RepairOrder.id == lock.ro_id).first()
            if ro:
                ro.status = "COMPLETED"
                bay = db.query(ServiceBay).filter(ServiceBay.id == ro.bay_id).first()
                if bay:
                    bay.status = "ACTIVE"
        elif action == "send-update":
            if not fulfillment.get("courier_id"):
                raise HTTPException(status_code=409, detail="Book the courier first.")
            fulfillment.setdefault("message_id", f"SIM-SMS-{lock_id}")
            fulfillment.setdefault("message_status", "QUEUED")
        elif action == "deliver-update":
            if not fulfillment.get("message_id"):
                raise HTTPException(status_code=409, detail="Send a customer update first.")
            fulfillment["message_status"] = "DELIVERED"

        lock.state_version += 1
        attempt.response_json = json.dumps(receipt)
        db.commit()
    except Exception:
        db.rollback()
        raise
    stage_code = _lock_lifecycle_stage(lock, attempt)
    event_bus.publish(
        "FULFILLMENT_UPDATE",
        {
            "lock_id": lock_id,
            "ro_id": lock.ro_id,
            "tenant_id": tenant_id,
            "action": action,
            "lifecycle_stage": stage_code,
        },
    )
    return {
        "simulation": get_integration_mode() in ("simulated", "local_simulator"),
        "integration_mode": get_integration_mode(),
        "lifecycle_stage": stage_code,
        "lifecycle_label": _LIFECYCLE_LABELS.get(stage_code, stage_code),
        "plan_version": lock.plan_version,
        "state_version": lock.state_version,
        **fulfillment,
    }


@app.post("/api/locks/{lock_id}/demo-fulfillment/{action}")
def simulate_fulfillment(
    lock_id: str,
    action: Literal[
        "queue-dispatch",
        "book-courier",
        "mark-delivered",
        "complete-repair",
        "send-update",
        "deliver-update",
    ],
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    with _session_for_lock(db, tenant_id, lock_id) as target_db:
        return _handle_fulfillment_action(lock_id, action, target_db, tenant_id=tenant_id)


@app.post("/api/locks/{lock_id}/fulfillment/{action}")
def fulfillment_transition(
    lock_id: str,
    action: Literal[
        "queue-dispatch",
        "book-courier",
        "mark-delivered",
        "complete-repair",
        "send-update",
        "deliver-update",
    ],
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    tenant_id, _ = _scope_from_request(request)
    with _session_for_lock(db, tenant_id, lock_id) as target_db:
        return _handle_fulfillment_action(lock_id, action, target_db, tenant_id=tenant_id)


from .operations import router as operations_router
app.include_router(operations_router)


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
