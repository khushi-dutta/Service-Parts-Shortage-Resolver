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
DEFAULT_ADVISOR_ID = "ADV-T1-102 (J. Alvarez)"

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


def _get_advisor_pin() -> str:
    return os.getenv("ADVISOR_PIN", "").strip() or _get_manager_pin()


def log_structured_event(event: str, **fields: Any) -> None:
    """Emit a single-line structured JSON log record."""
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event,
        **fields,
    }
    _logger.info(json.dumps(payload, default=str, separators=(",", ":")))


def _get_server_accounts() -> list[Dict[str, str]]:
    """Server-owned account directory binding credentials to fixed roles, tenants, and stores."""
    mgr_pin = _get_manager_pin()
    adv_pin = _get_advisor_pin()
    accounts: list[Dict[str, str]] = []
    if adv_pin:
        accounts.append(
            {
                "account_id": "demo-advisor",
                "pin": adv_pin,
                "role": "ADVISOR",
                "user_id": os.getenv("ADVISOR_ID", DEFAULT_ADVISOR_ID),
                "tenant_id": "TENANT-DEMO",
                "store_id": "STORE-01",
            }
        )
    if mgr_pin:
        accounts.append(
            {
                "account_id": "demo-manager",
                "pin": mgr_pin,
                "role": "MANAGER",
                "user_id": os.getenv("MANAGER_ID", DEFAULT_APPROVER_ID),
                "tenant_id": "TENANT-DEMO",
                "store_id": "STORE-01",
            }
        )
    alt_mgr_pin = os.getenv("ALT_TENANT_MANAGER_PIN", "").strip()
    if alt_mgr_pin:
        accounts.append(
            {
                "account_id": "west-manager",
                "pin": alt_mgr_pin,
                "role": "MANAGER",
                "user_id": os.getenv("ALT_TENANT_MANAGER_ID", "MGR-WEST-901 (T. Morales)"),
                "tenant_id": "TENANT-WEST",
                "store_id": "STORE-99",
            }
        )
    alt_adv_pin = os.getenv("ALT_TENANT_ADVISOR_PIN", "").strip()
    if alt_adv_pin:
        accounts.append(
            {
                "account_id": "west-advisor",
                "pin": alt_adv_pin,
                "role": "ADVISOR",
                "user_id": os.getenv("ALT_TENANT_ADVISOR_ID", "ADV-WEST-204 (N. Cho)"),
                "tenant_id": "TENANT-WEST",
                "store_id": "STORE-99",
            }
        )
    return accounts


