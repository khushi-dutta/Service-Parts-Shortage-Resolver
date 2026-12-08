"""Custom Dealership CSV Scenario Validator & Importer (Priority 5, Sandbox-Isolated)."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
import io
import threading
from typing import Any, Dict, List, Optional, Tuple
import uuid

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .database import (
    Base,
    PartInventory,
    RepairOrder,
    ServiceBay,
    Store,
    Technician,
)
from .domain_fitment import register_imported_fitment, resolve_vehicle_vin
from .seed import seed_database


SAMPLE_DEALERSHIP_CSV = """record_type,id,bay_id,vehicle,part_id,required_cert,duration_minutes,promised_clock,store_id,live_qty,eta_minutes,courier_fee,tech_name,certifications
TECH,TECH-101,BAY-04,,,,165,,STORE-01,,,,E. Ramirez,"BRAKES,EV_HV,DIAGNOSTICS"
TECH,TECH-102,BAY-05,,,,165,,STORE-01,,,,K. Tanaka,"EV_HV,ADAS,DIAGNOSTICS"
INVENTORY,INV-1,,,EV-880,,,,STORE-01,0,0,0,,
INVENTORY,INV-2,,,EV-880,,,,STORE-02,1,85,25,,
INVENTORY,INV-3,,,EV-880,,,,STORE-03,2,50,68,,
INVENTORY,INV-4,,,AF-112,,,,STORE-01,6,0,0,,
RO,RO #9101,BAY-04,2025 Rivian R1S,EV-880,EV_HV,120,13:30,STORE-01,,,,,
RO,RO #9102,BAY-04,2024 Audi Q7,AF-112,DIAGNOSTICS,40,16:00,STORE-01,,,,,
"""


def _parse_clock_offset(clock: str) -> int:
    c = (clock or "").strip()
    if not c:
        return 390
    parts = c.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid promised_clock '{clock}'; expected HH:MM (e.g. 13:30)")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"Out-of-range promised_clock '{clock}'")
    offset = (h * 60 + m) - 630  # shift starts 10:30 (630m)
    return max(30, min(390, offset))


@dataclass
class IsolatedCsvSandbox:
    sandbox_id: str
    tenant_id: str
    engine: Engine
    SessionLocal: sessionmaker
    primary_stalled_ro_id: str
    promised_completion_minutes: int
    promised_clock: str
    part_id: str
    bay_id: str
    ro_ids: set[str] = field(default_factory=set)
    run_ids: set[str] = field(default_factory=set)
    lock_ids: set[str] = field(default_factory=set)


_SANDBOX_LOCK = threading.Lock()
_SANDBOX_REGISTRY: Dict[Tuple[str, str], IsolatedCsvSandbox] = {}
_LATEST_SANDBOX_BY_TENANT: Dict[str, str] = {}
_MAX_SANDBOXES_PER_TENANT = 8


def _register_sandbox(sandbox: IsolatedCsvSandbox) -> None:
    with _SANDBOX_LOCK:
        _SANDBOX_REGISTRY[(sandbox.tenant_id, sandbox.sandbox_id)] = sandbox
        _LATEST_SANDBOX_BY_TENANT[sandbox.tenant_id] = sandbox.sandbox_id
        tenant_keys = [k for k in _SANDBOX_REGISTRY if k[0] == sandbox.tenant_id]
        while len(tenant_keys) > _MAX_SANDBOXES_PER_TENANT:
            oldest = tenant_keys.pop(0)
            if oldest[1] == _LATEST_SANDBOX_BY_TENANT.get(sandbox.tenant_id):
                continue
            old = _SANDBOX_REGISTRY.pop(oldest, None)
            if old:
                old.engine.dispose()


def get_csv_sandbox(tenant_id: str, sandbox_id: Optional[str] = None) -> Optional[IsolatedCsvSandbox]:
    with _SANDBOX_LOCK:
        sid = sandbox_id or _LATEST_SANDBOX_BY_TENANT.get(tenant_id)
        if not sid:
            return None
        return _SANDBOX_REGISTRY.get((tenant_id, sid))


def find_csv_sandbox_for_run(tenant_id: str, run_id: str) -> Optional[IsolatedCsvSandbox]:
    with _SANDBOX_LOCK:
        for (tid, _), sb in _SANDBOX_REGISTRY.items():
            if tid == tenant_id and run_id in sb.run_ids:
                return sb
    return None


def find_csv_sandbox_for_ro(tenant_id: str, ro_id: str) -> Optional[IsolatedCsvSandbox]:
    with _SANDBOX_LOCK:
        latest_id = _LATEST_SANDBOX_BY_TENANT.get(tenant_id)
        if latest_id:
            latest = _SANDBOX_REGISTRY.get((tenant_id, latest_id))
            if latest and ro_id in latest.ro_ids:
                return latest
        for (tid, _), sb in reversed(list(_SANDBOX_REGISTRY.items())):
            if tid == tenant_id and ro_id in sb.ro_ids:
                return sb
    return None


def find_csv_sandbox_for_lock(tenant_id: str, lock_id: str) -> Optional[IsolatedCsvSandbox]:
    with _SANDBOX_LOCK:
        latest_id = _LATEST_SANDBOX_BY_TENANT.get(tenant_id)
        if latest_id:
            latest = _SANDBOX_REGISTRY.get((tenant_id, latest_id))
            if latest and lock_id in latest.lock_ids:
                return latest
        for (tid, _), sb in reversed(list(_SANDBOX_REGISTRY.items())):
            if tid == tenant_id and lock_id in sb.lock_ids:
                return sb
    return None


def clear_csv_sandboxes(tenant_id: Optional[str] = None) -> None:
    with _SANDBOX_LOCK:
        if tenant_id is None:
            for sb in _SANDBOX_REGISTRY.values():
                sb.engine.dispose()
            _SANDBOX_REGISTRY.clear()
            _LATEST_SANDBOX_BY_TENANT.clear()
        else:
            keys = [k for k in _SANDBOX_REGISTRY if k[0] == tenant_id]
            for k in keys:
                sb = _SANDBOX_REGISTRY.pop(k, None)
                if sb:
                    sb.engine.dispose()
            _LATEST_SANDBOX_BY_TENANT.pop(tenant_id, None)


def _create_sandbox_session(tenant_id: str) -> Tuple[Engine, sessionmaker]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    SessionCls = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
    with SessionCls() as sdb:
        seed_database(sdb, reset=False, tenant_id=tenant_id)
    return engine, SessionCls


def validate_and_import_dealership_csv(
    db: Optional[Session],
    csv_text: str,
    tenant_id: str = "TENANT-DEMO",
) -> Dict[str, Any]:
    """Validate a custom dealership CSV and stage it inside an isolated per-tenant sandbox DB."""
    raw = (csv_text or "").strip()
    if not raw:
        raise ValueError("CSV content is empty.")

    reader = csv.DictReader(io.StringIO(raw))
    required_cols = {"record_type", "id"}
    if not reader.fieldnames or not required_cols.issubset(set(reader.fieldnames)):
        raise ValueError("CSV header must include at least 'record_type' and 'id'.")

    errors: List[str] = []
    tech_rows: List[Dict[str, Any]] = []
    inv_rows: List[Dict[str, Any]] = []
    ro_rows: List[Dict[str, Any]] = []

    for line_no, row in enumerate(reader, start=2):
        rtype = (row.get("record_type") or "").strip().upper()
        rec_id = (row.get("id") or "").strip()
        if not rtype or not rec_id:
            errors.append(f"Line {line_no}: missing record_type or id.")
            continue

        if rtype == "TECH":
            tname = (row.get("tech_name") or "").strip()
            certs = (row.get("certifications") or "").strip()
            bay_id = (row.get("bay_id") or "BAY-04").strip().upper()
            if not tname or not certs:
                errors.append(f"Line {line_no} (TECH): tech_name and certifications are required.")
                continue
            tech_rows.append({"id": rec_id, "bay_id": bay_id, "name": tname, "certs": certs})

        elif rtype == "INVENTORY":
            part_id = (row.get("part_id") or "").strip().upper()
            store_id = (row.get("store_id") or "").strip().upper()
            if not part_id or store_id not in ("STORE-01", "STORE-02", "STORE-03"):
                errors.append(f"Line {line_no} (INVENTORY): valid part_id and store_id (STORE-01..03) required.")
                continue
            try:
                qty = int(row.get("live_qty") or 0)
                eta = int(row.get("eta_minutes") or 0)
                fee = float(row.get("courier_fee") or 0.0)
            except ValueError:
                errors.append(f"Line {line_no} (INVENTORY): live_qty, eta_minutes, and courier_fee must be numeric.")
                continue
            if qty < 0 or eta < 0 or fee < 0:
                errors.append(f"Line {line_no} (INVENTORY): live_qty, eta_minutes, and courier_fee cannot be negative.")
                continue
            inv_rows.append({"part_id": part_id, "store_id": store_id, "qty": qty, "eta": eta, "fee": fee})

        elif rtype == "RO":
            bay_id = (row.get("bay_id") or "BAY-04").strip().upper()
            vehicle = (row.get("vehicle") or "").strip()
            part_id = (row.get("part_id") or "").strip().upper()
            cert = (row.get("required_cert") or "BRAKES").strip().upper()
            valid_bays = {f"BAY-{n:02d}" for n in range(1, 21)}
            if bay_id not in valid_bays:
                errors.append(f"Line {line_no} (RO): bay_id '{bay_id}' is invalid (expected BAY-01 through BAY-20).")
                continue
            if not vehicle or not part_id:
                errors.append(f"Line {line_no} (RO): vehicle and part_id are required.")
                continue
            try:
                dur = int(row.get("duration_minutes") or 120)
                promised_offset = _parse_clock_offset(row.get("promised_clock") or "16:00")
            except ValueError as exc:
                errors.append(f"Line {line_no} (RO): {exc}")
                continue
            if not (15 <= dur <= 480):
                errors.append(f"Line {line_no} (RO): duration_minutes must be between 15 and 480.")
                continue
            ro_rows.append(
                {
                    "id": rec_id,
                    "bay_id": bay_id,
                    "vehicle": vehicle,
                    "part_id": part_id,
                    "cert": cert,
                    "duration": dur,
                    "promised_offset": promised_offset,
                    "promised_clock": (row.get("promised_clock") or "16:00").strip(),
                }
            )
        else:
            errors.append(f"Line {line_no}: unsupported record_type '{rtype}' (expected TECH, INVENTORY, or RO).")

    if not ro_rows:
        errors.append("CSV must define at least one RO row.")
    if not inv_rows:
        errors.append("CSV must define at least one INVENTORY row.")
    if errors:
        raise ValueError(" | ".join(errors[:5]))

    # Stage exclusively inside an isolated in-memory sandbox DB; never delete shared/active DB rows
    sandbox_id = f"CSV-{uuid.uuid4().hex[:10].upper()}"
    sandbox_engine, SandboxSession = _create_sandbox_session(tenant_id)

    local_qty_by_part = {i["part_id"]: i["qty"] for i in inv_rows if i["store_id"] == "STORE-01"}
    primary_ro_in = next(
        (r for r in ro_rows if local_qty_by_part.get(r["part_id"], 0) == 0),
        ro_rows[0],
    )

    try:
        with SandboxSession() as sdb:
            # Apply imported technicians to sandbox bays
            for t in tech_rows:
                tech = sdb.query(Technician).filter(Technician.id == t["id"]).first()
                if not tech:
                    tech = Technician(
                        id=t["id"],
                        tenant_id=tenant_id,
                        store_id="STORE-01",
                        name=t["name"],
                        certifications=t["certs"],
                        hourly_rate=165.0,
                    )
                    sdb.add(tech)
                else:
                    tech.name = t["name"]
                    tech.certifications = t["certs"]
                sdb.flush()
                bay = sdb.query(ServiceBay).filter(ServiceBay.id == t["bay_id"]).first()
                if bay:
                    bay.assigned_tech_id = tech.id

            # Apply imported inventory & store ETA/fee updates
            for inv_in in inv_rows:
                pid = inv_in["part_id"]
                row = (
                    sdb.query(PartInventory)
                    .filter(PartInventory.store_id == inv_in["store_id"], PartInventory.part_id == pid)
                    .first()
                )
                if not row:
                    row = PartInventory(
                        store_id=inv_in["store_id"],
                        part_id=pid,
                        part_name=f"Imported Custom Part {pid}",
                        cached_qty=inv_in["qty"],
                        live_qty=inv_in["qty"],
                        reserved_qty=0,
                        unit_cost=195.0,
                        safety_critical=False,
                    )
                    sdb.add(row)
                else:
                    row.cached_qty = inv_in["qty"]
                    row.live_qty = inv_in["qty"]
                    row.reserved_qty = 0

                if inv_in["store_id"] != "STORE-01" and inv_in["eta"] > 0:
                    st = sdb.query(Store).filter(Store.id == inv_in["store_id"]).first()
                    if st:
                        st.eta_minutes = inv_in["eta"]
                        st.courier_fee = inv_in["fee"]

            # Clear seeded ROs occupying target bays inside this isolated sandbox only
            imported_bays = {r["bay_id"] for r in ro_rows}
            if imported_bays:
                sdb.query(RepairOrder).filter(
                    RepairOrder.tenant_id == tenant_id,
                    RepairOrder.bay_id.in_(imported_bays),
                ).delete(synchronize_session=False)
                sdb.flush()

            for r in ro_rows:
                is_primary = r["id"] == primary_ro_in["id"]
                register_imported_fitment(r["vehicle"], r["part_id"], tenant_id=tenant_id)
                custom_vin = resolve_vehicle_vin(r["vehicle"], r["id"])
                ro_obj = RepairOrder(
                    id=r["id"],
                    tenant_id=tenant_id,
                    store_id="STORE-01",
                    bay_id=r["bay_id"],
                    vehicle=r["vehicle"],
                    vin=custom_vin,
                    customer_name="Custom CSV Customer",
                    required_part_id=r["part_id"],
                    required_qty=1,
                    required_cert=r["cert"],
                    duration_minutes=r["duration"],
                    scheduled_window=f"10:30–{r['promised_clock']}",
                    priority="STANDARD",
                    same_day_sla=True,
                    status="STALLED" if is_primary else "QUEUED",
                    labour_rate=165.0,
                    notes="Imported via Custom Dealership CSV (Isolated Sandbox)",
                )
                sdb.merge(ro_obj)
                if is_primary:
                    bay = sdb.query(ServiceBay).filter(ServiceBay.id == r["bay_id"]).first()
                    if bay:
                        bay.status = "STALLED"
                        bay.current_ro_id = r["id"]

            sdb.commit()

            sandbox_stores = [
                {
                    "id": s.id,
                    "name": s.name,
                    "is_primary": s.is_primary,
                    "courier_fee": s.courier_fee,
                    "eta_minutes": s.eta_minutes,
                }
                for s in sdb.query(Store).filter(Store.tenant_id == tenant_id).order_by(Store.id).all()
            ]
            sandbox_bays = [
                {
                    "id": b.id,
                    "label": b.label,
                    "lift_type": b.lift_type,
                    "status": b.status,
                    "assigned_tech_id": b.assigned_tech_id,
                }
                for b in sdb.query(ServiceBay).filter(ServiceBay.tenant_id == tenant_id).order_by(ServiceBay.bay_number).all()
            ]
            sandbox_techs = [
                {
                    "id": t.id,
                    "name": t.name,
                    "certifications": [c.strip() for c in t.certifications.split(",") if c.strip()],
                }
                for t in sdb.query(Technician).filter(Technician.tenant_id == tenant_id).order_by(Technician.id).all()
            ]
            sandbox_ros = [
                {
                    "id": ro.id,
                    "bay_id": ro.bay_id,
                    "vehicle": ro.vehicle,
                    "customer_name": ro.customer_name,
                    "required_part_id": ro.required_part_id,
                    "required_cert": ro.required_cert,
                    "duration_minutes": ro.duration_minutes,
                    "scheduled_window": ro.scheduled_window,
                    "status": ro.status,
                }
                for ro in sdb.query(RepairOrder).filter(RepairOrder.tenant_id == tenant_id).all()
            ]
    except Exception:
        sandbox_engine.dispose()
        raise

    sandbox = IsolatedCsvSandbox(
        sandbox_id=sandbox_id,
        tenant_id=tenant_id,
        engine=sandbox_engine,
        SessionLocal=SandboxSession,
        primary_stalled_ro_id=primary_ro_in["id"],
        promised_completion_minutes=primary_ro_in["promised_offset"],
        promised_clock=primary_ro_in["promised_clock"],
        part_id=primary_ro_in["part_id"],
        bay_id=primary_ro_in["bay_id"],
        ro_ids={r["id"] for r in ro_rows},
    )
    _register_sandbox(sandbox)

    return {
        "valid": True,
        "isolated_sandbox": True,
        "sandbox_id": sandbox_id,
        "imported_counts": {
            "technicians": len(tech_rows),
            "inventory_rows": len(inv_rows),
            "repair_orders": len(ro_rows),
        },
        "primary_stalled_ro_id": primary_ro_in["id"],
        "promised_completion_minutes": primary_ro_in["promised_offset"],
        "promised_clock": primary_ro_in["promised_clock"],
        "part_id": primary_ro_in["part_id"],
        "bay_id": primary_ro_in["bay_id"],
        "sandbox_context": {
            "stores": sandbox_stores,
            "bays": sandbox_bays,
            "technicians": sandbox_techs,
            "repair_orders": sandbox_ros,
        },
    }
