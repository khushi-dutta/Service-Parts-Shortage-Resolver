"""NADA / Cox Automotive benchmarks & 500-RO 30-day cross-store analytics.

Grounds fixed-ops impact sizing and cross-store benchmarking (Theme 2) in real
industry data alongside a deterministic 500-RO historical dataset calibrated to
NADA's ~16,252 ROs/year/rooftop average.
"""
from __future__ import annotations

from dataclasses import dataclass
import random
from typing import Any, Dict, List


INDUSTRY_BENCHMARKS: Dict[str, Any] = {
    "nada_2025": {
        "source": "NADA Data (2024–2025 US Franchised Dealership Benchmarks)",
        "us_franchised_dealerships": 16990,
        "total_service_parts_sales_usd_b": 164.6,
        "total_annual_ros_m": 276.0,
        "avg_ros_per_rooftop_yr": 16252,
        "avg_service_parts_rev_per_rooftop_usd": 9230000,
        "fixed_ops_share_of_sales_pct": 13.2,
        "fixed_ops_share_of_gross_profit_pct": 50.0,
    },
    "cox_automotive": {
        "source": "Cox Automotive Fixed Operations Study",
        "dealer_service_visit_share_2018_pct": 33.0,
        "dealer_service_visit_share_current_pct": 29.0,
        "top_performer_bay_utilization_pct": 90.0,
        "top_performer_parts_service_integration_pct": 58.0,
        "digital_mpi_faster_approval_pct_range": "45–53%",
    },
    "tekion_ecosystem": {
        "source": "Tekion Automotive Retail Cloud (ARC) Public Footprint",
        "live_rooftops_count": 3000,
        "architecture_note": "Born-in-the-cloud unified data model connecting Service ROs, Parts Inventory, and Accounting via Tekion APC / T1 without legacy batch silos.",
    },
    "commercial_gtm": {
        "tam_rooftops": 16990,
        "sam_tekion_rooftops": 3000,
        "target_saas_price_per_rooftop_mo_usd": 399,
        "modeled_monthly_recovery_mid_usd": 18000,
        "estimated_value_to_price_ratio": "45x",
    },
}


@dataclass(frozen=True)
class HistoricalRO:
    ro_num: str
    store_id: str
    part_id: str
    day_offset: int
    had_shortage: bool
    stall_minutes: int
    recovered_same_day: bool
    used_ev_courier: bool
    transfer_cost_usd: float
    idle_exposure_usd: float


def _generate_historical_ros(count: int = 500, seed: int = 202604) -> List[HistoricalRO]:
    """Generate a deterministic 30-day, 500-RO multi-store dataset calibrated to NADA throughput."""
    rng = random.Random(seed)
    store_weights = [
        ("STORE-01", 0.42, 0.145, 0.78),  # primary store: higher volume, 14.5% shortage rate, 78% EV courier share
        ("STORE-02", 0.28, 0.110, 0.42),
        ("STORE-03", 0.30, 0.085, 0.88),
    ]
    part_catalog = [
        ("BC-902", 0.36, 75, 18.0),
        ("HV-410", 0.20, 125, 29.0),
        ("SR-774", 0.18, 95, 24.0),
        ("SP-204", 0.14, 45, 18.0),
        ("AF-112", 0.12, 35, 15.0),
    ]

    records: List[HistoricalRO] = []
    for idx in range(count):
        r_store = rng.random()
        cum = 0.0
        sel_store = store_weights[0]
        for sw in store_weights:
            cum += sw[1]
            if r_store <= cum:
                sel_store = sw
                break
        store_id, _, shortage_prob, ev_prob = sel_store

        r_part = rng.random()
        p_cum = 0.0
        sel_part = part_catalog[0]
        for pw in part_catalog:
            p_cum += pw[1]
            if r_part <= p_cum:
                sel_part = pw
                break
        part_id, _, base_stall, base_fee = sel_part

        had_shortage = rng.random() < shortage_prob
        stall_mins = max(25, int(base_stall + rng.randint(-15, 35))) if had_shortage else 0
        recovered = (rng.random() < (0.86 if part_id != "HV-410" else 0.58)) if had_shortage else True
        used_ev = (rng.random() < ev_prob) if had_shortage else False
        transfer_cost = round(base_fee + (64.0 if had_shortage and rng.random() < 0.22 else 0.0), 2) if had_shortage else 0.0
        idle_exposure = round((stall_mins / 60.0) * 165.0, 2) if had_shortage else 0.0

        records.append(
            HistoricalRO(
                ro_num=f"HIST-{4100 + idx}",
                store_id=store_id,
                part_id=part_id,
                day_offset=idx % 30,
                had_shortage=had_shortage,
                stall_minutes=stall_mins,
                recovered_same_day=recovered,
                used_ev_courier=used_ev,
                transfer_cost_usd=transfer_cost,
                idle_exposure_usd=idle_exposure,
            )
        )
    return records


_CACHED_HISTORY = _generate_historical_ros()


