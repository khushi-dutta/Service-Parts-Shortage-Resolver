"""Opt-in, additive synthetic fixtures for a judge walkthrough. Never live data."""
from datetime import timedelta
import json

from .database import AuditLog, DeadLetterEvent, PartInventory, RepairOrder, ServiceBay, utcnow
from .security import assign_audit_chain_hashes


def load_showcase(db):
    added = {"repair_orders": 0, "inventory_rows": 0, "audit_runs": 0, "alerts": 0}
    vehicles = ["2024 Audi A4", "2023 BMW X3", "2024 Volvo XC60", "2025 Hyundai Ioniq 5", "2024 Toyota RAV4", "2025 Ford Mustang Mach-E"]
    names = ["Alex Morgan", "Jordan Lee", "Taylor Reed", "Sam Rivera", "Casey Brooks", "Drew Patel"]
    parts = [("DEMO-FILTER", "Cabin filter kit", 48, "DIAGNOSTICS"), ("DEMO-PADS", "Rear brake pad set", 95, "BRAKES"), ("DEMO-VALVE", "Thermal control valve", 210, "EV_HV"), ("DEMO-SENSOR", "Parking sensor", 125, "DIAGNOSTICS"), ("DEMO-BELT", "Accessory belt", 72, "POWERTRAIN"), ("DEMO-BUSH", "Suspension bushing", 88, "SUSPENSION")]
    for i, (sku, name, cost, cert) in enumerate(parts):
        for store in range(1, 4):
            store_id = f"STORE-{store:02d}"
            if db.query(PartInventory).filter_by(store_id=store_id, part_id=sku).first():
                continue
            qty = 0 if store == 1 and i % 2 else 3 + i * store
            db.add(PartInventory(store_id=store_id, part_id=sku, part_name=f"{name} (synthetic demo)", cached_qty=qty + (2 if store == 2 else 0), live_qty=qty, reserved_qty=0, unit_cost=cost, safety_critical=False))
            added["inventory_rows"] += 1
    for bay in db.query(ServiceBay).filter_by(tenant_id="TENANT-DEMO").all():
        if bay.bay_number == 7 and bay.current_ro_id == "RO #4807":
            bay.current_ro_id = "RO #4840"
        if not bay.current_ro_id or db.get(RepairOrder, bay.current_ro_id):
            continue
        bay.status = "STALLED" if bay.bay_number in (3, 10) else "RECOVERED" if bay.bay_number in (5, 12) else "LOCKED_VIP" if bay.bay_number == 18 else "ACTIVE"
        i = bay.bay_number - 1
        sku, _, _, cert = parts[i % len(parts)]
        db.add(RepairOrder(id=bay.current_ro_id, tenant_id=bay.tenant_id, store_id=bay.store_id, bay_id=bay.id,
            vehicle=vehicles[i % len(vehicles)], vin="", customer_name=f"{names[i % len(names)]} (demo)",
            required_part_id=sku, required_qty=1, required_cert=cert, duration_minutes=30 + (i % 5) * 15,
            scheduled_window="10:30–12:00", priority="VIP" if bay.status == "LOCKED_VIP" else "STANDARD", same_day_sla=True, status="STALLED" if bay.status == "STALLED" else "RUNNING", labour_rate=165,
            notes="Synthetic showcase work order. Use Custom lab to explore constraints; fitment is not OEM verified."))
        added["repair_orders"] += 1
    db.flush()
    # These completed historical examples never hold inventory or alter a live plan.
    for i in range(24):
        run_id = f"DEMO-HISTORY-{i + 1:03d}"
        if db.query(AuditLog).filter_by(run_id=run_id).first():
            continue
        bay_num = [1, 2, 3, 5, 6, 8][i % 6]
        recovered = i % 4 != 0
        gross = round((30 + (i % 5) * 10) * 165 / 60, 2) if recovered else 0
        fee = [18, 29, 42][i % 3] if recovered else 0
        buffer = 13.75 if recovered else 0
        audit = AuditLog(run_id=run_id, tenant_id="TENANT-DEMO", home_store_id="STORE-01", timestamp=utcnow() - timedelta(hours=48-i*2),
            ro_id=f"RO #{4800 + bay_num}", bay_id=f"BAY-{bay_num:02d}", part_id=parts[i % 6][0], scenario_type="synthetic_showcase_history",
            outcome="AUTONOMOUS_RECOVERED" if recovered else "VENDOR_BACKORDER_HANDOFF", decision_latency_ms=42+i*7,
            gross_recovered_usd=gross, courier_cost_usd=fee, swap_buffer_usd=buffer, net_savings_usd=round(gross-fee-buffer,2),
            constraints_checked=json.dumps(["Synthetic fixture", "Promise window", "Technician certification", "Stock availability"]),
            rationale="Synthetic historical example for demo charts and exports; not an executed customer transaction.", trace_json="[]",
            parent_run_id=f"DEMO-HISTORY-{i:03d}" if i and i % 5 == 0 else None)
        db.add(audit)
        assign_audit_chain_hashes(db, audit)
        added["audit_runs"] += 1
    for i, message in enumerate(["Provider timeout; verify reservation before retrying", "Stale stock response; refresh inventory before dispatch", "Courier acknowledgement unavailable; contact provider"]):
        run_id = f"DEMO-ALERT-{i+1}"
        if not db.query(DeadLetterEvent).filter_by(run_id=run_id).first():
            db.add(DeadLetterEvent(run_id=run_id, ro_id=f"RO #{4801+i}", endpoint="synthetic/provider-example", attempts=i+1,
                error_message=f"Synthetic history: {message}. Use Uncertain reservation to create a current reconciliation workflow.", alert_dispatched=False))
            added["alerts"] += 1
    db.commit()
    return {"label": "Synthetic judge showcase", "added": added, "message": "Demo fixtures loaded. Existing plans, reservations, and stock were preserved."}
