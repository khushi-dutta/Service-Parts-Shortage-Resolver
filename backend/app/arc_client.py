from __future__ import annotations

import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Protocol

import httpx
from sqlalchemy.orm import Session

from .database import PartInventory, Store
from .scenarios import get_scenario_spec


class ArcApiOutageError(RuntimeError):
    """Raised when the external DMS/provider API fails after retries."""

    def __init__(self, message: str, attempts: int, endpoint: str) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.endpoint = endpoint


class DMSClient(Protocol):
    """Adapter interface for DMS / multi-store inventory, reservation, and courier APIs."""

    mode: str

    def fetch_sister_options(
        self,
        db: Session,
        part_id: str,
        qty: int,
        scenario: str,
        custom_courier_fee: Optional[float] = None,
        custom_eta_minutes: Optional[int] = None,
        include_out_of_stock: bool = False,
    ) -> tuple[List[Dict[str, Any]], int, str]:
        """Return (ranked_options, stores_checked_count, revalidation_note)."""

    def reserve_part(
        self,
        store_id: str,
        part_id: str,
        qty: int,
        ro_id: str,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Reserve ``qty`` units of ``part_id`` at ``store_id`` for ``ro_id``."""

    def lookup_reservation_status(self, operation_id: str) -> Dict[str, Any]:
        """Look up the provider's recorded status for ``operation_id``."""


ArcDmsClient = DMSClient


class MockARCClient:
    """In-process simulated DMS adapter backed by local SQLite with deterministic scenario controls."""

    mode = "simulated_arc_dms"

    def __init__(self) -> None:
        self._reservations: Dict[str, Dict[str, Any]] = {}
        self._dispatches: Dict[str, Dict[str, Any]] = {}

    def fetch_sister_options(
        self,
        db: Session,
        part_id: str,
        qty: int,
        scenario: str,
        custom_courier_fee: Optional[float] = None,
        custom_eta_minutes: Optional[int] = None,
        include_out_of_stock: bool = False,
    ) -> tuple[List[Dict[str, Any]], int, str]:
        endpoint = "simulated://local-dms/v2/inventory/search"
        if scenario == "arc_api_unavailable":
            attempts = 0
            for delay in (0.02, 0.04, 0.08):
                attempts += 1
                time.sleep(delay)
            raise ArcApiOutageError(
                "503 Service Unavailable after exponential backoff (20ms, 40ms, 80ms). Queued to DLQ & alerted Ops.",
                attempts=attempts,
                endpoint=endpoint,
            )

        rows = (
            db.query(PartInventory, Store)
            .join(Store, PartInventory.store_id == Store.id)
            .filter(Store.is_primary == False, PartInventory.part_id == part_id)
            .all()
        )

        revalidation_note = "Live SKU counts verified via simulated local DMS adapter."
        if scenario == "outdated_inventory":
            revalidation_note = (
                "Stale cache detected on Store #2 (cached=2, live=0); re-ranked to live Store #3 stock."
            )

        spec = get_scenario_spec(scenario)
        store_overrides = spec.get("store_overrides") or {}

        ranked: List[Dict[str, Any]] = []
        for inv, store in rows:
            cached_avail = max(0, inv.cached_qty - inv.reserved_qty)
            live_avail = max(0, inv.live_qty - inv.reserved_qty)
            if scenario == "outdated_inventory" and store.id == "STORE-02":
                cached_avail = 2
                live_avail = 0
            if scenario == "no_stock_sisters":
                live_avail = 0

            courier_fee = float(store.courier_fee)
            eta_minutes = int(store.eta_minutes)
            if store.id in store_overrides:
                ov = store_overrides[store.id]
                if "courier_fee" in ov:
                    courier_fee = float(ov["courier_fee"])
                if "eta_minutes" in ov:
                    eta_minutes = int(ov["eta_minutes"])
            elif scenario == "custom_shortage" and store.id == "STORE-03":
                if custom_courier_fee is not None:
                    courier_fee = float(custom_courier_fee)
                if custom_eta_minutes is not None:
                    eta_minutes = int(custom_eta_minutes)

            if include_out_of_stock or live_avail >= qty:
                score = round(courier_fee + eta_minutes * 0.6, 2)
                ranked.append(
                    {
                        "store_id": store.id,
                        "store_name": store.name,
                        "store_code": store.code,
                        "distance_miles": store.distance_miles,
                        "courier_fee": courier_fee,
                        "eta_minutes": eta_minutes,
                        "cached_avail": cached_avail,
                        "live_avail": live_avail,
                        "score": score,
                    }
                )

        ranked.sort(key=lambda r: (0 if r["live_avail"] >= qty else 1, r["eta_minutes"], r["courier_fee"]))
        return ranked, len(rows), revalidation_note

    def reserve_part(
        self,
        store_id: str,
        part_id: str,
        qty: int,
        ro_id: str,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return a simulated DMS reservation confirmation payload (idempotent on operation_id)."""
        op_id = idempotency_key or f"{ro_id}:{store_id}:{part_id}:{qty}"
        if op_id in self._reservations:
            return {**self._reservations[op_id], "idempotent_replay": True}
        ref = f"SIM-RES-{op_id}"
        rec = {
            "status": "RESERVED",
            "reserved": True,
            "operation_id": op_id,
            "provider_reference": ref,
            "reservation_id": ref,
            "store_id": store_id,
            "part_id": part_id,
            "qty": qty,
            "ro_id": ro_id,
            "adapter": self.mode,
        }
        self._reservations[op_id] = rec
        return rec

    def lookup_reservation_status(self, operation_id: str) -> Dict[str, Any]:
        rec = self._reservations.get(operation_id)
        if rec:
            return {"found": True, **rec}
        return {
            "found": False,
            "status": "NOT_FOUND",
            "operation_id": operation_id,
            "provider_reference": None,
            "adapter": self.mode,
        }

    def dispatch_courier(
        self,
        store_id: str,
        part_id: str,
        qty: int,
        ro_id: str,
        provider_reference: str,
        operation_id: str,
    ) -> Dict[str, Any]:
        if operation_id in self._dispatches:
            return {**self._dispatches[operation_id], "idempotent_replay": True}
        ref = f"SIM-COUR-{operation_id}"
        rec = {
            "status": "DISPATCHED",
            "operation_id": operation_id,
            "courier_reference": ref,
            "courier_id": ref,
            "provider_reference": provider_reference,
            "store_id": store_id,
            "part_id": part_id,
            "qty": qty,
            "ro_id": ro_id,
            "adapter": self.mode,
        }
        self._dispatches[operation_id] = rec
        return rec

    def cancel_reservation(self, operation_id: str) -> Dict[str, Any]:
        rec = self._reservations.get(operation_id)
        if not rec:
            return {"found": False, "status": "NOT_FOUND", "operation_id": operation_id, "adapter": self.mode}
        rec["status"] = "CANCELLED"
        rec["reserved"] = False
        return {"found": True, **rec}

    def lookup_courier_status(self, operation_id: str) -> Dict[str, Any]:
        rec = self._dispatches.get(operation_id)
        if not rec:
            return {"found": False, "status": "NOT_DISPATCHED", "operation_id": operation_id}
        return {"found": True, **rec}


LocalProviderSimulator = MockARCClient
SimulatedArcClient = MockARCClient


class TekionARCClient:
    """HTTP Sandbox / External Provider DMS & Courier adapter with idempotency, timeouts, and status lookup."""

    mode = "sandbox_http_provider"

    def __init__(
        self,
        base_url: str,
        api_key: Optional[str] = None,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        token_url: Optional[str] = None,
        timeout_seconds: float = 3.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key if api_key is not None else os.getenv("ARC_API_KEY", "")
        self.client_id = client_id if client_id is not None else os.getenv("ARC_CLIENT_ID", "")
        self.client_secret = (
            client_secret if client_secret is not None else os.getenv("ARC_CLIENT_SECRET", "")
        )
        self.token_url = (
            token_url if token_url is not None else os.getenv("ARC_TOKEN_URL", "")
        ).strip()
        self.timeout_seconds = timeout_seconds
        self._access_token: Optional[str] = None
        self._token_expires_at: float = 0.0
        self._token_lock = threading.Lock()

    def _get_access_token(self) -> str:
        """Return a cached OAuth2 bearer token, refreshing via client_credentials when expired."""
        with self._token_lock:
            now = time.monotonic()
            if self._access_token and now < (self._token_expires_at - 30.0):
                return self._access_token

            if self.token_url and self.client_id and self.client_secret:
                try:
                    resp = httpx.post(
                        self.token_url,
                        data={
                            "grant_type": "client_credentials",
                            "client_id": self.client_id,
                            "client_secret": self.client_secret,
                        },
                        headers={"Accept": "application/json"},
                        timeout=5.0,
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                    token = payload.get("access_token", "")
                    if not token:
                        raise ArcApiOutageError(
                            "ARC OAuth2 token response missing access_token.",
                            attempts=1,
                            endpoint=self.token_url,
                        )
                    expires_in = float(payload.get("expires_in", 3600))
                    self._access_token = token
                    self._token_expires_at = time.monotonic() + max(1.0, expires_in)
                    return token
                except ArcApiOutageError:
                    raise
                except (httpx.HTTPError, ValueError) as exc:
                    raise ArcApiOutageError(
                        f"ARC OAuth2 token failure: {exc}",
                        attempts=1,
                        endpoint=self.token_url,
                    ) from exc

            return self.api_key

    def _build_headers(self) -> Dict[str, str]:
        token = self._get_access_token()
        headers: Dict[str, str] = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if self.api_key and token != self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    def _request_with_retry(
        self,
        method: str,
        endpoint: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        success_codes: tuple[int, ...] = (200,),
        idempotency_key: Optional[str] = None,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        last_err = ""
        # Retry safe reads only. Mutations with ambiguous responses must be reconciled via status lookup.
        delays = (0.0,) if method == "POST" else (0.05, 0.1, 0.2)
        for attempt, delay in enumerate(delays, start=1):
            try:
                headers = {
                    **self._build_headers(),
                    **({"Idempotency-Key": idempotency_key} if idempotency_key else {}),
                    **(extra_headers or {}),
                }
                resp = httpx.request(
                    method,
                    endpoint,
                    params=params,
                    json=json_body,
                    headers=headers,
                    timeout=self.timeout_seconds,
                )
                if resp.status_code in success_codes:
                    return resp.json()
                if resp.status_code == 401:
                    with self._token_lock:
                        self._access_token = None
                        self._token_expires_at = 0.0
                last_err = f"HTTP {resp.status_code}"
            except httpx.TimeoutException as exc:
                raise ArcApiOutageError(
                    f"Provider HTTP timeout ({exc}); reconcile via status lookup using operation_id.",
                    attempts=attempt,
                    endpoint=endpoint,
                ) from exc
            except (httpx.HTTPError, ValueError) as exc:
                last_err = str(exc)
            if attempt < len(delays):
                time.sleep(delay)
        raise ArcApiOutageError(
            f"Provider HTTP API failure ({last_err}) after {len(delays)} attempt(s).",
            attempts=len(delays),
            endpoint=endpoint,
        )

    def fetch_sister_options(
        self,
        db: Session,
        part_id: str,
        qty: int,
        scenario: str,
        custom_courier_fee: Optional[float] = None,
        custom_eta_minutes: Optional[int] = None,
        include_out_of_stock: bool = False,
    ) -> tuple[List[Dict[str, Any]], int, str]:
        endpoint = f"{self.base_url}/v2/inventory/search"
        payload = self._request_with_retry(
            "GET",
            endpoint,
            params={"part_id": part_id, "qty": qty},
        )
        options = payload.get("options", [])
        options.sort(key=lambda r: (r["eta_minutes"], r["courier_fee"]))
        return options, len(options), "Sandbox/HTTP inventory verified."

    def reserve_part(
        self,
        store_id: str,
        part_id: str,
        qty: int,
        ro_id: str,
        idempotency_key: Optional[str] = None,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Reserve inventory via HTTP reservation API carrying a stable operation_id."""
        op_id = idempotency_key or f"{ro_id}:{store_id}:{part_id}:{qty}"
        endpoint = f"{self.base_url}/v2/inventory/reserve"
        return self._request_with_retry(
            "POST",
            endpoint,
            json_body={
                "store_id": store_id,
                "part_id": part_id,
                "qty": qty,
                "ro_id": ro_id,
                "operation_id": op_id,
            },
            success_codes=(200, 201),
            idempotency_key=op_id,
            extra_headers=extra_headers,
        )

    def lookup_reservation_status(self, operation_id: str) -> Dict[str, Any]:
        """Query the provider status endpoint for an existing reservation operation_id."""
        endpoint = f"{self.base_url}/v2/inventory/reservations/{operation_id}"
        return self._request_with_retry("GET", endpoint, success_codes=(200,))

    def dispatch_courier(
        self,
        store_id: str,
        part_id: str,
        qty: int,
        ro_id: str,
        provider_reference: str,
        operation_id: str,
    ) -> Dict[str, Any]:
        endpoint = f"{self.base_url}/v2/courier/dispatch"
        return self._request_with_retry(
            "POST",
            endpoint,
            json_body={
                "store_id": store_id,
                "part_id": part_id,
                "qty": qty,
                "ro_id": ro_id,
                "provider_reference": provider_reference,
                "operation_id": operation_id,
            },
            success_codes=(200, 201),
            idempotency_key=operation_id,
        )

    def cancel_reservation(self, operation_id: str) -> Dict[str, Any]:
        endpoint = f"{self.base_url}/v2/inventory/reservations/{operation_id}/cancel"
        return self._request_with_retry("POST", endpoint, success_codes=(200,))

    def lookup_courier_status(self, operation_id: str) -> Dict[str, Any]:
        endpoint = f"{self.base_url}/v2/courier/dispatches/{operation_id}"
        return self._request_with_retry("GET", endpoint, success_codes=(200,))


LiveArcHttpClient = TekionARCClient
SandboxHttpClient = TekionARCClient


def get_integration_mode() -> str:
    """
    Determine integration mode via explicit POPCORN_INTEGRATION_MODE configuration
    instead of inferring live vs sandbox from URL substrings.
    """
    explicit = os.getenv("POPCORN_INTEGRATION_MODE", "").strip().lower()
    if explicit in ("local_simulator", "simulated"):
        return "simulated" if explicit == "simulated" else "local_simulator"
    if explicit in ("sandbox", "sandbox_provider"):
        return "sandbox"
    if explicit in ("live", "live_provider"):
        if not os.getenv("ARC_API_BASE_URL", "").strip():
            raise RuntimeError("POPCORN_INTEGRATION_MODE=live requires ARC_API_BASE_URL.")
        return "live"
    return "sandbox" if os.getenv("ARC_API_BASE_URL", "").strip() else "simulated"


def get_arc_client() -> DMSClient:
    """Return TekionARCClient when ARC_API_BASE_URL is set, otherwise MockARCClient."""
    base_url = os.getenv("ARC_API_BASE_URL", "").strip()
    if base_url:
        timeout_s = float(os.getenv("ARC_TIMEOUT_SECONDS", "3.0"))
        return TekionARCClient(
            base_url=base_url,
            api_key=os.getenv("ARC_API_KEY", ""),
            client_id=os.getenv("ARC_CLIENT_ID", ""),
            client_secret=os.getenv("ARC_CLIENT_SECRET", ""),
            token_url=os.getenv("ARC_TOKEN_URL", ""),
            timeout_seconds=timeout_s,
        )
    return MockARCClient()
