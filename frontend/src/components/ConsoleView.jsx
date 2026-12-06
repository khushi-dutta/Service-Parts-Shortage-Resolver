import { money, hasSchedule } from "../presentation";
import React, { useMemo } from "react";
import { CheckCircle2, MessageSquare, Play, ShieldCheck, Sliders, Zap } from "lucide-react";
import { NetRecoveryWaterfallChart, SourcingTradeoffChart } from "./Charts";
import { GanttTimeline } from "./GanttTimeline";
import { SourcingNetworkMap } from "./SourcingNetworkMap";

function DemoFulfillment({ lockId, initial }) {
  const [updatedReceipt, setReceipt] = React.useState(null);
  const receipt = updatedReceipt || initial || {};
  const [pending, setPending] = React.useState(false);
  const [error, setError] = React.useState("");
  const action = !receipt.courier_id ? "book-courier"
    : !receipt.message_id ? "send-update"
    : receipt.message_status !== "DELIVERED" ? "deliver-update" : null;
  const label = {
    "book-courier": "Book demo courier",
    "send-update": "Queue demo customer update",
    "deliver-update": "Simulate delivery receipt",
  }[action];

  async function advance() {
    setPending(true);
    setError("");
    try {
      const response = await fetch(`/api/locks/${encodeURIComponent(lockId)}/demo-fulfillment/${action}`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Demo action failed");
      setReceipt(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="card">
      <h3>Simulated fulfillment</h3>
      <p>Courier booking and message delivery use demo receipts.</p>
      {receipt.courier_id && <p>Courier reference <strong>{receipt.courier_id}</strong></p>}
      {receipt.message_id && <p>Message reference <strong>{receipt.message_id}</strong> · {receipt.message_status}</p>}
      {action && <button className="btn btn-primary" disabled={pending} onClick={advance}>{label}</button>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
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
  const isCritical = resolution && !hasSchedule(resolution) && !isHold;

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
              display: "flex",
              alignItems: "center",
              flexWrap: "wrap",
              gap: 8,
              marginBottom: 5,
            }}
          >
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
                letterSpacing: "0.03em",
              }}
            >
              {activeBayId} &nbsp;·&nbsp; SHORTAGE: {activePart} ({storeStats.localAvail} LOCAL) &nbsp;·&nbsp;{" "}
              {resolution?.outcome || "STALLED_AWAITING_RECOVERY"}
            </div>
            {resolution?.vin_fitment && (
              <span className="badge badge-emerald">
                <ShieldCheck size={11} /> {resolution.vin_fitment.fitment_badge}
              </span>
            )}
          </div>
          <div style={{ fontSize: 14, lineHeight: 1.5, color: "var(--ink-primary)" }}>
            {isStandby ? (
              <>
                <strong>{selectedRo}</strong> ({activeRoObj?.vehicle || "2024 Audi Q7 · 3.0T"}) is stalled
                on <strong>{activeBayId}</strong>.{" "}
                <strong>{storeStats.s3.name}</strong> holds {storeStats.s3.avail} live unit(s) (
                {storeStats.s3.distance} mi · ${storeStats.s3.fee} · {storeStats.s3.eta}m ETA).
              </>
            ) : resolution?.selected_store && (isHold || hasSchedule(resolution)) ? (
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
                    : "RESERVATION CONFIRMED · DISPATCH PENDING"}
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
                <Play size={12} /> Plan Recovery ({selectedRo})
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
                hasSchedule(resolution)
                  ? "var(--emerald)"
                  : isStandby
                  ? "var(--amber)"
                  : "var(--crimson)",
            }}
          >
            {hasSchedule(resolution)
              ? "Projected within shift"
              : isStandby
              ? "At Risk"
              : "Escalated"}
          </div>
        </div>
      </div>

      <details className="card"><summary>Cost and sourcing details</summary>
      {/* Primary Visual Analytics Row: Recovery Waterfall + Store Cost vs Gate */}
      <div className="split-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-eyebrow">ESTIMATED CAPACITY VALUE</div>
              <div className="card-subtitle">
                Backfill during transit, less transfer and staging estimates
              </div>
            </div>
            <span
              className={
                resolution?.net_saved_usd > 0 ? "badge badge-emerald" : "badge badge-crimson"
              }
            >
              {isStandby
                ? `-$${baselineExposure} Exposure`
                : `Net ${money(resolution?.net_saved_usd)}`}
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

      </details>
      {resolution?.lock_id && resolution?.vin_fitment?.demo_match && hasSchedule(resolution) &&
        resolution?.selected_store?.reservation?.reservation_id && (
          <DemoFulfillment key={resolution.lock_id} lockId={resolution.lock_id}
            initial={dashboard?.locks?.find(lock => lock.id === resolution.lock_id)?.demo_fulfillment} />
      )}
      {/* Visual Gantt + Customer Digital SMS Card */}
      <div className="split-12">
        <GanttTimeline
          resolution={resolution}
          selectedRo={selectedRo}
          baselineExposure={baselineExposure}
        />

        {/* Customer SMS & Digital Approval Preview */}
        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">
              <MessageSquare size={13} />
              SMS DRAFT PREVIEW — NOT SENT
            </div>
            <span className="badge badge-emerald">
              {smsConfirmed ? "DEMO REPLY RECORDED" : resolution?.customer_sms?.status || "STANDBY"}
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
                ? "Simulated reply recorded ✓"
                : "Simulate Customer Reply"}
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
            <label>Unavailable from
              <input type="time" value={customForm.busyStart || ""} onChange={e => setCustomForm({ ...customForm, busyStart: e.target.value })} />
            </label>
            <label>Unavailable until
              <input type="time" value={customForm.busyEnd || ""} onChange={e => setCustomForm({ ...customForm, busyEnd: e.target.value })} />
            </label>
            <label>Promised completion
              <input type="time" value={customForm.promise || ""} onChange={e => setCustomForm({ ...customForm, promise: e.target.value })} />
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

      <details className="card"><summary>Sourcing map and solver diagnostics</summary>
      <div className="split-12">
        <SourcingNetworkMap
          resolution={resolution}
          storeStats={storeStats}
          activeBayId={activeBayId}
          activePart={activePart}
          activeRoObj={activeRoObj}
          selectedRo={selectedRo}
        />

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
                Solver Constraints Verified ({resolution.constraints_checked.length})
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                {resolution.constraints_checked.map((c, i) => (
                  <span
                    key={i}
                    className={
                      c.toLowerCase().includes("vin")
                        ? "badge badge-emerald"
                        : "badge badge-stone"
                    }
                    style={{ textTransform: "none" }}
                  >
                    <CheckCircle2 size={10} />
                    {c}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
      </details>
    </>
  );
}
