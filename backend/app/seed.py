from __future__ import annotations

from sqlalchemy.orm import Session

from .database import (
    AuditLog,
    DeadLetterEvent,
    InventoryLock,
    ReservationAttempt,
    PartInventory,
    RepairOrder,
    ServiceBay,
    Store,
    Technician,
    WorkflowThread,
)


def seed_database(db: Session, reset: bool = False, tenant_id: str = "TENANT-DEMO") -> None:
    if reset:
        db.query(ReservationAttempt).delete()
        db.query(WorkflowThread).delete()
        db.query(DeadLetterEvent).delete()
        db.query(AuditLog).delete()
        db.query(InventoryLock).delete()
        db.query(RepairOrder).delete()
        db.query(ServiceBay).delete()
        db.query(PartInventory).delete()
        db.query(Technician).delete()
        db.query(Store).delete()
        db.commit()

    if db.query(Store).count() > 0:
        return

    # 3-Store Dealership Network Schema (Slide 3, 4, 5)
    stores = [
        Store(
            id="STORE-01",
            tenant_id=tenant_id,
            name="Tekion Flagship Store #1 (Local)",
            code="ST-01",
            is_primary=True,
            distance_miles=0.0,
            courier_fee=0.0,
            eta_minutes=0,
            city="San Ramon, CA",
        ),
        Store(
            id="STORE-02",
            tenant_id=tenant_id,
            name="Sister Store #2 (East Bay)",
            code="ST-02",
            is_primary=False,
            distance_miles=11.8,
            courier_fee=29.0,
            eta_minutes=65,
            city="Walnut Creek, CA",
        ),
        Store(
            id="STORE-03",
            tenant_id=tenant_id,
            name="Sister Store #3 (Tri-Valley)",
            code="ST-03",
            is_primary=False,
            distance_miles=6.2,
            courier_fee=18.0,
            eta_minutes=45,
            city="Dublin, CA",
        ),
    ]
    db.add_all(stores)

    # Technicians
    techs = [
        Technician(id="TECH-01", tenant_id=tenant_id, store_id="STORE-01", name="M. Vance", certifications="BRAKES,ADAS,EV_HV", hourly_rate=165.0),
        Technician(id="TECH-02", tenant_id=tenant_id, store_id="STORE-01", name="R. Patel", certifications="BRAKES,SUSPENSION,POWERTRAIN", hourly_rate=165.0),
        Technician(id="TECH-03", tenant_id=tenant_id, store_id="STORE-01", name="D. Morales", certifications="BRAKES,DIAGNOSTICS,ALIGNMENT,ADAS", hourly_rate=165.0),
        Technician(id="TECH-04", tenant_id=tenant_id, store_id="STORE-01", name="S. Chen", certifications="POWERTRAIN,EV_HV,DIAGNOSTICS,BRAKES", hourly_rate=165.0),
    ]
    db.add_all(techs)
    db.flush()

    # 20 Active Service Bays (matching Slide 2: "20 Active bays")
    bays = []
    for num in range(1, 21):
        tech_id = techs[(num - 1) % len(techs)].id
        lift = "Heavy Two-Post Lift" if num <= 8 else ("Alignment Rack" if num <= 14 else "EV Express Bay")
        status = "STALLED" if num == 4 else "ACTIVE"
        ro_id = "RO #4821" if num == 4 else f"RO #{4800 + num}"
        bays.append(
            ServiceBay(
                id=f"BAY-{num:02d}",
                tenant_id=tenant_id,
                store_id="STORE-01",
                bay_number=num,
                label=f"Bay {num:02d}",
                lift_type=lift,
                status=status,
                assigned_tech_id=tech_id,
                current_ro_id=ro_id,
            )
        )
    db.add_all(bays)
    db.flush()

    # Parts Inventory across the 3 stores
    parts = [
        # BC-902 Brake Caliper Assembly (Canonical Slide 4 part: 0 local, 2 avail at Sister Store #3)
        PartInventory(
            store_id="STORE-01",
            part_id="BC-902",
            part_name="Front Brake Caliper Assembly",
            cached_qty=0,
            live_qty=0,
            reserved_qty=0,
            unit_cost=245.0,
            safety_critical=False,
            core_charge_usd=75.0,
            hazmat_class="NONE (DOT Exempt)",
        ),
        PartInventory(
            store_id="STORE-02",
            part_id="BC-902",
            part_name="Front Brake Caliper Assembly",
            cached_qty=1,
            live_qty=1,
            reserved_qty=0,
            unit_cost=245.0,
            safety_critical=False,
            core_charge_usd=75.0,
            hazmat_class="NONE (DOT Exempt)",
        ),
        PartInventory(
            store_id="STORE-03",
            part_id="BC-902",
            part_name="Front Brake Caliper Assembly",
            cached_qty=2,
            live_qty=2,
            reserved_qty=0,
            unit_cost=245.0,
            safety_critical=False,
            core_charge_usd=75.0,
            hazmat_class="NONE (DOT Exempt)",
        ),
        # HV-410 High-Voltage Coolant Valve (zero sister stock -> vendor fallback)
        PartInventory(
            store_id="STORE-01",
            part_id="HV-410",
            part_name="HV Battery Thermal Valve",
            cached_qty=0,
            live_qty=0,
            reserved_qty=0,
            unit_cost=410.0,
            safety_critical=False,
            core_charge_usd=120.0,
            hazmat_class="CLASS 9 (HV Thermal Coolant)",
        ),
        PartInventory(
            store_id="STORE-02",
            part_id="HV-410",
            part_name="HV Battery Thermal Valve",
            cached_qty=0,
            live_qty=0,
            reserved_qty=0,
            unit_cost=410.0,
            safety_critical=False,
            core_charge_usd=120.0,
            hazmat_class="CLASS 9 (HV Thermal Coolant)",
        ),
        PartInventory(
            store_id="STORE-03",
            part_id="HV-410",
            part_name="HV Battery Thermal Valve",
            cached_qty=0,
            live_qty=0,
            reserved_qty=0,
            unit_cost=410.0,
            safety_critical=False,
            core_charge_usd=120.0,
            hazmat_class="CLASS 9 (HV Thermal Coolant)",
        ),
        # SR-774 Safety-Critical Steering Rack (VIP/Safety escalation)
        PartInventory(
            store_id="STORE-01",
            part_id="SR-774",
            part_name="EPS Steering Rack Module",
            cached_qty=0,
            live_qty=0,
            reserved_qty=0,
            unit_cost=890.0,
            safety_critical=True,
            core_charge_usd=250.0,
            hazmat_class="NONE (DOT Exempt)",
        ),
        PartInventory(
            store_id="STORE-03",
            part_id="SR-774",
            part_name="EPS Steering Rack Module",
            cached_qty=1,
            live_qty=1,
            reserved_qty=0,
            unit_cost=890.0,
            safety_critical=True,
            core_charge_usd=250.0,
            hazmat_class="NONE (DOT Exempt)",
        ),
        # Local parts for backfill jobs RO #4829 & RO #4833
        PartInventory(
            store_id="STORE-01",
            part_id="AF-112",
            part_name="Cabin & Intake Filter Kit",
            cached_qty=14,
            live_qty=14,
            reserved_qty=0,
            unit_cost=48.0,
            safety_critical=False,
            core_charge_usd=0.0,
            hazmat_class="NONE (DOT Exempt)",
        ),
        PartInventory(
            store_id="STORE-01",
            part_id="SP-204",
            part_name="Rear Brake Pad Set",
            cached_qty=8,
            live_qty=8,
            reserved_qty=0,
            unit_cost=95.0,
            safety_critical=False,
            core_charge_usd=0.0,
            hazmat_class="NONE (DOT Exempt)",
        ),
    ]
    db.add_all(parts)

    # Repair Orders including Bay 04 primary RO #4821 and backfill queue RO #4829, RO #4833
    ros = [
        RepairOrder(
            id="RO #4821",
            tenant_id=tenant_id,
            store_id="STORE-01",
            bay_id="BAY-04",
            vehicle="2024 Audi Q7 · 3.0T",
            vin="WA1VAAF77RD018421",
            customer_name="E. Mercer",
            required_part_id="BC-902",
            required_qty=1,
            required_cert="BRAKES",
            duration_minutes=150,  # 2.5h x $165/h = $412.50 -> $412 illustrative
            scheduled_window="10:30–13:00",
            priority="STANDARD",
            same_day_sla=True,
            status="STALLED",
            labour_rate=165.0,
            notes="Front caliper seized mid-job; 0 local stock in Store #1.",
        ),
        RepairOrder(
            id="RO #4829",
            tenant_id=tenant_id,
            store_id="STORE-01",
            bay_id="BAY-04",
            vehicle="2023 BMW X3 · xDrive30i",
            vin="5UX53DP08P9R14829",
            customer_name="A. Lin",
            required_part_id="AF-112",
            required_qty=1,
            required_cert="DIAGNOSTICS",
            duration_minutes=20,
            scheduled_window="13:15–13:35",
            priority="STANDARD",
            same_day_sla=True,
            status="QUEUED",
            labour_rate=165.0,
            notes="Express filter & inspection ready in queue (part in local bin).",
        ),
        RepairOrder(
            id="RO #4833",
            tenant_id=tenant_id,
            store_id="STORE-01",
            bay_id="BAY-04",
            vehicle="2024 Volvo XC60 · Recharge",
            vin="YV4H60RM5R1048330",
            customer_name="J. Ortega",
            required_part_id="SP-204",
            required_qty=1,
            required_cert="BRAKES",
            duration_minutes=25,
            scheduled_window="13:45–14:10",
            priority="STANDARD",
            same_day_sla=True,
            status="QUEUED",
            labour_rate=165.0,
            notes="Rear pad replacement ready in queue (part in local bin).",
        ),
        RepairOrder(
            id="RO #4840",
            tenant_id=tenant_id,
            store_id="STORE-01",
            bay_id="BAY-07",
            vehicle="2025 Porsche Macan EV",
            vin="WP1AB2A56SLB44840",
            customer_name="VIP · S. Kapoor",
            required_part_id="SR-774",
            required_qty=1,
            required_cert="ADAS",
            duration_minutes=150,
            scheduled_window="11:00–13:30",
            priority="SAFETY_CRITICAL",
            same_day_sla=True,
            status="SCHEDULED",
            labour_rate=165.0,
            notes="VIP / Safety-critical steering rack recall.",
        ),
    ]
    db.add_all(ros)
    db.commit()
