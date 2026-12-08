from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from typing import Optional

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
    text,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

DB_PATH = Path(__file__).resolve().parent.parent / "popcorn_resolver.db"
_raw_db_url = os.getenv("DATABASE_URL", f"sqlite:///{DB_PATH}").strip() or f"sqlite:///{DB_PATH}"
if _raw_db_url.startswith("postgres://"):
    DATABASE_URL = "postgresql+psycopg://" + _raw_db_url[len("postgres://"):]
else:
    DATABASE_URL = _raw_db_url

IS_SQLITE = DATABASE_URL.startswith("sqlite")

if IS_SQLITE:
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False, "timeout": 15.0},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.close()
else:
    engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,
        future=True,
    )


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OperationsWorkspace(Base):
    __tablename__ = "operations_workspaces"
    scope = Column(String(160), primary_key=True)
    payload = Column(Text, nullable=False, default="{}")
    version = Column(Integer, nullable=False, default=0)


class Store(Base):
    __tablename__ = "stores"

    id = Column(String(32), primary_key=True)
    tenant_id = Column(String(64), default="TENANT-DEMO", nullable=False, index=True)
    name = Column(String(120), nullable=False)
    code = Column(String(32), nullable=False)
    is_primary = Column(Boolean, default=False, nullable=False)
    distance_miles = Column(Float, default=0.0, nullable=False)
    courier_fee = Column(Float, default=0.0, nullable=False)
    eta_minutes = Column(Integer, default=0, nullable=False)
    city = Column(String(80), nullable=False)
    timezone_name = Column(String(64), default="America/Los_Angeles", nullable=False)


class PartInventory(Base):
    __tablename__ = "parts_inventory"

    id = Column(Integer, primary_key=True, autoincrement=True)
    store_id = Column(String(32), ForeignKey("stores.id"), nullable=False, index=True)
    part_id = Column(String(32), nullable=False, index=True)
    part_name = Column(String(140), nullable=False)
    cached_qty = Column(Integer, default=0, nullable=False)
    live_qty = Column(Integer, default=0, nullable=False)
    reserved_qty = Column(Integer, default=0, nullable=False)
    unit_cost = Column(Float, default=0.0, nullable=False)
    safety_critical = Column(Boolean, default=False, nullable=False)
    core_charge_usd = Column(Float, default=0.0, nullable=False)
    hazmat_class = Column(String(48), default="NONE", nullable=False)

    store = relationship("Store")


class Technician(Base):
    __tablename__ = "technicians"

    id = Column(String(32), primary_key=True)
    tenant_id = Column(String(64), default="TENANT-DEMO", nullable=False, index=True)
    store_id = Column(String(32), default="STORE-01", nullable=False, index=True)
    name = Column(String(100), nullable=False)
    certifications = Column(String(200), nullable=False)  # comma-separated certs
    hourly_rate = Column(Float, default=165.0, nullable=False)


class ServiceBay(Base):
    __tablename__ = "service_bays"

    id = Column(String(16), primary_key=True)  # e.g. BAY-04
    tenant_id = Column(String(64), default="TENANT-DEMO", nullable=False, index=True)
    store_id = Column(String(32), default="STORE-01", nullable=False, index=True)
    bay_number = Column(Integer, nullable=False, unique=True)
    label = Column(String(32), nullable=False)  # e.g. Bay 04
    lift_type = Column(String(64), nullable=False)
    status = Column(String(32), default="ACTIVE", nullable=False)  # ACTIVE, STALLED, RECOVERED, LOCKED_VIP
    assigned_tech_id = Column(String(32), ForeignKey("technicians.id"), nullable=True)
    current_ro_id = Column(String(32), nullable=True)

    technician = relationship("Technician")


