from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from typing import Any, Deque, Dict, Optional, Tuple

from fastapi import HTTPException, Request
import jwt
from sqlalchemy.orm import Session

from .database import AuditLog, utcnow

try:
    import slowapi  # type: ignore[import-not-found]  # noqa: F401

    SLOWAPI_AVAILABLE = True
except ImportError:
    SLOWAPI_AVAILABLE = False

GENESIS_HASH = "0" * 64
DEFAULT_AUTH_SECRET_KEY = secrets.token_urlsafe(48)
DEFAULT_MANAGER_PIN = ""
DEFAULT_APPROVER_ID = "MGR-T1-409 (K. Dutta)"

_logger = logging.getLogger("popcorn.security")
if not _logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(_handler)
    _logger.setLevel(logging.INFO)
    _logger.propagate = False


def _get_auth_secret_key() -> str:
    return os.getenv("AUTH_SECRET_KEY", DEFAULT_AUTH_SECRET_KEY).strip() or DEFAULT_AUTH_SECRET_KEY


def _get_manager_pin() -> str:
    return os.getenv("MANAGER_PIN", DEFAULT_MANAGER_PIN).strip() or DEFAULT_MANAGER_PIN


def log_structured_event(event: str, **fields: Any) -> None:
    """Emit a single-line structured JSON log record."""
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event,
        **fields,
    }
    _logger.info(json.dumps(payload, default=str, separators=(",", ":")))


def issue_manager_token(pin: str, approver_id: str = DEFAULT_APPROVER_ID) -> Dict[str, Any]:
    """Validate manager PIN in constant time and issue a signed HS256 JWT."""
    expected_pin = _get_manager_pin()
    if not expected_pin:
        raise HTTPException(status_code=503, detail="Manager authentication is not configured. Set MANAGER_PIN on the server.")
    provided_pin = (pin or "").strip()
    if not provided_pin or not hmac.compare_digest(provided_pin, expected_pin):
        log_structured_event("manager_auth_failed", reason="invalid_pin", approver_id=approver_id)
        raise HTTPException(status_code=401, detail="Invalid manager PIN.")

    now_ts = int(time.time())
    expires_in = 3600
    resolved_approver = os.getenv("MANAGER_ID", DEFAULT_APPROVER_ID)
    claims = {
        "sub": resolved_approver,
        "approver_id": resolved_approver,
        "role": "MANAGER",
        "iat": now_ts,
        "exp": now_ts + expires_in,
    }
    token = jwt.encode(claims, _get_auth_secret_key(), algorithm="HS256")
    if isinstance(token, bytes):
        token = token.decode("utf-8")

    log_structured_event("manager_token_issued", approver_id=resolved_approver, expires_in=expires_in)
    return {
        "access_token": token,
        "token_type": "bearer",
        "role": "MANAGER",
        "approver_id": resolved_approver,
        "expires_in": expires_in,
    }


