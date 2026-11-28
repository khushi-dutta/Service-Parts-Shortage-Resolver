import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Clock,
  Cpu,
  Moon,
  Play,
  Radio,
  RefreshCw,
  ShieldAlert,
  Sun,
  TrendingUp,
  Truck,
  Wrench,
  Zap,
} from "lucide-react";
import { ConsoleView } from "./components/ConsoleView";
import { OrchestrationView } from "./components/OrchestrationView";
import { GuardrailsView } from "./components/GuardrailsView";
import { EconomicsView } from "./components/EconomicsView";
import { CopilotDrawer } from "./components/CopilotDrawer";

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
    tone: "stone",
  },
  {
    scenario: "outdated_inventory",
    roId: "RO #4821",
    label: "Stale Inventory Cache",
    short: "Live SKU Check",
    response: "Revalidate live SKU count before placing reservation",
    badge: "REVALIDATE",
    tone: "stone",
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
    tone: "accent",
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
  if (tone === "accent") return "badge badge-accent";
  return "badge badge-stone";
}

export default function App() {
  const [theme, setTheme] = useState("obsidian");
  const [activeView, setActiveView] = useState("console");
  const [dashboard, setDashboard] = useState(null);
  const [resolution, setResolution] = useState(() => {
    try {
      const saved = sessionStorage.getItem("popcorn_last_resolution");
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });
  const [selectedRo, setSelectedRo] = useState("RO #4821");
  const [bayFilter, setBayFilter] = useState("ALL");
  const [selectedBayDetail, setSelectedBayDetail] = useState(null);
  const [loading, setLoading] = useState(false);
  const [copilotLoading, setCopilotLoading] = useState(false);
  const [toast, setToast] = useState(null);
  const [errorMsg, setErrorMsg] = useState("");
  const [tick, setTick] = useState(0);
  const [fetchedAt, setFetchedAt] = useState(Date.now());
  const toastTimerRef = useRef(null);
  const expiredSyncRef = useRef(false);

  const [userRole, setUserRole] = useState("MANAGER");
  const [sseConnected, setSseConnected] = useState(false);
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [copilotInput, setCopilotInput] = useState("");
  const [copilotMessages, setCopilotMessages] = useState([
    {
      role: "bot",
      text: "Service Advisor Copilot online. Ask me about sister-store ranking, Net Savings Math, atomic locks, or tell me which RO to recover.",
      facts: ["Connected to 3-store SQLite & LangGraph state"],
    },
  ]);

  const [smsConfirmed, setSmsConfirmed] = useState(false);
  const [autopilotOn, setAutopilotOn] = useState(false);
  const [webhookFeed, setWebhookFeed] = useState([]);
  const autopilotTickRef = useRef(0);
  const [raceResult, setRaceResult] = useState(null);

  const [customOpen, setCustomOpen] = useState(false);
  const [customForm, setCustomForm] = useState({
    bayId: "BAY-04",
    durationMinutes: 150,
    labourRate: 165,
    courierFee: 18,
    etaMinutes: 45,
  });

  const [econ, setEcon] = useState({
    active_bays: 20,
    events_per_bay_min: 2.5,
    events_per_bay_max: 4.0,
    avg_idle_hours: 2.4,
    labour_rate: 165,
    recovery_rate_min: 0.65,
    recovery_rate_max: 0.75,
  });
  const [econApiResult, setEconApiResult] = useState(null);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    try {
      if (resolution) {
        sessionStorage.setItem("popcorn_last_resolution", JSON.stringify(resolution));
      } else {
        sessionStorage.removeItem("popcorn_last_resolution");
      }
    } catch {
      // ignore storage quota errors
    }
  }, [resolution]);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    };
  }, []);

  const showToast = useCallback((title, detail, tone = "emerald") => {
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    setToast({ title, detail, tone });
    toastTimerRef.current = setTimeout(() => {
      setToast(null);
    }, 4200);
  }, []);

  const econOutput = useMemo(() => {
    if (econApiResult) {
      return {
        expMin: econApiResult.exposure_min_usd,
        expMax: econApiResult.exposure_max_usd,
        recMin: econApiResult.recoverable_min_usd,
        recMax: econApiResult.recoverable_max_usd,
        recMid: econApiResult.recoverable_mid_usd,
      };
    }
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
  }, [econ, econApiResult]);

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const res = await fetch("/api/economics", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(econ),
          signal: controller.signal,
        });
        if (res.ok) {
          setEconApiResult(await res.json());
        }
      } catch {
        // local memo fallback remains active
      }
    }, 120);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [econ]);

  const fetchDashboard = useCallback(async () => {
    try {
      const res = await fetch("/api/dashboard");
      if (!res.ok) throw new Error(`Dashboard error ${res.status}`);
      const data = await res.json();
      setDashboard(data);
      setFetchedAt(Date.now());
      expiredSyncRef.current = false;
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
      if (!prompt || copilotLoading) return;
      setCopilotInput("");
      setCopilotLoading(true);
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
            mode: data.mode,
            toolsInvoked: data.tools_invoked,
          },
        ]);
      } catch (err) {
        setCopilotMessages((prev) => [
          ...prev,
          { role: "bot", text: `Copilot error: ${err.message}` },
        ]);
      } finally {
        setCopilotLoading(false);
      }
    },
    [copilotInput, copilotLoading, selectedRo]
  );

  const handleAcknowledgeSms = useCallback(async () => {
    const targetRoId = resolution?.ro_id || selectedRo;
    try {
      const res = await fetch("/api/customer-sms/acknowledge", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ro_id: targetRoId, run_id: resolution?.run_id || null }),
      });
      if (!res.ok) throw new Error("Failed to log customer acknowledgement");
      setSmsConfirmed(true);
      await fetchDashboard();
      showToast("Customer Replied: OK", `Digital service approval logged to ${targetRoId} audit trail.`);
    } catch (err) {
      setErrorMsg(err.message || "SMS acknowledgement failed");
    }
  }, [fetchDashboard, resolution, selectedRo, showToast]);

  const handleReset = useCallback(async () => {
    setLoading(true);
    setErrorMsg("");
    setRaceResult(null);
    setWebhookFeed([]);
    setAutopilotOn(false);
    setSmsConfirmed(false);
    try {
      await fetch("/api/reset", { method: "POST" });
      setResolution(null);
      setSelectedRo("RO #4821");
      await fetchDashboard();
      showToast("Simulation Reset", "Restored 3-store network & Bay 04 RO #4821 stalled baseline.");
    } catch (err) {
      setErrorMsg(err.message || "Reset failed");
    } finally {
      setLoading(false);
    }
  }, [fetchDashboard, showToast]);

  const handleLockDecision = async (lockId, action) => {
    setLoading(true);
    setErrorMsg("");
    try {
      const res = await fetch(`/api/locks/${lockId}/${action}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Role": userRole,
        },
        body: JSON.stringify({ approver_id: "MGR-T1-409 (K. Dutta)" }),
      });
      if (!res.ok) {
        const errPayload = await res.json().catch(() => null);
        throw new Error(errPayload?.detail || `Lock ${action} failed (${res.status})`);
      }
      const decisionData = await res.json();
      await fetchDashboard();
      if (decisionData.resolution) {
        setResolution(decisionData.resolution);
      } else {
        setResolution((prev) =>
          prev && prev.lock_id === lockId
            ? {
                ...prev,
                requires_manager_approval: false,
                outcome:
                  decisionData.outcome ||
                  (action === "approve" ? "MANAGER_APPROVED_DISPATCH" : "MANAGER_REJECTED_HOLD"),
                approver_id: decisionData.approver_id,
                guardrail_triggered:
                  action === "approve"
                    ? "Manager approved transfer (> $75) -> Courier dispatched"
                    : "Manager rejected transfer (> $75) -> Atomic hold released",
                net_saved_usd: action === "reject" ? 0 : prev.net_saved_usd,
                customer_sms:
                  decisionData.customer_sms && Object.keys(decisionData.customer_sms).length > 0
                    ? decisionData.customer_sms
                    : prev.customer_sms,
              }
            : prev
        );
      }
      showToast(
        action === "approve" ? `Dispatch Approved (${lockId})` : `Dispatch Rejected (${lockId})`,
        action === "approve"
          ? "Resumed LangGraph thread into OR-Tools CP-SAT scheduler."
          : "Resumed LangGraph thread into Fallback Agent; hold released.",
        action === "approve" ? "emerald" : "crimson"
      );
    } catch (err) {
      setErrorMsg(err.message);
      showToast("Authorization Blocked", err.message, "crimson");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchDashboard();
  }, [fetchDashboard]);

  useEffect(() => {
    if (typeof EventSource === "undefined") return undefined;
    const es = new EventSource("/api/events");
    es.onopen = () => setSseConnected(true);
    es.onerror = () => setSseConnected(false);
    es.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (
          msg.event_type === "RESOLUTION_UPDATE" ||
          msg.event_type === "MANAGER_DECISION" ||
          msg.event_type === "RACE_TEST_COMPLETED" ||
          msg.event_type === "SIMULATION_RESET"
        ) {
          fetchDashboard();
        }
      } catch {
        // ignore keepalive parse errors
      }
    };
    return () => {
      es.close();
      setSseConnected(false);
    };
  }, [fetchDashboard]);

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

  useEffect(() => {
    const hasExpired = activeLocks.some(
      (lk) =>
        (lk.status === "ACTIVE_HOLD" || lk.status === "PENDING_MANAGER") &&
        lk.ttl_remaining_seconds > 0 &&
        lk.live_ttl === 0
    );
    if (hasExpired && !expiredSyncRef.current) {
      expiredSyncRef.current = true;
      fetchDashboard();
    }
  }, [activeLocks, fetchDashboard]);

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
    <div className="app-shell">
      {/* LEFT NAVIGATION RAIL */}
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
                <TrendingUp size={15} className="rail-btn-icon" /> Dealership ROI
              </span>
              <span className="rail-count">${Math.round(econOutput.recMid / 1000)}K</span>
            </button>
          </nav>

          <div className="rail-section-label">Fixed-Ops Health</div>
          <div className="rail-status-card" style={{ display: "flex", flexDirection: "column", gap: 9 }}>
            <div>
              <div className="rail-health-row">
                <span style={{ color: "var(--ink-muted)" }}>Bay Utilization</span>
                <strong className="tabular-nums" style={{ fontFamily: "var(--font-mono)", color: "var(--emerald)" }}>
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
                <strong className="tabular-nums" style={{ fontFamily: "var(--font-mono)", color: "var(--ink-primary)" }}>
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
            <div className="meta-label">Session Net Saved</div>
            <div
              className="tabular-nums"
              style={{
                fontFamily: "var(--font-mono)",
                fontSize: 20,
                fontWeight: 700,
                color: "var(--emerald)",
              }}
            >
              +${dashboard ? dashboard.cumulative_net_saved_usd.toFixed(0) : "0"}
            </div>
            <div style={{ fontSize: 11, color: "var(--ink-faint)", marginTop: 2 }}>
              ISO/IEC 42001 audited · {dashboard?.total_audit_runs ?? dashboard?.audit_logs?.length ?? 0} runs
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

      {/* MAIN WORKSPACE */}
      <div className="app-main">
        <header className="topbar">
          <div className="topbar-title-wrap">
            <div className="topbar-kicker">
              <span className="pulse-dot" />
              <span>
                AUTONOMOUS INVENTORY SOURCING &amp; OR-TOOLS CP-SAT RECOVERY ·{" "}
                {sseConnected ? "SSE LIVE" : "POLL"}
              </span>
            </div>
            <h1 className="topbar-title">
              {activeView === "console" && `Service Bay Recovery Console · ${selectedRo}`}
              {activeView === "orchestration" && "Multi-Agent Orchestration & 20-Bay Floor"}
              {activeView === "guardrails" && "Chaos Trigger, Concurrency Race & Audit Trail"}
              {activeView === "economics" && "Dealership Economics & Network Scalability"}
            </h1>
          </div>

          <div className="topbar-actions">
            <select
              className="select-input"
              value={userRole}
              onChange={(e) => setUserRole(e.target.value)}
              aria-label="Active Persona Role"
              title="Switch persona role to test >$75 Manager Gate RBAC enforcement"
            >
              <option value="MANAGER">Role: Service Manager</option>
              <option value="ADVISOR">Role: Service Advisor</option>
            </select>

            <button
              className={`btn ${autopilotOn ? "btn-emerald" : ""}`}
              onClick={() => setAutopilotOn((v) => !v)}
              title="Stream simulated ARC DMS webhooks in real time"
            >
              <Radio size={13} />
              {autopilotOn ? "Auto-Pilot: LIVE" : "Auto-Pilot: OFF"}
            </button>

            <button className="btn" onClick={() => setCopilotOpen(true)}>
              <Bot size={14} style={{ color: "var(--accent)" }} /> Copilot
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

            <button className="btn btn-ghost" disabled={loading} onClick={handleReset} title="Reset baseline">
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
                <div className="card-eyebrow">
                  <span className="pulse-dot" />
                  LIVE DMS WEBHOOK EVENT STREAM
                </div>
                <div style={{ display: "flex", gap: 8 }}>
                  <button className="btn btn-sm" onClick={triggerAutopilotTick}>
                    <Zap size={12} /> Emit Webhook
                  </button>
                  <button className="btn btn-sm" onClick={() => setAutopilotOn((v) => !v)}>
                    {autopilotOn ? "Pause Stream" : "Resume Stream"}
                  </button>
                </div>
              </div>
              <div className="feed-list">
                {webhookFeed.map((ev, i) => (
                  <div className="feed-item" key={i}>
                    <div>
                      <span
                        className={ev.resolved ? "badge badge-emerald" : "badge badge-stone"}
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
                <span className="kpi-icon-well">
                  <Clock size={13} style={{ color: "var(--emerald)" }} />
                </span>
              </div>
              <div className="kpi-tile-val" style={{ color: resolution ? "var(--emerald)" : "var(--ink-primary)" }}>
                {resolution ? resolution.decision_latency_display : "Standby"}
              </div>
              <div className="kpi-tile-sub">Target automated SLA: &lt; 2.0s</div>
            </div>

            <div className="kpi-tile">
              <div className="kpi-tile-head">
                <span>Net Recovery (Run)</span>
                <span className="kpi-icon-well">
                  <TrendingUp size={13} style={{ color: "var(--emerald)" }} />
                </span>
              </div>
              <div
                className="kpi-tile-val"
                style={{
                  color:
                    resolution && resolution.net_saved_usd > 0
                      ? "var(--emerald)"
                      : "var(--ink-primary)",
                }}
              >
                {resolution
                  ? resolution.net_saved_usd > 0
                    ? `+$${resolution.net_saved_usd.toFixed(0)}`
                    : "$0"
                  : "$0"}
              </div>
              <div className="kpi-tile-sub">
                vs. -${resolution ? resolution.before_loss_usd.toFixed(0) : "412"} manual blockage
              </div>
            </div>

            <div className="kpi-tile">
              <div className="kpi-tile-head">
                <span>Courier Transfer ETA</span>
                <span className="kpi-icon-well">
                  <Truck size={13} style={{ color: "var(--accent)" }} />
                </span>
              </div>
              <div className="kpi-tile-val" style={{ color: "var(--accent)" }}>
                {resolution
                  ? resolution.selected_store
                    ? `${resolution.selected_store.eta_minutes}m`
                    : "N/A"
                  : "45m est."}
              </div>
              <div className="kpi-tile-sub">
                {resolution
                  ? resolution.selected_store
                    ? `${resolution.selected_store.store_code} · $${resolution.selected_store.courier_fee}`
                    : "Vendor / Human Escalation"
                  : "ST-03 ready ($18 courier)"}
              </div>
            </div>

            <div className="kpi-tile">
              <div className="kpi-tile-head">
                <span>Bay Utilization</span>
                <span className="kpi-icon-well">
                  <Wrench size={13} style={{ color: "var(--amber)" }} />
                </span>
              </div>
              <div className="kpi-tile-val">{fixedOps.bay_utilization_pct}%</div>
              <div className="kpi-tile-sub">
                Tech Efficiency {fixedOps.tech_efficiency_pct}% · CSI {fixedOps.csi_risk_score}
              </div>
            </div>
          </div>

          {activeView === "console" && (
            <ConsoleView
              resolution={resolution}
              dashboard={dashboard}
              selectedRo={selectedRo}
              loading={loading}
              smsConfirmed={smsConfirmed}
              handleAcknowledgeSms={handleAcknowledgeSms}
              customOpen={customOpen}
              setCustomOpen={setCustomOpen}
              customForm={customForm}
              setCustomForm={setCustomForm}
              runScenario={runScenario}
              handleLockDecision={handleLockDecision}
              guardrailScenarios={GUARDRAIL_SCENARIOS}
              toneBadgeClass={toneBadgeClass}
            />
          )}

          {activeView === "orchestration" && (
            <OrchestrationView
              dashboard={dashboard}
              stepMap={stepMap}
              bayFilter={bayFilter}
              setBayFilter={setBayFilter}
              filteredBays={filteredBays}
              selectedBayDetail={selectedBayDetail}
              setSelectedBayDetail={setSelectedBayDetail}
              setSelectedRo={setSelectedRo}
              setActiveView={setActiveView}
              runScenario={runScenario}
              setCustomForm={setCustomForm}
              setCustomOpen={setCustomOpen}
            />
          )}

          {activeView === "guardrails" && (
            <GuardrailsView
              loading={loading}
              raceResult={raceResult}
              runRaceTest={runRaceTest}
              runScenario={runScenario}
              activeLocks={activeLocks}
              handleLockDecision={handleLockDecision}
              dashboard={dashboard}
              guardrailScenarios={GUARDRAIL_SCENARIOS}
              toneBadgeClass={toneBadgeClass}
              formatCountdown={formatCountdown}
            />
          )}

          {activeView === "economics" && (
            <EconomicsView econ={econ} setEcon={setEcon} econOutput={econOutput} />
          )}
        </div>
      </div>

      <CopilotDrawer
        copilotOpen={copilotOpen}
        setCopilotOpen={setCopilotOpen}
        copilotMessages={copilotMessages}
        copilotInput={copilotInput}
        setCopilotInput={setCopilotInput}
        copilotLoading={copilotLoading}
        sendCopilot={sendCopilot}
        runScenario={runScenario}
        setActiveView={setActiveView}
        runRaceTest={runRaceTest}
      />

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