class RepairOrder(Base):
    __tablename__ = "repair_orders"

    id = Column(String(32), primary_key=True)  # e.g. RO #4821
    tenant_id = Column(String(64), default="TENANT-DEMO", nullable=False, index=True)
    store_id = Column(String(32), default="STORE-01", nullable=False, index=True)
    bay_id = Column(String(16), ForeignKey("service_bays.id"), nullable=False)
    vehicle = Column(String(120), nullable=False)
    vin = Column(String(32), default="", nullable=False)
    customer_name = Column(String(100), nullable=False)
    required_part_id = Column(String(32), nullable=False)
    required_qty = Column(Integer, default=1, nullable=False)
    required_cert = Column(String(64), nullable=False)
    duration_minutes = Column(Integer, default=150, nullable=False)
    scheduled_window = Column(String(48), nullable=False)
    priority = Column(String(24), default="STANDARD", nullable=False)  # STANDARD, VIP, SAFETY_CRITICAL
    same_day_sla = Column(Boolean, default=True, nullable=False)
    status = Column(String(32), default="SCHEDULED", nullable=False)  # SCHEDULED, STALLED, PARKED, RUNNING, COMPLETED, ESCALATED
    labour_rate = Column(Float, default=165.0, nullable=False)
    notes = Column(Text, default="", nullable=False)


class InventoryLock(Base):
    __tablename__ = "inventory_locks"

    id = Column(String(48), primary_key=True)
    tenant_id = Column(String(64), default="TENANT-DEMO", nullable=False, index=True)
    home_store_id = Column(String(32), default="STORE-01", nullable=False, index=True)
    ro_id = Column(String(32), nullable=False, index=True)
    store_id = Column(String(32), ForeignKey("stores.id"), nullable=False)
    part_id = Column(String(32), nullable=False)
    qty = Column(Integer, nullable=False)
    courier_fee = Column(Float, default=0.0, nullable=False)
    eta_minutes = Column(Integer, default=0, nullable=False)
    status = Column(String(32), default="ACTIVE_HOLD", nullable=False)  # ACTIVE_HOLD, PENDING_MANAGER, APPROVED, RESERVED, RECONCILED_RESERVED, RECONCILE, REJECTED, CANCELLED, EXPIRED, RELEASED
    requires_manager = Column(Boolean, default=False, nullable=False)
    approver_id = Column(String(64), nullable=True)
    plan_version = Column(Integer, default=1, nullable=False)
    state_version = Column(Integer, default=1, nullable=False)
    run_id = Column(String(48), nullable=True, index=True)
    parent_lock_id = Column(String(48), nullable=True)
    assigned_bay_id = Column(String(16), nullable=True)
    backfill_ro_ids_json = Column(Text, default="[]", nullable=False)
    courier_reference = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)


class ReservationAttempt(Base):
    __tablename__ = "reservation_attempts"
    lock_id = Column(String(48), primary_key=True)
    status = Column(String(32), nullable=False, default="PENDING")
    response_json = Column(Text, nullable=False, default="{}")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(48), nullable=False, index=True)
    tenant_id = Column(String(64), default="TENANT-DEMO", nullable=False, index=True)
    home_store_id = Column(String(32), default="STORE-01", nullable=False, index=True)
    plan_version = Column(Integer, default=1, nullable=False)
    parent_run_id = Column(String(48), nullable=True)
    timestamp = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    ro_id = Column(String(32), nullable=False)
    bay_id = Column(String(16), nullable=False)
    part_id = Column(String(32), nullable=False)
    scenario_type = Column(String(64), nullable=False)
    outcome = Column(String(48), nullable=False)
    decision_latency_ms = Column(Integer, nullable=False)
    net_savings_usd = Column(Float, default=0.0, nullable=False)
    gross_recovered_usd = Column(Float, default=0.0, nullable=False)
    courier_cost_usd = Column(Float, default=0.0, nullable=False)
    swap_buffer_usd = Column(Float, default=9.0, nullable=False)
    approver_id = Column(String(64), nullable=True)
    constraints_checked = Column(Text, nullable=False)
    rationale = Column(Text, nullable=False)
    trace_json = Column(Text, nullable=False)
    schedule_after_json = Column(Text, default="[]", nullable=False)
    alternative_plans_json = Column(Text, default="[]", nullable=False)
    infeasibility_options_json = Column(Text, default="[]", nullable=False)
    what_changed_json = Column(Text, default="{}", nullable=False)
    resolve_params_json = Column(Text, default="{}", nullable=False)
    prev_hash = Column(String(64), default="", nullable=False)
    record_hash = Column(String(64), default="", nullable=False)


