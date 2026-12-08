"""Tenant-scoped, persisted Theme 1 demo workflows. No external DMS writes."""
from datetime import date, datetime, timezone
import copy
import json
import re
import uuid
from typing import Literal, TypedDict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from ortools.sat.python import cp_model
from langgraph.graph import StateGraph, END

from .arc_client import get_integration_mode
from .database import OperationsWorkspace, SessionLocal
from .db_locking import begin_atomic_tx

router = APIRouter(prefix="/api/operations", tags=["Theme 1 operations"])
VIN = "WA1VAAF77RD018421"
RULE_SOURCE = "https://www.dmv.ca.gov/portal/vehicle-registration/insurance-requirements/"
TITLE_SOURCE = "https://www.dmv.ca.gov/portal/vehicle-registration/titles/title-transfers-and-changes/"


def now():
    return datetime.now(timezone.utc).isoformat()


class PlannerState(TypedDict, total=False):
    appointments: list
    resources: list
    trace: list
    assignments: list
    unscheduled: list


def intake_agent(state):
    active = [a for a in state["appointments"] if a["status"] not in ("no_show", "cancelled", "completed")]
    return {"trace": [{"agent": "Intake agent", "detail": f"{len(active)} active appointments; no-shows and completed jobs excluded."}]}


def resource_agent(state):
    available = [r for r in state["resources"] if r["available"]]
    return {"trace": state["trace"] + [{"agent": "Resource agent", "detail": f"{len(available)} technician/bay pairs available; certifications and parts-ready times enforced."}]}


def optimize_agent(state):
    jobs = [a for a in state["appointments"] if a["status"] not in ("no_show", "cancelled", "completed")]
    resources = state["resources"]
    model = cp_model.CpModel()
    slots, chosen, starts, ends, intervals, objective = {}, {}, {}, {}, {}, []
    for r in resources:
        intervals[r["id"]] = []
    for a in jobs:
        aid = a["id"]
        starts[aid] = model.new_int_var(0, 540, f"start_{aid}")
        ends[aid] = model.new_int_var(0, 540, f"end_{aid}")
        chosen[aid] = model.new_bool_var(f"scheduled_{aid}")
        model.add(ends[aid] == starts[aid] + a["duration"])
        model.add(starts[aid] >= max(a["arrival"], a["parts_ready"])).only_enforce_if(chosen[aid])
        model.add(starts[aid] == 0).only_enforce_if(chosen[aid].Not())
        options = []
        for r in resources:
            if a["cert"] not in r["certs"] or not r["available"]:
                continue
            selected = model.new_bool_var(f'{aid}_{r["id"]}')
            interval = model.new_optional_interval_var(starts[aid], a["duration"], ends[aid], selected, f'i_{aid}_{r["id"]}')
            intervals[r["id"]].append(interval)
            slots[(aid, r["id"])] = selected
            options.append(selected)
        model.add(sum(options) == chosen[aid])
        late = model.new_int_var(0, 540, f"late_{aid}")
        model.add(late >= ends[aid] - a["promise"]).only_enforce_if(chosen[aid])
        weight = 5 if a["urgent"] else 1
        objective += [(1 - chosen[aid]) * 100000 * weight, late * 100 * weight, starts[aid] * weight]
    for r in resources:
        model.add_no_overlap(intervals[r["id"]])
    # Each resource is a unique bay + unique technician; a technician cannot occupy two bays.
    model.minimize(sum(objective))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 2
    solver.parameters.num_search_workers = 1
    status = solver.solve(model)
    assignments, unscheduled = [], []
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for a in jobs:
            aid = a["id"]
            if not solver.value(chosen[aid]):
                unscheduled.append({"id": aid, "reason": "No eligible resource or insufficient shift capacity."})
                continue
            resource = next(r for r in resources if (aid, r["id"]) in slots and solver.value(slots[(aid, r["id"])]))
            start, end = solver.value(starts[aid]), solver.value(ends[aid])
            assignments.append({"id": aid, "resource_id": resource["id"], "technician": resource["technician"], "bay": resource["bay"], "start": start, "end": end, "late": max(0, end-a["promise"])})
    else:
        unscheduled = [{"id": a["id"], "reason": "No feasible shift allocation. Review arrival and parts-ready times."} for a in jobs]
    return {"assignments": sorted(assignments, key=lambda x: (x["start"], x["id"])), "unscheduled": unscheduled,
        "trace": state["trace"] + [{"agent": "Dispatch optimizer", "detail": f"CP-SAT {solver.status_name(status)}: {len(assignments)} scheduled, {len(unscheduled)} require review. Proposed allocations only."}]}