def _decode_manager_jwt(token: str) -> Optional[str]:
    try:
        payload = jwt.decode(token, _get_auth_secret_key(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    if str(payload.get("role", "")).strip().upper() != "MANAGER":
        return None
    return str(payload.get("approver_id") or payload.get("sub") or DEFAULT_APPROVER_ID)


def verify_manager_auth(
    authorization: Optional[str] = None,
    x_manager_auth: Optional[str] = None,
    x_role: Optional[str] = None,
) -> str:
    """
    Verify Service Manager authentication via a signed JWT.

    Sending X-Role alone without a valid credential raises 401; non-MANAGER X-Role raises 403.
    """
    if x_role is not None and x_role.strip() != "" and x_role.strip().upper() != "MANAGER":
        raise HTTPException(
            status_code=403,
            detail="Service Manager role required to authorize or reject transfers above $75.",
        )

    if authorization:
        auth_val = authorization.strip()
        if auth_val.lower().startswith("bearer "):
            bearer_token = auth_val[7:].strip()
            approver = _decode_manager_jwt(bearer_token) if bearer_token else None
            if approver:
                return approver

    if x_manager_auth:
        mgr_val = x_manager_auth.strip()
        if mgr_val.lower().startswith("bearer "):
            mgr_val = mgr_val[7:].strip()
        if mgr_val:
            approver = _decode_manager_jwt(mgr_val)
            if approver:
                return approver

    raise HTTPException(
        status_code=401,
        detail="Manager authentication required (sign in and provide a signed Bearer token).",
    )


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter with per-bucket limits."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)

    def check(self, bucket: str, client_key: str, limit: int, window_seconds: int = 60) -> None:
        if limit <= 0:
            raise HTTPException(status_code=429, detail="Rate limit exceeded")
        now = time.monotonic()
        cutoff = now - float(window_seconds)
        key = (bucket, client_key)
        with self._lock:
            dq = self._hits[key]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                log_structured_event("rate_limit_exceeded", bucket=bucket, client_key=client_key, limit=limit)
                raise HTTPException(status_code=429, detail="Rate limit exceeded")
            dq.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowRateLimiter()


def _client_key_from_request(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def enforce_resolve_rate_limit(request: Request) -> None:
    limit = _int_env("RATE_LIMIT_RESOLVE_PER_MIN", 60)
    rate_limiter.check("resolve", _client_key_from_request(request), limit=limit, window_seconds=60)


def enforce_race_rate_limit(request: Request) -> None:
    limit = _int_env("RATE_LIMIT_RACE_PER_MIN", 30)
    rate_limiter.check("race", _client_key_from_request(request), limit=limit, window_seconds=60)


def _normalize_timestamp(ts: Optional[datetime]) -> str:
    if ts is None:
        return ""
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc).isoformat()
    return ts.astimezone(timezone.utc).isoformat()


def _audit_to_payload(audit: AuditLog) -> Dict[str, Any]:
    return {
        "run_id": audit.run_id,
        "timestamp": _normalize_timestamp(audit.timestamp),
        "ro_id": audit.ro_id,
        "bay_id": audit.bay_id,
        "part_id": audit.part_id,
        "scenario_type": audit.scenario_type,
        "outcome": audit.outcome,
        "decision_latency_ms": int(audit.decision_latency_ms),
        "net_savings_usd": float(audit.net_savings_usd),
        "gross_recovered_usd": float(audit.gross_recovered_usd),
        "courier_cost_usd": float(audit.courier_cost_usd),
        "swap_buffer_usd": float(audit.swap_buffer_usd),
        "approver_id": audit.approver_id or "",
        "constraints_checked": audit.constraints_checked,
        "rationale": audit.rationale,
        "trace_json": audit.trace_json,
    }


def compute_audit_hash(prev_hash: str, audit_payload: Dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hash linking prev_hash and canonical audit payload."""
    canonical = json.dumps(audit_payload, sort_keys=True, separators=(",", ":"), default=str)
    material = f"{prev_hash}|{canonical}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def assign_audit_chain_hashes(db: Session, audit: AuditLog) -> None:
    """Assign prev_hash and record_hash on an AuditLog row and re-chain subsequent rows if needed."""
    if audit.timestamp is None:
        audit.timestamp = utcnow()
    if audit.id is None:
        db.add(audit)
        db.flush()

    prior = (
        db.query(AuditLog)
        .filter(AuditLog.id < audit.id)
        .order_by(AuditLog.id.desc())
        .first()
    )
    prev_hash = prior.record_hash if (prior and prior.record_hash) else GENESIS_HASH
    audit.prev_hash = prev_hash
    audit.record_hash = compute_audit_hash(prev_hash, _audit_to_payload(audit))

    running_hash = audit.record_hash
    later_rows = (
        db.query(AuditLog)
        .filter(AuditLog.id > audit.id)
        .order_by(AuditLog.id.asc())
        .all()
    )
    for row in later_rows:
        row.prev_hash = running_hash
        row.record_hash = compute_audit_hash(running_hash, _audit_to_payload(row))
        running_hash = row.record_hash


def verify_audit_chain(db: Session) -> Dict[str, Any]:
    """Verify SHA-256 prev_hash and record_hash integrity across all AuditLog records."""
    rows = db.query(AuditLog).order_by(AuditLog.id.asc()).all()
    if not rows:
        return {
            "valid": True,
            "total_records": 0,
            "broken_at_id": None,
            "head_hash": GENESIS_HASH,
        }

    expected_prev = GENESIS_HASH
    for row in rows:
        expected_record = compute_audit_hash(expected_prev, _audit_to_payload(row))
        if row.prev_hash != expected_prev or row.record_hash != expected_record:
            return {
                "valid": False,
                "total_records": len(rows),
                "broken_at_id": row.id,
                "head_hash": rows[-1].record_hash or "",
            }
        expected_prev = row.record_hash

    return {
        "valid": True,
        "total_records": len(rows),
        "broken_at_id": None,
        "head_hash": expected_prev,
    }


def enforce_auth_rate_limit(request: Request) -> None:
    rate_limiter.check("manager-auth", _client_key_from_request(request), limit=5, window_seconds=60)
