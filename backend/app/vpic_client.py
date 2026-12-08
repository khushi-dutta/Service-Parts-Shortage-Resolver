"""Optional read-only NHTSA vPIC VIN decoder & Safety Recalls lookup helper.

Honest boundary: decodes public vehicle year/make/model metadata and model-level recall campaigns. It does not verify outstanding VIN-specific recalls. It NEVER verifies OEM part fitment or dealership inventory availability.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re
from urllib.parse import urlencode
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


RECALLS_URL = "https://api.nhtsa.gov/recalls/recallsByVehicle"
RECALL_NOTE = (
    "Potentially relevant campaigns matched by year, make and model. "
    "Applicability and outstanding repair status for this VIN are unverified. "
    "Confirm with NHTSA's VIN lookup or the manufacturer."
)


def _fetch_nhtsa_recalls(make: str, model: str, year: str) -> List[Dict[str, str]]:
    resp = httpx.get(RECALLS_URL, params={"make": make, "model": model, "modelYear": year}, timeout=1.5)
    resp.raise_for_status()
    results = (resp.json() or {}).get("results")
    if not isinstance(results, list):
        raise ValueError("NHTSA recall response did not contain a results list")
    return [
        {
            "campaign": str(item.get("NHTSACampaignNumber") or "NHTSA"),
            "component": str(item.get("Component") or "Unspecified component"),
            "summary": str(item.get("Summary") or ""),
            "remedy": str(item.get("Remedy") or ""),
            "report_received_date": str(item.get("ReportReceivedDate") or ""),
            "source_url": "https://api.nhtsa.gov/recalls/campaignNumber?" + urlencode({"campaignNumber": item.get("NHTSACampaignNumber") or ""}),
            "is_demo": False,
        }
        for item in results
    ]


def decode_vin_nhtsa(vin: str) -> Dict[str, Any]:
    clean = (vin or "").strip().upper()
    checked_at = datetime.now(timezone.utc).isoformat()
    result: Dict[str, Any] = {
        "vin": clean, "decoded": False, "vehicle_identity_only": True,
        "fitment_verified": False, "vin_recall_status_verified": False,
        # Deprecated compatibility field: outstanding VIN-specific recalls are unknown.
        "open_recalls_count": None,
        "potential_campaigns_count": None, "recalls_preview": [],
        "safety_escalation_recommended": False,
        "identity_status": "unavailable", "recall_status": "unavailable",
        "source": "NHTSA lookup unavailable", "checked_at": checked_at,
        "recalls_fetched_at": None, "recall_note": RECALL_NOTE,
        "vin_lookup_url": "https://www.nhtsa.gov/recalls",
        "fitment_note": "Vehicle identity only; OEM part fitment and inventory require separate verification.",
    }
    if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", clean):
        result.update(identity_status="invalid_input", recall_status="not_checked",
                      fitment_note="Enter a 17-character VIN without I, O or Q.")
        return result

    seeded = _SEEDED_OFFLINE_VIN_SPECS.get(clean)
    identity = None
    try:
        resp = httpx.get(f"https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{clean}?format=json", timeout=1.5)
        resp.raise_for_status()
        rows = (resp.json() or {}).get("Results") or []
        row = rows[0] if rows else {}
        make, model, year = (str(row.get(k) or "").strip() for k in ("Make", "Model", "ModelYear"))
        if make and model and year and str(row.get("ErrorCode") or "0").strip() == "0":
            identity = (make, model, year)
    except Exception:
        pass

    if identity:
        make, model, year = identity
        result.update(decoded=True, identity_status="live", vehicle_label=f"{year} {make} {model}", source="Live NHTSA vPIC; recall lookup unavailable")
        result["recall_source_url"] = RECALLS_URL + "?" + urlencode({"make": make, "model": model, "modelYear": year})
        try:
            campaigns = _fetch_nhtsa_recalls(make, model, year)
            result.update(recall_status="live", source="Live NHTSA vPIC and model-level recall API",
                          potential_campaigns_count=len(campaigns), recalls_preview=campaigns[:3],
                          safety_escalation_recommended=bool(campaigns),
                          recalls_fetched_at=datetime.now(timezone.utc).isoformat())
            return result
        except Exception:
            pass
    elif seeded:
        result.update(identity_status="demo_fallback", vehicle_label=seeded["vehicle_label"])

    if seeded:
        result.update(recall_status="demo_fallback", source=("Live NHTSA vPIC; demo recall fallback" if identity else "Demo vehicle and recall fallback"),
                      recalls_preview=[{**item, "is_demo": True} for item in seeded["recalls_preview"]])
    return result
