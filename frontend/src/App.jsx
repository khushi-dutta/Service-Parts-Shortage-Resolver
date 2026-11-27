import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Boxes,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  Lock,
  Play,
  RefreshCw,
  ShieldAlert,
  Sliders,
  Truck,
  Wrench,
  Zap,
} from "lucide-react";

const GUARDRAIL_SCENARIOS = [
  {
    scenario: "bay04_standard",
    roId: "RO #4821",
    label: "Bay 04 standard shortage (BC-902)",
    response: "Reserve from Sister Store #3 (6.2 mi · $18 · 45m ETA) & resequence #4829/#4833",
    badge: "AUTONOMOUS",
    tone: "emerald",
  },
  {
    scenario: "no_stock_sisters",
    roId: "RO #4821",
    label: "No stock in sister stores",
    response: "Vendor fallback quote + backorder ETA",
    badge: "FALLBACK",
    tone: "slate",
  },
  {
    scenario: "outdated_inventory",
    roId: "RO #4821",
    label: "Inventory data outdated",
    response: "Revalidate live SKU count before reservation",
    badge: "REVALIDATE",
    tone: "slate",
  },
  {
    scenario: "duplicate_reservation",
    roId: "RO #4821",
    label: "Duplicate reservation",
    response: "Atomic inventory lock (10-min TTL hold)",
    badge: "ATOMIC LOCK",
    tone: "emerald",
  },
  {
    scenario: "transfer_above_75",
    roId: "RO #4821",
    label: "Transfer cost above $75",
    response: "Hold dispatch; require Manager approval",
    badge: "MGR GATE",
    tone: "crimson",
  },
  {
    scenario: "safety_critical_vip",
    roId: "RO #4840",
    label: "Safety-critical / VIP repair",
    response: "Priority escalation; bay SLA locked",
    badge: "VIP SLA",
    tone: "crimson",
  },
  {
    scenario: "no_feasible_schedule",
    roId: "RO #4821",
    label: "No feasible schedule",
    response: "Human intervention; schedule preserved",
    badge: "SAFE PATH",
    tone: "crimson",
  },
  {
    scenario: "arc_api_unavailable",
    roId: "RO #4821",
    label: "ARC API unavailable",
    response: "Exponential retry + dead-letter queue + alert",
    badge: "DLQ RETRY",
    tone: "crimson",
  },
];

const STOCKOUT_CASCADE = [
  {
    num: "01",
    title: "Part unavailable",
    desc: "Required brake component missing from local stock.",
  },
  {
    num: "02",
    title: "Vehicle stuck on lift",
    desc: "Repair halts mid-job; service bay stays occupied.",
  },
  {
    num: "03",
    title: "Manual coordination",
    desc: "Advisors call sister stores and vendors by phone.",
  },
  {
    num: "04",
    title: "Business impact",
    desc: "Lost billable hours, delayed appointments, lower CSI.",
  },
];

