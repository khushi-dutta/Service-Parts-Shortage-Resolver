import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  Download,
  MessageSquare,
  Moon,
  Network,
  Play,
  Radio,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Sparkles,
  Sun,
  TrendingUp,
  Truck,
  Wrench,
  X,
  Zap,
} from "lucide-react";

const GUARDRAIL_SCENARIOS = [
  {
    scenario: "bay04_standard",
    roId: "RO #4821",
    label: "Bay 04 Recovery (BC-902)",
    short: "Store #3 · $18 · 45m",
    response: "Reserve BC-902 from Sister Store #3 & backfill #4829/#4833",
    badge: "AUTONOMOUS",
    tone: "emerald",
  },
  {
    scenario: "no_stock_sisters",
    roId: "RO #4821",
    label: "No Sister Store Stock",
    short: "Vendor OEM Quote",
    response: "Vendor fallback quote + backorder ETA + advisor handoff",
    badge: "FALLBACK",
    tone: "slate",
  },
  {
    scenario: "outdated_inventory",
    roId: "RO #4821",
    label: "Stale Inventory Cache",
    short: "Live SKU Check",
    response: "Revalidate live SKU count before placing reservation",
    badge: "REVALIDATE",
    tone: "slate",
  },
  {
    scenario: "duplicate_reservation",
    roId: "RO #4821",
    label: "Duplicate Booking Race",
    short: "10m TTL Lock",
    response: "Atomic row-level lock prevents double reservation",
    badge: "ATOMIC LOCK",
    tone: "emerald",
  },
  {
    scenario: "transfer_above_75",
    roId: "RO #4821",
    label: "Courier Cost > $75",
    short: "Manager Gate",
    response: "Hold dispatch & require Service Manager approval",
    badge: "MGR GATE",
    tone: "amber",
  },
  {
    scenario: "safety_critical_vip",
    roId: "RO #4840",
    label: "VIP / Safety-Critical",
    short: "Bay SLA Lock",
    response: "Priority escalation & lock bay SLA for immediate install",
    badge: "VIP SLA",
    tone: "crimson",
  },
  {
    scenario: "no_feasible_schedule",
    roId: "RO #4821",
    label: "Infeasible Schedule",
    short: "Preserve Plan",
    response: "Safe exception path: preserve existing schedule + escalate",
    badge: "SAFE PATH",
    tone: "crimson",
  },
  {
    scenario: "arc_api_unavailable",
    roId: "RO #4821",
    label: "ARC API 503 Outage",
    short: "Retry + DLQ",
    response: "Exponential retry + dead-letter queue + ops alert",
    badge: "DLQ RETRY",
    tone: "crimson",
  },
];

const STOCKOUT_CASCADE = [
  { num: "01", title: "Part unavailable", desc: "Required component missing from local bin during repair." },
  { num: "02", title: "Vehicle stuck on lift", desc: "Job halts mid-repair while the bay stays occupied." },
  { num: "03", title: "Manual coordination", desc: "Advisors phone sister stores and vendors sequentially." },
  { num: "04", title: "Fixed-ops margin loss", desc: "Lost billable hours, missed SLAs, lower CSI." },
];

const COPILOT_PROMPTS = [
  "Why did we reject Store #2?",
  "Explain the $412 to $385 savings math",
  "How do atomic 10-min TTL locks stop races?",
  "Resolve VIP RO #4840 on Bay 07",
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
  if (tone === "amber") return "badge badge-amber";
  return "badge badge-slate";
}

