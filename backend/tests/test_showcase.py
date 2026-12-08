import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.database import Base, AuditLog, InventoryLock, PartInventory, RepairOrder, ServiceBay
from app.seed import seed_database
from app.showcase import load_showcase
from app.security import verify_audit_chain


def test_showcase_is_additive_idempotent_and_has_valid_audit_chain():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        seed_database(db)
        stock = db.query(PartInventory).filter_by(part_id="BC-902", store_id="STORE-03").one()
        stock.reserved_qty = 1
        db.commit()
        result = load_showcase(db)
        assert result["added"] == {"repair_orders": 18, "inventory_rows": 18, "audit_runs": 24, "alerts": 3}
        assert stock.reserved_qty == 1
        assert db.query(InventoryLock).count() == 0
        assert all(db.get(RepairOrder, bay.current_ro_id) for bay in db.query(ServiceBay).all())
        assert {bay.status for bay in db.query(ServiceBay).all()} == {"ACTIVE", "STALLED", "RECOVERED", "LOCKED_VIP"}
        assert verify_audit_chain(db)["valid"]
        assert all("Synthetic" in row.rationale for row in db.query(AuditLog).all())
        assert all(v == 0 for v in load_showcase(db)["added"].values())
        assert verify_audit_chain(db)["valid"]
