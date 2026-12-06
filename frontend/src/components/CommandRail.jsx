import { money } from "../presentation";
import React from "react";
import { Activity, Cpu, Moon, ShieldAlert, Sun, TrendingUp } from "lucide-react";

export function CommandRail({
  activeView,
  setActiveView,
  resolution,
  dashboard,
  pendingApprovals,
  econOutput,
  fixedOps,
  theme,
  setTheme,
}) {
  return (
    <aside className="app-rail">
      <div>
        <div className="brand-lockup">
          <div className="brand-mark">SR</div>
          <div>
            <div className="brand-name">Shortage Resolver</div>
            <div className="brand-sub">Fixed-Ops Command</div>
          </div>
        </div>

        <div className="rail-section-label">Workspace</div>
        <nav className="rail-nav">
          <button
            className={`rail-btn ${activeView === "console" ? "active" : ""}`}
            onClick={() => setActiveView("console")}
          >
            <span className="rail-btn-left">
              <Activity size={15} className="rail-btn-icon" /> Recovery Console
            </span>
            <span className="rail-count">{resolution?.bay_id || "BAY-04"}</span>
          </button>

          <button
            className={`rail-btn ${activeView === "orchestration" ? "active" : ""}`}
            onClick={() => setActiveView("orchestration")}
          >
            <span className="rail-btn-left">
              <Cpu size={15} className="rail-btn-icon" /> LangGraph &amp; Bays
            </span>
            <span className="rail-count">{dashboard?.bays?.length ?? 20}</span>
          </button>

          <button
            className={`rail-btn ${activeView === "guardrails" ? "active" : ""}`}
            onClick={() => setActiveView("guardrails")}
          >
            <span className="rail-btn-left">
              <ShieldAlert size={15} className="rail-btn-icon" /> Chaos &amp; Guardrails
            </span>
            <span
              className="rail-count"
              style={
                pendingApprovals > 0
                  ? { color: "var(--amber)", borderColor: "var(--amber-border)" }
                  : undefined
              }
            >
              {pendingApprovals > 0 ? `${pendingApprovals} hold` : "8"}
            </span>
          </button>

          <button
            className={`rail-btn ${activeView === "economics" ? "active" : ""}`}
            onClick={() => setActiveView("economics")}
          >
            <span className="rail-btn-left">
              <TrendingUp size={15} className="rail-btn-icon" /> Capacity Model
            </span>
            <span className="rail-count">${Math.round(econOutput.recMid / 1000)}K</span>
          </button>
        </nav>

        <div className="rail-section-label">Fixed-Ops Health</div>
        <div className="rail-status-card" style={{ display: "flex", flexDirection: "column", gap: 9 }}>
          <div>
            <div className="rail-health-row">
              <span style={{ color: "var(--ink-muted)" }}>Bay Utilization</span>
              <strong
                className="tabular-nums"
                style={{ fontFamily: "var(--font-mono)", color: "var(--emerald)" }}
              >
                {fixedOps.bay_utilization_pct}%
              </strong>
            </div>
            <div className="rail-health-bar">
              <div className="rail-health-fill" style={{ width: `${fixedOps.bay_utilization_pct}%` }} />
            </div>
          </div>

          <div>
            <div className="rail-health-row">
              <span style={{ color: "var(--ink-muted)" }}>Tech Efficiency</span>
              <strong
                className="tabular-nums"
                style={{ fontFamily: "var(--font-mono)", color: "var(--ink-primary)" }}
              >
                {fixedOps.tech_efficiency_pct}%
              </strong>
            </div>
            <div className="rail-health-bar">
              <div
                className="rail-health-fill"
                style={{ width: `${fixedOps.tech_efficiency_pct}%`, background: "var(--accent)" }}
              />
            </div>
          </div>

          <div className="rail-health-row" style={{ paddingTop: 2 }}>
            <span style={{ color: "var(--ink-muted)" }}>CSI Risk</span>
            <strong
              style={{
                fontFamily: "var(--font-mono)",
                color: fixedOps.csi_risk_score === "LOW" ? "var(--emerald)" : "var(--amber)",
              }}
            >
              {fixedOps.csi_risk_score}
            </strong>
          </div>
        </div>
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div className="rail-status-card">
          <div className="meta-label">Estimated Net Capacity</div>
          <div
            className="tabular-nums"
            style={{
              fontFamily: "var(--font-mono)",
              fontSize: 20,
              fontWeight: 700,
              color: "var(--emerald)",
            }}
          >
            {money(dashboard?.cumulative_net_saved_usd)}
          </div>
          <div style={{ fontSize: 11, color: "var(--ink-faint)", marginTop: 2 }}>
            Local audit trail · {dashboard?.total_audit_runs ?? dashboard?.audit_logs?.length ?? 0} runs
          </div>
        </div>

        <button
          className="btn btn-ghost"
          style={{ justifyContent: "center" }}
          onClick={() => setTheme((t) => (t === "obsidian" ? "porcelain" : "obsidian"))}
        >
          {theme === "obsidian" ? <Sun size={14} /> : <Moon size={14} />}
          {theme === "obsidian" ? "Porcelain Light" : "Obsidian Dark"}
        </button>
      </div>
    </aside>
  );
}
