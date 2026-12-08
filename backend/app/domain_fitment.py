from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class PartFitmentSpec:
    part_id: str
    part_name: str
    oem_part_number: str
    core_charge_usd: float
    hazmat_class: str
    hazmat_compliant: bool
    platform_note: str


PART_FITMENT_CATALOG: Dict[str, PartFitmentSpec] = {
    "BC-902": PartFitmentSpec(
        part_id="BC-902",
        part_name="Front Brake Caliper Assembly",
        oem_part_number="4M0-615-123-G",
        core_charge_usd=75.0,
        hazmat_class="NONE (DOT Exempt)",
        hazmat_compliant=True,
        platform_note="Audi MLB Evo (4M) · Q7 3.0T Front Axle",
    ),
    "HV-410": PartFitmentSpec(
        part_id="HV-410",
        part_name="HV Battery Thermal Valve",
        oem_part_number="9J1-819-683-B",
        core_charge_usd=120.0,
        hazmat_class="CLASS 9 (HV Thermal Coolant)",
        hazmat_compliant=True,
        platform_note="PPE / J1 High-Voltage Battery Thermal Loop",
    ),
    "SR-774": PartFitmentSpec(
        part_id="SR-774",
        part_name="EPS Steering Rack Module",
        oem_part_number="95B-423-061-EX",
        core_charge_usd=250.0,
        hazmat_class="NONE (DOT Exempt)",
        hazmat_compliant=True,
        platform_note="Porsche PPE / Macan EV Electromechanical Steering",
    ),
    "AF-112": PartFitmentSpec(
        part_id="AF-112",
        part_name="Cabin & Intake Filter Kit",
        oem_part_number="13-71-8-577-171",
        core_charge_usd=0.0,
        hazmat_class="NONE (DOT Exempt)",
        hazmat_compliant=True,
        platform_note="BMW CLAR (G01) · X3 xDrive30i",
    ),
    "SP-204": PartFitmentSpec(
        part_id="SP-204",
        part_name="Rear Brake Pad Set",
        oem_part_number="32373093",
        core_charge_usd=0.0,
        hazmat_class="NONE (DOT Exempt)",
        hazmat_compliant=True,
        platform_note="Volvo SPA · XC60 Recharge Rear Axle",
    ),
}

# Realistic 17-character WMI-accurate VINs for seeded dealership vehicles
VEHICLE_VIN_MAP: Dict[str, str] = {
    "2024 audi q7": "WA1VAAF77RD018421",
    "2025 porsche macan ev": "WP1AB2A56SLB44840",
    "2023 bmw x3": "5UX53DP08P9R14829",
    "2024 volvo xc60": "YV4H60RM5R1048330",
}

RO_DEFAULT_VIN_MAP: Dict[str, str] = {
    "RO #4821": "WA1VAAF77RD018421",
    "RO #4829": "5UX53DP08P9R14829",
    "RO #4833": "YV4H60RM5R1048330",
    "RO #4840": "WP1AB2A56SLB44840",
}

_VIN_SAFE_ALPHABET = "0123456789ABCDEFGHJKLMNPRSTUVWXYZ"
_CUSTOM_IMPORTED_FITMENTS: Dict[str, Dict[str, set[str]]] = {}


def clear_imported_fitments(tenant_id: Optional[str] = None) -> None:
    """Clear custom CSV-imported fitments for one tenant or all tenants on demo reset."""
    if tenant_id is None:
        _CUSTOM_IMPORTED_FITMENTS.clear()
    else:
        _CUSTOM_IMPORTED_FITMENTS.pop(tenant_id, None)


def register_imported_fitment(vehicle: str, part_id: str, tenant_id: str = "TENANT-DEMO") -> None:
    """Register a custom CSV-imported vehicle/part pair scoped to a tenant."""
    vkey = (vehicle or "").strip().lower()
    pkey = (part_id or "").strip().upper()
    if vkey and pkey:
        _CUSTOM_IMPORTED_FITMENTS.setdefault(tenant_id, {}).setdefault(vkey, set()).add(pkey)


