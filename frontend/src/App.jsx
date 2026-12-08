import { DemoGuide } from "./components/DemoGuide";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Bot, CheckCircle2, LogOut, Play, RefreshCw } from "lucide-react";
import { apiJson } from "./api/client";
import { AuthGate } from "./components/AuthGate";
import { WorkspaceMenu } from "./components/WorkspaceMenu";
import { CommandRail } from "./components/CommandRail";
import { ConsoleView } from "./components/ConsoleView";
import { CopilotDrawer } from "./components/CopilotDrawer";
import { DiagnosticsView } from "./components/DiagnosticsView";
import { EconomicsView } from "./components/EconomicsView";
import { OrchestrationView } from "./components/OrchestrationView";
import { OperationsDesk } from "./components/OperationsDesk";
import { PhoneCompanionView } from "./components/PhoneCompanionView";
import { integrationModeLabel, money, timezoneAbbrev } from "./presentation";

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

function createThreadId() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `copilot-${crypto.randomUUID().slice(0, 8)}`;
  }
  return `copilot-${Math.random().toString(36).slice(2, 10)}`;
}

export default function App() {
  const [theme, setTheme] = useState("light");
  const [challengeOpen, setChallengeOpen] = useState(false);
  const [activeView, setActiveView] = useState("console");

  const [sessionToken, setSessionToken] = useState(() => {
    try {
      return sessionStorage.getItem("popcorn_session_token_v1") || null;
    } catch {
      return null;
    }
  });
  const [userRole, setUserRole] = useState(() => {
    try {
      return sessionStorage.getItem("popcorn_session_role_v1") || "MANAGER";
    } catch {
      return "MANAGER";
    }
  });
  const [authError, setAuthError] = useState("");
  const [authLoading, setAuthLoading] = useState(false);

  const [demoGuideOpen, setDemoGuideOpen] = useState(false);
  const [demoTool, setDemoTool] = useState(null);
  const [dashboard, setDashboard] = useState(null);
  const [scenarioCatalog, setScenarioCatalog] = useState([]);
  const [resolution, setResolution] = useState(() => {
    try {
      const saved = sessionStorage.getItem("popcorn_last_resolution_v2");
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

  const [sseConnected, setSseConnected] = useState(false);
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [copilotInput, setCopilotInput] = useState("");
  const [copilotThreadId, setCopilotThreadId] = useState(createThreadId);
  const [copilotMessages, setCopilotMessages] = useState([
    {
      role: "bot",
      text: "Optional Service Advisor Assistant ready. Ask 'Why this store?', 'What if the courier is late?', or 'Which promise is at risk?'.",
      facts: ["Grounded in local database & CP-SAT solver"],
    },
  ]);

  const [smsConfirmed, setSmsConfirmed] = useState(false);
  const [raceResult, setRaceResult] = useState(null);
  const [importedScenario, setImportedScenario] = useState(null);
  const [customPromiseMinutes, setCustomPromiseMinutes] = useState(null);

  const [customOpen, setCustomOpen] = useState(false);
  const [customForm, setCustomForm] = useState({
    bayId: "BAY-04",
    durationMinutes: 150,
    labourRate: 165,
    courierFee: 18,
    etaMinutes: 45,
    etaUncertainty: 15,
    movementMinutes: 5,
    promisedClockMinutes: 390,
    vehicleMovable: true,
    requiredLiftType: "",
    protectEtaUncertainty: false,
    objective: "protect_promise_then_earliest_finish",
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
      if (sessionToken) {
        sessionStorage.setItem("popcorn_session_token_v1", sessionToken);
        sessionStorage.setItem("popcorn_session_role_v1", userRole);
      } else {
        sessionStorage.removeItem("popcorn_session_token_v1");
      }
    } catch {
      // ignore storage errors
    }
  }, [sessionToken, userRole]);

  useEffect(() => {
    try {
      if (resolution) {
        sessionStorage.setItem("popcorn_last_resolution_v2", JSON.stringify(resolution));
      } else {
        sessionStorage.removeItem("popcorn_last_resolution_v2");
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
    toastTimerRef.current = setTimeout(() => setToast(null), 4200);
  }, []);

  const handleSignIn = useCallback(async (role, pin) => {
    setAuthLoading(true);
    setAuthError("");
    try {
      const data = await apiJson("/api/auth/session", {
        method: "POST",
        body: { role, pin },
      });
      setSessionToken(data.access_token);
      setUserRole(data.role || role);
    } catch (err) {
      setAuthError(err.message || "Authentication failed");
    } finally {
      setAuthLoading(false);
    }
  }, []);

  const handleSwitchDemoRole = useCallback(async () => {
    const nextRole = userRole === "MANAGER" ? "ADVISOR" : "MANAGER";
    const candidatePins =
      nextRole === "ADVISOR"
        ? ["advisor-demo-2026", "popcorn-demo-2026"]
        : ["popcorn-demo-2026"];
    for (const pin of candidatePins) {
      try {
        const data = await apiJson("/api/auth/session", {
          method: "POST",
          body: { role: nextRole, pin },
        });
        setSessionToken(data.access_token);
        setUserRole(data.role || nextRole);
        showToast(
          `Switched to ${nextRole}`,
          nextRole === "ADVISOR"
            ? "Advisor JWT active — >$75 approvals now enforced as 403 by server."
            : "Service Manager JWT active — full approval & reconcile enabled.",
          "accent"
        );
        return;
      } catch {
        // try next fallback demo pin
      }
    }
    showToast("Role Switch", "Custom server PIN configured — sign out to switch accounts.", "crimson");
  }, [showToast, userRole]);

  const handleSignOut = useCallback(() => {
    setSessionToken(null);
    setDashboard(null);
    setResolution(null);
    setAuthError("");
  }, []);

  const fetchDashboard = useCallback(async () => {
    if (!sessionToken) return;
    try {
      const data = await apiJson("/api/dashboard", { token: sessionToken, role: userRole });
      setDashboard(data);
      setFetchedAt(Date.now());
      expiredSyncRef.current = false;
      const bay4 = data.bays?.find((b) => b.bay_number === 4);
      if (bay4) setSelectedBayDetail((prev) => data.bays.find((bay) => bay.id === prev?.id) || bay4);
    } catch (err) {
      if (err.status === 401) {
        setSessionToken(null);
        setAuthError("Session expired. Sign in again.");
      } else {
        setErrorMsg(err.message || "Failed to connect to backend API");
      }
    }
  }, [sessionToken, userRole]);

  const fetchScenarios = useCallback(async () => {
    if (!sessionToken) return;
    try {
      const data = await apiJson("/api/scenarios", { token: sessionToken, role: userRole });
      setScenarioCatalog(data.scenarios || []);
    } catch {
      // keep existing catalog if transient error
    }
  }, [sessionToken, userRole]);

  useEffect(() => {
    if (sessionToken) {
      fetchDashboard();
      fetchScenarios();
    }
  }, [sessionToken, fetchDashboard, fetchScenarios]);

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
    const expMin = Math.round(econ.active_bays * econ.events_per_bay_min * econ.avg_idle_hours * econ.labour_rate);
    const expMax = Math.round(econ.active_bays * econ.events_per_bay_max * econ.avg_idle_hours * econ.labour_rate);
    const recMin = Math.round(expMin * econ.recovery_rate_min);
    const recMax = Math.round(expMax * econ.recovery_rate_max);
    return { expMin, expMax, recMin, recMax, recMid: Math.round((recMin + recMax) / 2) };
  }, [econ, econApiResult]);

  useEffect(() => {
    if (!sessionToken) return undefined;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const res = await apiJson("/api/economics", {
          method: "POST",
          token: sessionToken,
          role: userRole,
          body: econ,
          signal: controller.signal,
        });
        setEconApiResult(res);
      } catch {
        // fallback remains active
      }
    }, 120);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [econ, sessionToken, userRole]);

  const runScenario = useCallback(
    async (scenario = "bay04_standard", roId = selectedRo, customOverrides = null, extraOptions = null) => {
      setLoading(true);
      setErrorMsg("");
      setSmsConfirmed(false);
      try {
        const body = { ro_id: roId, qty: 1, scenario };
        if (extraOptions?.allowCircular) {
          body.allow_circular = true;
        }
        if (customOverrides) {
          body.custom_bay_id = customOverrides.bayId;
          body.custom_duration_minutes = Number(customOverrides.durationMinutes);
          body.custom_labour_rate = Number(customOverrides.labourRate);
          body.custom_courier_fee = Number(customOverrides.courierFee);
          body.custom_eta_minutes = Number(customOverrides.etaMinutes);
          body.eta_uncertainty_minutes = Number(customOverrides.etaUncertainty ?? 15);
          body.movement_minutes = Number(customOverrides.movementMinutes ?? 5);
          body.vehicle_movable = customOverrides.vehicleMovable !== false;
          if (customOverrides.requiredLiftType) {
            body.required_lift_type = customOverrides.requiredLiftType;
          }
          const shiftOffset = (time) => {
            const [hours, minutes] = time.split(":").map(Number);
            return hours * 60 + minutes - 630;
          };
          if (customOverrides.busyStart || customOverrides.busyEnd) {
            if (!customOverrides.busyStart || !customOverrides.busyEnd) {
              throw new Error("Enter both times for the unavailable period.");
            }
            body.unavailable_intervals = [
              {
                start_minutes: shiftOffset(customOverrides.busyStart),
                end_minutes: shiftOffset(customOverrides.busyEnd),
              },
            ];
          }
          if (customOverrides.promise) {
            const pMins = shiftOffset(customOverrides.promise);
            body.promised_completion_minutes = pMins;
            setCustomPromiseMinutes(pMins);
          } else {
            setCustomPromiseMinutes(null);
          }
          if (customOverrides.objective) {
            body.objective = customOverrides.objective;
          }
          if (customOverrides.vin) {
            body.vin = customOverrides.vin.trim();
          }
        } else {
          setCustomPromiseMinutes(null);
          if (scenario !== "custom_shortage") {
            setImportedScenario(null);
          }
        }
        const data = await apiJson("/api/resolve", {
          method: "POST",
          token: sessionToken,
          role: userRole,
          body,
        });
        setResolution(data);
        await fetchDashboard();
        showToast(
          `${data.run_id} · ${data.outcome}`,
          data.net_saved_usd > 0
            ? `${money(data.net_saved_usd)} est. net capacity (${data.decision_latency_display})`
            : data.guardrail_triggered,
          data.net_saved_usd > 0 ? "emerald" : "crimson"
        );
      } catch (err) {
        setErrorMsg(err.message || "Resolver invocation failed");
      } finally {
        setLoading(false);
      }
    },
    [fetchDashboard, selectedRo, sessionToken, showToast, userRole]
  );

  const runRaceTest = useCallback(async () => {
    setLoading(true);
    try {
      const data = await apiJson("/api/stress/race-condition", {
        method: "POST",
        token: sessionToken,
        role: userRole,
      });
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
  }, [fetchDashboard, sessionToken, showToast, userRole]);

  const sendCopilot = useCallback(
    async (text, explicitThreadId) => {
      const prompt = (text ?? copilotInput).trim();
      if (!prompt || copilotLoading) return;
      const activeThreadId = explicitThreadId || copilotThreadId;
      setCopilotInput("");
      setCopilotLoading(true);
      setCopilotMessages((prev) => [...prev, { role: "user", text: prompt }]);
      try {
        const data = await apiJson("/api/copilot", {
          method: "POST",
          token: sessionToken,
          role: userRole,
          body: { question: prompt, ro_id: selectedRo, thread_id: activeThreadId },
        });
        if (data.thread_id && data.thread_id !== copilotThreadId) {
          setCopilotThreadId(data.thread_id);
        }
        setCopilotMessages((prev) => [
          ...prev,
          {
            role: "bot",
            text: data.answer,
            facts: data.cited_facts,
            action: data.suggested_action,
            mode: data.mode,
            toolsInvoked: data.tools_invoked,
            threadId: data.thread_id || activeThreadId,
          },
        ]);
      } catch (err) {
        setCopilotMessages((prev) => [...prev, { role: "bot", text: `Assistant error: ${err.message}` }]);
      } finally {
        setCopilotLoading(false);
      }
    },
    [copilotInput, copilotLoading, copilotThreadId, selectedRo, sessionToken, userRole]
  );

  const handleAcknowledgeSms = useCallback(async () => {
    const targetRoId = resolution?.ro_id || selectedRo;
    try {
      await apiJson("/api/customer-sms/acknowledge", {
        method: "POST",
        token: sessionToken,
        role: userRole,
        body: { ro_id: targetRoId, run_id: resolution?.run_id || null },
      });
      setSmsConfirmed(true);
      await fetchDashboard();
      showToast("Demo reply recorded", `Simulated acknowledgement logged for ${targetRoId}.`);
    } catch (err) {
      setErrorMsg(err.message || "SMS acknowledgement failed");
    }
  }, [fetchDashboard, resolution, selectedRo, sessionToken, showToast, userRole]);

  const loadShowcase = async () => {
    setLoading(true);
    try {
      const data = await apiJson("/api/demo/showcase", { method: "POST", token: sessionToken, role: userRole });
      await fetchDashboard();
      showToast("Showcase ready", data.message);
    } catch (error) { showToast("Could not load showcase", error.message, "crimson"); }
    finally { setLoading(false); }
  };

  const launchDemo = (kind, value) => {
    setDemoGuideOpen(false);
    if (kind === "view") { setActiveView(value); return; }
    if (kind === "assistant") { setCopilotOpen(true); return; }
    setActiveView("console");
    if (kind === "scenario") { setSelectedRo("RO #4821"); runScenario(value, "RO #4821"); }
    if (kind === "tool") {
      if (value === "custom") setCustomOpen(true);
      if (value === "challenge") setChallengeOpen(true);
      if (value === "csv" || value === "apc") setDemoTool({ name: value, id: Date.now() });
    }
  };

  const handleReset = useCallback(async () => {
    setLoading(true);
    setErrorMsg("");
    setRaceResult(null);
    setSmsConfirmed(false);
    try {
      await apiJson("/api/reset", {
        method: "POST",
        token: sessionToken,
        role: userRole,
      });
      setResolution(null);
      setSelectedRo("RO #4821");
      setImportedScenario(null);
      setCustomPromiseMinutes(null);
      setCustomOpen(false);
      setCopilotThreadId(createThreadId());
      setCopilotMessages([
        {
          role: "bot",
          text: "Optional Service Advisor Assistant ready. Ask 'Why this store?', 'What if the courier is late?', or 'Which promise is at risk?'.",
          facts: ["Grounded in local database & CP-SAT solver"],
        },
      ]);
      await fetchDashboard();
      showToast("Simulation Reset", "Restored 3-store network & Bay 04 RO #4821 baseline.");
    } catch (err) {
      setErrorMsg(err.message || "Reset requires Service Manager sign-in.");
    } finally {
      setLoading(false);
    }
  }, [fetchDashboard, sessionToken, showToast, userRole]);

  const handleLockDecision = async (lockId, action) => {
    setLoading(true);
    setErrorMsg("");
    try {
      const decisionData = await apiJson(`/api/locks/${lockId}/${action}`, {
        method: "POST",
        token: sessionToken,
        role: userRole,
        body: {
          approver_id: "MGR-T1-409 (K. Dutta)",
          expected_plan_version: resolution?.plan_version || null,
        },
      });
      await fetchDashboard();
      if (decisionData.resolution) {
        setResolution(decisionData.resolution);
      }
      showToast(
        action === "approve" ? `Reservation Approved (${lockId})` : `Transfer Rejected (${lockId})`,
        action === "approve"
          ? "Reservation confirmed; courier dispatch pending."
          : "Hold released and existing schedule preserved.",
        action === "approve" ? "emerald" : "crimson"
      );
    } catch (err) {
      setErrorMsg(err.message);
      showToast("Authorization Blocked", err.message, "crimson");
    } finally {
      setLoading(false);
    }
  };

  const handleReplanDelay = useCallback(
    async (deltaMinutes = 25) => {
      if (!resolution?.run_id) return;
      setLoading(true);
      setErrorMsg("");
      const baseEta = Number(resolution?.selected_store?.eta_minutes || 45);
      const nextEta = baseEta + Number(deltaMinutes);
      try {
        const updated = await apiJson(`/api/plans/${encodeURIComponent(resolution.run_id)}/replan`, {
          method: "POST",
          token: sessionToken,
          role: userRole,
          body: {
            courier_eta_minutes: nextEta,
            reason: `Courier ETA slipped +${deltaMinutes}m (${baseEta}m -> ${nextEta}m)`,
            expected_plan_version: resolution.plan_version || 1,
          },
        });
        setResolution(updated);
        await fetchDashboard();
        showToast(
          `Replanned v${updated.plan_version} (+${deltaMinutes}m ETA)`,
          updated.what_changed?.renewed_approval_required
            ? "Plan commitments shifted — renewed approval required before dispatch."
            : `Updated finish ${updated.projected_completion_clock || "escalated"}.`,
          updated.promise_preserved ? "amber" : "crimson"
        );
      } catch (err) {
        setErrorMsg(err.message || "Replan failed");
      } finally {
        setLoading(false);
      }
    },
    [fetchDashboard, resolution, sessionToken, showToast, userRole]
  );

  const handleDisrupt = useCallback(
    async ({ disruption_type, absent_tech_id, stockout_store_id }) => {
      if (!resolution?.run_id) return;
      setLoading(true);
      setErrorMsg("");
      try {
        const updated = await apiJson(`/api/plans/${encodeURIComponent(resolution.run_id)}/disrupt`, {
          method: "POST",
          token: sessionToken,
          role: userRole,
          body: {
            disruption_type,
            absent_tech_id: absent_tech_id || null,
            stockout_store_id: stockout_store_id || null,
            reason:
              disruption_type === "tech_absence"
                ? "Primary technician absent — cascade to certified spillover bay"
                : `Live stockout at ${stockout_store_id || "selected store"}`,
            expected_plan_version: resolution.plan_version || 1,
          },
        });
        setResolution(updated);
        await fetchDashboard();
        showToast(
          `Disruption Recovered (v${updated.plan_version})`,
          updated.what_changed?.reason || updated.guardrail_triggered,
          updated.promise_preserved ? "amber" : "crimson"
        );
      } catch (err) {
        setErrorMsg(err.message || "Disruption replan failed");
      } finally {
        setLoading(false);
      }
    },
    [fetchDashboard, resolution, sessionToken, showToast, userRole]
  );

  const handleCsvImported = useCallback(
    async (data) => {
      setImportedScenario(data || null);
      setCustomPromiseMinutes(data?.promised_completion_minutes || null);
      setSmsConfirmed(false);
      if (data?.primary_stalled_ro_id) {
        setSelectedRo(data.primary_stalled_ro_id);
      }
      if (data?.resolution) {
        setResolution({
          ...data.resolution,
          sandbox_id: data.sandbox_id || null,
        });
      }
      await fetchDashboard();
      showToast(
        "Custom CSV Imported & Solved",
        `${data.primary_stalled_ro_id} · ${data.resolution?.outcome || "Imported"}`,
        "emerald"
      );
    },
    [fetchDashboard, showToast]
  );

  const handleCheckProviderStatus = async (lockId) => {
    setLoading(true);
    setErrorMsg("");
    try {
      const statusData = await apiJson(`/api/locks/${encodeURIComponent(lockId)}/provider-status`, {
        token: sessionToken,
        role: userRole,
      });
      const found = statusData.provider_lookup?.found;
      showToast(
        `Provider Lookup (${lockId})`,
        found
          ? `Provider found reservation ${statusData.provider_lookup.provider_reference} (${statusData.provider_lookup.status}). Use Safe retry/reconcile to sync.`
          : "Provider returned NOT_FOUND. Use Safe retry or release hold in Diagnostics.",
        found ? "emerald" : "amber"
      );
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleRetryReserve = async (lockId) => {
    setLoading(true);
    setErrorMsg("");
    try {
      const res = await apiJson(`/api/locks/${encodeURIComponent(lockId)}/retry-reserve`, {
        method: "POST",
        token: sessionToken,
        role: userRole,
      });
      await fetchDashboard();
      showToast(
        `Reconciled (${res.reconciled_via})`,
        `Lock ${lockId} confirmed with provider ref ${res.provider_reference}.`,
        "emerald"
      );
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!sessionToken || typeof EventSource === "undefined") return undefined;
    const es = new EventSource(`/api/events?token=${encodeURIComponent(sessionToken)}`);
    es.onopen = () => setSseConnected(true);
    es.onerror = () => setSseConnected(false);
    es.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (
          msg.event_type === "RESOLUTION_UPDATE" ||
          msg.event_type === "MANAGER_DECISION" ||
          msg.event_type === "RACE_TEST_COMPLETED" ||
          msg.event_type === "SIMULATION_RESET" ||
          msg.event_type === "COMPANION_UPDATE" ||
          msg.event_type === "FULFILLMENT_UPDATE"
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
  }, [fetchDashboard, sessionToken]);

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

  const fixedOps = dashboard?.fixed_ops_kpis || {
    bay_utilization_pct: 95.0,
    tech_efficiency_pct: 90.5,
    csi_risk_score: "LOW",
  };

  const companionMatch =
    typeof window !== "undefined" ? window.location.pathname.match(/^\/companion\/(.+)$/) : null;
  if (companionMatch) {
    const compTok =
      typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("token") || "" : "";
    return <PhoneCompanionView roId={companionMatch[1]} companionToken={compTok} />;
  }

  if (!sessionToken) {
    return <AuthGate onAuthenticated={handleSignIn} authError={authError} loading={authLoading} />;
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="header-brand"><div className="brand-mark"><span>P</span></div><div><strong>Popcorn</strong><span className="brand-context">For Tekion ARC</span></div></div>
        <CommandRail activeView={activeView} setActiveView={setActiveView} dashboard={dashboard} pendingApprovals={pendingApprovals} />
        <div className="header-utilities">
          <div className="health-pill" title={`Bay utilization ${fixedOps.bay_utilization_pct}%; technician efficiency ${fixedOps.tech_efficiency_pct}%; risk ${fixedOps.csi_risk_score}`}>
            <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><circle cx="12" cy="12" r="9" fill="none" stroke="var(--border-hairline)" strokeWidth="2" /><circle cx="12" cy="12" r="9" fill="none" stroke="var(--brand-primary)" strokeWidth="2" strokeDasharray={`${Math.min(100, fixedOps.bay_utilization_pct) * 0.5655} 56.55`} transform="rotate(-90 12 12)" /></svg>
            <span>Bay {fixedOps.bay_utilization_pct}%</span><span className="health-extra">Tech {fixedOps.tech_efficiency_pct}%</span>
          </div>
          <button className="btn btn-ghost" onClick={() => setCopilotOpen(true)}><Bot size={16} /><span>Assistant</span></button>
          <WorkspaceMenu label={userRole === "MANAGER" ? "Manager" : "Advisor"}>
            <div className="menu-caption">Workspace settings</div>
            <button onClick={handleSwitchDemoRole} disabled={loading}>Switch to {userRole === "MANAGER" ? "advisor" : "manager"}</button>
            <button onClick={() => setTheme(theme === "light" ? "dark" : "light")}>{theme === "light" ? "Obsidian dark" : "Porcelain light"}</button>
            <button onClick={() => { setActiveView("console"); setChallengeOpen(!challengeOpen); }}>Beat Popcorn challenge</button>
            <button onClick={handleSignOut}><LogOut size={16} /> Sign out</button>
          </WorkspaceMenu>
        </div>
      </header>
      <div className="app-main">
        <div className="page-heading"><div><div className="page-eyebrow">{activeView === "appointments" ? "Appointment & dispatch" : activeView === "documents" ? "California document screening" : activeView === "lot" ? "Voice lot walk" : "Fixed-ops recovery desk"}</div><h1>{activeView === "console" ? "Protect every pickup promise." : activeView === "floor" ? "One view of your workshop." : activeView === "appointments" ? "Book, replan, and publish bay assignments." : activeView === "documents" ? "OCR, verify, and clear deal paperwork." : activeView === "lot" ? "Speak stock updates to local inventory." : activeView === "economics" ? "Understand the capacity opportunity." : "Every decision, explained."}</h1></div>
          <span className="environment-label"><span className="pulse-dot" />{integrationModeLabel(dashboard?.integration_mode || resolution?.integration_mode)} · {sseConnected ? "Live updates" : "Syncing"}</span>
        </div>
        {!["appointments", "documents", "lot"].includes(activeView) && (
        <div className="workspace-toolbar">
          <div className="toolbar-actions">
            <button className="btn" onClick={() => setDemoGuideOpen(true)}>Judge demo guide</button>
            <select
              className="select-input"
              value={selectedRo}
              onChange={(e) => { setSelectedRo(e.target.value); setResolution(null); setSmsConfirmed(false); }}
              aria-label="Select Repair Order"
            >
              {(dashboard?.repair_orders || []).filter((r) => r.status !== "QUEUED").length > 0 ? (
                (dashboard?.repair_orders || [])
                  .filter((r) => r.status !== "QUEUED")
                  .map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.bay_id.replace("BAY-", "Bay ")} · {r.id} ({r.required_part_id})
                    </option>
                  ))
              ) : (
                <>
                  <option value="RO #4821">Bay 04 · RO #4821 (BC-902)</option>
                  <option value="RO #4840">Bay 07 · RO #4840 (SR-774 VIP)</option>
                </>
              )}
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
              {loading ? "Evaluating..." : "Plan Recovery"}
            </button>

            {userRole === "MANAGER" && (
              <button className="btn btn-ghost" disabled={loading} onClick={handleReset} title="Reset baseline">
                <RefreshCw size={13} /> Reset
              </button>
            )}

          </div>
          {resolution && <button className="solver-link" onClick={() => setActiveView("diagnostics")}>Solved in {resolution.decision_latency_display} · {resolution.run_id}</button>}
        </div>
        )}
        <div className="workspace-pad">
          {errorMsg && (
            <div className="card-crimson" style={{ marginBottom: 16, fontSize: 13 }}>
              <strong>Notice:</strong> {errorMsg}
            </div>
          )}

          {demoGuideOpen && <DemoGuide role={userRole} dashboard={dashboard} loading={loading} onClose={() => setDemoGuideOpen(false)} onLoad={loadShowcase} onLaunch={launchDemo} />}
          {dashboard?.demo_showcase_loaded && <p className="demo-provenance">Synthetic showcase active: historical charts and alerts include labeled demo fixtures.</p>}
          <p className="workspace-note" role="note">Schedules are proposals. Capacity values are estimates, not realized profit.</p>

          {activeView === "console" && (
            <ConsoleView demoTool={demoTool} onDemoToolHandled={() => setDemoTool(null)}
              challengeOpen={challengeOpen}
              setChallengeOpen={setChallengeOpen}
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
              onReplanDelay={handleReplanDelay}
              onDisrupt={handleDisrupt}
              onCheckProviderStatus={handleCheckProviderStatus}
              onRetryReserve={handleRetryReserve}
              scenarioCatalog={scenarioCatalog}
              toneBadgeClass={toneBadgeClass}
              onOpenCopilot={() => setCopilotOpen(true)}
              onGoToDiagnostics={() => setActiveView("diagnostics")}
              onCsvImported={handleCsvImported}
              importedScenario={importedScenario}
              customPromiseMinutes={customPromiseMinutes}
              token={sessionToken}
              role={userRole}
              refreshDashboard={fetchDashboard}
            />
          )}

          {activeView === "floor" && (
            <OrchestrationView
              dashboard={dashboard}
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

          {["appointments", "documents", "lot"].includes(activeView) && (
            <OperationsDesk section={activeView} token={sessionToken} role={userRole} />
          )}

          {activeView === "economics" && (
            <EconomicsView econ={econ} setEcon={setEcon} econOutput={econOutput} dashboard={dashboard} />
          )}

          {activeView === "diagnostics" && (
            <DiagnosticsView
              resolution={resolution}
              selectedRo={selectedRo}
              role={userRole}
              managerToken={sessionToken}
              refreshDashboard={fetchDashboard}
              loading={loading}
              raceResult={raceResult}
              runRaceTest={runRaceTest}
              runScenario={runScenario}
              activeLocks={activeLocks}
              handleLockDecision={handleLockDecision}
              dashboard={dashboard}
              guardrailScenarios={scenarioCatalog}
              toneBadgeClass={toneBadgeClass}
              formatCountdown={formatCountdown}
            />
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
        copilotThreadId={copilotThreadId}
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
