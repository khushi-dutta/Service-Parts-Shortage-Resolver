import React, { useMemo, useState } from "react";
import { Bot, Play, ShieldCheck, Sliders, Zap } from "lucide-react";
import { apiJson } from "../api/client";
import { FulfillmentPanel } from "./FulfillmentPanel";
import { GanttTimeline } from "./GanttTimeline";
import { RecommendationCard } from "./RecommendationCard";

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
  onReplanDelay,
  onCheckProviderStatus,
  onRetryReserve,
  scenarioCatalog,
  toneBadgeClass,
  onOpenCopilot,
  onGoToDiagnostics,
  token,
  role,
  refreshDashboard,
}) {
  const [vinCheck, setVinCheck] = useState(null);

  async function checkVinIdentity() {
    const vin = (customForm.vin || "").trim();
    if (!vin) return;
    try {
      const data = await apiJson(`/api/vin/${encodeURIComponent(vin)}`, { token, role });
      setVinCheck(data);
    } catch (err) {
      setVinCheck({ vehicle_label: err.message, fitment_note: "Lookup error" });
    }
  }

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

  const primaryScenarios = useMemo(
    () =>
      (scenarioCatalog || []).filter((s) =>
        ["flagship", "routine", "approval", "reconciliation", "infeasible", "vip"].includes(s.category)
      ),
    [scenarioCatalog]
  );

  return (
    <>
      {/* 1. Recovery Plan Recommendation Card */}
      <RecommendationCard
        resolution={resolution}
        dashboard={dashboard}
        selectedRo={selectedRo}
        activeRoObj={activeRoObj}
        activePart={activePart}
        activeBayId={activeBayId}
        storeStats={storeStats}
        loading={loading}
        userRole={role}
        onRunDefault={() =>
          runScenario(selectedRo === "RO #4840" ? "safety_critical_vip" : "bay04_standard", selectedRo)
        }
        onLockDecision={handleLockDecision}
        onReplanDelay={onReplanDelay}
        onCheckProviderStatus={onCheckProviderStatus}
        onRetryReserve={onRetryReserve}
        onGoToDiagnostics={onGoToDiagnostics}
      />

      {/* Before-and-After Timeline + Fulfillment & Customer Update */}
      <div className="split-12">
        <GanttTimeline
          resolution={resolution}
          selectedRo={selectedRo}
          baselineExposure={baselineExposure}
        />

        <FulfillmentPanel
          resolution={resolution}
          dashboard={dashboard}
          selectedRo={selectedRo}
          activeRoObj={activeRoObj}
          smsConfirmed={smsConfirmed}
          handleAcknowledgeSms={handleAcknowledgeSms}
          loading={loading}
          token={token}
          role={role}
          refreshDashboard={refreshDashboard}
        />
      </div>

      {/* Advisor Scenarios & Practical Constraint Lab */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-header">
          <div>
            <div className="card-eyebrow">SHORTAGE SCENARIOS &amp; PRACTICAL CONSTRAINTS</div>
            <div className="card-subtitle">
              Test routine, approval, uncertain reservation, and infeasible cases — or adjust bay, lift, movability, and deadline constraints.
            </div>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            {onOpenCopilot && (
              <button type="button" className="btn btn-sm" onClick={onOpenCopilot}>
                <Bot size={13} style={{ color: "var(--accent)" }} /> Ask Assistant
              </button>
            )}
            <button
              className={`btn btn-sm ${customOpen ? "btn-primary" : ""}`}
              onClick={() => setCustomOpen((v) => !v)}
            >
              <Sliders size={12} /> {customOpen ? "Hide Custom Lab" : "Custom Shortage Lab"}
            </button>
          </div>
        </div>

        {customOpen && (
          <div className="custom-lab-grid" style={{ marginBottom: 16 }}>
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
                    {b.label} ({b.lift_type})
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
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              ETA uncertainty (±min)
              <input
                className="input-text"
                type="number"
                min={0}
                max={90}
                style={{ marginTop: 4 }}
                value={customForm.etaUncertainty ?? 15}
                onChange={(e) => setCustomForm({ ...customForm, etaUncertainty: e.target.value })}
              />
            </label>
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              Movement time (min)
              <input
                className="input-text"
                type="number"
                min={0}
                max={45}
                style={{ marginTop: 4 }}
                value={customForm.movementMinutes ?? 5}
                onChange={(e) => setCustomForm({ ...customForm, movementMinutes: e.target.value })}
              />
            </label>
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              Required lift
              <select
                className="select-input"
                style={{ width: "100%", marginTop: 4 }}
                value={customForm.requiredLiftType || ""}
                onChange={(e) => setCustomForm({ ...customForm, requiredLiftType: e.target.value })}
              >
                <option value="">Any compatible lift</option>
                <option value="Heavy Two-Post Lift">Heavy Two-Post Lift</option>
                <option value="Alignment Rack">Alignment Rack</option>
                <option value="EV Express Bay">EV Express Bay</option>
              </select>
            </label>
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              Unavailable from
              <input
                className="input-text"
                type="time"
                style={{ marginTop: 4 }}
                value={customForm.busyStart || ""}
                onChange={(e) => setCustomForm({ ...customForm, busyStart: e.target.value })}
              />
            </label>
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              Unavailable until
              <input
                className="input-text"
                type="time"
                style={{ marginTop: 4 }}
                value={customForm.busyEnd || ""}
                onChange={(e) => setCustomForm({ ...customForm, busyEnd: e.target.value })}
              />
            </label>
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              VIN (17-char optional)
              <div style={{ display: "flex", gap: 4, marginTop: 4 }}>
                <input
                  className="input-text"
                  type="text"
                  maxLength={17}
                  placeholder="WA1VAAF77RD018421"
                  value={customForm.vin || ""}
                  onChange={(e) => setCustomForm({ ...customForm, vin: e.target.value })}
                />
                <button type="button" className="btn btn-sm" onClick={checkVinIdentity}>
                  <ShieldCheck size={12} /> Decode
                </button>
              </div>
              {vinCheck && (
                <div style={{ fontSize: 10.5, color: "var(--ink-muted)", marginTop: 3 }}>
                  {vinCheck.vehicle_label || "Offline"} — {vinCheck.fitment_note}
                </div>
              )}
            </label>
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              Promised completion
              <input
                className="input-text"
                type="time"
                style={{ marginTop: 4 }}
                value={customForm.promise || ""}
                onChange={(e) => setCustomForm({ ...customForm, promise: e.target.value })}
              />
            </label>
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              Optimization objective
              <select
                className="select-input"
                style={{ width: "100%", marginTop: 4 }}
                value={customForm.objective || "protect_promise_then_earliest_finish"}
                onChange={(e) => setCustomForm({ ...customForm, objective: e.target.value })}
              >
                <option value="protect_promise_then_earliest_finish">Protect promise → Earliest finish</option>
                <option value="net_capacity">Protect promise → Max Net Capacity</option>
                <option value="earliest_completion">Earliest completion</option>
                <option value="lowest_transfer_cost">Lowest transfer cost</option>
                <option value="delay_resilient">Delay resilient (+uncertainty)</option>
              </select>
            </label>
            <label style={{ fontSize: 11.5, color: "var(--ink-secondary)", display: "flex", alignItems: "center", gap: 6, paddingTop: 18 }}>
              <input
                type="checkbox"
                checked={customForm.vehicleMovable !== false}
                onChange={(e) => setCustomForm({ ...customForm, vehicleMovable: e.target.checked })}
              />
              Vehicle can be moved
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
          {primaryScenarios.map((g) => (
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
    </>
  );
}