def issue_session_token(
    pin: str,
    role: str = "ADVISOR",
    user_id: Optional[str] = None,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate role PIN in constant time against server-controlled accounts and issue a signed HS256 JWT."""
    norm_role = (role or "ADVISOR").strip().upper()
    if norm_role not in ("ADVISOR", "MANAGER"):
        raise HTTPException(status_code=400, detail="Unsupported role.")

    if norm_role == "MANAGER" and not _get_manager_pin():
        raise HTTPException(
            status_code=503,
            detail="Manager authentication is not configured. Set MANAGER_PIN on the server.",
        )
    if norm_role == "ADVISOR" and not _get_advisor_pin():
        raise HTTPException(
            status_code=503,
            detail="Application authentication is not configured. Set ADVISOR_PIN or MANAGER_PIN on the server.",
        )

    provided_pin = (pin or "").strip()
    req_acct = (account_id or "").strip().lower()
    candidates = [
        acct
        for acct in _get_server_accounts()
        if acct["role"] == norm_role and (not req_acct or acct["account_id"].lower() == req_acct)
    ]

    matched_account: Optional[Dict[str, str]] = None
    if provided_pin:
        for acct in candidates:
            if hmac.compare_digest(provided_pin, acct["pin"]):
                matched_account = acct
                break

    if not matched_account:
        log_structured_event("auth_failed", role=norm_role, reason="invalid_pin_or_account", account_id=req_acct or "default")
        raise HTTPException(status_code=401, detail=f"Invalid {norm_role.lower()} credentials.")

    resolved_user = matched_account["user_id"]
    clean_tenant = matched_account["tenant_id"]
    clean_store = matched_account["store_id"]
    now_ts = int(time.time())
    expires_in = 3600
    claims = {
        "sub": resolved_user,
        "approver_id": resolved_user,
        "user_id": resolved_user,
        "role": norm_role,
        "tenant_id": clean_tenant,
        "store_id": clean_store,
        "account_id": matched_account["account_id"],
        "iat": now_ts,
        "exp": now_ts + expires_in,
    }
    token = jwt.encode(claims, _get_auth_secret_key(), algorithm="HS256")
    if isinstance(token, bytes):
        token = token.decode("utf-8")

    log_structured_event(
        "session_token_issued",
        role=norm_role,
        user_id=resolved_user,
        tenant_id=clean_tenant,
        store_id=clean_store,
        account_id=matched_account["account_id"],
        expires_in=expires_in,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "role": norm_role,
        "user_id": resolved_user,
        "approver_id": resolved_user,
        "tenant_id": clean_tenant,
        "store_id": clean_store,
        "account_id": matched_account["account_id"],
        "expires_in": expires_in,
    }


def issue_manager_token(
    pin: str,
    approver_id: str = DEFAULT_APPROVER_ID,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate manager PIN in constant time against server-owned accounts and issue a signed HS256 JWT."""
    return issue_session_token(
        pin=pin,
        role="MANAGER",
        account_id=account_id,
    )


def decode_session_jwt(token: str) -> Optional[Dict[str, str]]:
    try:
        payload = jwt.decode(token, _get_auth_secret_key(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    role = str(payload.get("role", "")).strip().upper()
    if role not in ("ADVISOR", "MANAGER"):
        return None
    user_id = str(payload.get("approver_id") or payload.get("user_id") or payload.get("sub") or DEFAULT_ADVISOR_ID)
    tenant_id = str(payload.get("tenant_id") or "TENANT-DEMO")
    store_id = str(payload.get("store_id") or "STORE-01")
    return {"role": role, "user_id": user_id, "tenant_id": tenant_id, "store_id": store_id}


def _decode_manager_jwt(token: str) -> Optional[str]:
    decoded = decode_session_jwt(token)
    if not decoded or decoded["role"] != "MANAGER":
        return None
    return decoded["user_id"]


def issue_companion_token(
    ro_id: str,
    tenant_id: str = "TENANT-DEMO",
    sandbox_id: Optional[str] = None,
    expires_in: int = 86400,
) -> Dict[str, Any]:
    """Issue a signed, expiring HS256 token scoped strictly to one customer repair order."""
    clean_ro = (ro_id or "").strip()
    if not clean_ro:
        raise HTTPException(status_code=400, detail="Repair order ID is required.")
    now_ts = int(time.time())
    ttl = max(60, min(604800, int(expires_in)))
    claims: Dict[str, Any] = {
        "sub": f"companion:{clean_ro}",
        "token_type": "companion",
        "scope": "customer_companion",
        "ro_id": clean_ro,
        "tenant_id": tenant_id,
        "iat": now_ts,
        "exp": now_ts + ttl,
    }
    if sandbox_id:
        claims["sandbox_id"] = sandbox_id
    token = jwt.encode(claims, _get_auth_secret_key(), algorithm="HS256")
    if isinstance(token, bytes):
        token = token.decode("utf-8")
    return {
        "token": token,
        "ro_id": clean_ro,
        "tenant_id": tenant_id,
        "expires_in": ttl,
    }


def verify_companion_token(
    expected_ro_id: str,
    authorization: Optional[str] = None,
    query_token: Optional[str] = None,
) -> Dict[str, str]:
    """Verify a signed, non-expired customer companion token scoped to expected_ro_id."""
    raw_token = ""
    if authorization:
        auth_val = authorization.strip()
        if auth_val.lower().startswith("bearer "):
            raw_token = auth_val[7:].strip()
    if not raw_token and query_token:
        raw_token = query_token.strip()

    if not raw_token:
        raise HTTPException(
            status_code=401,
            detail="Signed customer companion token required. Open the link from your QR code or advisor.",
        )
    try:
        payload = jwt.decode(raw_token, _get_auth_secret_key(), algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=401,
            detail="Customer companion link has expired. Request a new link from your advisor.",
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid customer companion token.",
        ) from exc

    if payload.get("token_type") != "companion" or payload.get("scope") != "customer_companion":
        raise HTTPException(status_code=403, detail="Token is not valid for customer companion access.")

    token_ro = str(payload.get("ro_id") or "")
    if token_ro != expected_ro_id:
        raise HTTPException(
            status_code=403,
            detail="Customer companion token is scoped to a different repair order.",
        )
    return {
        "ro_id": token_ro,
        "tenant_id": str(payload.get("tenant_id") or "TENANT-DEMO"),
        "sandbox_id": str(payload.get("sandbox_id") or ""),
    }


def verify_authenticated_session(
    authorization: Optional[str] = None,
    query_token: Optional[str] = None,
    x_role: Optional[str] = None,
) -> Dict[str, str]:
    """Verify an active ADVISOR or MANAGER JWT session. Never trusts X-Role to elevate privileges."""
    raw_token = ""
    if authorization:
        auth_val = authorization.strip()
        if auth_val.lower().startswith("bearer "):
            raw_token = auth_val[7:].strip()
    if not raw_token and query_token:
        raw_token = query_token.strip()

    decoded = decode_session_jwt(raw_token) if raw_token else None
    if not decoded:
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Sign in with an advisor or manager session token.",
        )

    # Allow a signed-in manager to optionally test the advisor view via X-Role: ADVISOR,
    # while never allowing X-Role: MANAGER to escalate an advisor token.
    effective_role = decoded["role"]
    if x_role is not None and x_role.strip() != "":
        requested_role = x_role.strip().upper()
        if requested_role == "ADVISOR":
            effective_role = "ADVISOR"
        elif requested_role != decoded["role"]:
            raise HTTPException(
                status_code=403,
                detail="Service Manager role required to elevate or perform manager actions.",
            )
    return {
        "role": effective_role,
        "user_id": decoded["user_id"],
        "tenant_id": decoded["tenant_id"],
        "store_id": decoded["store_id"],
    }


def verify_manager_auth(
    authorization: Optional[str] = None,
    x_manager_auth: Optional[str] = None,
    x_role: Optional[str] = None,
) -> str:
    """
    Verify Service Manager authentication via a signed JWT.

    Sending X-Role alone without a valid credential raises 401; non-MANAGER X-Role or
    an ADVISOR JWT raises 403.
    """
    if x_role is not None and x_role.strip() != "" and x_role.strip().upper() != "MANAGER":
        raise HTTPException(
            status_code=403,
            detail="Service Manager role required to authorize, reject, reconcile, or reset.",
        )

    for candidate in (authorization, x_manager_auth):
        if not candidate:
            continue
        val = candidate.strip()
        if val.lower().startswith("bearer "):
            val = val[7:].strip()
        if not val:
            continue
        decoded = decode_session_jwt(val)
        if decoded:
            if decoded["role"] != "MANAGER":
                raise HTTPException(
                    status_code=403,
                    detail="Service Manager role required to authorize, reject, reconcile, or reset.",
                )
            return decoded["user_id"]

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
    limit = _int_env("RATE_LIMIT_AUTH_PER_MIN", 5)
    rate_limiter.check("manager-auth", _client_key_from_request(request), limit=limit, window_seconds=60)
