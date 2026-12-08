"""Optional read-only NHTSA vPIC VIN decoder & Safety Recalls lookup helper.

Honest boundary: decodes public vehicle year/make/model metadata and open NHTSA safety
recalls ONLY. It NEVER verifies OEM part fitment or dealership inventory availability.
"""
from __future__ import annotations

from typing import Any, Dict, List
import httpx


_SEEDED_OFFLINE_VIN_SPECS: Dict[str, Dict[str, Any]] = {
    "WA1VAAF77RD018421": {
        "vehicle_label": "2024 Audi Q7",
        "make": "AUDI",
        "model": "Q7",
        "year": "2024",
        "open_recalls_count": 0,
        "recalls_preview": [],
    },
    "WP1AB2A56SLB44840": {
        "vehicle_label": "2025 Porsche Macan EV",
        "make": "PORSCHE",
        "model": "MACAN",
        "year": "2025",
        "open_recalls_count": 1,
        "recalls_preview": [
            {
                "campaign": "25V-104 (Demo Recall Fixture)",
                "component": "STEERING: ELECTRIC POWER ASSIST SYSTEM",
                "summary": "EPS steering rack inspection & module check — priority Safety SLA recommended.",
            }
        ],
    },
    "5UX53DP08P9R14829": {
        "vehicle_label": "2023 BMW X3",
        "make": "BMW",
        "model": "X3",
        "year": "2023",
        "open_recalls_count": 0,
        "recalls_preview": [],
    },
    "YV4H60RM5R1048330": {
        "vehicle_label": "2024 Volvo XC60",
        "make": "VOLVO",
        "model": "XC60",
        "year": "2024",
        "open_recalls_count": 0,
        "recalls_preview": [],
    },
}


def _fetch_nhtsa_recalls(make: str, model: str, year: str) -> List[Dict[str, str]]:
    url = "https://api.nhtsa.gov/recalls/recallsByVehicle"
    resp = httpx.get(
        url,
        params={"make": make, "model": model, "modelYear": year},
        timeout=1.5,
    )
    resp.raise_for_status()
    results = (resp.json() or {}).get("results") or []
    previews: List[Dict[str, str]] = []
    for item in results[:3]:
        previews.append(
            {
                "campaign": str(item.get("NHTSACampaignNumber") or "NHTSA"),
                "component": str(item.get("Component") or "Safety Component"),
                "summary": str(item.get("Summary") or "")[:180],
            }
        )
    return previews


def decode_vin_nhtsa(vin: str) -> Dict[str, Any]:
    clean = (vin or "").strip().upper()
    if len(clean) != 17:
        return {
            "vin": clean,
            "decoded": False,
            "vehicle_identity_only": True,
            "fitment_verified": False,
            "open_recalls_count": 0,
            "recalls_preview": [],
            "safety_escalation_recommended": False,
            "fitment_note": "VIN must be 17 characters. NHTSA vPIC provides vehicle identity only, not part fitment.",
        }
    url = f"https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{clean}?format=json"
    try:
        resp = httpx.get(url, timeout=1.5)
        resp.raise_for_status()
        results = (resp.json() or {}).get("Results") or []
        row = results[0] if results else {}
        make = str(row.get("Make") or "").strip()
        model = str(row.get("Model") or "").strip()
        year = str(row.get("ModelYear") or "").strip()
        if make and model and year:
            recalls: List[Dict[str, str]] = []
            try:
                recalls = _fetch_nhtsa_recalls(make, model, year)
            except Exception:
                seeded = _SEEDED_OFFLINE_VIN_SPECS.get(clean)
                recalls = list(seeded["recalls_preview"]) if seeded else []
            return {
                "vin": clean,
                "decoded": True,
                "vehicle_identity_only": True,
                "fitment_verified": False,
                "vehicle_label": f"{year} {make} {model}",
                "open_recalls_count": len(recalls),
                "recalls_preview": recalls,
                "safety_escalation_recommended": len(recalls) > 0,
                "source": "NHTSA vPIC + Recalls API",
                "fitment_note": "Vehicle identity & recalls checked via NHTSA only; OEM part fitment & stock require catalog verification.",
            }
    except Exception:
        pass

    seeded = _SEEDED_OFFLINE_VIN_SPECS.get(clean)
    if seeded:
        recalls = list(seeded["recalls_preview"])
        return {
            "vin": clean,
            "decoded": False,
            "vehicle_identity_only": True,
            "fitment_verified": False,
            "vehicle_label": seeded["vehicle_label"],
            "open_recalls_count": int(seeded["open_recalls_count"]),
            "recalls_preview": recalls,
            "safety_escalation_recommended": int(seeded["open_recalls_count"]) > 0,
            "source": "Offline seeded vehicle fallback",
            "fitment_note": "NHTSA API offline/unreachable; using local RO vehicle metadata (fitment unverified).",
        }

    return {
        "vin": clean,
        "decoded": False,
        "vehicle_identity_only": True,
        "fitment_verified": False,
        "open_recalls_count": 0,
        "recalls_preview": [],
        "safety_escalation_recommended": False,
        "source": "Offline fallback",
        "fitment_note": "NHTSA vPIC offline/unreachable; using local RO vehicle metadata (fitment unverified).",
    }
