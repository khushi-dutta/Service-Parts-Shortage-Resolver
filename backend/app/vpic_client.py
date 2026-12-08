"""Optional read-only NHTSA vPIC VIN decoder helper.

Honest boundary: decodes public vehicle year/make/model/body metadata ONLY.
It NEVER verifies OEM part fitment or dealership inventory availability.
"""
from __future__ import annotations

from typing import Any, Dict
import httpx


def decode_vin_nhtsa(vin: str) -> Dict[str, Any]:
    clean = (vin or "").strip().upper()
    if len(clean) != 17:
        return {
            "vin": clean,
            "decoded": False,
            "vehicle_identity_only": True,
            "fitment_verified": False,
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
            return {
                "vin": clean,
                "decoded": True,
                "vehicle_identity_only": True,
                "fitment_verified": False,
                "vehicle_label": f"{year} {make} {model}",
                "source": "NHTSA vPIC API",
                "fitment_note": "Vehicle identity decoded via NHTSA vPIC only; OEM part fitment & stock require catalog verification.",
            }
    except Exception:
        pass
    return {
        "vin": clean,
        "decoded": False,
        "vehicle_identity_only": True,
        "fitment_verified": False,
        "source": "Offline fallback",
        "fitment_note": "NHTSA vPIC offline/unreachable; using local RO vehicle metadata (fitment unverified).",
    }
