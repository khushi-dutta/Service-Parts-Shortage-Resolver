from __future__ import annotations

import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Protocol

import httpx
from sqlalchemy.orm import Session

from .database import PartInventory, Store


class ArcApiOutageError(RuntimeError):
    """Raised when the external ARC DMS API fails after exponential retries."""

    def __init__(self, message: str, attempts: int, endpoint: str) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.endpoint = endpoint


class DMSClient(Protocol):
    """Adapter interface for Tekion ARC DMS / multi-store inventory & reservation APIs."""

    mode: str

    def fetch_sister_options(
        self,
        db: Session,
        part_id: str,
        qty: int,
        scenario: str,
        custom_courier_fee: Optional[float] = None,
        custom_eta_minutes: Optional[int] = None,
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


ArcDmsClient = DMSClient


class MockARCClient:
    """In-process ARC DMS adapter backed by local DB with deterministic chaos fault injection."""

    mode = "simulated_arc_dms"

    def fetch_sister_options(
        self,
        db: Session,
        part_id: str,
        qty: int,
        scenario: str,
        custom_courier_fee: Optional[float] = None,
        custom_eta_minutes: Optional[int] = None,
    ) -> tuple[List[Dict[str, Any]], int, str]:
        endpoint = "https://arc-api.tekion.mock/v2/inventory/reserve"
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

        revalidation_note = "Live SKU counts verified via ARC adapter."
        if scenario == "outdated_inventory":
            revalidation_note = (
                "Stale cache detected on Store #2 (cached=2, live=0); re-ranked to live Store #3 stock."
            )

        ranked: List[Dict[str, Any]] = []
        for inv, store in rows:
            cached_avail = max(0, inv.cached_qty - inv.reserved_qty)
            live_avail = max(0, inv.live_qty - inv.reserved_qty)
            if scenario == "outdated_inventory" and store.id == "STORE-02":
                cached_avail = 2
                live_avail = 0
            if scenario == "no_stock_sisters":
                live_avail = 0

            courier_fee = store.courier_fee
            eta_minutes = store.eta_minutes
            if scenario in ("transfer_above_75", "judge_case") and store.id == "STORE-03":
                courier_fee = 92.0
            elif scenario == "custom_shortage" and store.id == "STORE-03":
                if custom_courier_fee is not None:
                    courier_fee = custom_courier_fee
                if custom_eta_minutes is not None:
                    eta_minutes = custom_eta_minutes

            if live_avail >= qty:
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

        ranked.sort(key=lambda r: (r["eta_minutes"], r["courier_fee"]))
        return ranked, len(rows), revalidation_note

    def reserve_part(
        self,
        store_id: str,
        part_id: str,
        qty: int,
        ro_id: str,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return a simulated ARC reservation confirmation payload."""
        return {
            "status": "RESERVED",
            "reserved": True,
            "reservation_id": f"MOCK-ARC-{idempotency_key or uuid.uuid4().hex[:8].upper()}",
            "store_id": store_id,
            "part_id": part_id,
            "qty": qty,
            "ro_id": ro_id,
            "adapter": self.mode,
        }


SimulatedArcClient = MockARCClient


class TekionARCClient:
    """Production HTTP Tekion ARC DMS adapter with OAuth2 token caching and exponential retries."""

    mode = "live_arc_http"

    def __init__(
        self,
        base_url: str,
        api_key: Optional[str] = None,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        token_url: Optional[str] = None,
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
    ) -> Dict[str, Any]:
        last_err = ""
        # Retry safe reads. An ambiguous mutation must be reconciled with the provider.
        delays = (0.0,) if method == "POST" else (0.05, 0.1, 0.2)
        for attempt, delay in enumerate(delays, start=1):
            try:
                resp = httpx.request(
                    method,
                    endpoint,
                    params=params,
                    json=json_body,
                    headers={**self._build_headers(), **({"Idempotency-Key": idempotency_key} if idempotency_key else {})},
                    timeout=3.0,
                )
                if resp.status_code in success_codes:
                    return resp.json()
                if resp.status_code == 401:
                    with self._token_lock:
                        self._access_token = None
                        self._token_expires_at = 0.0
                last_err = f"HTTP {resp.status_code}"
            except (httpx.HTTPError, ValueError) as exc:
                last_err = str(exc)
            if attempt < len(delays):
                time.sleep(delay)
        raise ArcApiOutageError(
            f"ARC HTTP API failure ({last_err}) after {len(delays)} attempt(s).",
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
    ) -> tuple[List[Dict[str, Any]], int, str]:
        endpoint = f"{self.base_url}/v2/inventory/search"
        payload = self._request_with_retry(
            "GET",
            endpoint,
            params={"part_id": part_id, "qty": qty},
        )
        options = payload.get("options", [])
        options.sort(key=lambda r: (r["eta_minutes"], r["courier_fee"]))
        return options, len(options), "Live HTTP ARC inventory verified."

    def reserve_part(
        self,
        store_id: str,
        part_id: str,
        qty: int,
        ro_id: str,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Reserve inventory via Tekion ARC HTTP reservation API."""
        endpoint = f"{self.base_url}/v2/inventory/reserve"
        return self._request_with_retry(
            "POST",
            endpoint,
            json_body={
                "store_id": store_id,
                "part_id": part_id,
                "qty": qty,
                "ro_id": ro_id,
            },
            success_codes=(200, 201),
            idempotency_key=idempotency_key or f"{ro_id}:{store_id}:{part_id}:{qty}",
        )


LiveArcHttpClient = TekionARCClient


def get_arc_client() -> DMSClient:
    """Return TekionARCClient when ARC_API_BASE_URL is set, otherwise MockARCClient."""
    base_url = os.getenv("ARC_API_BASE_URL", "").strip()
    if base_url:
        return TekionARCClient(
            base_url=base_url,
            api_key=os.getenv("ARC_API_KEY", ""),
            client_id=os.getenv("ARC_CLIENT_ID", ""),
            client_secret=os.getenv("ARC_CLIENT_SECRET", ""),
            token_url=os.getenv("ARC_TOKEN_URL", ""),
        )
    return MockARCClient()
