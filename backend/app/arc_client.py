from __future__ import annotations

import os
import time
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


class ArcDmsClient(Protocol):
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


class SimulatedArcClient:
    """In-process ARC DMS adapter backed by SQLite with deterministic chaos fault injection."""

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
            if scenario == "transfer_above_75" and store.id == "STORE-03":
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


class LiveArcHttpClient:
    """Production HTTP ARC DMS adapter with exponential retries and fallback."""

    mode = "live_arc_http"

    def __init__(self, base_url: str, api_key: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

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
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        last_err = ""
        for attempt, delay in enumerate((0.05, 0.1, 0.2), start=1):
            try:
                resp = httpx.get(
                    endpoint,
                    params={"part_id": part_id, "qty": qty},
                    headers=headers,
                    timeout=3.0,
                )
                if resp.status_code == 200:
                    payload = resp.json()
                    options = payload.get("options", [])
                    options.sort(key=lambda r: (r["eta_minutes"], r["courier_fee"]))
                    return options, len(options), "Live HTTP ARC inventory verified."
                last_err = f"HTTP {resp.status_code}"
            except httpx.HTTPError as exc:
                last_err = str(exc)
            if attempt < 3:
                time.sleep(delay)
        raise ArcApiOutageError(
            f"ARC HTTP API failure ({last_err}) after 3 attempts.",
            attempts=3,
            endpoint=endpoint,
        )


def get_arc_client() -> ArcDmsClient:
    """Return LiveArcHttpClient when ARC_API_BASE_URL is set, otherwise SimulatedArcClient."""
    base_url = os.getenv("ARC_API_BASE_URL", "").strip()
    if base_url:
        return LiveArcHttpClient(base_url=base_url, api_key=os.getenv("ARC_API_KEY", ""))
    return SimulatedArcClient()