graph = StateGraph(PlannerState)
graph.add_node("intake", intake_agent)
graph.add_node("resources", resource_agent)
graph.add_node("optimize", optimize_agent)
graph.set_entry_point("intake")
graph.add_edge("intake", "resources")
graph.add_edge("resources", "optimize")
graph.add_edge("optimize", END)
planner = graph.compile()


def replan(state):
    previous = {a["id"]: a for a in state.get("plan", {}).get("assignments", [])}
    result = planner.invoke({"appointments": state["appointments"], "resources": state["resources"]})
    changed = [a["id"] for a in result["assignments"] if previous.get(a["id"]) != a]
    state["plan"] = {"assignments": result["assignments"], "unscheduled": result["unscheduled"], "trace": result["trace"], "changed": changed,
        "version": state.get("plan", {}).get("version", 0)+1, "updated_at": now(), "status": "proposal"}


def initial_state():
    state = {"resources": [
        {"id": "PAIR-1", "technician": "Maya Chen", "bay": "Demo bay A", "certs": ["BRAKES", "DIAGNOSTICS"], "available": True},
        {"id": "PAIR-2", "technician": "Ravi Patel", "bay": "Demo bay B", "certs": ["BRAKES", "EV_HV"], "available": True},
        {"id": "PAIR-3", "technician": "Alex Rivera", "bay": "Demo bay C", "certs": ["DIAGNOSTICS", "EV_HV"], "available": True}],
        "appointments": [], "documents": [], "lot_events": [], "events": [], "vehicles": []}
    for i, (customer, cert, duration, arrival, promise) in enumerate([
        ("Jordan Lee", "BRAKES", 60, 0, 120), ("Taylor Reed", "EV_HV", 90, 30, 210),
        ("Casey Brooks", "DIAGNOSTICS", 45, 60, 180), ("Drew Morgan", "BRAKES", 75, 120, 270),
        ("Sam Rivera", "EV_HV", 60, 180, 330), ("Alex Lin", "DIAGNOSTICS", 30, 240, 360)]):
        state["appointments"].append({"id": f"APT-{i+1:03d}", "customer": customer, "vehicle": ["Audi Q7", "Ioniq 5", "BMW X3"][i%3], "cert": cert, "duration": duration, "arrival": arrival, "promise": promise, "parts_ready": arrival, "urgent": False, "status": "booked"})
    for i, vehicle in enumerate(["2024 Audi Q7", "2025 Hyundai Ioniq 5", "2024 BMW X3", "2025 Volvo XC60", "2024 Toyota RAV4", "2025 Ford Mach-E"]):
        state["vehicles"].append({"stock": f"LOT-{101+i}", "vehicle": vehicle, "vin": VIN if i == 0 else f"SYNTHETIC-{i+1}", "location": f"Row {chr(65+i//3)} space {i%3+1}", "condition": "Awaiting walk-around", "version": 0, "updated_at": now()})
    replan(state)
    return state


def session_db():
    with SessionLocal() as db:
        yield db


def identity(request):
    session = getattr(request.state, "session", None)
    if not session:
        raise HTTPException(401, "Sign in to access operations.")
    return session


def load(db, request, mutation=False):
    user = identity(request)
    if get_integration_mode() == "live":
        raise HTTPException(403, "These new modules use a local demo workspace. Production integration is not configured.")
    key = f'{user["tenant_id"]}:{user["store_id"]}'
    begin_atomic_tx(db, advisory_key=f"operations:{key}")
    row = db.get(OperationsWorkspace, key)
    if row is None:
        row = OperationsWorkspace(scope=key, payload=json.dumps(initial_state()), version=0)
        db.add(row)
        db.flush()
    return row, json.loads(row.payload), user


def save(db, row, state, user, action):
    state["events"] = ([{"at": now(), "actor": user.get("user_id", user["role"]), "role": user["role"], "action": action}] + state["events"])[:100]
    row.payload = json.dumps(state)
    row.version += 1
    db.commit()
    return {**state, "version": row.version, "mode": "Local demo workspace"}


def manager(user):
    if user["role"] != "MANAGER":
        raise HTTPException(403, "Manager approval required for this action.")


@router.get("")
def overview(request: Request, db=Depends(session_db)):
    row, state, _ = load(db, request)
    db.commit()
    return {**state, "version": row.version, "mode": "Local demo workspace"}