function formatCountdown(seconds) {
  const s = Math.max(0, Number(seconds) || 0);
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(mins).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

function toneBadgeClass(tone) {
  if (tone === "emerald") return "badge badge-emerald";
  if (tone === "crimson") return "badge badge-crimson";
  return "badge badge-slate";
}

export default function App() {
  const [activeTab, setActiveTab] = useState("console");
  const [dashboard, setDashboard] = useState(null);
  const [resolution, setResolution] = useState(null);
  const [selectedRo, setSelectedRo] = useState("RO #4821");
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [tick, setTick] = useState(0);

  // Interactive Economics Model (Slide 2)
  const [econ, setEcon] = useState({
    active_bays: 20,
    events_per_bay_min: 2.5,
    events_per_bay_max: 4.0,
    avg_idle_hours: 2.4,
    labour_rate: 165,
    recovery_rate_min: 0.65,
    recovery_rate_max: 0.75,
  });

  const econOutput = useMemo(() => {
    const expMin = Math.round(
      econ.active_bays * econ.events_per_bay_min * econ.avg_idle_hours * econ.labour_rate
    );
    const expMax = Math.round(
      econ.active_bays * econ.events_per_bay_max * econ.avg_idle_hours * econ.labour_rate
    );
    const recMin = Math.round(expMin * econ.recovery_rate_min);
    const recMax = Math.round(expMax * econ.recovery_rate_max);
    const recMid = Math.round((recMin + recMax) / 2);
    return { expMin, expMax, recMin, recMax, recMid };
  }, [econ]);

  const fetchDashboard = useCallback(async () => {
    try {
      const res = await fetch("/api/dashboard");
      if (!res.ok) throw new Error(`Dashboard error ${res.status}`);
      const data = await res.json();
      setDashboard(data);
    } catch (err) {
      setErrorMsg(err.message || "Failed to connect to backend API");
    }
  }, []);

  const runScenario = useCallback(
    async (scenario = "bay04_standard", roId = selectedRo) => {
      setLoading(true);
      setErrorMsg("");
      try {
        const res = await fetch("/api/resolve", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            ro_id: roId,
            qty: 1,
            scenario,
          }),
        });
        if (!res.ok) {
          const detail = await res.text();
          throw new Error(detail || `Resolve failed (${res.status})`);
        }
        const data = await res.json();
        setResolution(data);
        await fetchDashboard();
      } catch (err) {
        setErrorMsg(err.message || "Resolver invocation failed");
      } finally {
        setLoading(false);
      }
    },
    [fetchDashboard, selectedRo]
  );

  const handleReset = useCallback(async () => {
    setLoading(true);
    setErrorMsg("");
    try {
      await fetch("/api/reset", { method: "POST" });
      await fetchDashboard();
      await runScenario("bay04_standard", "RO #4821");
      setSelectedRo("RO #4821");
    } catch (err) {
      setErrorMsg(err.message || "Reset failed");
    } finally {
      setLoading(false);
    }
  }, [fetchDashboard, runScenario]);

  const handleLockDecision = async (lockId, action) => {
    setLoading(true);
    try {
      const res = await fetch(`/api/locks/${lockId}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approver_id: "MGR-T1-409 (K. Dutta)" }),
      });
      if (!res.ok) throw new Error(`Lock ${action} failed`);
      await fetchDashboard();
      setResolution((prev) =>
        prev && prev.lock_id === lockId
          ? {
              ...prev,
              requires_manager_approval: false,
              outcome:
                action === "approve" ? "MANAGER_APPROVED_DISPATCH" : "MANAGER_REJECTED_HOLD",
              approver_id:
                action === "approve"
                  ? "MGR-T1-409 (K. Dutta)"
                  : "REJECTED BY MGR-T1-409 (K. Dutta)",
              net_saved_usd: action === "reject" ? 0 : prev.net_saved_usd,
            }
          : prev
      );
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchDashboard().then(() => {
      runScenario("bay04_standard", "RO #4821");
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const timer = setInterval(() => setTick((t) => t + 1), 1000);
    return () => clearInterval(timer);
  }, []);

  const heroLatency = resolution ? resolution.decision_latency_display : "1.4s";
  const heroEta = resolution?.selected_store
    ? `${resolution.selected_store.eta_minutes}m`
    : "45m";

  const activeLocks = useMemo(() => {
    if (!dashboard?.locks) return [];
    return dashboard.locks.map((lk) => ({
      ...lk,
      live_ttl: Math.max(0, lk.ttl_remaining_seconds - (tick % 10 === 0 ? 0 : 0)),
    }));
  }, [dashboard, tick]);

  const stepMap = useMemo(() => {
    const map = {};
    if (resolution?.steps) {
      for (const s of resolution.steps) {
        map[s.title] = s;
      }
    }
    return map;
  }, [resolution]);

  return (
    <div className="page-shell">
      {/* SLIDE 1 MASTHEAD */}
      <header className="masthead">
        <div className="container">
          <div className="eyebrow-row">
            <span>TEK-QUBIT: WOMEN OF IMPACT 2026 &nbsp;·&nbsp; THEME 1: AI &amp; AUTOMATION</span>
            <span className="eyebrow-accent">BUILT FOR TEKION ARC &amp; T1</span>
          </div>

          <h1 className="hero-title">Service Parts Shortage Resolver</h1>

          <div className="hero-subtitle-bar">
            <p className="hero-subtitle">
              AN AGENTIC AI SYSTEM FOR AUTONOMOUS INVENTORY SOURCING &amp; SERVICE BAY RECOVERY
            </p>
            <div className="status-pill-bar">
              <span className="badge badge-emerald">
                <CheckCircle2 size={12} /> CP-SAT SOLVER LIVE
              </span>
              <span className="badge badge-slate">
                <Cpu size={12} /> LANGGRAPH 4-AGENT ORCHESTRATION
              </span>
              <span className="badge badge-crimson">
                <Lock size={12} /> 10-MIN ATOMIC TTL LOCKS
              </span>
            </div>
          </div>

          <div className="cap-strip">
            <div className="cap-item">
              <Activity size={17} style={{ color: "var(--ink-muted)", flexShrink: 0, marginTop: 2 }} />
              <span>Detect parts shortages in real time before bays stall</span>
            </div>
            <div className="cap-item">
              <Boxes size={17} style={{ color: "var(--slate)", flexShrink: 0, marginTop: 2 }} />
              <span>Source parts across multi-store dealership networks</span>
            </div>
            <div className="cap-item">
              <Sliders size={17} style={{ color: "var(--emerald)", flexShrink: 0, marginTop: 2 }} />
              <span>Optimise bay schedules with deterministic constraints</span>
            </div>
          </div>

          <div className="kpi-grid-3">
            <div className="kpi-card">
              <div className="kpi-value" style={{ color: "var(--emerald)" }}>
                {heroLatency}
              </div>
              <div className="kpi-label">Decision &amp; schedule computation (latest run)</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-value" style={{ color: "var(--ink-primary)" }}>
                &lt; 2.0s
              </div>
              <div className="kpi-label">Target automated scheduling response SLA</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-value" style={{ color: "var(--crimson)" }}>
                {heroEta}
              </div>
              <div className="kpi-label">Physical courier transfer ETA (external)</div>
            </div>
          </div>

          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              fontFamily: "var(--font-mono)",
              fontSize: 11,
              color: "var(--ink-muted)",
              letterSpacing: "0.08em",
              textTransform: "uppercase",
              flexWrap: "wrap",
              gap: 8,
            }}
          >
            <span>TEAM POPCORN &nbsp;·&nbsp; KHUSHI DUTTA &amp; KHUSHI</span>
            <span>
              CUMULATIVE SESSION SAVINGS:{" "}
              <strong style={{ color: "var(--emerald)" }}>
                +${dashboard ? dashboard.cumulative_net_saved_usd.toFixed(0) : "385"}
              </strong>
            </span>
          </div>
        </div>
      </header>

      {/* STICKY CONSOLE NAV & ACTION BAR */}
      <nav className="nav-bar">
        <div className="container nav-inner">
          <div className="nav-tabs">
            <button
              className={`nav-tab ${activeTab === "console" ? "active" : ""}`}
              onClick={() => setActiveTab("console")}
            >
              03 · Resolver Console &amp; Bay 04
            </button>
            <button
              className={`nav-tab ${activeTab === "workflow" ? "active" : ""}`}
              onClick={() => setActiveTab("workflow")}
            >
              02 · Multi-Agent &amp; 20 Bays
            </button>
            <button
              className={`nav-tab ${activeTab === "guardrails" ? "active" : ""}`}
              onClick={() => setActiveTab("guardrails")}
            >
              04 · Chaos Trigger &amp; Guardrails
            </button>
            <button
              className={`nav-tab ${activeTab === "economics" ? "active" : ""}`}
              onClick={() => setActiveTab("economics")}
            >
              01 · Dealership Economics
            </button>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <select
              className="select-input"
              value={selectedRo}
              onChange={(e) => setSelectedRo(e.target.value)}
              aria-label="Select Repair Order"
            >
              <option value="RO #4821">Bay 04 · RO #4821 (BC-902)</option>
              <option value="RO #4840">Bay 07 · RO #4840 (SR-774 VIP)</option>
            </select>

            <button
              className="btn btn-primary"
              disabled={loading}
              onClick={() =>
                runScenario(
                  selectedRo === "RO #4840" ? "safety_critical_vip" : "bay04_standard",
                  selectedRo
                )
              }
            >
              <Play size={13} />
              {loading ? "Solving..." : "Run Resolver"}
            </button>

            <button className="btn" disabled={loading} onClick={handleReset}>
              <RefreshCw size={13} /> Reset Baseline
            </button>
          </div>
        </div>
      </nav>

      {errorMsg && (
        <div className="container" style={{ marginTop: 14 }}>
          <div className="card-crimson" style={{ padding: "10px 16px", fontSize: 13 }}>
            <strong>Notice:</strong> {errorMsg}
          </div>
        </div>
      )}

      {/* MAIN CONTENT AREA */}
      <main className="container" style={{ flex: 1 }}>
        {/* VIEW 1: RESOLVER CONSOLE & BAY 04 SIMULATION (SLIDE 4 + LIVE PIPELINE) */}
        {activeTab === "console" && (
          <section className="section-block">
            <div className="section-eyebrow">
              <span>03 · INSIDE THE RESOLVER: LIVE OPERATIONAL SCENARIO</span>
              <span>
                {resolution ? `RUN ${resolution.run_id} · ${resolution.outcome}` : "INITIALIZING"}
              </span>
            </div>

            <h2 className="section-heading">
              Resolver Console &amp; Bay 04 Recovery Simulation ({resolution?.ro_id || "RO #4821"})
            </h2>

            {/* Top Console Banner (Slide 4 exact structure) */}
            <div className="banner-console">
              <div>
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    letterSpacing: "0.08em",
                    color: "var(--crimson)",
                    fontWeight: 600,
                    marginBottom: 4,
                  }}
                >
                  RESOLVER CONTROL CONSOLE · {resolution?.bay_id || "BAY-04"} &nbsp;|&nbsp; SHORTAGE:{" "}
                  {resolution?.part_id || "BC-902"} (0 LOCAL)
                </div>
                <div style={{ fontSize: 14, color: "var(--ink-primary)", lineHeight: 1.45 }}>
                  <strong>Action:</strong>{" "}
                  {resolution?.selected_store ? (
                    <>
                      Reserve {resolution.part_id} from {resolution.selected_store.store_name} (
                      {resolution.selected_store.distance_miles} mi · $
                      {resolution.selected_store.courier_fee} ·{" "}
                      {resolution.selected_store.eta_minutes}m ETA) —{" "}
                      <strong
                        style={{
                          color: resolution.requires_manager_approval
                            ? "var(--crimson)"
                            : "var(--emerald)",
                        }}
                      >
                        {resolution.requires_manager_approval
                          ? "HOLD: MANAGER APPROVAL REQUIRED"
                          : resolution.approver_id || "MANAGER APPROVED"}
                      </strong>
                    </>
                  ) : (
                    <span>{resolution?.rationale || "Awaiting simulation run..."}</span>
                  )}
                </div>

                {resolution?.requires_manager_approval && resolution?.lock_id && (
                  <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                    <button
                      className="btn btn-primary btn-sm"
                      onClick={() => handleLockDecision(resolution.lock_id, "approve")}
                    >
                      Approve Dispatch (${resolution.courier_cost_usd})
                    </button>
                    <button
                      className="btn btn-danger btn-sm"
                      onClick={() => handleLockDecision(resolution.lock_id, "reject")}
                    >
                      Reject &amp; Hold
                    </button>
                  </div>
                )}
              </div>

              <div>
                <div className="banner-meta-label">
                  {resolution?.selected_store ? resolution.selected_store.store_code : "Sister Stock"}
                </div>
                <div className="banner-meta-val">
                  {resolution?.selected_store
                    ? `${resolution.part_id} · ${resolution.selected_store.live_avail} avail`
                    : `${resolution?.part_id || "BC-902"} · 0 avail`}
                </div>
              </div>

              <div>
                <div className="banner-meta-label">Transfer / ETA</div>
                <div className="banner-meta-val">
                  {resolution?.selected_store
                    ? `$${resolution.selected_store.courier_fee} · ${resolution.selected_store.eta_minutes} min`
                    : "Vendor Quote"}
                </div>
              </div>

              <div>
                <div className="banner-meta-label">Original RO</div>
                <div
                  className="banner-meta-val"
                  style={{
                    color:
                      resolution && resolution.net_saved_usd > 0
                        ? "var(--emerald)"
                        : "var(--crimson)",
                  }}
                >
                  {resolution && resolution.net_saved_usd > 0
                    ? "Yes (Same Day)"
                    : "Escalated / Hold"}
                </div>
              </div>
            </div>

            {/* BEFORE vs AFTER Split Cards (Slide 4) */}
            <div className="split-2">
              <div className="card-crimson">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    letterSpacing: "0.09em",
                    color: "var(--crimson)",
                    fontWeight: 600,
                  }}
                >
                  BEFORE · MANUAL DMS (2.5h BLOCKAGE)
                </div>
                <div className="big-delta" style={{ color: "var(--crimson)" }}>
                  -${resolution ? resolution.before_loss_usd.toFixed(0) : "412"}{" "}
                  <span style={{ fontSize: 18, fontFamily: "var(--font-mono)" }}>LOST</span>
                </div>
                <div
                  style={{
                    background: "#ffffff",
                    border: "1px solid var(--crimson-border)",
                    borderRadius: 6,
                    padding: "12px 14px",
                  }}
                >
                  <div
                    style={{
                      fontFamily: "var(--font-mono)",
                      fontSize: 11,
                      color: "var(--crimson)",
                      fontWeight: 600,
                      marginBottom: 4,
                    }}
                  >
                    {resolution?.ro_id || "RO #4821"} · 10:30–13:00 STALLED
                  </div>
                  <div style={{ fontSize: 13.5, color: "var(--ink-secondary)" }}>
                    Manual calls &amp; idle technician while bay stays blocked.
                  </div>
                </div>
              </div>

              <div className="card-emerald">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    letterSpacing: "0.09em",
                    color: "var(--emerald)",
                    fontWeight: 600,
                  }}
                >
                  AFTER · RESOLVER AGENT (DECISION vs. DELIVERY)
                </div>
                <div className="big-delta" style={{ color: "var(--emerald)" }}>
                  +${resolution ? resolution.net_saved_usd.toFixed(0) : "385"}{" "}
                  <span style={{ fontSize: 18, fontFamily: "var(--font-mono)" }}>NET SAVED</span>
                </div>
                <div className="timeline-row">
                  {(resolution?.timeline || []).map((item, idx) => (
                    <div className="timeline-step" key={idx}>
                      <div className="timeline-badge">{item.badge}</div>
                      <div style={{ fontSize: 12.5, fontWeight: 600, color: "var(--ink-primary)" }}>
                        {item.title}
                      </div>
                      <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 2 }}>
                        {item.detail}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* Net Savings Math Bar */}
            <div className="math-bar">
              <strong>
                NET SAVINGS MATH (${resolution?.before_loss_usd?.toFixed(0) || "412"} → $
                {resolution?.net_saved_usd?.toFixed(0) || "385"}):
              </strong>{" "}
              ${resolution?.gross_recovered_usd?.toFixed(0) || "412"} recovered (2.5h × $165/h) − $
              {resolution?.courier_cost_usd?.toFixed(0) || "18"} courier − $
              {resolution?.swap_buffer_usd?.toFixed(0) || "9"} swap buffer ={" "}
              <strong>${resolution?.net_saved_usd?.toFixed(0) || "385"} net.</strong>
            </div>

            {/* Quick Chaos Trigger Strip right inside Console */}
            <div className="card" style={{ marginBottom: 18 }}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  marginBottom: 12,
                  flexWrap: "wrap",
                  gap: 8,
                }}
              >
                <div>
                  <div
                    style={{
                      fontFamily: "var(--font-mono)",
                      fontSize: 11,
                      letterSpacing: "0.08em",
                      color: "var(--ink-muted)",
                      fontWeight: 600,
                    }}
                  >
                    CHAOS TRIGGER · TEST EDGE &amp; FAILURE SCENARIOS LIVE
                  </div>
                  <div style={{ fontSize: 13, color: "var(--ink-secondary)", marginTop: 2 }}>
                    Inject any Slide 5 edge scenario into the LangGraph + CP-SAT backend and inspect
                    the guardrail response.
                  </div>
                </div>
                {resolution?.guardrail_triggered && (
                  <span className="badge badge-slate">{resolution.guardrail_triggered}</span>
                )}
              </div>

              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                {GUARDRAIL_SCENARIOS.map((g) => (
                  <button
                    key={g.scenario}
                    className={`btn btn-sm ${
                      resolution?.scenario === g.scenario ? "btn-primary" : ""
                    }`}
                    disabled={loading}
                    onClick={() => runScenario(g.scenario, g.roId)}
                  >
                    <Zap size={12} /> {g.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Live LangGraph 4-Node Pipeline Trace + Schedule Comparison */}
            <div className="split-2">
              <div className="card">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    letterSpacing: "0.08em",
                    color: "var(--ink-muted)",
                    fontWeight: 600,
                    marginBottom: 12,
                  }}
                >
                  CP-SAT REVISED BAY SCHEDULE (DETERMINISTIC SLOTS)
                </div>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Time Slot</th>
                      <th>RO</th>
                      <th>State</th>
                      <th>Solver Allocation</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(resolution?.schedule_after || []).map((row, idx) => (
                      <tr key={idx}>
                        <td style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>{row.slot}</td>
                        <td style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>
                          {row.ro_id}
                        </td>
                        <td>
                          <span
                            className={
                              row.state.includes("BACKFILL") || row.state === "COMPLETED"
                                ? "badge badge-emerald"
                                : row.state.includes("HOLD") || row.state.includes("STALLED")
                                ? "badge badge-crimson"
                                : "badge badge-slate"
                            }
                          >
                            {row.state}
                          </span>
                        </td>
                        <td style={{ fontSize: 12.5 }}>{row.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="card">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    letterSpacing: "0.08em",
                    color: "var(--ink-muted)",
                    fontWeight: 600,
                    marginBottom: 12,
                  }}
                >
                  LANGGRAPH EXECUTION TRACE &amp; CONSTRAINTS
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  {(resolution?.steps || []).map((st, idx) => (
                    <div
                      key={idx}
                      style={{
                        border: "1px solid var(--border-hairline)",
                        borderRadius: 6,
                        padding: "10px 12px",
                        background: "var(--bg-subtle)",
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          marginBottom: 4,
                        }}
                      >
                        <span
                          style={{
                            fontFamily: "var(--font-mono)",
                            fontSize: 11,
                            fontWeight: 600,
                          }}
                        >
                          {st.node}
                        </span>
                        <span
                          className={
                            st.status === "COMPLETED"
                              ? "badge badge-emerald"
                              : st.status === "BLOCKED" || st.status === "ESCALATED"
                              ? "badge badge-crimson"
                              : "badge badge-slate"
                          }
                        >
                          {st.status} · {st.duration_ms}ms
                        </span>
                      </div>
                      <div style={{ fontSize: 12.5, color: "var(--ink-secondary)" }}>
                        {st.summary}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </section>
        )}

        {/* VIEW 2: MULTI-AGENT WORKFLOW & 20-BAY SERVICE FLOOR (SLIDE 3) */}
        {activeTab === "workflow" && (
          <section className="section-block">
            <div className="section-eyebrow">
              <span>02 · SYSTEM WORKFLOW &amp; ARCHITECTURE</span>
              <span>STACK: FASTAPI · LANGGRAPH · CP-SAT · SQLITE/POSTGRES · REACT</span>
            </div>

            <h2 className="section-heading">
              Multi-Agent Orchestration with Deterministic CP-SAT Core
            </h2>

            {/* 4-Stage Pipeline matching Slide 3 */}
            <div className="pipeline-grid">
              {[
                {
                  key: "Stall Detector",
                  eyebrow: "01 · STALL DETECTOR",
                  cls: "card-slate",
                  accent: "var(--slate)",
                  inText: "RO ID, ETA, local stock",
                  outText: "Confirmed shortage event",
                },
                {
                  key: "Sourcing Agent",
                  eyebrow: "02 · SOURCING AGENT",
                  cls: "card-slate",
                  accent: "var(--slate)",
                  inText: "Part ID, qty, store geo",
                  outText: "Ranked cost & ETA options",
                },
                {
                  key: "CP-SAT Solver",
                  eyebrow: "03 · CP-SAT SOLVER",
                  cls: "card-emerald",
                  accent: "var(--emerald)",
                  inText: "Stock, bays, tech certs, SLA",
                  outText: "Feasible revised schedule",
                },
                {
                  key: "Fallback Agent",
                  eyebrow: "04 · FALLBACK AGENT",
                  cls: "card-crimson",
                  accent: "var(--crimson)",
                  inText: "No viable stock/schedule",
                  outText: "Backorder & human handoff",
                },
              ].map((node) => {
                const liveStep = stepMap[node.key];
                return (
                  <div className={`pipeline-node ${node.cls}`} key={node.key}>
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                      }}
                    >
                      <span
                        style={{
                          fontFamily: "var(--font-mono)",
                          fontSize: 11,
                          fontWeight: 600,
                          color: node.accent,
                        }}
                      >
                        {node.eyebrow}
                      </span>
                      {liveStep && (
                        <span className="badge badge-emerald" style={{ fontSize: 9.5 }}>
                          {liveStep.duration_ms}ms
                        </span>
                      )}
                    </div>
                    <div className="pipeline-io">
                      <strong>In:</strong> {node.inText}
                    </div>
                    <div className="pipeline-io" style={{ color: node.accent }}>
                      <strong>Out:</strong> {node.outText}
                    </div>
                    {liveStep && (
                      <div style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                        {liveStep.summary}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* Atomic Reservation & Safe Exception Callouts (Slide 3 bottom) */}
            <div className="split-2">
              <div className="card-emerald">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    fontWeight: 600,
                    color: "var(--emerald)",
                    marginBottom: 6,
                    display: "flex",
                    alignItems: "center",
                    gap: 6,
                  }}
                >
                  <Lock size={13} /> ATOMIC INVENTORY RESERVATION
                </div>
                <div style={{ fontSize: 13.5, color: "var(--ink-secondary)" }}>
                  Transactional row-level locking with 10-minute TTL prevents duplicate reservations
                  across sister stores.
                </div>
              </div>
              <div className="card-crimson">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    fontWeight: 600,
                    color: "var(--crimson)",
                    marginBottom: 6,
                    display: "flex",
                    alignItems: "center",
                    gap: 6,
                  }}
                >
                  <ShieldAlert size={13} /> SAFE EXCEPTION PATH
                </div>
                <div style={{ fontSize: 13.5, color: "var(--ink-secondary)" }}>
                  No feasible schedule → Human escalation → Existing schedule preserved (never
                  auto-commits invalid plans).
                </div>
              </div>
            </div>

            {/* 3-Store Inventory Schema */}
            <div className="card" style={{ marginBottom: 18 }}>
              <div
                style={{
                  fontFamily: "var(--font-mono)",
                  fontSize: 11,
                  letterSpacing: "0.08em",
                  color: "var(--ink-muted)",
                  fontWeight: 600,
                  marginBottom: 12,
                  display: "flex",
                  alignItems: "center",
                  gap: 6,
                }}
              >
                <Database size={13} /> 3-STORE DEALERSHIP INVENTORY MATRIX (LIVE VS. RESERVED)
              </div>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th>Part Description</th>
                    <th>Store</th>
                    <th>Cached</th>
                    <th>Live</th>
                    <th>Reserved</th>
                    <th>Available</th>
                  </tr>
                </thead>
                <tbody>
                  {(dashboard?.inventory || []).map((item) => (
                    <tr key={item.id}>
                      <td style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>
                        {item.part_id}
                      </td>
                      <td>
                        {item.part_name}{" "}
                        {item.safety_critical && (
                          <span className="badge badge-crimson" style={{ marginLeft: 6 }}>
                            SAFETY CRITICAL
                          </span>
                        )}
                      </td>
                      <td style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>
                        {item.store_id}
                      </td>
                      <td style={{ fontFamily: "var(--font-mono)" }}>{item.cached_qty}</td>
                      <td style={{ fontFamily: "var(--font-mono)" }}>{item.live_qty}</td>
                      <td style={{ fontFamily: "var(--font-mono)" }}>{item.reserved_qty}</td>
                      <td>
                        <span
                          className={
                            item.available_qty > 0 ? "badge badge-emerald" : "badge badge-crimson"
                          }
                        >
                          {item.available_qty} avail
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* 20-Bay Service Floor Grid */}
            <div className="card">
              <div
                style={{
                  fontFamily: "var(--font-mono)",
                  fontSize: 11,
                  letterSpacing: "0.08em",
                  color: "var(--ink-muted)",
                  fontWeight: 600,
                  marginBottom: 12,
                  display: "flex",
                  alignItems: "center",
                  gap: 6,
                }}
              >
                <Wrench size={13} /> 20-BAY DEALERSHIP FLOOR STATUS (CLICK BAY 04 OR BAY 07 TO
                SIMULATE)
              </div>
              <div className="bay-grid">
                {(dashboard?.bays || []).map((bay) => {
                  const isFocus = bay.bay_number === 4 || bay.bay_number === 7;
                  const cls = [
                    "bay-tile",
                    bay.status === "STALLED"
                      ? "bay-stalled"
                      : bay.status === "RECOVERED"
                      ? "bay-recovered"
                      : "",
                    isFocus ? "bay-highlight" : "",
                  ].join(" ");
                  return (
                    <div
                      key={bay.id}
                      className={cls}
                      onClick={() => {
                        if (bay.bay_number === 4) {
                          setSelectedRo("RO #4821");
                          setActiveTab("console");
                          runScenario("bay04_standard", "RO #4821");
                        } else if (bay.bay_number === 7) {
                          setSelectedRo("RO #4840");
                          setActiveTab("console");
                          runScenario("safety_critical_vip", "RO #4840");
                        }
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          marginBottom: 4,
                        }}
                      >
                        <strong style={{ fontFamily: "var(--font-mono)" }}>{bay.label}</strong>
                        <span
                          style={{
                            fontFamily: "var(--font-mono)",
                            fontSize: 10,
                            color:
                              bay.status === "STALLED"
                                ? "var(--crimson)"
                                : bay.status === "RECOVERED"
                                ? "var(--emerald)"
                                : "var(--ink-muted)",
                            fontWeight: 600,
                          }}
                        >
                          {bay.status}
                        </span>
                      </div>
                      <div style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                        {bay.current_ro_id}
                      </div>
                      <div style={{ fontSize: 10.5, color: "var(--ink-muted)", marginTop: 2 }}>
                        {bay.technician?.name} · {bay.lift_type.split(" ")[0]}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </section>
        )}

        {/* VIEW 3: GUARDRAILS, CHAOS TRIGGER & ISO/IEC 42001 AUDIT (SLIDE 5) */}
        {activeTab === "guardrails" && (
          <section className="section-block">
            <div className="section-eyebrow">
              <span>04 · ENTERPRISE RELIABILITY &amp; PROTOTYPE EXECUTION</span>
              <span>ISO/IEC 42001 INSPIRED AUDITABILITY</span>
            </div>

            <h2 className="section-heading">
              System Failure Handling, Guardrails &amp; Build Status
            </h2>

            {/* Guardrails Table with Live Inject Buttons (Slide 5 exact table + live triggers) */}
            <div className="card" style={{ marginBottom: 18 }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Failure / Edge Scenario</th>
                    <th>Automated System Response</th>
                    <th>Category</th>
                    <th>Live Chaos Trigger</th>
                  </tr>
                </thead>
                <tbody>
                  {GUARDRAIL_SCENARIOS.map((row) => (
                    <tr key={row.scenario}>
                      <td style={{ fontWeight: 600, color: "var(--ink-primary)" }}>{row.label}</td>
                      <td>{row.response}</td>
                      <td>
                        <span className={toneBadgeClass(row.tone)}>{row.badge}</span>
                      </td>
                      <td>
                        <button
                          className="btn btn-sm"
                          disabled={loading}
                          onClick={() => {
                            runScenario(row.scenario, row.roId);
                          }}
                        >
                          <Zap size={12} /> Trigger
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Active Atomic Locks & Dead-Letter Queue */}
            <div className="split-2">
              <div className="card">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    letterSpacing: "0.08em",
                    color: "var(--emerald)",
                    fontWeight: 600,
                    marginBottom: 10,
                  }}
                >
                  ATOMIC INVENTORY LOCKS (10-MIN TTL HOLDS)
                </div>
                {activeLocks.length === 0 ? (
                  <div style={{ fontSize: 13, color: "var(--ink-muted)" }}>
                    No active inventory locks yet.
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {activeLocks.slice(0, 6).map((lk) => (
                      <div
                        key={lk.id}
                        style={{
                          border: "1px solid var(--border-hairline)",
                          borderRadius: 6,
                          padding: "10px 12px",
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: 10,
                          flexWrap: "wrap",
                        }}
                      >
                        <div>
                          <div style={{ fontFamily: "var(--font-mono)", fontSize: 12, fontWeight: 600 }}>
                            {lk.id} · {lk.part_id} @ {lk.store_id}
                          </div>
                          <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                            {lk.ro_id} · ${lk.courier_fee} · {lk.eta_minutes}m ETA · TTL{" "}
                            {formatCountdown(lk.live_ttl)}
                          </div>
                        </div>
                        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                          <span
                            className={
                              lk.status === "APPROVED" || lk.status === "ACTIVE_HOLD"
                                ? "badge badge-emerald"
                                : "badge badge-crimson"
                            }
                          >
                            {lk.status}
                          </span>
                          {lk.status === "PENDING_MANAGER" && (
                            <>
                              <button
                                className="btn btn-primary btn-sm"
                                onClick={() => handleLockDecision(lk.id, "approve")}
                              >
                                Approve
                              </button>
                              <button
                                className="btn btn-danger btn-sm"
                                onClick={() => handleLockDecision(lk.id, "reject")}
                              >
                                Reject
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="card">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    letterSpacing: "0.08em",
                    color: "var(--crimson)",
                    fontWeight: 600,
                    marginBottom: 10,
                  }}
                >
                  ARC API DEAD-LETTER QUEUE &amp; ALERTS
                </div>
                {(dashboard?.dead_letter_queue || []).length === 0 ? (
                  <div style={{ fontSize: 13, color: "var(--ink-muted)" }}>
                    No ARC API outage events queued. Trigger &ldquo;ARC API unavailable&rdquo; above
                    to test exponential retry + DLQ.
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {dashboard.dead_letter_queue.map((d) => (
                      <div
                        key={d.id}
                        className="card-crimson"
                        style={{ padding: "10px 12px", fontSize: 12.5 }}
                      >
                        <div style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>
                          DLQ #{d.id} · {d.ro_id} · {d.attempts} retries
                        </div>
                        <div style={{ marginTop: 3 }}>{d.error_message}</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            {/* ISO/IEC 42001 Governance Audit Log */}
            <div className="card" style={{ marginBottom: 18 }}>
              <div
                style={{
                  fontFamily: "var(--font-mono)",
                  fontSize: 11,
                  letterSpacing: "0.08em",
                  color: "var(--ink-muted)",
                  fontWeight: 600,
                  marginBottom: 10,
                }}
              >
                ISO/IEC 42001 AUDIT TRAIL (RATIONALE, CONSTRAINTS &amp; APPROVER ID)
              </div>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Run</th>
                    <th>RO / Part</th>
                    <th>Scenario</th>
                    <th>Outcome</th>
                    <th>Latency</th>
                    <th>Net Saved</th>
                    <th>Approver</th>
                  </tr>
                </thead>
                <tbody>
                  {(dashboard?.audit_logs || []).slice(0, 8).map((a) => (
                    <tr key={a.id}>
                      <td style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>{a.run_id}</td>
                      <td style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>
                        {a.ro_id} · {a.part_id}
                      </td>
                      <td>{a.scenario_type}</td>
                      <td>
                        <span
                          className={
                            a.net_savings_usd > 0 ? "badge badge-emerald" : "badge badge-crimson"
                          }
                        >
                          {a.outcome}
                        </span>
                      </td>
                      <td style={{ fontFamily: "var(--font-mono)" }}>{a.decision_latency_ms}ms</td>
                      <td style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>
                        +${a.net_savings_usd.toFixed(0)}
                      </td>
                      <td style={{ fontSize: 12 }}>{a.approver_id || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Build Status Footer (Slide 5 bottom 3 cards) */}
            <div className="kpi-grid-3">
              <div className="card-emerald">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    fontWeight: 600,
                    color: "var(--emerald)",
                    marginBottom: 6,
                  }}
                >
                  IMPLEMENTED · 100%
                </div>
                <div style={{ fontSize: 13.5, color: "var(--ink-secondary)" }}>
                  CP-SAT bay solver, sourcing ranker &amp; 3-store schema.
                </div>
              </div>
              <div className="card-slate">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    fontWeight: 600,
                    color: "var(--slate)",
                    marginBottom: 6,
                  }}
                >
                  PROTOTYPE ACTIVE · LIVE
                </div>
                <div style={{ fontSize: 13.5, color: "var(--ink-secondary)" }}>
                  LangGraph 4-agent orchestration &amp; transactional atomic stock locking.
                </div>
              </div>
              <div className="card">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    fontWeight: 600,
                    color: "var(--ink-muted)",
                    marginBottom: 6,
                  }}
                >
                  CONSOLE ACTIVE · LIVE
                </div>
                <div style={{ fontSize: 13.5, color: "var(--ink-secondary)" }}>
                  React Console, Chaos Trigger &amp; mock Tekion ARC APIs.
                </div>
              </div>
            </div>
          </section>
        )}

        {/* VIEW 4: PROBLEM & DEALERSHIP ECONOMICS (SLIDE 2) */}
        {activeTab === "economics" && (
          <section className="section-block">
            <div className="section-eyebrow">
              <span>01 · PROBLEM &amp; DEALERSHIP ECONOMICS</span>
              <span>INTERACTIVE ROI &amp; STOCKOUT CASCADE</span>
            </div>

            <h2 className="section-heading">
              One Missing Part Stalls the Bay and Drains Fixed-Ops Margin
            </h2>

            <div className="split-2">
              <div className="card">
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    marginBottom: 14,
                  }}
                >
                  <strong style={{ fontSize: 15 }}>
                    Monthly Financial Impact ({econ.active_bays}-Bay Store)
                  </strong>
                  <span
                    style={{
                      fontFamily: "var(--font-mono)",
                      fontSize: 10.5,
                      color: "var(--ink-muted)",
                    }}
                  >
                    ILLUSTRATIVE MODEL
                  </span>
                </div>

                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    fontSize: 13.5,
                  }}
                >
                  <span>Idle Bay Revenue Exposure</span>
                  <strong style={{ fontFamily: "var(--font-mono)", color: "var(--crimson)" }}>
                    ${(econOutput.expMin / 1000).toFixed(1)}K – $
                    {(econOutput.expMax / 1000).toFixed(1)}K / mo
                  </strong>
                </div>
                <div className="bar-track">
                  <div className="bar-fill-crimson" style={{ width: "100%" }} />
                </div>

                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    fontSize: 13.5,
                  }}
                >
                  <span>
                    Recoverable via Resequencing ({Math.round(econ.recovery_rate_min * 100)}–
                    {Math.round(econ.recovery_rate_max * 100)}%)
                  </span>
                  <strong style={{ fontFamily: "var(--font-mono)", color: "var(--emerald)" }}>
                    ${Math.round(econOutput.recMin / 1000)}K – $
                    {Math.round(econOutput.recMax / 1000)}K (mid: $
                    {Math.round(econOutput.recMid / 1000)}K)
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

                <div className="math-bar" style={{ marginBottom: 16 }}>
                  Formula: {econ.active_bays} bays × ({econ.events_per_bay_min.toFixed(1)}–
                  {econ.events_per_bay_max.toFixed(1)}) × {econ.avg_idle_hours.toFixed(1)}h × $
                  {econ.labour_rate} = ${(econOutput.expMin / 1000).toFixed(1)}K–$
                  {(econOutput.expMax / 1000).toFixed(1)}K
                </div>

                {/* Interactive Sliders */}
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                  <label style={{ fontSize: 12 }}>
                    Active Bays: <strong>{econ.active_bays}</strong>
                    <input
                      type="range"
                      min={5}
                      max={40}
                      value={econ.active_bays}
                      onChange={(e) => setEcon({ ...econ, active_bays: Number(e.target.value) })}
                      style={{ width: "100%" }}
                    />
                  </label>
                  <label style={{ fontSize: 12 }}>
                    Labour Rate: <strong>${econ.labour_rate}/h</strong>
                    <input
                      type="range"
                      min={100}
                      max={250}
                      step={5}
                      value={econ.labour_rate}
                      onChange={(e) => setEcon({ ...econ, labour_rate: Number(e.target.value) })}
                      style={{ width: "100%" }}
                    />
                  </label>
                  <label style={{ fontSize: 12 }}>
                    Avg Idle Time: <strong>{econ.avg_idle_hours.toFixed(1)}h</strong>
                    <input
                      type="range"
                      min={1.0}
                      max={4.5}
                      step={0.1}
                      value={econ.avg_idle_hours}
                      onChange={(e) =>
                        setEcon({ ...econ, avg_idle_hours: Number(e.target.value) })
                      }
                      style={{ width: "100%" }}
                    />
                  </label>
                  <label style={{ fontSize: 12 }}>
                    Max Events/Bay/Mo: <strong>{econ.events_per_bay_max.toFixed(1)}</strong>
                    <input
                      type="range"
                      min={2.5}
                      max={6.0}
                      step={0.1}
                      value={econ.events_per_bay_max}
                      onChange={(e) =>
                        setEcon({ ...econ, events_per_bay_max: Number(e.target.value) })
                      }
                      style={{ width: "100%" }}
                    />
                  </label>
                </div>
              </div>

              {/* Manual Stockout Cascade (Slide 2 Right Column) */}
              <div className="card">
                <div
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 11,
                    letterSpacing: "0.08em",
                    color: "var(--ink-primary)",
                    fontWeight: 600,
                    marginBottom: 16,
                  }}
                >
                  THE MANUAL STOCKOUT CASCADE
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
                  {STOCKOUT_CASCADE.map((item) => (
                    <div
                      key={item.num}
                      style={{ display: "flex", gap: 14, alignItems: "flex-start" }}
                    >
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
                        <div style={{ fontWeight: 600, fontSize: 14.5 }}>{item.title}</div>
                        <div style={{ fontSize: 13.5, color: "var(--ink-muted)", marginTop: 2 }}>
                          {item.desc}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </section>
        )}
      </main>

      {/* SLIDE 6 DARK FINALE: BUSINESS IMPACT, TEKION ARC FIT & ROADMAP */}
      <footer className="dark-finale">
        <div className="container">
          <div className="dark-eyebrow">
            05 · BUSINESS IMPACT, PLATFORM FIT &amp; ROADMAP
          </div>
          <h2 className="dark-heading">
            Defensible ROI, Tekion ARC Fit &amp; Path to Network Scale
          </h2>

          <div className="dark-kpi-grid">
            <div>
              <div className="dark-kpi-val" style={{ color: "var(--dark-mint)" }}>
                65–75%
              </div>
              <div style={{ fontSize: 13, color: "#9CA3AF" }}>
                Target reduction in part-related bay idle time
              </div>
            </div>
            <div>
              <div className="dark-kpi-val" style={{ color: "#F2F1EC" }}>
                ${Math.round(econOutput.recMid / 1000)}K/mo
              </div>
              <div style={{ fontSize: 13, color: "#9CA3AF" }}>
                Illustrative recovered capacity per {econ.active_bays}-bay store
              </div>
            </div>
            <div>
              <div className="dark-kpi-val" style={{ color: "var(--dark-coral)" }}>
                &lt; 2.0s
              </div>
              <div style={{ fontSize: 13, color: "#9CA3AF" }}>
                Target scheduling response SLA (excl. courier)
              </div>
            </div>
          </div>

          <div className="split-2">
            <div>
              <div
                style={{
                  fontFamily: "var(--font-mono)",
                  fontSize: 11,
                  letterSpacing: "0.1em",
                  color: "var(--dark-mint)",
                  marginBottom: 12,
                }}
              >
                WHY TEKION ARC IS THE IDEAL PLATFORM
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 13.5, color: "#C8CDD4" }}>
                <div>
                  <strong style={{ color: "#F2F1EC" }}>Unified Data Model:</strong> Connects Service
                  ROs and Parts stock natively without legacy silos.
                </div>
                <div>
                  <strong style={{ color: "#F2F1EC" }}>Cross-Store Visibility:</strong> Real-time
                  inventory lookup across multi-rooftop dealer groups.
                </div>
                <div>
                  <strong style={{ color: "#F2F1EC" }}>Planned API Connectivity:</strong> Designed
                  for ARC scheduling &amp; controlled T1 write-back.
                </div>
              </div>
            </div>

            <div>
              <div
                style={{
                  fontFamily: "var(--font-mono)",
                  fontSize: 11,
                  letterSpacing: "0.1em",
                  color: "var(--dark-coral)",
                  marginBottom: 12,
                }}
              >
                SCALABILITY ROADMAP
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 13.5, color: "#C8CDD4" }}>
                <div>
                  <strong style={{ color: "var(--dark-mint)" }}>
                    Stage 1 · Single-Store Validation:
                  </strong>{" "}
                  Validate shortage detection, sourcing ranker &amp; CP-SAT scheduling.
                </div>
                <div>
                  <strong style={{ color: "#F2F1EC" }}>Stage 2 · Multi-Store Prototype:</strong>{" "}
                  Connect 3 sister stores, simulate shortages &amp; test atomic locks.
                </div>
                <div>
                  <strong style={{ color: "#F2F1EC" }}>Stage 3 · Network-Wide Deployment:</strong>{" "}
                  Expand dealer-group APIs, monitoring &amp; measured ROI tracking.
                </div>
              </div>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