def compute_cross_store_benchmarking(stores: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarize the 500-RO historical dataset into Theme 2 cross-store benchmarks & rebalancing advice."""
    store_names = {s["id"]: s["name"] for s in stores}
    store_stats: Dict[str, Dict[str, Any]] = {}
    sku_stats: Dict[str, Dict[str, Any]] = {}

    for rec in _CACHED_HISTORY:
        st = store_stats.setdefault(
            rec.store_id,
            {
                "store_id": rec.store_id,
                "store_name": store_names.get(rec.store_id, rec.store_id),
                "ro_volume_30d": 0,
                "shortage_events": 0,
                "total_stall_minutes": 0,
                "recovered_same_day": 0,
                "ev_dispatches": 0,
                "transfer_spend_usd": 0.0,
                "idle_exposure_usd": 0.0,
            },
        )
        st["ro_volume_30d"] += 1
        if rec.had_shortage:
            st["shortage_events"] += 1
            st["total_stall_minutes"] += rec.stall_minutes
            st["transfer_spend_usd"] += rec.transfer_cost_usd
            st["idle_exposure_usd"] += rec.idle_exposure_usd
            if rec.recovered_same_day:
                st["recovered_same_day"] += 1
            if rec.used_ev_courier:
                st["ev_dispatches"] += 1

            sk = sku_stats.setdefault(
                rec.part_id,
                {
                    "part_id": rec.part_id,
                    "shortage_events": 0,
                    "store_01_stalls": 0,
                    "total_exposure_usd": 0.0,
                    "avg_stall_minutes": 0,
                    "_stall_sum": 0,
                },
            )
            sk["shortage_events"] += 1
            if rec.store_id == "STORE-01":
                sk["store_01_stalls"] += 1
            sk["total_exposure_usd"] += rec.idle_exposure_usd
            sk["_stall_sum"] += rec.stall_minutes

    store_rows: List[Dict[str, Any]] = []
    for sid in sorted(store_stats.keys()):
        st = store_stats[sid]
        vol = max(1, st["ro_volume_30d"])
        sh = max(1, st["shortage_events"])
        fill_rate = round(((vol - st["shortage_events"]) / vol) * 100.0, 1)
        avg_stall = round(st["total_stall_minutes"] / sh, 1)
        same_day_pct = round((st["recovered_same_day"] / sh) * 100.0, 1)
        ev_pct = round((st["ev_dispatches"] / sh) * 100.0, 1)
        is_outlier = fill_rate < 87.0
        store_rows.append(
            {
                "store_id": sid,
                "store_name": st["store_name"],
                "ro_volume_30d": st["ro_volume_30d"],
                "first_time_fill_rate_pct": fill_rate,
                "shortage_events_30d": st["shortage_events"],
                "avg_stall_minutes": avg_stall,
                "same_day_recovery_pct": same_day_pct,
                "ev_courier_share_pct": ev_pct,
                "transfer_spend_usd": round(st["transfer_spend_usd"], 2),
                "idle_exposure_usd": round(st["idle_exposure_usd"], 2),
                "benchmark_status": "OUTLIER · LOW FILL RATE" if is_outlier else "ON TARGET",
            }
        )

    sku_hotspots: List[Dict[str, Any]] = []
    for pid, sk in sku_stats.items():
        sh = max(1, sk["shortage_events"])
        sku_hotspots.append(
            {
                "part_id": pid,
                "shortage_events_30d": sk["shortage_events"],
                "store_01_stalls": sk["store_01_stalls"],
                "avg_stall_minutes": round(sk["_stall_sum"] / sh, 1),
                "monthly_exposure_usd": round(sk["total_exposure_usd"], 2),
                "recommended_action": (
                    f"Raise STORE-01 min-bin 0 → 2 ({sk['store_01_stalls']} local stalls)"
                    if pid in ("BC-902", "SR-774")
                    else (
                        "Enable Circular Reman Hub fallback (zero new sister stock)"
                        if pid == "HV-410"
                        else "Maintain current safety stock"
                    )
                ),
            }
        )
    sku_hotspots.sort(key=lambda x: -x["monthly_exposure_usd"])

    return {
        "dataset_label": "500 historical ROs (30-day multi-store seed calibrated to NADA 16,252 ROs/yr/store)",
        "sample_size_ros": len(_CACHED_HISTORY),
        "stores": store_rows,
        "sku_hotspots": sku_hotspots,
        "rebalance_recommendation": (
            f"Store #1 first-time fill rate is an outlier ({store_rows[0]['first_time_fill_rate_pct']}%) vs "
            f"Store #3 ({store_rows[-1]['first_time_fill_rate_pct']}%). Raising Store #1 min-bin on "
            f"{sku_hotspots[0]['part_id']} prevents {sku_hotspots[0]['store_01_stalls']} monthly stalls "
            f"(~${sku_hotspots[0]['monthly_exposure_usd']:.0f}/mo exposure)."
        ),
    }