class Booking(BaseModel):
    customer: str = Field(min_length=2, max_length=80)
    vehicle: str = Field(min_length=2, max_length=80)
    cert: Literal["BRAKES", "EV_HV", "DIAGNOSTICS"]
    duration: int = Field(ge=15, le=240)
    arrival: int = Field(ge=0, le=480)
    promise: int = Field(ge=15, le=540)
    urgent: bool = False


@router.post("/appointments")
def book(body: Booking, request: Request, db=Depends(session_db)):
    if body.promise < body.arrival + body.duration:
        raise HTTPException(422, "Pickup promise must allow the requested repair duration after arrival.")
    row, state, user = load(db, request, True)
    if len(state["appointments"]) >= 40:
        raise HTTPException(409, "Demo workspace is limited to 40 appointments. Reset the demo to start again.")
    item = body.model_dump()
    item.update(id=f"APT-{uuid.uuid4().hex[:6].upper()}", status="booked", parts_ready=body.arrival)
    state["appointments"].append(item)
    replan(state)
    return save(db, row, state, user, f'Booked {item["id"]}; automatically replanned')


class AppointmentEvent(BaseModel):
    action: Literal["no_show", "restore", "parts_delay", "cancel", "replan", "publish", "resource_toggle"]
    target: str = Field(default="", max_length=64)
    plan_version: int | None = None


@router.post("/appointments/event")
def appointment_event(body: AppointmentEvent, request: Request, db=Depends(session_db)):
    row, state, user = load(db, request, True)
    if body.action == "publish":
        manager(user)
        if body.plan_version != state["plan"]["version"]:
            raise HTTPException(409, "Plan changed. Review the latest assignments before publishing.")
        if state["plan"]["unscheduled"] or any(a["late"] for a in state["plan"]["assignments"]):
            raise HTTPException(409, "Resolve unscheduled jobs and missed promises before publishing.")
        state["plan"]["status"] = "published_locally"
    else:
        if body.action == "resource_toggle":
            resource = next((r for r in state["resources"] if r["id"] == body.target), None)
            if not resource:
                raise HTTPException(404, "Resource not found.")
            resource["available"] = not resource["available"]
        elif body.action != "replan":
            appointment = next((a for a in state["appointments"] if a["id"] == body.target), None)
            if not appointment:
                raise HTTPException(404, "Appointment not found.")
            if body.action == "parts_delay":
                appointment["parts_ready"] = min(480, appointment["parts_ready"]+30)
            else:
                appointment["status"] = {"no_show": "no_show", "restore": "booked", "cancel": "cancelled"}[body.action]
        replan(state)
    return save(db, row, state, user, f"Appointment {body.action}: {body.target or 'plan'}")


class DocumentInput(BaseModel):
    kind: Literal["title", "registration", "insurance"]
    text: str = Field(min_length=10, max_length=30000)
    expected_vin: str = Field(min_length=17, max_length=17)
    expected_owner: str = Field(min_length=2, max_length=80)
    state: str = Field(default="CA", min_length=2, max_length=2)
    source: Literal["browser_ocr", "pasted_text", "demo_text", "human_edited"] = "pasted_text"
    confidence: float | None = Field(default=None, ge=0, le=100)
    fields: dict[str, str] | None = None


DOCUMENT_LABELS = {
    "vin": r"VIN|VEHICLE IDENTIFICATION NUMBER",
    "owner": r"OWNER|REGISTERED OWNER|NAMED INSURED|INSURED",
    "expiration": r"EXPIRATION|EXPIRES|EXPIRY|POLICY END",
    "effective": r"EFFECTIVE|POLICY START",
    "policy": r"POLICY(?: NUMBER| NO)?",
    "title_number": r"TITLE NUMBER|TITLE NO",
    "plate": r"PLATE|LICENSE PLATE",
    "state": r"STATE",
    "coverage": r"LIABILITY|COVERAGE",
    "lienholder": r"LIENHOLDER",
}


