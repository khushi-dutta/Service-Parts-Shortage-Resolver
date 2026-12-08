"""Circular parts marketplace & EV/green courier sustainability scoring.

Integrates Theme 4 sustainability capabilities directly into Theme 1 parts recovery:
- Evaluates Certified OEM Remanufactured / Circular network stock when new OEM stock is exhausted
  or when the advisor enables circular recovery.
- Computes modeled tailpipe CO2e avoided by dispatching EV/Hybrid shuttles vs. ICE couriers,
  plus embodied manufacturing CO2e saved from remanufactured part reuse.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional


# EPA light-duty commercial courier baseline (~0.41 kg CO2e per mile driven)
ICE_COURIER_KG_CO2_PER_MILE = 0.41

STORE_FLEET_PROFILES: Dict[str, Dict[str, Any]] = {
    "STORE-03": {
        "courier_mode": "EV Parts Shuttle (Zero-Tailpipe)",
        "is_ev": True,
        "emission_factor_kg_per_mile": 0.0,
    },
    "STORE-02": {
        "courier_mode": "Hybrid Courier Van",
        "is_ev": False,
        "emission_factor_kg_per_mile": 0.19,
    },
}


@dataclass(frozen=True)
class CircularPartListing:
    part_id: str
    store_id: str
    store_name: str
    store_code: str
    distance_miles: float
    eta_minutes: int
    courier_fee: float
    live_avail: int
    part_condition: str
    certification: str
    warranty_months: int
    new_oem_price_usd: float
    circular_price_usd: float
    embodied_co2_saved_kg: float


CIRCULAR_NETWORK_CATALOG: Dict[str, List[CircularPartListing]] = {
    "HV-410": [
        CircularPartListing(
            part_id="HV-410",
            store_id="STORE-02",
            store_name="Sister Store #2 (Circular Reman Hub)",
            store_code="ST-02-CIRC",
            distance_miles=11.8,
            eta_minutes=65,
            courier_fee=29.0,
            live_avail=1,
            part_condition="OEM_REMAN_CIRCULAR",
            certification="OEM Certified Remanufactured · 24-mo Warranty",
            warranty_months=24,
            new_oem_price_usd=410.0,
            circular_price_usd=295.0,
            embodied_co2_saved_kg=18.5,
        ),
    ],
    "BC-902": [
        CircularPartListing(
            part_id="BC-902",
            store_id="STORE-03",
            store_name="Sister Store #3 (Circular Reman Hub)",
            store_code="ST-03-CIRC",
            distance_miles=6.2,
            eta_minutes=45,
            courier_fee=18.0,
            live_avail=1,
            part_condition="OEM_REMAN_CIRCULAR",
            certification="OEM Certified Remanufactured · 24-mo Warranty",
            warranty_months=24,
            new_oem_price_usd=245.0,
            circular_price_usd=176.0,
            embodied_co2_saved_kg=14.2,
        ),
    ],
    "SR-774": [
        CircularPartListing(
            part_id="SR-774",
            store_id="STORE-03",
            store_name="Sister Store #3 (Circular Reman Hub)",
            store_code="ST-03-CIRC",
            distance_miles=6.2,
            eta_minutes=50,
            courier_fee=24.0,
            live_avail=1,
            part_condition="OEM_REMAN_CIRCULAR",
            certification="OEM Certified Remanufactured · 24-mo Warranty",
            warranty_months=24,
            new_oem_price_usd=890.0,
            circular_price_usd=640.0,
            embodied_co2_saved_kg=26.4,
        ),
    ],
}


def compute_courier_sustainability(store_id: str, distance_miles: float) -> Dict[str, Any]:
    """Compute courier fleet mode and modeled round-trip tailpipe CO2e avoided vs ICE van."""
    profile = STORE_FLEET_PROFILES.get(
        store_id,
        {
            "courier_mode": "Standard Courier",
            "is_ev": False,
            "emission_factor_kg_per_mile": ICE_COURIER_KG_CO2_PER_MILE,
        },
    )
    round_trip_miles = max(0.0, float(distance_miles)) * 2.0
    baseline_kg = round_trip_miles * ICE_COURIER_KG_CO2_PER_MILE
    actual_kg = round_trip_miles * float(profile["emission_factor_kg_per_mile"])
    avoided_kg = round(max(0.0, baseline_kg - actual_kg), 2)
    return {
        "courier_mode": profile["courier_mode"],
        "is_ev_courier": bool(profile["is_ev"]),
        "round_trip_miles": round(round_trip_miles, 1),
        "co2_avoided_kg": avoided_kg,
    }


def get_circular_listings(part_id: str) -> List[Dict[str, Any]]:
    """Return certified remanufactured / circular network options for a part SKU."""
    key = (part_id or "").strip().upper()
    rows = CIRCULAR_NETWORK_CATALOG.get(key, [])
    out: List[Dict[str, Any]] = []
    for item in rows:
        fleet = compute_courier_sustainability(item.store_id, item.distance_miles)
        customer_savings = round(item.new_oem_price_usd - item.circular_price_usd, 2)
        total_co2 = round(item.embodied_co2_saved_kg + fleet["co2_avoided_kg"], 2)
        out.append(
            {
                "store_id": item.store_id,
                "store_name": item.store_name,
                "store_code": item.store_code,
                "part_id": item.part_id,
                "distance_miles": item.distance_miles,
                "courier_fee": item.courier_fee,
                "eta_minutes": item.eta_minutes,
                "cached_avail": item.live_avail,
                "live_avail": item.live_avail,
                "part_condition": item.part_condition,
                "certification": item.certification,
                "warranty_months": item.warranty_months,
                "new_oem_price_usd": item.new_oem_price_usd,
                "circular_price_usd": item.circular_price_usd,
                "customer_savings_usd": customer_savings,
                "embodied_co2_saved_kg": item.embodied_co2_saved_kg,
                "courier_co2_avoided_kg": fleet["co2_avoided_kg"],
                "total_co2_saved_kg": total_co2,
                "courier_mode": fleet["courier_mode"],
                "is_ev_courier": fleet["is_ev_courier"],
                "stock_freshness": "Circular Reman Hub · Certified",
            }
        )
    return out


def build_resolution_sustainability(
    part_id: str,
    selected_store: Optional[Dict[str, Any]],
    allow_circular: bool,
) -> Dict[str, Any]:
    """Assemble Theme 4 sustainability summary for a resolution response."""
    circular_options = get_circular_listings(part_id)
    top_circular = circular_options[0] if circular_options else None

    if not selected_store:
        return {
            "courier_mode": "Pending sourcing",
            "is_ev_courier": False,
            "courier_co2_avoided_kg": 0.0,
            "embodied_co2_saved_kg": 0.0,
            "total_co2_saved_kg": 0.0,
            "part_condition": "OEM_NEW",
            "customer_part_savings_usd": 0.0,
            "circular_rescue_available": bool(top_circular),
            "circular_option": top_circular,
        }

    is_circular_selected = bool(selected_store.get("part_condition") == "OEM_REMAN_CIRCULAR") or allow_circular and bool(
        selected_store.get("circular_price_usd")
    )
    fleet = compute_courier_sustainability(
        str(selected_store.get("store_id") or ""),
        float(selected_store.get("distance_miles") or 0.0),
    )
    embodied = float(selected_store.get("embodied_co2_saved_kg") or 0.0) if is_circular_selected else 0.0
    cust_savings = float(selected_store.get("customer_savings_usd") or 0.0) if is_circular_selected else 0.0
    return {
        "courier_mode": fleet["courier_mode"],
        "is_ev_courier": fleet["is_ev_courier"],
        "courier_co2_avoided_kg": fleet["co2_avoided_kg"],
        "embodied_co2_saved_kg": embodied,
        "total_co2_saved_kg": round(fleet["co2_avoided_kg"] + embodied, 2),
        "part_condition": "OEM_REMAN_CIRCULAR" if is_circular_selected else "OEM_NEW",
        "certification": selected_store.get("certification") if is_circular_selected else "OEM New Replacement",
        "customer_part_savings_usd": cust_savings,
        "circular_rescue_available": bool(top_circular) and not is_circular_selected,
        "circular_option": top_circular,
    }