export default function App() {
  const [theme, setTheme] = useState("arc-dark");
  const [activeView, setActiveView] = useState("console");
  const [dashboard, setDashboard] = useState(null);
  const [resolution, setResolution] = useState(null);
  const [selectedRo, setSelectedRo] = useState("RO #4821");
  const [bayFilter, setBayFilter] = useState("ALL");
  const [selectedBayDetail, setSelectedBayDetail] = useState(null);
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState(null);
  const [errorMsg, setErrorMsg] = useState("");
  const [tick, setTick] = useState(0);
  const [fetchedAt, setFetchedAt] = useState(Date.now());

  // Feature 1: Copilot Drawer
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [copilotInput, setCopilotInput] = useState("");
  const [copilotMessages, setCopilotMessages] = useState([
    {
      role: "bot",
      text: "Service Advisor Copilot online. Ask me about sister-store ranking, Net Savings Math, atomic locks, or tell me which RO to recover.",
      facts: ["Connected to 3-store SQLite & LangGraph state"],
    },
  ]);

  // Feature 2: Customer SMS confirmation state
  const [smsConfirmed, setSmsConfirmed] = useState(false);

  // Feature 3: Live ARC Webhook Auto-Pilot
  const [autopilotOn, setAutopilotOn] = useState(false);
  const [webhookFeed, setWebhookFeed] = useState([]);
  const autopilotTickRef = useRef(0);

  // Feature 4: Concurrent Race-Condition Stress Test
  const [raceResult, setRaceResult] = useState(null);

  // Feature 6: Custom Shortage Lab
  const [customOpen, setCustomOpen] = useState(false);
  const [customForm, setCustomForm] = useState({
    bayId: "BAY-04",
    durationMinutes: 150,
    labourRate: 165,
    courierFee: 18,
    etaMinutes: 45,
  });

  // Economics sliders
  const [econ, setEcon] = useState({
    active_bays: 20,
    events_per_bay_min: 2.5,
    events_per_bay_max: 4.0,
    avg_idle_hours: 2.4,
    labour_rate: 165,
    recovery_rate_min: 0.65,
    recovery_rate_max: 0.75,
  });

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  const showToast = useCallback((title, detail, tone = "emerald") => {
    setToast({ title, detail, tone });
    setTimeout(() => {
      setToast((prev) => (prev?.title === title ? null : prev));
    }, 4200);
  }, []);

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
      setFetchedAt(Date.now());
      const bay4 = data.bays?.find((b) => b.bay_number === 4);
      if (bay4) setSelectedBayDetail((prev) => prev || bay4);
    } catch (err) {
      setErrorMsg(err.message || "Failed to connect to backend API");
    }
  }, []);

  const runScenario = useCallback(
    async (scenario = "bay04_standard", roId = selectedRo, customOverrides = null) => {
      setLoading(true);
      setErrorMsg("");
      setSmsConfirmed(false);
      try {
        const body = { ro_id: roId, qty: 1, scenario };
        if (customOverrides) {
          body.custom_bay_id = customOverrides.bayId;
          body.custom_duration_minutes = Number(customOverrides.durationMinutes);
          body.custom_labour_rate = Number(customOverrides.labourRate);
          body.custom_courier_fee = Number(customOverrides.courierFee);
          body.custom_eta_minutes = Number(customOverrides.etaMinutes);
        }
        const res = await fetch("/api/resolve", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!res.ok) throw new Error((await res.text()) || `Resolve failed (${res.status})`);
        const data = await res.json();
        setResolution(data);
        await fetchDashboard();
        showToast(
          `${data.run_id} · ${data.outcome}`,
          data.net_saved_usd > 0
            ? `+$${data.net_saved_usd.toFixed(0)} net saved (${data.decision_latency_display})`
            : data.guardrail_triggered,
          data.net_saved_usd > 0 ? "emerald" : "crimson"
        );
      } catch (err) {
        setErrorMsg(err.message || "Resolver invocation failed");
      } finally {
        setLoading(false);
      }
    },
    [fetchDashboard, selectedRo, showToast]
  );

  const runRaceTest = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch("/api/stress/race-condition", { method: "POST" });
      if (!res.ok) throw new Error("Concurrency race test failed");
      const data = await res.json();
      setRaceResult(data);
      await fetchDashboard();
      showToast(
        "Concurrency Race Test Complete",
        "1 thread acquired atomic lock; 2nd thread safely re-routed to Store #2.",
        "emerald"
      );
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setLoading(false);
    }
  }, [fetchDashboard, showToast]);

  const triggerAutopilotTick = useCallback(async () => {
    try {
      const idx = autopilotTickRef.current++;
      const res = await fetch(`/api/autopilot/tick?tick_index=${idx}`, { method: "POST" });
      if (!res.ok) return;
      const evt = await res.json();
      setWebhookFeed((prev) => [
        { ...evt, ts: new Date().toLocaleTimeString() },
        ...prev.slice(0, 9),
      ]);
      if (evt.resolved) {
        setResolution(evt.resolved);
        setSmsConfirmed(false);
        await fetchDashboard();
      }
    } catch {
      // ignore transient tick errors
    }
  }, [fetchDashboard]);

  const sendCopilot = useCallback(
    async (text) => {
      const prompt = (text ?? copilotInput).trim();
      if (!prompt) return;
      setCopilotInput("");
      setCopilotMessages((prev) => [...prev, { role: "user", text: prompt }]);
      try {
        const res = await fetch("/api/copilot", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: prompt, ro_id: selectedRo }),
        });
        const data = await res.json();
        setCopilotMessages((prev) => [
          ...prev,
          {
            role: "bot",
            text: data.answer,
            facts: data.cited_facts,
            action: data.suggested_action,
          },
        ]);
      } catch (err) {
        setCopilotMessages((prev) => [
          ...prev,
          { role: "bot", text: `Copilot error: ${err.message}` },
        ]);
      }
    },
    [copilotInput, selectedRo]
  );

  const handleReset = useCallback(async () => {
    setLoading(true);
    setErrorMsg("");
    setRaceResult(null);
    setWebhookFeed([]);
    setAutopilotOn(false);
    try {
      await fetch("/api/reset", { method: "POST" });
      await fetchDashboard();
      setSelectedRo("RO #4821");
      await runScenario("bay04_standard", "RO #4821");
      showToast("Simulation Reset", "Restored 3-store network & Bay 04 RO #4821 baseline.");
    } catch (err) {
      setErrorMsg(err.message || "Reset failed");
    } finally {
      setLoading(false);
    }
  }, [fetchDashboard, runScenario, showToast]);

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
      showToast(
        action === "approve" ? `Dispatch Approved (${lockId})` : `Dispatch Rejected (${lockId})`,
        action === "approve"
          ? "Courier released from Sister Store #3."
          : "Atomic hold released back to inventory.",
        action === "approve" ? "emerald" : "crimson"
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

  useEffect(() => {
    if (!copilotOpen) return undefined;
    const onKeyDown = (e) => {
      if (e.key === "Escape") setCopilotOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [copilotOpen]);

  useEffect(() => {
    if (!autopilotOn) return undefined;
    triggerAutopilotTick();
    const id = setInterval(() => {
      triggerAutopilotTick();
    }, 3800);
    return () => clearInterval(id);
  }, [autopilotOn, triggerAutopilotTick]);

  const pendingApprovals = useMemo(
    () => (dashboard?.locks || []).filter((l) => l.status === "PENDING_MANAGER").length,
    [dashboard]
  );

  const activeLocks = useMemo(() => {
    if (!dashboard?.locks) return [];
    const elapsed = Math.max(0, Math.floor((Date.now() - fetchedAt) / 1000));
    return dashboard.locks.map((lk) => ({
      ...lk,
      live_ttl:
        lk.status === "ACTIVE_HOLD" || lk.status === "PENDING_MANAGER"
          ? Math.max(0, lk.ttl_remaining_seconds - elapsed)
          : lk.ttl_remaining_seconds,
    }));
  }, [dashboard, fetchedAt, tick]);

  const filteredBays = useMemo(() => {
    const list = dashboard?.bays || [];
    if (bayFilter === "ALL") return list;
    return list.filter((b) => b.status === bayFilter);
  }, [dashboard, bayFilter]);

  const stepMap = useMemo(() => {
    const m = {};
    for (const s of resolution?.steps || []) m[s.title] = s;
    return m;
  }, [resolution]);

  const fixedOps = dashboard?.fixed_ops_kpis || {
    bay_utilization_pct: 95.0,
    tech_efficiency_pct: 90.5,
    csi_risk_score: "LOW",
  };

  return (
    <div className="arc-shell">
      {/* LEFT TEKION ARC COMMAND RAIL */}
      <aside className="arc-rail">
        <div>
          <div className="brand-lockup">
            <div className="brand-mark">SR</div>
            <div>
              <div className="brand-name">Parts Shortage Resolver</div>
              <div className="brand-sub">ARC · FIXED-OPS AI</div>
            </div>
          </div>

          <div className="rail-section-label">Operations</div>
          <div className="rail-nav">
            <button
              className={`rail-btn ${activeView === "console" ? "active" : ""}`}
              onClick={() => setActiveView("console")}
            >
              <span className="rail-btn-left">
                <Activity size={15} /> Recovery Console
              </span>
              <span className="rail-count">Bay 04</span>
            </button>

            <button
              className={`rail-btn ${activeView === "orchestration" ? "active" : ""}`}
              onClick={() => setActiveView("orchestration")}
            >
              <span className="rail-btn-left">
                <Cpu size={15} /> LangGraph &amp; Bays
              </span>
              <span className="rail-count">20</span>
            </button>

            <button
              className={`rail-btn ${activeView === "guardrails" ? "active" : ""}`}
              onClick={() => setActiveView("guardrails")}
            >
              <span className="rail-btn-left">
                <ShieldAlert size={15} /> Chaos &amp; Guardrails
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
                <TrendingUp size={15} /> Dealership ROI
              </span>
              <span className="rail-count">${Math.round(econOutput.recMid / 1000)}K</span>
            </button>
          </div>

          <div className="rail-section-label">Fixed-Ops Health</div>
          <div className="rail-status-card" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }}>
              <span style={{ color: "var(--ink-muted)" }}>Bay Utilization</span>
              <strong style={{ fontFamily: "var(--font-mono)", color: "var(--emerald)" }}>
                {fixedOps.bay_utilization_pct}%
              </strong>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }}>
              <span style={{ color: "var(--ink-muted)" }}>Tech Efficiency</span>
              <strong style={{ fontFamily: "var(--font-mono)", color: "var(--slate)" }}>
                {fixedOps.tech_efficiency_pct}%
              </strong>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }}>
              <span style={{ color: "var(--ink-muted)" }}>CSI Risk</span>
              <strong
                style={{
                  fontFamily: "var(--font-mono)",
                  color:
                    fixedOps.csi_risk_score === "LOW" ? "var(--emerald)" : "var(--amber)",
                }}
              >
                {fixedOps.csi_risk_score}
              </strong>
            </div>
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div className="rail-status-card">
            <div className="meta-label">Session Net Saved</div>
            <div
              style={{
                fontFamily: "var(--font-mono)",
                fontSize: 20,
                fontWeight: 700,
                color: "var(--emerald)",
              }}
            >
              +${dashboard ? dashboard.cumulative_net_saved_usd.toFixed(0) : "385"}
            </div>
            <div style={{ fontSize: 11, color: "var(--ink-faint)", marginTop: 2 }}>
              ISO/IEC 42001 audited · {dashboard?.audit_logs?.length || 1} runs
            </div>
          </div>

          <button
            className="btn"
            style={{ justifyContent: "center" }}
            onClick={() => setTheme((t) => (t === "arc-dark" ? "editorial-light" : "arc-dark"))}
          >
            {theme === "arc-dark" ? <Sun size={14} /> : <Moon size={14} />}
            {theme === "arc-dark" ? "Editorial Light Mode" : "ARC Dark Mode"}
          </button>
        </div>
      </aside>

      {/* MAIN WORKSPACE */}
      <div className="arc-main">
        {/* TOP COMMAND BAR */}
        <header className="topbar">
          <div className="topbar-title-wrap">
            <div className="topbar-kicker">
              <Sparkles size={12} /> AUTONOMOUS INVENTORY SOURCING &amp; CP-SAT BAY RECOVERY
            </div>
            <h1 className="topbar-title">
              {activeView === "console" && "Service Bay Recovery Console · RO #4821"}
              {activeView === "orchestration" && "Multi-Agent Orchestration & 20-Bay Floor"}
              {activeView === "guardrails" && "Chaos Trigger, Concurrency Race & Audit Trail"}
              {activeView === "economics" && "Dealership Economics & Network Scalability"}
            </h1>
          </div>

          <div className="topbar-actions">
            <button
              className={`btn ${autopilotOn ? "btn-primary" : ""}`}
              onClick={() => setAutopilotOn((v) => !v)}
              title="Stream simulated ARC DMS webhooks in real time"
            >
              <Radio size={13} />
              {autopilotOn ? "ARC Auto-Pilot: LIVE" : "ARC Auto-Pilot: OFF"}
            </button>

            <button className="btn" onClick={() => setCopilotOpen(true)}>
              <Bot size={14} style={{ color: "var(--emerald)" }} /> Advisor Copilot
            </button>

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
              <RefreshCw size={13} /> Reset
            </button>
          </div>
        </header>

        <div className="workspace-pad">
          {errorMsg && (
            <div className="card-crimson" style={{ marginBottom: 16, fontSize: 13 }}>
              <strong>Notice:</strong> {errorMsg}
            </div>
          )}

          {/* LIVE ARC WEBHOOK AUTO-PILOT TICKER */}
          {(autopilotOn || webhookFeed.length > 0) && (
            <div className="card" style={{ marginBottom: 18 }}>
              <div className="card-header">
                <div className="card-eyebrow" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span className="pulse-dot" />
                  LIVE ARC DMS WEBHOOK EVENT STREAM
                </div>
                <div style={{ display: "flex", gap: 8 }}>
                  <button className="btn btn-sm" onClick={triggerAutopilotTick}>
                    <Zap size={12} /> Emit Webhook
                  </button>
                  <button
                    className="btn btn-sm"
                    onClick={() => setAutopilotOn((v) => !v)}
                  >
                    {autopilotOn ? "Pause Stream" : "Resume Stream"}
                  </button>
                </div>
              </div>
              <div className="feed-list">
                {webhookFeed.map((ev, i) => (
                  <div className="feed-item" key={i}>
                    <div>
                      <span
                        className={
                          ev.resolved ? "badge badge-emerald" : "badge badge-slate"
                        }
                        style={{ marginRight: 8 }}
                      >
                        {ev.event_type}
                      </span>
                      <span>{ev.message}</span>
                    </div>
                    <span style={{ fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--ink-faint)" }}>
                      {ev.ts}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* PERSISTENT TOP KPI STRIP */}
          <div className="kpi-strip">
            <div className="kpi-tile">
              <div className="kpi-tile-head">
                <span>Solver Decision Time</span>
                <Clock size={13} style={{ color: "var(--emerald)" }} />
              </div>
              <div className="kpi-tile-val" style={{ color: "var(--emerald)" }}>
                {resolution ? resolution.decision_latency_display : "0.35s"}
              </div>
              <div className="kpi-tile-sub">Target automated SLA: &lt; 2.0s</div>
            </div>

            <div className="kpi-tile">
              <div className="kpi-tile-head">
                <span>Net Recovery (Run)</span>
                <TrendingUp size={13} style={{ color: "var(--emerald)" }} />
              </div>
              <div className="kpi-tile-val" style={{ color: "var(--emerald)" }}>
                +${resolution ? resolution.net_saved_usd.toFixed(0) : "385"}
              </div>
              <div className="kpi-tile-sub">
                vs. -${resolution ? resolution.before_loss_usd.toFixed(0) : "412"} manual blockage
              </div>
            </div>

            <div className="kpi-tile">
              <div className="kpi-tile-head">
                <span>Courier Transfer ETA</span>
                <Truck size={13} style={{ color: "var(--slate)" }} />
              </div>
              <div className="kpi-tile-val" style={{ color: "var(--slate)" }}>
                {resolution?.selected_store ? `${resolution.selected_store.eta_minutes}m` : "N/A"}
              </div>
              <div className="kpi-tile-sub">
                {resolution?.selected_store
                  ? `${resolution.selected_store.store_code} · $${resolution.selected_store.courier_fee}`
                  : "Vendor / Human Escalation"}
              </div>
            </div>

            <div className="kpi-tile">
              <div className="kpi-tile-head">
                <span>Bay Utilization</span>
                <Wrench size={13} style={{ color: "var(--amber)" }} />
              </div>
              <div className="kpi-tile-val">{fixedOps.bay_utilization_pct}%</div>
              <div className="kpi-tile-sub">
                Tech Efficiency {fixedOps.tech_efficiency_pct}% · CSI {fixedOps.csi_risk_score}
              </div>
            </div>
          </div>

          {/* VIEW 1: RECOVERY CONSOLE */}
          {activeView === "console" && (
            <>
              {/* Decision Action Banner */}
              <div
                className={`action-banner ${
                  resolution?.requires_manager_approval || resolution?.net_saved_usd === 0
                    ? "banner-hold"
                    : ""
                }`}
              >
                <div>
                  <div
                    style={{
                      fontFamily: "var(--font-mono)",
                      fontSize: 11,
                      color: resolution?.requires_manager_approval
                        ? "var(--amber)"
                        : "var(--emerald)",
                      fontWeight: 600,
                      marginBottom: 5,
                    }}
                  >
                    {resolution?.bay_id || "BAY-04"} &nbsp;|&nbsp; SHORTAGE:{" "}
                    {resolution?.part_id || "BC-902"} (0 LOCAL) &nbsp;|&nbsp;{" "}
                    {resolution?.outcome || "AUTONOMOUS_RECOVERED"}
                  </div>
                  <div style={{ fontSize: 14, lineHeight: 1.5, color: "var(--ink-primary)" }}>
                    {resolution?.selected_store ? (
                      <>
                        Reserve <strong>{resolution.part_id}</strong> from{" "}
                        <strong>{resolution.selected_store.store_name}</strong> (
                        {resolution.selected_store.distance_miles} mi · $
                        {resolution.selected_store.courier_fee} ·{" "}
                        {resolution.selected_store.eta_minutes}m ETA) —{" "}
                        <strong
                          style={{
                            color: resolution.requires_manager_approval
                              ? "var(--amber)"
                              : "var(--emerald)",
                          }}
                        >
                          {resolution.requires_manager_approval
                            ? "HOLD: MANAGER APPROVAL REQUIRED"
                            : resolution.approver_id || "MANAGER APPROVED"}
                        </strong>
                      </>
                    ) : (
                      <span>{resolution?.rationale}</span>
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
                  <div className="meta-label">Sister Stock</div>
                  <div className="meta-val">
                    {resolution?.selected_store
                      ? `${resolution.part_id} · ${resolution.selected_store.live_avail} avail`
                      : "0 avail"}
                  </div>
                </div>

                <div>
                  <div className="meta-label">Transfer / ETA</div>
                  <div className="meta-val">
                    {resolution?.selected_store
                      ? `$${resolution.selected_store.courier_fee} · ${resolution.selected_store.eta_minutes} min`
                      : "Fallback"}
                  </div>
                </div>

                <div>
                  <div className="meta-label">Same-Day SLA</div>
                  <div
                    className="meta-val"
                    style={{
                      color:
                        resolution && resolution.net_saved_usd > 0
                          ? "var(--emerald)"
                          : "var(--crimson)",
                    }}
                  >
                    {resolution && resolution.net_saved_usd > 0 ? "Preserved" : "Escalated"}
                  </div>
                </div>
              </div>

              {/* Visual Gantt + Customer Digital SMS Card */}
              <div className="split-12">
                <div className="card">
                  <div className="card-header">
                    <div>
                      <div className="card-eyebrow">
                        DETERMINISTIC CP-SAT TIMELINE (BEFORE VS. AFTER)
                      </div>
                      <div style={{ fontSize: 12.5, color: "var(--ink-muted)", marginTop: 3 }}>
                        Idle lift blockage under manual DMS vs. park-and-backfill recovery.
                      </div>
                    </div>
                    <span className="badge badge-emerald">
                      ${resolution?.gross_recovered_usd?.toFixed(0) || "412"} − $
                      {resolution?.courier_cost_usd?.toFixed(0) || "18"} courier − $
                      {resolution?.swap_buffer_usd?.toFixed(0) || "9"} swap = +$
                      {resolution?.net_saved_usd?.toFixed(0) || "385"}
                    </span>
                  </div>

                  <div className="gantt-wrap">
                    <div className="gantt-axis">
                      <span>TIMELINE</span>
                      <span>10:30</span>
                      <span>11:15</span>
                      <span>12:00</span>
                      <span>13:00</span>
                      <span>14:00</span>
                    </div>

                    <div className="gantt-row">
                      <div style={{ fontSize: 12, fontWeight: 600, color: "var(--crimson)" }}>
                        Manual DMS
                        <div style={{ fontSize: 10.5, fontWeight: 400, color: "var(--ink-faint)" }}>
                          -${resolution?.before_loss_usd?.toFixed(0) || "412"} lost
                        </div>
                      </div>
                      <div className="gantt-track">
                        <div className="gantt-seg seg-crimson" style={{ width: "76%" }}>
                          {resolution?.ro_id || "RO #4821"} STALLED ON LIFT (IDLE BAY)
                        </div>
                        <div className="gantt-seg seg-slate" style={{ width: "24%" }}>
                          DELAYED
                        </div>
                      </div>
                    </div>

                    <div className="gantt-row">
                      <div style={{ fontSize: 12, fontWeight: 600, color: "var(--emerald)" }}>
                        Resolver AI
                        <div style={{ fontSize: 10.5, fontWeight: 400, color: "var(--ink-faint)" }}>
                          +${resolution?.net_saved_usd?.toFixed(0) || "385"} saved
                        </div>
                      </div>
                      <div className="gantt-track">
                        {resolution?.net_saved_usd > 0 ? (
                          <>
                            <div className="gantt-seg seg-slate" style={{ width: "10%" }}>
                              PARK
                            </div>
                            <div className="gantt-seg seg-emerald" style={{ width: "15%" }}>
                              #4829
                            </div>
                            <div className="gantt-seg seg-emerald" style={{ width: "18%" }}>
                              #4833
                            </div>
                            <div className="gantt-seg seg-amber" style={{ width: "10%" }}>
                              ETA
                            </div>
                            <div className="gantt-seg seg-emerald" style={{ width: "47%" }}>
                              {resolution?.ro_id || "RO #4821"} COMPLETED SAME DAY
                            </div>
                          </>
                        ) : (
                          <div className="gantt-seg seg-amber" style={{ width: "100%" }}>
                            SAFE EXCEPTION PATH · EXISTING SCHEDULE PRESERVED
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                </div>

                {/* Feature #2: Customer SMS & Digital Inspection Approval Preview */}
                <div className="card">
                  <div className="card-header">
                    <div className="card-eyebrow">
                      <MessageSquare size={13} style={{ verticalAlign: "middle", marginRight: 6 }} />
                      CUSTOMER SMS &amp; PICKUP PROMISE
                    </div>
                    <span className="badge badge-emerald">
                      {smsConfirmed ? "CUSTOMER CONFIRMED" : resolution?.customer_sms?.status || "READY"}
                    </span>
                  </div>
                  <div style={{ fontSize: 12, color: "var(--ink-muted)", marginBottom: 8 }}>
                    To: <strong>{resolution?.customer_sms?.recipient || "E. Mercer · 2024 Audi Q7"}</strong>
                  </div>
                  <div className="sms-bubble">
                    {resolution?.customer_sms?.message ||
                      "Part BC-902 sourced from Sister Store #3 (45m courier). Zero delay to 5:00 PM pickup."}
                  </div>
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      marginTop: 12,
                      gap: 8,
                      flexWrap: "wrap",
                    }}
                  >
                    <span className="badge badge-slate">
                      {resolution?.customer_sms?.pickup_promise || "Same Day · 5:00 PM"}
                    </span>
                    <button
                      className={`btn btn-sm ${smsConfirmed ? "" : "btn-primary"}`}
                      onClick={() => {
                        setSmsConfirmed(true);
                        showToast("Customer Replied: OK", "Digital service approval logged to RO timeline.");
                      }}
                    >
                      {smsConfirmed
                        ? "Customer Acknowledged ✓"
                        : resolution?.customer_sms?.cta_label || "Simulate Customer Reply"}
                    </button>
                  </div>
                </div>
              </div>

              {/* Feature #6: Custom Shortage Lab + Chaos Trigger */}
              <div className="card" style={{ marginBottom: 18 }}>
                <div className="card-header">
                  <div>
                    <div className="card-eyebrow">
                      ONE-CLICK CHAOS TRIGGER &amp; CUSTOM SHORTAGE LAB
                    </div>
                    <div style={{ fontSize: 12.5, color: "var(--ink-muted)", marginTop: 2 }}>
                      Inject Slide 5 failure scenarios or configure custom bay/rate/ETA parameters.
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    <button
                      className={`btn btn-sm ${customOpen ? "btn-primary" : ""}`}
                      onClick={() => setCustomOpen((v) => !v)}
                    >
                      <Sliders size={12} /> {customOpen ? "Hide Custom Lab" : "Custom Shortage Lab"}
                    </button>
                    {resolution?.guardrail_triggered && (
                      <span className="badge badge-slate">{resolution.guardrail_triggered}</span>
                    )}
                  </div>
                </div>

                {customOpen && (
                  <div
                    style={{
                      background: "var(--bg-subtle)",
                      border: "1px solid var(--border-strong)",
                      borderRadius: 10,
                      padding: 14,
                      marginBottom: 14,
                      display: "grid",
                      gridTemplateColumns: "repeat(6, minmax(0, 1fr))",
                      gap: 10,
                      alignItems: "end",
                    }}
                  >
                    <label style={{ fontSize: 11.5 }}>
                      Bay
                      <select
                        className="select-input"
                        style={{ width: "100%", marginTop: 4 }}
                        value={customForm.bayId}
                        onChange={(e) => setCustomForm({ ...customForm, bayId: e.target.value })}
                      >
                        {(dashboard?.bays || []).map((b) => (
                          <option key={b.id} value={b.id}>
                            {b.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label style={{ fontSize: 11.5 }}>
                      Duration (min)
                      <input
                        className="input-text"
                        type="number"
                        min={30}
                        max={480}
                        style={{ marginTop: 4 }}
                        value={customForm.durationMinutes}
                        onChange={(e) =>
                          setCustomForm({ ...customForm, durationMinutes: e.target.value })
                        }
                      />
                    </label>
                    <label style={{ fontSize: 11.5 }}>
                      Labour ($/h)
                      <input
                        className="input-text"
                        type="number"
                        min={50}
                        max={400}
                        style={{ marginTop: 4 }}
                        value={customForm.labourRate}
                        onChange={(e) =>
                          setCustomForm({ ...customForm, labourRate: e.target.value })
                        }
                      />
                    </label>
                    <label style={{ fontSize: 11.5 }}>
                      Courier ($)
                      <input
                        className="input-text"
                        type="number"
                        min={0}
                        max={250}
                        style={{ marginTop: 4 }}
                        value={customForm.courierFee}
                        onChange={(e) =>
                          setCustomForm({ ...customForm, courierFee: e.target.value })
                        }
                      />
                    </label>
                    <label style={{ fontSize: 11.5 }}>
                      ETA (min)
                      <input
                        className="input-text"
                        type="number"
                        min={15}
                        max={180}
                        style={{ marginTop: 4 }}
                        value={customForm.etaMinutes}
                        onChange={(e) =>
                          setCustomForm({ ...customForm, etaMinutes: e.target.value })
                        }
                      />
                    </label>
                    <button
                      className="btn btn-primary"
                      disabled={loading}
                      onClick={() => runScenario("custom_shortage", "RO #4821", customForm)}
                    >
                      <Play size={13} /> Solve Custom
                    </button>
                  </div>
                )}

                <div className="chaos-grid">
                  {GUARDRAIL_SCENARIOS.map((g) => (
                    <button
                      key={g.scenario}
                      className={`chaos-chip ${
                        resolution?.scenario === g.scenario ? "selected" : ""
                      }`}
                      disabled={loading}
                      onClick={() => runScenario(g.scenario, g.roId)}
                    >
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          marginBottom: 4,
                        }}
                      >
                        <span className={toneBadgeClass(g.tone)}>{g.badge}</span>
                        <Zap size={12} style={{ color: "var(--ink-faint)" }} />
                      </div>
                      <div style={{ fontWeight: 600, fontSize: 12.5 }}>{g.label}</div>
                      <div style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 2 }}>
                        {g.short}
                      </div>
                    </button>
                  ))}
                </div>
              </div>

              {/* Split: Multi-Store Sourcing Network + LangGraph Execution Trace */}
              <div className="split-12">
                <div className="card">
                  <div className="card-header">
                    <div className="card-eyebrow">
                      <Network size={13} style={{ verticalAlign: "middle", marginRight: 5 }} />
                      MULTI-STORE SOURCING TOPOLOGY &amp; REVISED SLOTS
                    </div>
                    <span className="badge badge-slate">3-Store Geo Ranker</span>
                  </div>

                  <div
                    style={{
                      background: "var(--bg-subtle)",
                      border: "1px solid var(--border-hairline)",
                      borderRadius: 10,
                      padding: 12,
                      marginBottom: 14,
                    }}
                  >
                    <svg viewBox="0 0 640 155" style={{ width: "100%", height: "auto" }}>
                      <line
                        x1="120"
                        y1="78"
                        x2="340"
                        y2="34"
                        stroke={
                          resolution?.selected_store?.store_id === "STORE-03"
                            ? "var(--emerald)"
                            : "var(--border-strong)"
                        }
                        strokeWidth={resolution?.selected_store?.store_id === "STORE-03" ? 3 : 1.5}
                        strokeDasharray={resolution?.selected_store?.store_id === "STORE-03" ? "0" : "5 4"}
                      />
                      <line
                        x1="120"
                        y1="78"
                        x2="340"
                        y2="122"
                        stroke={
                          resolution?.selected_store?.store_id === "STORE-02"
                            ? "var(--emerald)"
                            : "var(--border-strong)"
                        }
                        strokeWidth="1.5"
                        strokeDasharray="5 4"
                      />
                      <line
                        x1="120"
                        y1="78"
                        x2="540"
                        y2="78"
                        stroke={
                          resolution?.outcome === "VENDOR_BACKORDER_HANDOFF"
                            ? "var(--crimson)"
                            : "var(--border-hairline)"
                        }
                        strokeWidth={resolution?.outcome === "VENDOR_BACKORDER_HANDOFF" ? 2.5 : 1}
                        strokeDasharray="4 4"
                      />
                      <rect x="14" y="46" width="160" height="64" rx="8" fill="var(--bg-card)" stroke="var(--ink-muted)" />
                      <text x="26" y="70" fill="var(--ink-primary)" fontSize="12" fontWeight="700">
                        Store #1 · {resolution?.bay_id || "BAY-04"}
                      </text>
                      <text x="26" y="88" fill="var(--crimson)" fontSize="11" fontFamily="monospace">
                        {resolution?.part_id || "BC-902"}: 0 local
                      </text>

                      <rect
                        x="260"
                        y="8"
                        width="195"
                        height="54"
                        rx="8"
                        fill={
                          resolution?.selected_store?.store_id === "STORE-03"
                            ? "var(--emerald-bg)"
                            : "var(--bg-card)"
                        }
                        stroke={
                          resolution?.selected_store?.store_id === "STORE-03"
                            ? "var(--emerald)"
                            : "var(--border-strong)"
                        }
                      />
                      <text x="274" y="30" fill="var(--ink-primary)" fontSize="12" fontWeight="700">
                        Sister Store #3 (6.2 mi)
                      </text>
                      <text x="274" y="48" fill="var(--emerald)" fontSize="11" fontFamily="monospace">
                        ${resolution?.selected_store?.store_id === "STORE-03" ? resolution.selected_store.courier_fee : 18} ·{" "}
                        {resolution?.selected_store?.store_id === "STORE-03" ? resolution.selected_store.eta_minutes : 45}m ETA
                      </text>

                      <rect x="260" y="94" width="195" height="54" rx="8" fill="var(--bg-card)" stroke="var(--border-strong)" />
                      <text x="274" y="116" fill="var(--ink-primary)" fontSize="12" fontWeight="700">
                        Sister Store #2 (11.8 mi)
                      </text>
                      <text x="274" y="134" fill="var(--ink-muted)" fontSize="11" fontFamily="monospace">
                        $29 · 65m ETA · 1 avail
                      </text>

                      <rect
                        x="490"
                        y="48"
                        width="136"
                        height="60"
                        rx="8"
                        fill={
                          resolution?.outcome === "VENDOR_BACKORDER_HANDOFF"
                            ? "var(--crimson-bg)"
                            : "var(--bg-card)"
                        }
                        stroke={
                          resolution?.outcome === "VENDOR_BACKORDER_HANDOFF"
                            ? "var(--crimson)"
                            : "var(--border-strong)"
                        }
                      />
                      <text x="504" y="72" fill="var(--ink-primary)" fontSize="12" fontWeight="700">
                        OEM Fallback
                      </text>
                      <text x="504" y="90" fill="var(--ink-muted)" fontSize="10.5" fontFamily="monospace">
                        Next-day 09:00
                      </text>
                    </svg>
                  </div>

                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Slot</th>
                        <th>RO</th>
                        <th>State</th>
                        <th>Schedule Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(resolution?.schedule_after || []).map((row, idx) => (
                        <tr key={idx}>
                          <td style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>{row.slot}</td>
                          <td style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>{row.ro_id}</td>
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
                  <div className="card-header">
                    <div className="card-eyebrow">LANGGRAPH EXECUTION TRACE</div>
                    <span className="badge badge-emerald">
                      {resolution?.steps?.length || 3} Nodes Executed
                    </span>
                  </div>

                  <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    {(resolution?.steps || []).map((st, idx) => (
                      <div
                        key={idx}
                        style={{
                          background: "var(--bg-subtle)",
                          border: "1px solid var(--border-hairline)",
                          borderRadius: 9,
                          padding: "11px 13px",
                        }}
                      >
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginBottom: 5,
                          }}
                        >
                          <strong style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>
                            {st.node}
                          </strong>
                          <span
                            className={
                              st.status === "COMPLETED"
                                ? "badge badge-emerald"
                                : st.status === "BLOCKED"
                                ? "badge badge-crimson"
                                : "badge badge-amber"
                            }
                          >
                            {st.status} · {st.duration_ms}ms
                          </span>
                        </div>
                        <div style={{ fontSize: 12.5, color: "var(--ink-secondary)" }}>{st.summary}</div>
                      </div>
                    ))}
                  </div>

                  {resolution?.constraints_checked?.length > 0 && (
                    <div style={{ marginTop: 14 }}>
                      <div className="meta-label" style={{ marginBottom: 6 }}>
                        Solver Constraints Verified
                      </div>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                        {resolution.constraints_checked.map((c, i) => (
                          <span key={i} className="badge badge-slate" style={{ textTransform: "none" }}>
                            {c}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </>
          )}

          {/* VIEW 2: LANGGRAPH & 20 BAYS */}
          {activeView === "orchestration" && (
            <>
              <div className="pipeline-grid">
                {[
                  {
                    key: "Stall Detector",
                    eyebrow: "01 · STALL DETECTOR",
                    inText: "RO ID, ETA, local stock",
                    outText: "Confirmed shortage event",
                  },
                  {
                    key: "Sourcing Agent",
                    eyebrow: "02 · SOURCING AGENT",
                    inText: "Part ID, qty, store geo",
                    outText: "Ranked cost & ETA options",
                  },
                  {
                    key: "CP-SAT Solver",
                    eyebrow: "03 · CP-SAT SOLVER",
                    inText: "Stock, bays, tech certs, SLA",
                    outText: "Feasible revised schedule",
                  },
                  {
                    key: "Fallback Agent",
                    eyebrow: "04 · FALLBACK AGENT",
                    inText: "No viable stock/schedule",
                    outText: "Backorder & human handoff",
                  },
                ].map((node) => {
                  const st = stepMap[node.key];
                  return (
                    <div
                      key={node.key}
                      className={`pipeline-card ${
                        st?.status === "COMPLETED"
                          ? "active-node"
                          : st?.status === "BLOCKED" || st?.status === "ESCALATED"
                          ? "alert-node"
                          : ""
                      }`}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <span className="card-eyebrow">{node.eyebrow}</span>
                        <span className={st ? "badge badge-emerald" : "badge badge-slate"}>
                          {st ? `${st.duration_ms}ms` : "STANDBY"}
                        </span>
                      </div>
                      <div className="pipeline-io">
                        <strong>In:</strong> {node.inText}
                      </div>
                      <div className="pipeline-io">
                        <strong>Out:</strong> {node.outText}
                      </div>
                      {st && <div style={{ fontSize: 12, color: "var(--ink-secondary)" }}>{st.summary}</div>}
                    </div>
                  );
                })}
              </div>

              <div className="split-12">
                <div className="card">
                  <div className="card-header">
                    <div className="card-eyebrow">
                      <Wrench size={13} style={{ verticalAlign: "middle", marginRight: 6 }} />
                      20-BAY DEALERSHIP FLOOR
                    </div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {["ALL", "ACTIVE", "STALLED", "RECOVERED"].map((f) => (
                        <button
                          key={f}
                          className={`btn btn-sm ${bayFilter === f ? "btn-primary" : ""}`}
                          onClick={() => setBayFilter(f)}
                        >
                          {f}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="bay-grid">
                    {filteredBays.map((bay) => (
                      <div
                        key={bay.id}
                        className={[
                          "bay-tile",
                          bay.status === "STALLED"
                            ? "bay-stalled"
                            : bay.status === "RECOVERED"
                            ? "bay-recovered"
                            : "",
                          selectedBayDetail?.id === bay.id ? "bay-selected" : "",
                        ].join(" ")}
                        onClick={() => setSelectedBayDetail(bay)}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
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
                                  : "var(--ink-faint)",
                              fontWeight: 700,
                            }}
                          >
                            {bay.status}
                          </span>
                        </div>
                        <div style={{ fontSize: 11.5 }}>{bay.current_ro_id}</div>
                        <div style={{ fontSize: 10.5, color: "var(--ink-faint)", marginTop: 2 }}>
                          {bay.technician?.name}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="card">
                  <div className="card-header">
                    <div className="card-eyebrow">BAY INSPECTOR</div>
                    <span className="badge badge-slate">{selectedBayDetail?.label || "Bay 04"}</span>
                  </div>
                  {selectedBayDetail ? (
                    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                      <div>
                        <div className="meta-label">Assigned Repair Order</div>
                        <div className="meta-val">{selectedBayDetail.current_ro_id}</div>
                      </div>
                      <div>
                        <div className="meta-label">Lift Hardware</div>
                        <div style={{ fontSize: 13.5 }}>{selectedBayDetail.lift_type}</div>
                      </div>
                      <div>
                        <div className="meta-label">Technician &amp; Certifications</div>
                        <div style={{ fontSize: 13.5, marginBottom: 6 }}>
                          {selectedBayDetail.technician?.name}
                        </div>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                          {(selectedBayDetail.technician?.certifications || []).map((cert) => (
                            <span key={cert} className="badge badge-emerald">
                              {cert}
                            </span>
                          ))}
                        </div>
                      </div>
                      {(selectedBayDetail.bay_number === 4 || selectedBayDetail.bay_number === 7) && (
                        <button
                          className="btn btn-primary"
                          onClick={() => {
                            const targetRo =
                              selectedBayDetail.bay_number === 7 ? "RO #4840" : "RO #4821";
                            setSelectedRo(targetRo);
                            setActiveView("console");
                            runScenario(
                              selectedBayDetail.bay_number === 7
                                ? "safety_critical_vip"
                                : "bay04_standard",
                              targetRo
                            );
                          }}
                        >
                          <Play size={13} /> Simulate Recovery on {selectedBayDetail.label}
                        </button>
                      )}
                    </div>
                  ) : (
                    <div style={{ color: "var(--ink-muted)", fontSize: 13 }}>
                      Click any bay tile to inspect certifications and active repair order.
                    </div>
                  )}
                </div>
              </div>

              <div className="card">
                <div className="card-header">
                  <div className="card-eyebrow">
                    <Database size={13} style={{ verticalAlign: "middle", marginRight: 6 }} />
                    3-STORE NETWORK INVENTORY MATRIX
                  </div>
                </div>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Part SKU</th>
                      <th>Description</th>
                      <th>Store</th>
                      <th>Cached</th>
                      <th>Live</th>
                      <th>Reserved</th>
                      <th>Available</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(dashboard?.inventory || []).map((inv) => (
                      <tr key={inv.id}>
                        <td style={{ fontFamily: "var(--font-mono)", fontWeight: 700 }}>{inv.part_id}</td>
                        <td>
                          {inv.part_name}{" "}
                          {inv.safety_critical && (
                            <span className="badge badge-crimson" style={{ marginLeft: 6 }}>
                              SAFETY
                            </span>
                          )}
                        </td>
                        <td style={{ fontFamily: "var(--font-mono)" }}>{inv.store_id}</td>
                        <td style={{ fontFamily: "var(--font-mono)" }}>{inv.cached_qty}</td>
                        <td style={{ fontFamily: "var(--font-mono)" }}>{inv.live_qty}</td>
                        <td style={{ fontFamily: "var(--font-mono)" }}>{inv.reserved_qty}</td>
                        <td>
                          <span
                            className={
                              inv.available_qty > 0 ? "badge badge-emerald" : "badge badge-crimson"
                            }
                          >
                            {inv.available_qty} avail
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {/* VIEW 3: GUARDRAILS, CONCURRENCY RACE TEST & ISO/IEC 42001 AUDIT */}
          {activeView === "guardrails" && (
            <>
              {/* Feature #4: Concurrent Race-Condition Stress Test */}
              <div className="card" style={{ marginBottom: 18 }}>
                <div className="card-header">
                  <div>
                    <div className="card-eyebrow">
                      CONCURRENCY RACE-CONDITION STRESS TEST (2 BAYS VS. LAST 1 UNIT)
                    </div>
                    <div style={{ fontSize: 12.5, color: "var(--ink-muted)", marginTop: 2 }}>
                      Fires two simultaneous backend threads competing for the last 1 BC-902 unit at
                      Sister Store #3 under SQLite BEGIN IMMEDIATE row locking.
                    </div>
                  </div>
                  <button className="btn btn-primary" disabled={loading} onClick={runRaceTest}>
                    <Zap size={13} /> Fire Simultaneous Requests (Bay 04 vs Bay 09)
                  </button>
                </div>

                {raceResult && (
                  <div className="split-2" style={{ marginBottom: 0 }}>
                    {raceResult.results.map((r, idx) => (
                      <div
                        key={idx}
                        className={r.status === "LOCK_ACQUIRED" ? "card-emerald" : "card-slate"}
                      >
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginBottom: 6,
                          }}
                        >
                          <strong style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>
                            {r.worker} ({r.ro_id})
                          </strong>
                          <span
                            className={
                              r.status === "LOCK_ACQUIRED" ? "badge badge-emerald" : "badge badge-slate"
                            }
                          >
                            {r.status} · {r.elapsed_ms}ms
                          </span>
                        </div>
                        <div style={{ fontSize: 13 }}>{r.assigned_store}</div>
                        {r.lock_id && (
                          <div style={{ fontFamily: "var(--font-mono)", fontSize: 11.5, marginTop: 4 }}>
                            Lock ID: {r.lock_id} (10-min TTL)
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="card" style={{ marginBottom: 18 }}>
                <div className="card-header">
                  <div className="card-eyebrow">
                    ENTERPRISE FAILURE HANDLING &amp; GUARDRAIL MATRIX
                  </div>
                  <span className="badge badge-slate">Live Chaos Injection</span>
                </div>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Failure / Edge Scenario</th>
                      <th>Automated System Response</th>
                      <th>Guardrail</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {GUARDRAIL_SCENARIOS.map((g) => (
                      <tr key={g.scenario}>
                        <td style={{ fontWeight: 600, color: "var(--ink-primary)" }}>{g.label}</td>
                        <td>{g.response}</td>
                        <td>
                          <span className={toneBadgeClass(g.tone)}>{g.badge}</span>
                        </td>
                        <td>
                          <button
                            className="btn btn-sm"
                            disabled={loading}
                            onClick={() => runScenario(g.scenario, g.roId)}
                          >
                            <Zap size={12} /> Trigger
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="split-2">
                <div className="card">
                  <div className="card-header">
                    <div className="card-eyebrow">ATOMIC INVENTORY LOCKS (10-MIN TTL)</div>
                  </div>
                  {activeLocks.length === 0 ? (
                    <div style={{ color: "var(--ink-muted)", fontSize: 13 }}>
                      No active locks yet.
                    </div>
                  ) : (
                    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                      {activeLocks.slice(0, 6).map((lk) => (
                        <div
                          key={lk.id}
                          style={{
                            background: "var(--bg-subtle)",
                            border: "1px solid var(--border-hairline)",
                            borderRadius: 8,
                            padding: "10px 12px",
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: 10,
                            flexWrap: "wrap",
                          }}
                        >
                          <div>
                            <div style={{ fontFamily: "var(--font-mono)", fontSize: 12, fontWeight: 700 }}>
                              {lk.id} · {lk.part_id} @ {lk.store_id}
                            </div>
                            <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
                              {lk.ro_id} · ${lk.courier_fee} · {lk.eta_minutes}m · TTL{" "}
                              {formatCountdown(lk.live_ttl)}
                            </div>
                          </div>
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <span
                              className={
                                lk.status === "APPROVED" || lk.status === "ACTIVE_HOLD"
                                  ? "badge badge-emerald"
                                  : lk.status === "PENDING_MANAGER"
                                  ? "badge badge-amber"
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
                  <div className="card-header">
                    <div className="card-eyebrow">DEAD-LETTER QUEUE &amp; OPS ALERTS</div>
                  </div>
                  {(dashboard?.dead_letter_queue || []).length === 0 ? (
                    <div style={{ color: "var(--ink-muted)", fontSize: 13 }}>
                      No API outage events queued. Trigger &ldquo;ARC API 503 Outage&rdquo; to verify
                      exponential retry + dead-letter persistence.
                    </div>
                  ) : (
                    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                      {dashboard.dead_letter_queue.map((d) => (
                        <div key={d.id} className="card-crimson" style={{ padding: "11px 13px", fontSize: 12.5 }}>
                          <div style={{ fontFamily: "var(--font-mono)", fontWeight: 700 }}>
                            DLQ #{d.id} · {d.ro_id} · {d.attempts} attempts
                          </div>
                          <div style={{ marginTop: 4 }}>{d.error_message}</div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {/* Feature #5: Exportable ISO/IEC 42001 Audit Trail */}
              <div className="card">
                <div className="card-header">
                  <div className="card-eyebrow">
                    <ShieldCheck size={13} style={{ verticalAlign: "middle", marginRight: 6 }} />
                    ISO/IEC 42001 AUDIT TRAIL
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <a className="btn btn-sm" href="/api/audit-logs/export?format=csv" download>
                      <Download size={12} /> Export CSV
                    </a>
                    <a className="btn btn-sm" href="/api/audit-logs/export?format=json" download>
                      <Download size={12} /> Export JSON
                    </a>
                  </div>
                </div>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Run ID</th>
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
                        <td style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>{a.run_id}</td>
                        <td style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>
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
                        <td style={{ fontFamily: "var(--font-mono)", fontWeight: 700 }}>
                          +${a.net_savings_usd.toFixed(0)}
                        </td>
                        <td style={{ fontSize: 12 }}>{a.approver_id || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {/* VIEW 4: DEALERSHIP ECONOMICS & ROADMAP */}
          {activeView === "economics" && (
            <>
              <div className="split-2">
                <div className="card">
                  <div className="card-header">
                    <div className="card-eyebrow">
                      MONTHLY FIXED-OPS IMPACT ({econ.active_bays}-BAY STORE)
                    </div>
                    <span className="badge badge-slate">Interactive Model</span>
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

                  <div className="math-strip" style={{ marginBottom: 16 }}>
                    {econ.active_bays} bays × ({econ.events_per_bay_min.toFixed(1)}–
                    {econ.events_per_bay_max.toFixed(1)}) × {econ.avg_idle_hours.toFixed(1)}h × $
                    {econ.labour_rate} = ${(econOutput.expMin / 1000).toFixed(1)}K–$
                    {(econOutput.expMax / 1000).toFixed(1)}K
                  </div>

                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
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
                      Events/Bay/Mo (Max): <strong>{econ.events_per_bay_max.toFixed(1)}</strong>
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

                <div className="card">
                  <div className="card-header">
                    <div className="card-eyebrow">THE MANUAL STOCKOUT CASCADE</div>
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
                    <div className="card-eyebrow">WHY UNIFIED DEALERSHIP CLOUD ARCHITECTURE</div>
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 13.5, color: "var(--ink-secondary)" }}>
                    <div>
                      <strong style={{ color: "var(--ink-primary)" }}>Unified Data Model:</strong>{" "}
                      Connects Service ROs and Parts stock natively without legacy silos.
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
                  <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 13.5, color: "var(--ink-secondary)" }}>
                    <div>
                      <strong style={{ color: "var(--emerald)" }}>
                        Stage 1 · Single-Store Validation:
                      </strong>{" "}
                      Validate shortage detection, sourcing ranker &amp; CP-SAT scheduling.
                    </div>
                    <div>
                      <strong style={{ color: "var(--ink-primary)" }}>
                        Stage 2 · Multi-Store Prototype:
                      </strong>{" "}
                      Connect 3 sister stores, simulate shortages &amp; verify atomic locks.
                    </div>
                    <div>
                      <strong style={{ color: "var(--ink-primary)" }}>
                        Stage 3 · Network-Wide Scale:
                      </strong>{" "}
                      Expand dealer-group APIs, observability &amp; measured ROI tracking.
                    </div>
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      </div>

      {/* FEATURE #1: AI SERVICE ADVISOR COPILOT DRAWER */}
      {copilotOpen && (
        <div className="drawer-backdrop" onClick={() => setCopilotOpen(false)}>
          <div className="copilot-drawer" onClick={(e) => e.stopPropagation()}>
            <div className="card-header" style={{ marginBottom: 8 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <Bot size={18} style={{ color: "var(--emerald)" }} />
                <strong>Service Advisor Copilot</strong>
              </div>
              <button className="btn btn-sm" onClick={() => setCopilotOpen(false)}>
                <X size={14} />
              </button>
            </div>

            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10 }}>
              {COPILOT_PROMPTS.map((p) => (
                <button key={p} className="btn btn-sm" onClick={() => sendCopilot(p)}>
                  {p}
                </button>
              ))}
            </div>

            <div className="copilot-messages">
              {copilotMessages.map((m, idx) => (
                <div key={idx} className={`msg-bubble ${m.role === "user" ? "msg-user" : "msg-bot"}`}>
                  <div>{m.text}</div>
                  {m.facts?.length > 0 && (
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 5, marginTop: 8 }}>
                      {m.facts.map((f, j) => (
                        <span key={j} className="badge badge-slate" style={{ textTransform: "none" }}>
                          {f}
                        </span>
                      ))}
                    </div>
                  )}
                  {m.action && (
                    <div style={{ marginTop: 8 }}>
                      <button
                        className="btn btn-primary btn-sm"
                        onClick={() => {
                          if (m.action.type === "resolve") {
                            runScenario(m.action.scenario, m.action.ro_id);
                          } else if (m.action.type === "race_test") {
                            setActiveView("guardrails");
                            runRaceTest();
                          }
                          setCopilotOpen(false);
                        }}
                      >
                        <Play size={12} /> {m.action.label}
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                sendCopilot();
              }}
              style={{ display: "flex", gap: 8, paddingTop: 10, borderTop: "1px solid var(--border-hairline)" }}
            >
              <input
                className="input-text"
                placeholder="Ask about Store #3, math, atomic locks, or RO #4821..."
                value={copilotInput}
                onChange={(e) => setCopilotInput(e.target.value)}
              />
              <button className="btn btn-primary" type="submit">
                <Send size={14} />
              </button>
            </form>
          </div>
        </div>
      )}

      {/* TOAST NOTIFICATION */}
      {toast && (
        <div
          className="toast-banner"
          style={{
            borderColor:
              toast.tone === "crimson" ? "var(--crimson-border)" : "var(--emerald-border)",
          }}
        >
          {toast.tone === "crimson" ? (
            <AlertTriangle size={18} style={{ color: "var(--crimson)", flexShrink: 0 }} />
          ) : (
            <CheckCircle2 size={18} style={{ color: "var(--emerald)", flexShrink: 0 }} />
          )}
          <div>
            <div style={{ fontWeight: 700, fontSize: 12.5 }}>{toast.title}</div>
            <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>{toast.detail}</div>
          </div>
        </div>
      )}
    </div>
  );
}