def validate_document_fields(kind, fields, expected_vin, expected_owner, state, source, confidence, evidence=None):
    normalized_fields = {k: str(fields.get(k, "") or "").strip() for k in DOCUMENT_LABELS}
    normalized_fields["vin"] = normalized_fields["vin"].upper().replace(" ", "")
    issues = []
    if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", normalized_fields["vin"]):
        issues.append("VIN is missing or invalid; verify the original scan.")
    elif normalized_fields["vin"] != expected_vin.upper():
        issues.append("VIN does not match the deal vehicle.")
    normalize = lambda value: re.sub(r"[^a-z0-9]", "", value.lower())
    if not normalized_fields["owner"] or normalize(normalized_fields["owner"]) != normalize(expected_owner):
        issues.append("Owner/insured name does not match the deal record; review aliases or ownership.")
    if state.upper() != "CA":
        issues.append("Unsupported state: only the limited California review rules are configured.")
    if normalized_fields["state"].upper() not in ("CA", "CALIFORNIA"):
        issues.append("California issuing/coverage state was not confirmed from the document.")
    if kind in ("registration", "insurance"):
        try:
            expires = date.fromisoformat(normalized_fields["expiration"])
            if expires < date.today():
                issues.append("Document is expired.")
        except ValueError:
            issues.append("Expiration missing or unreadable; use YYYY-MM-DD after reviewing the scan.")
    if kind == "insurance":
        for field in ("policy", "effective"):
            if not normalized_fields[field]:
                issues.append(f"Insurance {field} is missing.")
        try:
            effective = date.fromisoformat(normalized_fields["effective"])
            if effective > date.today():
                issues.append("Insurance coverage has not started yet.")
            if normalized_fields["expiration"] and effective > date.fromisoformat(normalized_fields["expiration"]):
                issues.append("Policy start is after expiration.")
        except ValueError:
            issues.append("Policy effective date is unreadable; use YYYY-MM-DD.")
        amounts = re.findall(r"\d[\d,]*", normalized_fields["coverage"])
        limits = [int(x.replace(",", "")) for x in amounts]
        if len(limits) != 3 or any(actual < minimum for actual, minimum in zip(limits, (30000, 60000, 15000))):
            issues.append("CA standard liability limits require at least $30,000 / $60,000 / $15,000; confirm full dollar amounts and policy type.")
    if kind == "title":
        if not normalized_fields["title_number"]:
            issues.append("Title number is missing.")
        if normalized_fields["lienholder"].upper() not in ("NONE", "NO LIEN"):
            issues.append("Lien status requires manual verification and any required release.")
    if kind == "registration" and not normalized_fields["plate"]:
        issues.append("Registration plate is missing.")
    if source == "browser_ocr" and (confidence is None or confidence < 80):
        issues.append("OCR confidence is low or unavailable; inspect and correct extracted text.")
    return {
        "fields": normalized_fields,
        "evidence": evidence or {},
        "issues": issues,
        "rule_source": RULE_SOURCE,
        "title_source": TITLE_SOURCE,
        "rule_scope": "Limited CA standard-policy screening; signatures, authenticity, DMV status, exemptions, and complete legal compliance require human review.",
    }


def extract_document(body):
    text = body.text
    fields, evidence = {}, {}
    for field, label in DOCUMENT_LABELS.items():
        match = re.search(rf"^\s*(?:{label})\s*[:#]\s*(.+?)\s*$", text, re.I | re.M)
        fields[field] = match.group(1).strip() if match else ""
        if match:
            evidence[field] = match.group(0).strip()
    if body.fields:
        for key in DOCUMENT_LABELS:
            if key in body.fields and body.fields[key] is not None:
                fields[key] = str(body.fields[key]).strip()
    return validate_document_fields(body.kind, fields, body.expected_vin, body.expected_owner, body.state, body.source, body.confidence, evidence)


@router.post("/documents")
def document_review(body: DocumentInput, request: Request, db=Depends(session_db)):
    row, state, user = load(db, request, True)
    doc = {**body.model_dump(exclude={"fields"}), **extract_document(body), "id": f"DOC-{uuid.uuid4().hex[:8]}", "at": now(), "reviewed": False}
    state["documents"] = [doc] + state["documents"][:29]
    return save(db, row, state, user, f'Extracted {body.kind}: {len(doc["issues"])} review flags')


class DocumentUpdate(BaseModel):
    document_id: str = Field(max_length=64)
    fields: dict[str, str]
    expected_vin: str = Field(min_length=17, max_length=17)
    expected_owner: str = Field(min_length=2, max_length=80)
    state: str = Field(default="CA", min_length=2, max_length=2)


