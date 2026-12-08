import React from "react";
import { EconomicsProjectionChart } from "./Charts";

const STOCKOUT_CASCADE = [
  { num: "01", title: "Part unavailable", desc: "Required component missing from local bin during repair." },
  { num: "02", title: "Vehicle stuck on lift", desc: "Job halts mid-repair while the bay stays occupied." },
  { num: "03", title: "Manual coordination", desc: "Advisors phone sister stores and vendors sequentially." },
  { num: "04", title: "Fixed-ops margin loss", desc: "Lost billable hours, missed SLAs, lower CSI & share loss." },
];

export function EconomicsView({ econ, setEcon, econOutput, dashboard }) {
  const annualMid = Math.round((econOutput.recMid * 12) / 1000);
  const benchmarks = dashboard?.industry_benchmarks;
  const nada = benchmarks?.nada_2025;
  const cox = benchmarks?.cox_automotive;
  const tekion = benchmarks?.tekion_ecosystem;
  const gtm = benchmarks?.commercial_gtm;

  return (
    <>
      <div className="card demo-presets"><div><strong>Dealership presets</strong><p className="card-subtitle">Illustrative inputs; every chart updates from the capacity model.</p></div>
        {[["Small dealership", 8, 145, 1.8], ["Flagship dealership", 20, 165, 2.4], ["Large dealership", 40, 195, 3.2]].map(([name, active_bays, labour_rate, avg_idle_hours]) => <button key={name} className="btn" onClick={() => setEcon({ ...econ, active_bays, labour_rate, avg_idle_hours })}>{name}</button>)}
      </div>
      {/* Industry Grounding & Commercial Opportunity Strip (NADA, Cox Automotive, Tekion) */}
      <div className="kpi-strip" style={{ marginBottom: 18 }}>
        <div className="kpi-card">
          <div className="kpi-label">NADA 2025 US Fixed Ops</div>
          <div className="kpi-value tabular-nums">
            ${nada?.total_service_parts_sales_usd_b ?? 164.6}B
          </div>
          <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 4 }}>
            {nada?.us_franchised_dealerships?.toLocaleString() || "16,990"} stores ·{" "}
            {nada?.fixed_ops_share_of_gross_profit_pct ?? 50}% of dealer gross profit
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Cox Service Share Leak</div>
          <div className="kpi-value tabular-nums" style={{ color: "var(--amber)" }}>
            {cox?.dealer_service_visit_share_2018_pct ?? 33}% → {cox?.dealer_service_visit_share_current_pct ?? 29}%
          </div>
          <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 4 }}>
            Digital MPI speeds approvals {cox?.digital_mpi_faster_approval_pct_range || "45–53%"}
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Tekion ARC Footprint (SAM)</div>
          <div className="kpi-value tabular-nums" style={{ color: "var(--emerald)" }}>
            {(tekion?.live_rooftops_count ?? 3000).toLocaleString()}+ Rooftops
          </div>
          <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 4 }}>
            Unified RO + Parts cloud via Tekion APC
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Commercial SaaS GTM</div>
          <div className="kpi-value tabular-nums">
            ${gtm?.target_saas_price_per_rooftop_mo_usd ?? 399}/mo
          </div>
          <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 4 }}>
            vs ~${Math.round(econOutput.recMid / 1000)}K/mo modeled capacity ({gtm?.estimated_value_to_price_ratio || "45x"} ratio)
          </div>
        </div>
      </div>

      {/* Live 12-Month Cumulative ROI Projection Chart */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-header">
          <div>
            <div className="card-eyebrow">12-MONTH CAPACITY SCENARIO ({econ.active_bays} BAYS)</div>
            <div className="card-subtitle">
              Calibrated to NADA rooftop throughput (~{(nada?.avg_ros_per_rooftop_yr ?? 16252).toLocaleString()} ROs/yr).
              Modeled capacity estimate only; excludes software, transfer, and labor costs.
            </div>
          </div>
          <span className="badge badge-emerald">
            Modeled Capacity: +${annualMid}K / yr
          </span>
        </div>
        <EconomicsProjectionChart econOutput={econOutput} />
      </div>

      <div className="split-2">
        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">MONTHLY FIXED-OPS IMPACT ({econ.active_bays}-BAY STORE)</div>
            <span className="badge badge-accent">Interactive Model</span>
          </div>

          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13.5 }}>
            <span>Idle Bay Revenue Exposure</span>
            <strong style={{ fontFamily: "var(--font-mono)", color: "var(--crimson)" }}>
              ${(econOutput.expMin / 1000).toFixed(1)}K – $
              {(econOutput.expMax / 1000).toFixed(1)}K / mo
            </strong>
          </div>
          <div className="bar-track">
            <div className="bar-fill-crimson" style={{ width: "100%" }} />
          </div>

          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13.5 }}>
            <span>
              Recoverable via Resequencing ({Math.round(econ.recovery_rate_min * 100)}–
              {Math.round(econ.recovery_rate_max * 100)}%)
            </span>
            <strong style={{ fontFamily: "var(--font-mono)", color: "var(--emerald)" }}>
              ${Math.round(econOutput.recMin / 1000)}K – $
              {Math.round(econOutput.recMax / 1000)}K (mid: ${Math.round(econOutput.recMid / 1000)}K)
            </strong>
          </div>
          <div className="bar-track">
            <div
              className="bar-fill-emerald"
              style={{
                width: `${Math.round(
                  ((econ.recovery_rate_min + econ.recovery_rate_max) / 2) * 100
                )}%`,
              }}
            />
          </div>

          <div className="math-strip" style={{ marginBottom: 16 }}>
            {econ.active_bays} bays × ({econ.events_per_bay_min.toFixed(1)}–
            {econ.events_per_bay_max.toFixed(1)}) × {econ.avg_idle_hours.toFixed(1)}h × $
            {econ.labour_rate} = ${(econOutput.expMin / 1000).toFixed(1)}K–$
            {(econOutput.expMax / 1000).toFixed(1)}K
          </div>

          <div className="econ-sliders-grid">
            <label style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
              Active Bays: <strong style={{ color: "var(--ink-primary)" }}>{econ.active_bays}</strong>
              <input
                className="styled-range"
                type="range"
                min={5}
                max={40}
                value={econ.active_bays}
                onChange={(e) => setEcon({ ...econ, active_bays: Number(e.target.value) })}
              />
            </label>
            <label style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
              Labour Rate: <strong style={{ color: "var(--ink-primary)" }}>${econ.labour_rate}/h</strong>
              <input
                className="styled-range"
                type="range"
                min={100}
                max={250}
                step={5}
                value={econ.labour_rate}
                onChange={(e) => setEcon({ ...econ, labour_rate: Number(e.target.value) })}
              />
            </label>
            <label style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
              Avg Idle Time:{" "}
              <strong style={{ color: "var(--ink-primary)" }}>{econ.avg_idle_hours.toFixed(1)}h</strong>
              <input
                className="styled-range"
                type="range"
                min={1.0}
                max={4.5}
                step={0.1}
                value={econ.avg_idle_hours}
                onChange={(e) => setEcon({ ...econ, avg_idle_hours: Number(e.target.value) })}
              />
            </label>
            <label style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
              Events/Bay/Mo (Max):{" "}
              <strong style={{ color: "var(--ink-primary)" }}>{econ.events_per_bay_max.toFixed(1)}</strong>
              <input
                className="styled-range"
                type="range"
                min={2.5}
                max={6.0}
                step={0.1}
                value={econ.events_per_bay_max}
                onChange={(e) =>
                  setEcon({ ...econ, events_per_bay_max: Number(e.target.value) })
                }
              />
            </label>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">The manual stockout cascade</div>
            <span className="badge badge-crimson">Legacy Bottleneck</span>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            {STOCKOUT_CASCADE.map((item) => (
              <div key={item.num} style={{ display: "flex", gap: 14, alignItems: "flex-start" }}>
                <span
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 13,
                    fontWeight: 700,
                    color: "var(--crimson)",
                    marginTop: 2,
                  }}
                >
                  {item.num}
                </span>
                <div>
                  <div style={{ fontWeight: 600, fontSize: 14 }}>{item.title}</div>
                  <div style={{ fontSize: 13, color: "var(--ink-muted)", marginTop: 2 }}>
                    {item.desc}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="split-2">
        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">Why tekion arc + apc is the ideal platform</div>
          </div>
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 10,
              fontSize: 13.5,
              color: "var(--ink-secondary)",
            }}
          >
            <div>
              <strong style={{ color: "var(--ink-primary)" }}>Unified Data Model:</strong> Connects
              Service ROs and Parts stock natively in Tekion ARC without legacy batch silos.
            </div>
            <div>
              <strong style={{ color: "var(--ink-primary)" }}>Cross-Rooftop Visibility:</strong>{" "}
              Real-time bin &amp; circular reman lookup across 3,000+ Tekion dealer-group rooftops.
            </div>
            <div>
              <strong style={{ color: "var(--ink-primary)" }}>Controlled APC Write-Back:</strong>{" "}
              OR-Tools CP-SAT + LangGraph HITL gate before any idempotent schedule mutation.
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">Commercialization &amp; scale roadmap</div>
          </div>
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 10,
              fontSize: 13.5,
              color: "var(--ink-secondary)",
            }}
          >
            <div>
              <strong style={{ color: "var(--emerald)" }}>Stage 1 · Single-Store Pilot:</strong>{" "}
              Validate CP-SAT backfill &amp; Advisor approval desk on 1 Tekion rooftop (~45 ROs/day).
            </div>
            <div>
              <strong style={{ color: "var(--ink-primary)" }}>
                Stage 2 · Regional Dealer Group (3–15 Stores):
              </strong>{" "}
              Enable cross-store EV courier routing, Circular Reman Hub &amp; fill-rate benchmarking.
            </div>
            <div>
              <strong style={{ color: "var(--ink-primary)" }}>Stage 3 · Tekion APC Marketplace:</strong>{" "}
              Turnkey $399/rooftop/mo add-on across multi-rooftop enterprise groups (e.g., Asbury/Dolan scale).
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
