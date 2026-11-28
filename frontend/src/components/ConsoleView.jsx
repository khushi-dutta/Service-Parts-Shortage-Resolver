import React, { useMemo } from "react";
import {
  MessageSquare,
  Network,
  Play,
  Sliders,
  Zap,
} from "lucide-react";
import { NetRecoveryWaterfallChart, SourcingTradeoffChart } from "./Charts";

function parseTimeToMins(hhmm) {
  const [h, m] = (hhmm || "").split(":").map(Number);
  if (Number.isNaN(h) || Number.isNaN(m)) return null;
  return h * 60 + m;
}

function formatMins(mins) {
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

function segmentTone(state) {
  if (!state) return "seg-stone";
  if (state.includes("BACKFILL") || state === "COMPLETED" || state === "RESUMED") return "seg-emerald";
  if (state.includes("SPILLOVER") || state.includes("VIP") || state.includes("PRIORITY")) return "seg-accent";
  if (state.includes("SLA_LOCKED") || state.includes("WAIT") || state.includes("PENDING")) return "seg-amber";
  if (state.includes("HOLD") || state.includes("STALLED")) return "seg-crimson";
  return "seg-stone";
}

function shortSegLabel(row) {
  if (row.state === "PARKED" || row.state === "PARKED_WAIT") return "PARK";
  if (row.state === "BACKFILL_RUN") return row.ro_id.replace("RO ", "");
  if (row.state === "SPILLOVER_BAY") return `${row.ro_id.replace("RO ", "")} SPILL`;
  if (row.state === "SLA_LOCKED") return "SLA LOCK";
  if (row.state === "PRIORITY_ACTIVE") return `${row.ro_id} PRIORITY`;
  if (row.state === "PENDING_MANAGER") return "PAUSED · >$75 MGR GATE";
  if (row.state === "COMPLETED" || row.state === "RESUMED") return `${row.ro_id} DONE`;
  if (row.state === "PRESERVED_HOLD" || row.state === "BACKORDER_HOLD") return "PRESERVED / HOLD";
  return row.ro_id;
}

export function ConsoleView({
  resolution,
  dashboard,
  selectedRo,
  loading,
  smsConfirmed,
  handleAcknowledgeSms,
  customOpen,
  setCustomOpen,
  customForm,
  setCustomForm,
  runScenario,
  handleLockDecision,
  guardrailScenarios,
  toneBadgeClass,
}) {
  const isStandby = !resolution;
  const isHold = resolution?.requires_manager_approval;
  const isCritical = resolution && resolution.net_saved_usd === 0 && !isHold;

  const activeRoObj = useMemo(
    () => (dashboard?.repair_orders || []).find((r) => r.id === (resolution?.ro_id || selectedRo)),
    [dashboard, resolution, selectedRo]
  );

  const activePart = resolution?.part_id || activeRoObj?.required_part_id || "BC-902";
  const activeBayId = resolution?.bay_id || activeRoObj?.bay_id || "BAY-04";

  const storeStats = useMemo(() => {
    const stores = dashboard?.stores || [];
    const inv = dashboard?.inventory || [];
    const getStore = (id) => {
      const s = stores.find((st) => st.id === id);
      const item = inv.find((i) => i.store_id === id && i.part_id === activePart);
      return {
        id,
        name: s?.name || (id === "STORE-03" ? "Sister Store #3" : "Sister Store #2"),
        distance: s?.distance_miles ?? (id === "STORE-03" ? 6.2 : 11.8),
        fee: s?.courier_fee ?? (id === "STORE-03" ? 18 : 29),
        eta: s?.eta_minutes ?? (id === "STORE-03" ? 45 : 65),
        avail: item ? item.available_qty : 0,
      };
    };
    const s1Inv = inv.find((i) => i.store_id === "STORE-01" && i.part_id === activePart);
    const s3 = getStore("STORE-03");
    const s2 = getStore("STORE-02");
    if (resolution?.selected_store?.store_id === "STORE-03") {
      s3.fee = resolution.selected_store.courier_fee;
      s3.eta = resolution.selected_store.eta_minutes;
      s3.avail = resolution.selected_store.live_avail;
    } else if (resolution?.selected_store?.store_id === "STORE-02") {
      s2.fee = resolution.selected_store.courier_fee;
      s2.eta = resolution.selected_store.eta_minutes;
      s2.avail = resolution.selected_store.live_avail;
    }
    return {
      localAvail: s1Inv ? s1Inv.available_qty : 0,
      s3,
      s2,
    };
  }, [dashboard, activePart, resolution]);

  const ganttData = useMemo(() => {
    const rows = resolution?.schedule_after || [];
    const parsed = rows
      .map((row) => {
        const parts = (row.slot || "").split(/[–-]/);
        const start = parseTimeToMins(parts[0]?.trim());
        const end = parseTimeToMins(parts[1]?.trim());
        return { row, start, end };
      })
      .filter((x) => x.start !== null && x.end !== null && x.end > x.start);

    if (parsed.length === 0) {
      return {
        ticks: ["10:30", "11:15", "12:00", "13:00", "14:00"],
        afterSegments: [],
      };
    }

    const minStart = Math.min(...parsed.map((p) => p.start));
    const maxEnd = Math.max(...parsed.map((p) => p.end));
    const span = Math.max(60, maxEnd - minStart);
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((r) => formatMins(Math.round(minStart + r * span)));

    const afterSegments = parsed.map((p) => {
      const dur = p.end - p.start;
      return {
        label: shortSegLabel(p.row),
        title: `${p.row.slot} · ${p.row.ro_id}: ${p.row.detail}`,
        pct: Math.max(6, (dur / span) * 100),
        cls: segmentTone(p.row.state),
      };
    });

    return { ticks, afterSegments };
  }, [resolution]);

  const baselineExposure = activeRoObj
    ? Math.round((activeRoObj.duration_minutes / 60) * activeRoObj.labour_rate)
    : 412;

  return (
    <>
      {/* Executive Decision Summary Banner */}
      <div
        className={`action-banner ${
          isStandby ? "banner-critical" : isHold ? "banner-hold" : isCritical ? "banner-critical" : ""
        }`}
      >
        <div>
          <div
            style={{
              fontFamily: "var(--font-mono)",
              fontSize: 11,
              color: isStandby
                ? "var(--crimson)"
                : isHold
                ? "var(--amber)"
                : isCritical
                ? "var(--crimson)"
                : "var(--emerald)",
              fontWeight: 600,
              marginBottom: 5,
              letterSpacing: "0.03em",
            }}
          >
            {activeBayId} &nbsp;·&nbsp; SHORTAGE: {activePart} ({storeStats.localAvail} LOCAL) &nbsp;·&nbsp;{" "}
            {resolution?.outcome || "STALLED_AWAITING_RECOVERY"}
          </div>
          <div style={{ fontSize: 14, lineHeight: 1.5, color: "var(--ink-primary)" }}>
            {isStandby ? (
              <>
                <strong>{selectedRo}</strong> ({activeRoObj?.vehicle || "2024 Audi Q7 · 3.0T"}) is stalled
                on <strong>{activeBayId}</strong>.{" "}
                <strong>{storeStats.s3.name}</strong> holds {storeStats.s3.avail} live unit(s) (
                {storeStats.s3.distance} mi · ${storeStats.s3.fee} · {storeStats.s3.eta}m ETA).
              </>
            ) : resolution?.selected_store ? (
              <>
                Reserve <strong>{resolution.part_id}</strong> from{" "}
                <strong>{resolution.selected_store.store_name}</strong> (
                {resolution.selected_store.distance_miles} mi · $
                {resolution.selected_store.courier_fee} ·{" "}
                {resolution.selected_store.eta_minutes}m ETA) —{" "}
                <strong
                  style={{
                    color: isHold ? "var(--amber)" : "var(--emerald)",
                  }}
                >
                  {isHold
                    ? "HOLD: MANAGER APPROVAL REQUIRED"
                    : resolution.approver_id || "MANAGER APPROVED"}
                </strong>
              </>
            ) : (
              <span>{resolution?.rationale}</span>
            )}
          </div>

          {isStandby && (
            <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
              <button
                className="btn btn-primary btn-sm"
                disabled={loading}
                onClick={() =>
                  runScenario(
                    selectedRo === "RO #4840" ? "safety_critical_vip" : "bay04_standard",
                    selectedRo
                  )
                }
              >
                <Play size={12} /> Run Autonomous Recovery ({selectedRo})
              </button>
            </div>
          )}

          {isHold && resolution?.lock_id && (
            <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
              <button
                className="btn btn-primary btn-sm"
                disabled={loading}
                onClick={() => handleLockDecision(resolution.lock_id, "approve")}
              >
                Approve Dispatch (${resolution.courier_cost_usd})
              </button>
              <button
                className="btn btn-danger btn-sm"
                disabled={loading}
                onClick={() => handleLockDecision(resolution.lock_id, "reject")}
              >
                Reject &amp; Hold
              </button>
            </div>
          )}
        </div>

        <div className="banner-metric-cell">
          <div className="meta-label">Sister Stock</div>
          <div className="meta-val">
            {resolution?.selected_store
              ? `${resolution.part_id} · ${resolution.selected_store.live_avail} avail`
              : `${activePart} · ${storeStats.s3.avail + storeStats.s2.avail} network`}
          </div>
        </div>

        <div className="banner-metric-cell">
          <div className="meta-label">Transfer / ETA</div>
          <div className="meta-val">
            {resolution?.selected_store
              ? `$${resolution.selected_store.courier_fee} · ${resolution.selected_store.eta_minutes} min`
              : isStandby
              ? `$${storeStats.s3.fee} · ${storeStats.s3.eta} min est.`
              : "Fallback"}
          </div>
        </div>

        <div className="banner-metric-cell">
          <div className="meta-label">Same-Day SLA</div>
          <div
            className="meta-val"
            style={{
              color:
                resolution && resolution.net_saved_usd > 0
                  ? "var(--emerald)"
                  : isStandby
                  ? "var(--amber)"
                  : "var(--crimson)",
            }}
          >
            {resolution && resolution.net_saved_usd > 0
              ? "Preserved"
              : isStandby
              ? "At Risk"
              : "Escalated"}
          </div>
        </div>
      </div>

      {/* Primary Visual Analytics Row: Recovery Waterfall + Store Cost vs Gate */}
      <div className="split-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-eyebrow">FIXED-OPS MARGIN WATERFALL</div>
              <div className="card-subtitle">
                Idle lift exposure vs. courier &amp; swap deductions
              </div>
            </div>
            <span
              className={
                resolution?.net_saved_usd > 0 ? "badge badge-emerald" : "badge badge-crimson"
              }
            >
              {isStandby
                ? `-$${baselineExposure} Exposure`
                : `Net ${resolution?.net_saved_usd > 0 ? `+$${resolution.net_saved_usd.toFixed(0)}` : "$0"}`}
            </span>
          </div>
          <NetRecoveryWaterfallChart
            resolution={
              resolution || {
                before_loss_usd: baselineExposure,
                gross_recovered_usd: 0,
                courier_cost_usd: 0,
                swap_buffer_usd: 0,
                net_saved_usd: 0,
              }
            }
          />
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-eyebrow">SISTER-STORE COST VS. $75 APPROVAL GATE</div>
              <div className="card-subtitle">
                Live inventory ranked by courier fee and transit ETA
              </div>
            </div>
            <span className="badge badge-accent">3-Store Ranker</span>
          </div>
          <SourcingTradeoffChart resolution={resolution} dashboard={dashboard} activePart={activePart} />
        </div>
      </div>

      {/* Visual Gantt + Customer Digital SMS Card */}
      <div className="split-12">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-eyebrow">DETERMINISTIC SCHEDULE TIMELINE (BEFORE VS. AFTER)</div>
              <div className="card-subtitle">
                Idle lift blockage under manual DMS vs. deterministic bay recovery.
              </div>
            </div>
            <span className={resolution?.net_saved_usd > 0 ? "badge badge-emerald" : "badge badge-stone"}>
              {resolution
                ? `$${resolution.gross_recovered_usd.toFixed(0)} − $${resolution.courier_cost_usd.toFixed(0)} − $${resolution.swap_buffer_usd.toFixed(0)} = ${resolution.net_saved_usd > 0 ? `+$${resolution.net_saved_usd.toFixed(0)}` : "$0"}`
                : `Exposure: -$${baselineExposure}`}
            </span>
          </div>

          <div className="gantt-wrap">
            <div className="gantt-axis">
              <span>TIMELINE</span>
              {ganttData.ticks.map((t, idx) => (
                <span key={idx}>{t}</span>
              ))}
            </div>

            <div className="gantt-row">
              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--crimson)" }}>
                Manual DMS
                <div style={{ fontSize: 10.5, fontWeight: 400, color: "var(--ink-faint)" }}>
                  -${resolution?.before_loss_usd?.toFixed(0) ?? baselineExposure} lost
                </div>
              </div>
              <div className="gantt-track">
                <div
                  className="gantt-seg seg-crimson"
                  style={{ width: "76%" }}
                  title="Technician & bay idle waiting on manual phone sourcing"
                >
                  {resolution?.ro_id || selectedRo} STALLED ON LIFT (IDLE BAY)
                </div>
                <div className="gantt-seg seg-stone" style={{ width: "24%" }}>
                  DELAYED
                </div>
              </div>
            </div>

            <div className="gantt-row">
              <div
                style={{
                  fontSize: 12,
                  fontWeight: 600,
                  color: resolution?.net_saved_usd > 0 ? "var(--emerald)" : "var(--amber)",
                }}
              >
                Resolver AI
                <div style={{ fontSize: 10.5, fontWeight: 400, color: "var(--ink-faint)" }}>
                  {isStandby
                    ? "Standby"
                    : resolution?.net_saved_usd > 0
                    ? `+$${resolution.net_saved_usd.toFixed(0)} saved`
                    : "Schedule preserved"}
                </div>
              </div>
              <div className="gantt-track">
                {isStandby ? (
                  <div className="gantt-seg seg-stone" style={{ width: "100%" }}>
                    STANDBY · CLICK RUN RESOLVER TO COMPUTE RECOVERY SCHEDULE
                  </div>
                ) : resolution?.net_saved_usd > 0 && ganttData.afterSegments.length > 0 ? (
                  ganttData.afterSegments.map((seg, idx) => (
                    <div
                      key={idx}
                      className={`gantt-seg ${seg.cls}`}
                      style={{ width: `${seg.pct}%` }}
                      title={seg.title}
                    >
                      {seg.label}
                    </div>
                  ))
                ) : (
                  <div className="gantt-seg seg-amber" style={{ width: "100%" }}>
                    SAFE EXCEPTION PATH · EXISTING SCHEDULE PRESERVED
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Customer SMS & Digital Approval Preview */}
        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">
              <MessageSquare size={13} />
              CUSTOMER SMS &amp; PICKUP PROMISE
            </div>
            <span className="badge badge-emerald">
              {smsConfirmed ? "CUSTOMER CONFIRMED" : resolution?.customer_sms?.status || "STANDBY"}
            </span>
          </div>
          <div style={{ fontSize: 12, color: "var(--ink-muted)", marginBottom: 8 }}>
            To:{" "}
            <strong>
              {resolution?.customer_sms?.recipient ||
                `${activeRoObj?.customer_name || "E. Mercer"} · ${activeRoObj?.vehicle || "2024 Audi Q7"}`}
            </strong>
          </div>
          <div className="sms-bubble">
            {resolution?.customer_sms?.message ||
              `Ready to draft proactive customer SMS once ${selectedRo} sourcing & schedule recovery executes.`}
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
            <span className="badge badge-stone">
              {resolution?.customer_sms?.pickup_promise || "Same Day · 5:00 PM Target"}
            </span>
            <button
              className={`btn btn-sm ${smsConfirmed ? "" : "btn-primary"}`}
              disabled={!resolution || smsConfirmed || loading}
              onClick={handleAcknowledgeSms}
            >
              {smsConfirmed
                ? "Customer Acknowledged ✓"
                : resolution?.customer_sms?.cta_label || "Simulate Customer Reply"}
            </button>
          </div>
        </div>
      </div>

      {/* Chaos Trigger & Custom Shortage Lab */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-header">
          <div>
            <div className="card-eyebrow">SCENARIO SIMULATOR &amp; CUSTOM SHORTAGE LAB</div>
            <div className="card-subtitle">
              Test operational edge cases or inject custom bay, labour rate, and courier parameters.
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
              <span className="badge badge-stone">{resolution.guardrail_triggered}</span>
            )}
          </div>
        </div>

        {customOpen && (
          <div className="custom-lab-grid">
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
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
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              Duration (min)
              <input
                className="input-text"
                type="number"
                min={30}
                max={480}
                style={{ marginTop: 4 }}
                value={customForm.durationMinutes}
                onChange={(e) => setCustomForm({ ...customForm, durationMinutes: e.target.value })}
              />
            </label>
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              Labour ($/h)
              <input
                className="input-text"
                type="number"
                min={50}
                max={400}
                style={{ marginTop: 4 }}
                value={customForm.labourRate}
                onChange={(e) => setCustomForm({ ...customForm, labourRate: e.target.value })}
              />
            </label>
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              Courier ($)
              <input
                className="input-text"
                type="number"
                min={0}
                max={250}
                style={{ marginTop: 4 }}
                value={customForm.courierFee}
                onChange={(e) => setCustomForm({ ...customForm, courierFee: e.target.value })}
              />
            </label>
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              ETA (min)
              <input
                className="input-text"
                type="number"
                min={15}
                max={180}
                style={{ marginTop: 4 }}
                value={customForm.etaMinutes}
                onChange={(e) => setCustomForm({ ...customForm, etaMinutes: e.target.value })}
              />
            </label>
            <button
              className="btn btn-primary"
              disabled={loading}
              onClick={() => runScenario("custom_shortage", selectedRo, customForm)}
            >
              <Play size={13} /> Solve Custom
            </button>
          </div>
        )}

        <div className="chaos-grid">
          {guardrailScenarios.map((g) => (
            <button
              key={g.scenario}
              className={`chaos-chip ${resolution?.scenario === g.scenario ? "selected" : ""}`}
              disabled={loading}
              onClick={() => runScenario(g.scenario, g.roId)}
            >
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  marginBottom: 5,
                }}
              >
                <span className={toneBadgeClass(g.tone)}>{g.badge}</span>
                <Zap size={12} style={{ color: "var(--ink-faint)" }} />
              </div>
              <div style={{ fontWeight: 600, fontSize: 12.5 }}>{g.label}</div>
              <div style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 2 }}>{g.short}</div>
            </button>
          ))}
        </div>
      </div>

      {/* Multi-Store Topology + Revised Slots & LangGraph Execution Trace */}
      <div className="split-12">
        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">
              <Network size={13} />
              SOURCING TOPOLOGY &amp; REVISED SLOTS
            </div>
            <span className="badge badge-stone">Live Graph Route</span>
          </div>

          <div className="chart-surface" style={{ marginBottom: 14 }}>
            <svg viewBox="0 0 640 155" style={{ width: "100%", height: "auto", display: "block" }}>
              <line
                x1="174"
                y1="78"
                x2="258"
                y2="35"
                stroke={
                  resolution?.selected_store?.store_id === "STORE-03"
                    ? "var(--emerald)"
                    : "var(--border-strong)"
                }
                strokeWidth={resolution?.selected_store?.store_id === "STORE-03" ? 2.5 : 1.5}
                strokeDasharray={resolution?.selected_store?.store_id === "STORE-03" ? "0" : "5 4"}
              />
              <line
                x1="174"
                y1="78"
                x2="258"
                y2="121"
                stroke={
                  resolution?.selected_store?.store_id === "STORE-02"
                    ? "var(--emerald)"
                    : "var(--border-strong)"
                }
                strokeWidth={resolution?.selected_store?.store_id === "STORE-02" ? 2.5 : 1.5}
                strokeDasharray={resolution?.selected_store?.store_id === "STORE-02" ? "0" : "5 4"}
              />
              <line
                x1="174"
                y1="78"
                x2="490"
                y2="78"
                stroke={
                  resolution?.outcome === "VENDOR_BACKORDER_HANDOFF"
                    ? "var(--crimson)"
                    : "var(--border-hairline)"
                }
                strokeWidth={resolution?.outcome === "VENDOR_BACKORDER_HANDOFF" ? 2.5 : 1}
                strokeDasharray="4 4"
              />
              <rect x="14" y="46" width="160" height="64" rx="8" fill="var(--bg-card)" stroke="var(--border-strong)" />
              <text x="26" y="70" fill="var(--ink-primary)" fontSize="12" fontWeight="700">
                Store #1 · {activeBayId}
              </text>
              <text x="26" y="88" fill="var(--crimson)" fontSize="11" fontFamily="var(--font-mono)">
                {activePart}: {storeStats.localAvail} local
              </text>

              <rect
                x="258"
                y="8"
                width="202"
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
              <text x="270" y="30" fill="var(--ink-primary)" fontSize="11.5" fontWeight="700">
                Sister Store #3 ({storeStats.s3.distance} mi)
              </text>
              <text
                x="270"
                y="48"
                fill={storeStats.s3.avail > 0 ? "var(--emerald)" : "var(--crimson)"}
                fontSize="10.5"
                fontFamily="var(--font-mono)"
              >
                ${storeStats.s3.fee} · {storeStats.s3.eta}m ETA · {storeStats.s3.avail} avail
              </text>

              <rect
                x="258"
                y="94"
                width="202"
                height="54"
                rx="8"
                fill={
                  resolution?.selected_store?.store_id === "STORE-02"
                    ? "var(--emerald-bg)"
                    : "var(--bg-card)"
                }
                stroke={
                  resolution?.selected_store?.store_id === "STORE-02"
                    ? "var(--emerald)"
                    : "var(--border-strong)"
                }
              />
              <text x="270" y="116" fill="var(--ink-primary)" fontSize="11.5" fontWeight="700">
                Sister Store #2 ({storeStats.s2.distance} mi)
              </text>
              <text
                x="270"
                y="134"
                fill={storeStats.s2.avail > 0 ? "var(--ink-muted)" : "var(--crimson)"}
                fontSize="10.5"
                fontFamily="var(--font-mono)"
              >
                ${storeStats.s2.fee} · {storeStats.s2.eta}m ETA · {storeStats.s2.avail} avail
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
              <text x="504" y="90" fill="var(--ink-muted)" fontSize="10.5" fontFamily="var(--font-mono)">
                Next-day 09:00
              </text>
            </svg>
          </div>

          <div className="table-scroll">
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
                {(resolution?.schedule_after || [
                  {
                    slot: activeRoObj?.scheduled_window || "10:30–13:00",
                    ro_id: selectedRo,
                    state: "STALLED",
                    detail: `Awaiting recovery run for ${activePart} (0 local stock).`,
                  },
                ]).map((row, idx) => (
                  <tr key={idx}>
                    <td style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>{row.slot}</td>
                    <td style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>{row.ro_id}</td>
                    <td>
                      <span
                        className={
                          row.state.includes("BACKFILL") ||
                          row.state === "COMPLETED" ||
                          row.state.includes("PRIORITY")
                            ? "badge badge-emerald"
                            : row.state.includes("HOLD") || row.state.includes("STALLED")
                            ? "badge badge-crimson"
                            : "badge badge-stone"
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
        </div>

        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">LANGGRAPH EXECUTION TRACE</div>
            <span className={resolution ? "badge badge-emerald" : "badge badge-stone"}>
              {resolution
                ? `${resolution.steps?.length || 0} Nodes · ${resolution.solver_telemetry?.status || "DONE"}`
                : "Standby"}
            </span>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 9 }}>
            {(resolution?.steps || []).length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--ink-muted)", padding: "8px 0" }}>
                No pipeline run executed in this session yet. Click{" "}
                <strong>Run Resolver</strong> or select a scenario chip to inspect live node-by-node
                LangGraph execution trace and constraints.
              </div>
            ) : (
              resolution.steps.map((st, idx) => (
                <div
                  key={idx}
                  style={{
                    background: "var(--bg-subtle)",
                    border: "1px solid var(--border-hairline)",
                    borderRadius: 8,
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
                    <strong style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>{st.node}</strong>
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
              ))
            )}
          </div>

          {resolution?.constraints_checked?.length > 0 && (
            <div style={{ marginTop: 14 }}>
              <div className="meta-label" style={{ marginBottom: 6 }}>
                Solver Constraints Verified
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                {resolution.constraints_checked.map((c, i) => (
                  <span key={i} className="badge badge-stone" style={{ textTransform: "none" }}>
                    {c}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </>
  );
}
