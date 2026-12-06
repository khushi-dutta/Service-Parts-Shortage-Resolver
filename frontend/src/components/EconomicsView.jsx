import React from "react";
import { EconomicsProjectionChart } from "./Charts";

const STOCKOUT_CASCADE = [
  { num: "01", title: "Part unavailable", desc: "Required component missing from local bin during repair." },
  { num: "02", title: "Vehicle stuck on lift", desc: "Job halts mid-repair while the bay stays occupied." },
  { num: "03", title: "Manual coordination", desc: "Advisors phone sister stores and vendors sequentially." },
  { num: "04", title: "Fixed-ops margin loss", desc: "Lost billable hours, missed SLAs, lower CSI." },
];

export function EconomicsView({ econ, setEcon, econOutput }) {
  const annualMid = Math.round((econOutput.recMid * 12) / 1000);

  return (
    <>
      {/* Live 12-Month Cumulative ROI Projection Chart */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-header">
          <div>
            <div className="card-eyebrow">12-MONTH CAPACITY SCENARIO ({econ.active_bays} BAYS)</div>
            <div className="card-subtitle">
              Assumption-based capacity estimate, not ROI or profit. Excludes software, implementation, transfer costs and labor margin.
            </div>
          </div>
          <span className="badge badge-emerald">
            Hypothetical Capacity: +${annualMid}K / yr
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
            <div className="card-eyebrow">THE MANUAL STOCKOUT CASCADE</div>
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
            <div className="card-eyebrow">UNIFIED DEALERSHIP CLOUD ARCHITECTURE</div>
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
              Service ROs and Parts stock natively without legacy silos.
            </div>
            <div>
              <strong style={{ color: "var(--ink-primary)" }}>Cross-Store Visibility:</strong>{" "}
              Real-time inventory lookup across multi-rooftop dealer groups.
            </div>
            <div>
              <strong style={{ color: "var(--ink-primary)" }}>Controlled Write-Back:</strong>{" "}
              Deterministic scheduling constraints before any schedule mutation.
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">SCALABILITY ROADMAP</div>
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
              <strong style={{ color: "var(--emerald)" }}>Stage 1 · Single-Store Validation:</strong>{" "}
              Validate shortage detection, sourcing ranker &amp; CP-SAT scheduling.
            </div>
            <div>
              <strong style={{ color: "var(--ink-primary)" }}>
                Stage 2 · Multi-Store Prototype:
              </strong>{" "}
              Connect 3 sister stores, simulate shortages &amp; verify atomic locks.
            </div>
            <div>
              <strong style={{ color: "var(--ink-primary)" }}>Stage 3 · Network-Wide Scale:</strong>{" "}
              Expand dealer-group APIs, observability &amp; measured ROI tracking.
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