class DeadLetterEvent(Base):
    __tablename__ = "dead_letter_queue"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(48), nullable=False)
    ro_id = Column(String(32), nullable=False)
    endpoint = Column(String(120), nullable=False)
    attempts = Column(Integer, nullable=False)
    error_message = Column(Text, nullable=False)
    alert_dispatched = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class WorkflowThread(Base):
    __tablename__ = "workflow_threads"

    lock_id = Column(String(48), primary_key=True)
    run_id = Column(String(48), nullable=False, index=True)
    ro_id = Column(String(32), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


def _ensure_sqlite_columns() -> None:
    if not IS_SQLITE:
        return
    migrations = {
        "stores": [
            ("tenant_id", "VARCHAR(64) NOT NULL DEFAULT 'TENANT-DEMO'"),
            ("timezone_name", "VARCHAR(64) NOT NULL DEFAULT 'America/Los_Angeles'"),
        ],
        "technicians": [
            ("tenant_id", "VARCHAR(64) NOT NULL DEFAULT 'TENANT-DEMO'"),
            ("store_id", "VARCHAR(32) NOT NULL DEFAULT 'STORE-01'"),
        ],
        "service_bays": [
            ("tenant_id", "VARCHAR(64) NOT NULL DEFAULT 'TENANT-DEMO'"),
            ("store_id", "VARCHAR(32) NOT NULL DEFAULT 'STORE-01'"),
        ],
        "repair_orders": [
            ("vin", "VARCHAR(32) NOT NULL DEFAULT ''"),
            ("tenant_id", "VARCHAR(64) NOT NULL DEFAULT 'TENANT-DEMO'"),
            ("store_id", "VARCHAR(32) NOT NULL DEFAULT 'STORE-01'"),
        ],
        "parts_inventory": [
            ("core_charge_usd", "FLOAT NOT NULL DEFAULT 0.0"),
            ("hazmat_class", "VARCHAR(48) NOT NULL DEFAULT 'NONE'"),
        ],
        "inventory_locks": [
            ("tenant_id", "VARCHAR(64) NOT NULL DEFAULT 'TENANT-DEMO'"),
            ("home_store_id", "VARCHAR(32) NOT NULL DEFAULT 'STORE-01'"),
            ("plan_version", "INTEGER NOT NULL DEFAULT 1"),
            ("state_version", "INTEGER NOT NULL DEFAULT 1"),
            ("run_id", "VARCHAR(48)"),
            ("parent_lock_id", "VARCHAR(48)"),
            ("assigned_bay_id", "VARCHAR(16)"),
            ("backfill_ro_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("courier_reference", "VARCHAR(64)"),
        ],
        "audit_logs": [
            ("tenant_id", "VARCHAR(64) NOT NULL DEFAULT 'TENANT-DEMO'"),
            ("home_store_id", "VARCHAR(32) NOT NULL DEFAULT 'STORE-01'"),
            ("plan_version", "INTEGER NOT NULL DEFAULT 1"),
            ("parent_run_id", "VARCHAR(48)"),
            ("schedule_after_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("alternative_plans_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("infeasibility_options_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("what_changed_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("resolve_params_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("prev_hash", "VARCHAR(64) NOT NULL DEFAULT ''"),
            ("record_hash", "VARCHAR(64) NOT NULL DEFAULT ''"),
        ],
    }
    with engine.begin() as conn:
        for table, cols in migrations.items():
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            }
            for col_name, col_def in cols:
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}"))


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns()


def default_ttl_expiry(minutes: int = 10) -> datetime:
    return utcnow() + timedelta(minutes=minutes)