@router.post("/documents/update")
def update_document_fields(body: DocumentUpdate, request: Request, db=Depends(session_db)):
    row, state, user = load(db, request, True)
    doc = next((d for d in state["documents"] if d["id"] == body.document_id), None)
    if not doc:
        raise HTTPException(404, "Document not found.")
    validated = validate_document_fields(
        doc["kind"],
        body.fields,
        body.expected_vin,
        body.expected_owner,
        body.state,
        "human_edited",
        doc.get("confidence"),
        doc.get("evidence"),
    )
    doc.update(
        expected_vin=body.expected_vin.upper(),
        expected_owner=body.expected_owner,
        state=body.state.upper(),
        source="human_edited",
        reviewed=False,
        reviewed_by=None,
        reviewed_at=None,
        **validated,
    )
    return save(db, row, state, user, f'Updated {doc["id"]} fields: {len(doc["issues"])} review flags')


class ReviewInput(BaseModel):
    document_id: str = Field(max_length=64)


@router.post("/documents/review")
def mark_reviewed(body: ReviewInput, request: Request, db=Depends(session_db)):
    row, state, user = load(db, request, True)
    manager(user)
    doc = next((d for d in state["documents"] if d["id"] == body.document_id), None)
    if not doc:
        raise HTTPException(404, "Document not found.")
    if doc["issues"]:
        raise HTTPException(409, "Resolve extraction and validation flags before marking reviewed.")
    doc.update(reviewed=True, reviewed_by=user.get("user_id", "MANAGER"), reviewed_at=now())
    return save(db, row, state, user, f'Reviewed {doc["id"]}; human verification still required for deal finalization')


class LotPreview(BaseModel):
    transcript: str = Field(min_length=5, max_length=1500)


def parse_lot(transcript, vehicles):
    stock_match = re.search(r"(?:lot|stock)\s*[-#]?\s*(\d{3})\b", transcript, re.I)
    location = re.search(r"\brow\s+([a-z])\s*(?:,|space|spot|bay|number)*\s*(\d{1,2})\b", transcript, re.I)
    stock = f"LOT-{stock_match.group(1)}" if stock_match else ""
    vehicle = next((v for v in vehicles if v["stock"] == stock), None)
    condition_match = re.search(r"\b(?:condition|damage|note)\s*[:\-]?\s*(.+)", transcript, re.I)
    condition = condition_match.group(1).strip().rstrip(".") if condition_match else ""
    errors = []
    if not vehicle:
        errors.append("Say a known stock ID, for example 'stock 101'.")
    if not location:
        errors.append("Say a location, for example 'row B space 4'.")
    if not condition:
        errors.append("Add a condition, for example 'condition scratch on rear bumper'.")
    return {"stock": stock, "location": f"Row {location.group(1).upper()} space {int(location.group(2))}" if location else "", "condition": condition,
        "vehicle_version": vehicle["version"] if vehicle else None, "errors": errors, "transcript": transcript}


@router.post("/lot/preview")
def preview_lot(body: LotPreview, request: Request, db=Depends(session_db)):
    row, state, user = load(db, request)
    result = parse_lot(body.transcript, state["vehicles"])
    db.commit()
    return result


class LotUpdate(BaseModel):
    stock: str = Field(min_length=3, max_length=32)
    location: str = Field(min_length=3, max_length=80)
    condition: str = Field(min_length=3, max_length=500)
    vehicle_version: int = Field(ge=0)
    transcript: str = Field(default="", max_length=1500)


@router.post("/lot/sync")
def sync_lot(body: LotUpdate, request: Request, db=Depends(session_db)):
    row, state, user = load(db, request, True)
    vehicle = next((v for v in state["vehicles"] if v["stock"] == body.stock), None)
    if not vehicle:
        raise HTTPException(404, "Stock ID not found.")
    if vehicle["version"] != body.vehicle_version:
        raise HTTPException(409, "Vehicle changed since preview. Parse the transcript again before syncing.")
    before = copy.deepcopy(vehicle)
    vehicle.update(location=body.location.strip(), condition=body.condition.strip(), version=vehicle["version"]+1, updated_at=now())
    state["lot_events"] = [{"id": f"LOT-EVT-{uuid.uuid4().hex[:8]}", "at": now(), "stock": body.stock, "before": before, "after": copy.deepcopy(vehicle), "transcript": body.transcript, "actor": user.get("user_id", user["role"]), "sync_status": "Synced to local inventory"}] + state["lot_events"][:49]
    return save(db, row, state, user, f"Lot update synced: {body.stock}")


@router.post("/reset")
def reset_operations(request: Request, db=Depends(session_db)):
    row, _, user = load(db, request, True)
    manager(user)
    return save(db, row, initial_state(), user, "Reset Theme 1 demo workspace")