def _deterministic_vin(vehicle: str, ro_id: str = "") -> str:
    seed = f"{vehicle.strip().lower()}|{ro_id.strip().upper()}".encode("utf-8")
    digest = hashlib.sha256(seed).digest()
    chars = [_VIN_SAFE_ALPHABET[b % len(_VIN_SAFE_ALPHABET)] for b in digest[:17]]
    return "".join(chars)


def resolve_vehicle_vin(vehicle: str, ro_id: str = "") -> str:
    """Resolve a realistic 17-character VIN for a seeded or custom vehicle."""
    normalized = (vehicle or "").strip().lower()
    for key, vin in VEHICLE_VIN_MAP.items():
        if key in normalized:
            return vin
    ro_key = (ro_id or "").strip().upper()
    if ro_key in RO_DEFAULT_VIN_MAP:
        return RO_DEFAULT_VIN_MAP[ro_key]
    return _deterministic_vin(vehicle or "DEALER-VEHICLE", ro_id)


def get_part_metadata(part_id: str) -> PartFitmentSpec:
    """Lookup OEM part number, core charge, and hazmat classification."""
    key = (part_id or "").strip().upper()
    if key in PART_FITMENT_CATALOG:
        return PART_FITMENT_CATALOG[key]
    return PartFitmentSpec(
        part_id=key or "UNKNOWN",
        part_name=f"OEM Replacement Part {key or 'UNKNOWN'}",
        oem_part_number=f"OEM-{key or '000'}",
        core_charge_usd=0.0,
        hazmat_class="NONE (DOT Exempt)",
        hazmat_compliant=True,
        platform_note="General Dealership OEM Catalog",
    )


def verify_vin_fitment(
    part_id: str,
    vehicle: str,
    vin: Optional[str] = None,
    ro_id: str = "",
    tenant_id: str = "TENANT-DEMO",
) -> Dict[str, Any]:
    """
    Verify OEM part fitment against vehicle VIN and return Fixed-Ops domain metadata
    (OEM part number, core charge, and DOT/hazmat compliance).
    """
    spec = get_part_metadata(part_id)
    resolved_vin = (vin or "").strip() or resolve_vehicle_vin(vehicle, ro_id)
    vin_upper = resolved_vin.upper()

    # Explicit seeded fixtures (plus user-imported custom CSV fixtures); there is no connected OEM EPC provider.
    expected_parts = {
        "2024 audi q7": {"BC-902"}, "2025 porsche macan ev": {"SR-774", "HV-410"},
        "2023 bmw x3": {"AF-112"}, "2024 volvo xc60": {"SP-204"},
    }
    valid_format = bool(re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin_upper))
    demo_match = valid_format and (
        any(
            key in vehicle.lower() and vin_upper == VEHICLE_VIN_MAP[key] and part_id in parts
            for key, parts in expected_parts.items()
        )
        or any(
            key in vehicle.lower() and part_id in parts
            for key, parts in _CUSTOM_IMPORTED_FITMENTS.get(tenant_id, {}).items()
        )
    )
    fitment_verified = False
    fitment_badge = "Demo catalog match (not OEM verified)" if demo_match else "Fitment unverified — manual check required"
    fitment_note = f"{fitment_badge}. VIN {resolved_vin}; part {part_id}. No OEM EPC verification has been performed."

    return {
        "vin": resolved_vin,
        "part_id": spec.part_id,
        "oem_part_number": spec.oem_part_number,
        "fitment_verified": fitment_verified,
        "demo_match": demo_match,
        "verification_source": "seeded_demo_catalog",
        "vin_format_valid": valid_format,
        "fitment_badge": fitment_badge,
        "core_charge_usd": float(spec.core_charge_usd),
        "hazmat_class": spec.hazmat_class,
        "hazmat_compliant": False,
        "fitment_note": fitment_note,
    }
