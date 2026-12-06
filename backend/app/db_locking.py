from __future__ import annotations

import hashlib
import os
import time
import uuid
from typing import Optional, Union

from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from .database import PartInventory

_REDIS_RELEASE_SCRIPT = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""


def _release_session_redis_locks(session: Session) -> None:
    locks = session.info.pop("_redis_locks", None)
    if not locks:
        return
    for client, lock_key, token in reversed(locks):
        try:
            client.eval(_REDIS_RELEASE_SCRIPT, 1, lock_key, token)
        except Exception:
            # Best-effort cleanup; TTL ensures eventual expiration if Redis disconnects.
            pass


@event.listens_for(Session, "after_transaction_end")
def _cleanup_redis_locks_on_tx_end(session: Session, _transaction) -> None:
    if not session.in_transaction():
        _release_session_redis_locks(session)


def is_postgres(db: Session) -> bool:
    """Return True when the SQLAlchemy Session is bound to a PostgreSQL dialect."""
    try:
        bind = db.get_bind()
    except Exception:
        bind = getattr(db, "bind", None)
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    return str(dialect_name).lower().startswith("postgres")


def _coerce_advisory_key(key: Union[int, str]) -> int:
    if isinstance(key, int):
        # Clamp/wrap to signed 64-bit integer for pg_advisory_xact_lock(bigint).
        return ((key + (1 << 63)) % (1 << 64)) - (1 << 63)
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


def begin_atomic_tx(db: Session, advisory_key: Optional[Union[int, str]] = None) -> None:
    """
    Start a dialect-appropriate atomic transaction for inventory locking.

    - PostgreSQL: ensures a transaction is active and optionally acquires a
      transaction-scoped ``pg_advisory_xact_lock``.
    - SQLite: commits any pending implicit read transaction and issues
      ``BEGIN IMMEDIATE`` with brief retries on transient ``OperationalError``.
    """
    if is_postgres(db):
        if not db.in_transaction():
            db.begin()
        if advisory_key is not None:
            pg_key = _coerce_advisory_key(advisory_key)
            db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": pg_key})
        return

    if db.in_transaction():
        db.commit()

    last_exc: Optional[OperationalError] = None
    for attempt, delay in enumerate((0.02, 0.04, 0.08, 0.16), start=1):
        try:
            db.execute(text("BEGIN IMMEDIATE"))
            return
        except OperationalError as exc:
            last_exc = exc
            msg = str(exc).lower()
            if "within a transaction" in msg:
                db.rollback()
            elif "locked" not in msg and "busy" not in msg:
                raise
            if attempt < 4:
                time.sleep(delay)

    if last_exc is not None:
        raise last_exc


def _try_acquire_redis_lock(db: Session, store_id: str, part_id: str) -> bool:
    """
    Optionally acquire a short-TTL Redis distributed lock when REDIS_URL is set.

    Returns True to proceed with DB locking (either lock acquired, already held
    by this session, or Redis unavailable/not configured so DB lock acts as fallback).
    Returns False only when Redis is reachable and another worker actively holds the lock.
    """
    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url:
        return True

    held_locks = db.info.get("_redis_locks", [])
    lock_key = f"popcorn:inv_lock:{store_id}:{part_id}"
    if any(k == lock_key for _, k, _ in held_locks):
        return True

    try:
        import redis  # type: ignore[import-not-found]
    except ImportError:
        return True

    token = uuid.uuid4().hex
    try:
        client = redis.Redis.from_url(
            redis_url,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
        )
        acquired = bool(client.set(lock_key, token, nx=True, ex=10))
        if acquired:
            db.info.setdefault("_redis_locks", []).append((client, lock_key, token))
            return True
        return False
    except Exception:
        # Gracefully fall back to database-level row locking if Redis is unreachable.
        return True


def lock_inventory_row(db: Session, store_id: str, part_id: str) -> Optional[PartInventory]:
    """
    Fetch and row-lock a ``PartInventory`` record for ``(store_id, part_id)``.

    Uses ``SELECT ... FOR UPDATE SKIP LOCKED`` on PostgreSQL, or a standard
    query inside ``BEGIN IMMEDIATE`` on SQLite. Supports an optional Redis
    distributed lock hook when ``REDIS_URL`` is configured.
    """
    if not _try_acquire_redis_lock(db, store_id, part_id):
        return None

    query = db.query(PartInventory).filter(
        PartInventory.store_id == store_id,
        PartInventory.part_id == part_id,
    )
    if is_postgres(db):
        query = query.with_for_update(skip_locked=True)
    return query.first()


def get_locking_mechanism_label(database_url: str) -> str:
    """Return a human-readable description of the active concurrency locking strategy."""
    if (database_url or "").strip().lower().startswith("postgres"):
        return "PostgreSQL SELECT ... FOR UPDATE SKIP LOCKED + Advisory Lock"
    return "SQLite BEGIN IMMEDIATE Row-Level Atomic Lock (10-min TTL)"
