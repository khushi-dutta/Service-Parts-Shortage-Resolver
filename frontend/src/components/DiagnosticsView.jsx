import { DecisionInspector } from "./DecisionInspector";
import React, { useMemo, useState } from "react";
import { CheckCircle2, Download, ShieldCheck, Zap } from "lucide-react";
import { apiJson } from "../api/client";
import { AuditTelemetryCharts, NetRecoveryWaterfallChart, SourcingTradeoffChart } from "./Charts";
import { TekionEvidence } from "./TekionEvidence";
import { GuardrailsMatrix } from "./GuardrailsMatrix";
import { SourcingNetworkMap } from "./SourcingNetworkMap";

export function DiagnosticsView({
  resolution,
  selectedRo,
  role,
  managerToken,
  refreshDashboard,
  loading,
  raceResult,
  runRaceTest,
  runScenario,
  activeLocks,
  handleLockDecision,
  dashboard,
  guardrailScenarios,
  toneBadgeClass,
  formatCountdown,
}) {
  const [reconcileId, setReconcileId] = useState("");
  const [reference, setReference] = useState("");
  const [evidence, setEvidence] = useState("");
  const [reconcileMessage, setReconcileMessage] = useState("");
  const [reconciling, setReconciling] = useState(false);
  const [auditFilter, setAuditFilter] = useState("ALL");

  async function reconcile(outcome) {
    setReconciling(true);
    try {
      const result = await apiJson(`/api/locks/${encodeURIComponent(reconcileId)}/reconcile`, {
        method: "POST",
        token: managerToken,
        role,
        body: { outcome, provider_reference: reference, evidence },
      });
      setReconcileMessage(result.next_action);
      await refreshDashboard();
    } catch (error) {
      setReconcileMessage(error.message);
    } finally {
      setReconciling(false);
    }
  }

  const filteredAudits = useMemo(() => {
    const logs = dashboard?.audit_logs || [];
    if (auditFilter === "RECOVERED") return logs.filter((a) => a.net_savings_usd > 0);
    if (auditFilter === "ESCALATED") return logs.filter((a) => a.net_savings_usd <= 0);
    return logs;
  }, [dashboard, auditFilter]);

  const activePart = resolution?.part_id || "BC-902";
  const activeBayId = resolution?.bay_id || "BAY-04";
  const storeStats = useMemo(() => {
    const stores = dashboard?.stores || [];
    const inv = dashboard?.inventory || [];
    const getStore = (id) => {
      const s = stores.find((st) => st.id === id);
      const item = inv.find((i) => i.store_id === id && i.part_id === activePart);
      return {
        id,
        name: s?.name || id,
        distance: s?.distance_miles ?? 0,
        fee: s?.courier_fee ?? 0,
        eta: s?.eta_minutes ?? 0,
        avail: item ? item.available_qty : 0,
      };
    };
    const s1 = inv.find((i) => i.store_id === "STORE-01" && i.part_id === activePart);
    return { localAvail: s1 ? s1.available_qty : 0, s3: getStore("STORE-03"), s2: getStore("STORE-02") };
  }, [dashboard, activePart]);

  return (
    <>
      <DecisionInspector resolution={resolution} />
      <TekionEvidence />
      {/* Concise Shortage Analytics Summary */}
      {dashboard?.shortage_analytics && (
        <div className="kpi-strip" style={{ marginBottom: 18 }}>
          <div className="kpi-card">
            <div className="kpi-label">Recovery Runs Logged</div>
            <div className="kpi-value tabular-nums">{dashboard.shortage_analytics.total_runs}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Feasible Rate</div>
            <div className="kpi-value tabular-nums">{dashboard.shortage_analytics.feasible_rate_pct}%</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">ETA Delay Replans</div>
            <div className="kpi-value tabular-nums">{dashboard.shortage_analytics.replanned_runs}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Top Bottleneck Part</div>
            <div className="kpi-value tabular-nums">{dashboard.shortage_analytics.top_shortage_part}</div>
          </div>
        </div>
      )}

      {/* Theme 2: Cross-Store Parts Fill-Rate & Stockout Benchmarking */}
      {dashboard?.cross_store_benchmarking && (
        <div className="card" style={{ marginBottom: 18 }}>
          <div className="card-header">
            <div>
              <div className="card-eyebrow">Theme 2 · cross-store parts benchmarking &amp; rebalancing</div>
              <div className="card-subtitle">
                {dashboard.cross_store_benchmarking.dataset_label}
              </div>
            </div>
            <span className="badge badge-amber">Outlier Detection</span>
          </div>

          <div
            className="card-amber"
            style={{
              padding: "10px 12px",
              borderRadius: 8,
              border: "1px solid var(--amber-border)",
              background: "var(--amber-bg)",
              fontSize: 12.5,
              marginBottom: 12,
            }}
          >
            <strong>Proactive Rebalance Action:</strong>{" "}
            {dashboard.cross_store_benchmarking.rebalance_recommendation}
          </div>

          <div className="table-scroll" style={{ marginBottom: 12 }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Store</th>
                  <th>30d ROs</th>
                  <th>1st-Time Fill Rate</th>
                  <th>Shortages</th>
                  <th>Avg Stall</th>
                  <th>Same-Day Recovery</th>
                  <th>EV Courier %</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {(dashboard.cross_store_benchmarking.stores || []).map((st) => (
                  <tr key={st.store_id}>
                    <td><strong>{st.store_name}</strong></td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>{st.ro_volume_30d}</td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>{st.first_time_fill_rate_pct}%</td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>{st.shortage_events_30d}</td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>{st.avg_stall_minutes}m</td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>{st.same_day_recovery_pct}%</td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>{st.ev_courier_share_pct}%</td>
                    <td>
                      <span className={st.benchmark_status.includes("OUTLIER") ? "badge badge-amber" : "badge badge-emerald"}>
                        {st.benchmark_status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="meta-label" style={{ marginBottom: 6 }}>Top chronic stockout skus</div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {(dashboard.cross_store_benchmarking.sku_hotspots || []).slice(0, 3).map((sku) => (
              <div
                key={sku.part_id}
                style={{
                  flex: "1 1 210px",
                  padding: "8px 10px",
                  borderRadius: 8,
                  background: "var(--bg-subtle)",
                  border: "1px solid var(--border-hairline)",
                  fontSize: 12,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 700 }}>
                  <span style={{ fontFamily: "var(--font-mono)" }}>{sku.part_id}</span>
                  <span style={{ color: "var(--crimson)" }}>${Math.round(sku.monthly_exposure_usd)}/mo</span>
                </div>
                <div style={{ color: "var(--ink-muted)", marginTop: 2 }}>{sku.recommended_action}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* LangGraph Execution Trace & Solver Branch/Conflict Telemetry */}
      <div className="split-12" style={{ marginBottom: 18 }}>
        <SourcingNetworkMap
          resolution={resolution}
          storeStats={storeStats}
          activeBayId={activeBayId}
          activePart={activePart}
          activeRoObj={(dashboard?.repair_orders || []).find((r) => r.id === (resolution?.ro_id || selectedRo))}
          selectedRo={selectedRo}
        />

        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">Workflow &amp; cp-sat solver telemetry</div>
            <span className={resolution ? "badge badge-emerald" : "badge badge-stone"}>
              {resolution
                ? `${resolution.steps?.length || 0} Nodes · ${resolution.solver_telemetry?.status || "DONE"}`
                : "Standby"}
            </span>
          </div>

          {resolution?.solver_telemetry && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 12 }}>
              <span className="badge badge-stone">Engine: {resolution.solver_telemetry.engine || "OR-Tools CP-SAT"}</span>
              {resolution.solver_telemetry.wall_time_ms !== undefined && (
                <span className="badge badge-stone">Wall: {resolution.solver_telemetry.wall_time_ms}ms</span>
              )}
              {resolution.solver_telemetry.num_branches !== undefined && (
                <span className="badge badge-stone">Branches: {resolution.solver_telemetry.num_branches}</span>
              )}
              {resolution.solver_telemetry.num_conflicts !== undefined && (
                <span className="badge badge-stone">Conflicts: {resolution.solver_telemetry.num_conflicts}</span>
              )}
            </div>
          )}

          <div style={{ display: "flex", flexDirection: "column", gap: 9 }}>
            {(resolution?.steps || []).length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--ink-muted)" }}>
                Run a recovery scenario to inspect LangGraph execution steps, branches, and conflicts.
              </div>
            ) : (
              resolution.steps.map((st, idx) => (
                <div
                  key={idx}
                  style={{
                    background: "var(--bg-subtle)",
                    border: "1px solid var(--border-hairline)",
                    borderRadius: 8,
                    padding: "10px 12px",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
                    <strong style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>{st.node}</strong>
                    <span className={st.status === "COMPLETED" ? "badge badge-emerald" : st.status === "BLOCKED" ? "badge badge-crimson" : "badge badge-amber"}>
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
                Constraints Checked ({resolution.constraints_checked.length})
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                {resolution.constraints_checked.map((c, i) => (
                  <span key={i} className="badge badge-stone" style={{ textTransform: "none" }}>
                    <CheckCircle2 size={10} />
                    {c}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Cost Breakdown & 3-Store Tradeoff Charts */}
      <div className="split-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-eyebrow">Estimated capacity value waterfall</div>
              <div className="card-subtitle">Backfill during transit minus courier and staging estimates</div>
            </div>
          </div>
          <NetRecoveryWaterfallChart
            resolution={
              resolution || {
                before_loss_usd: 412,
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
              <div className="card-eyebrow">Sister-store cost vs. $75 approval gate</div>
              <div className="card-subtitle">Supplier options ranked by schedule feasibility and ETA</div>
            </div>
          </div>
          <SourcingTradeoffChart resolution={resolution} dashboard={dashboard} activePart={activePart} />
        </div>
      </div>

      {/* Uncertain Reservation Reconciliation */}
      <section className="card" style={{ marginBottom: 18 }}>
        <div className="card-header">
          <div>
            <div className="card-eyebrow">Resolve an uncertain reservation</div>
            {role !== "MANAGER" && <p>Advisor view: collect provider evidence, then ask a manager to authorize reconciliation.</p>}
            <div className="card-subtitle">
              Check the DMS/provider using the operation/lock ID. Record the provider reference and evidence before confirming or releasing the hold.
            </div>
          </div>
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 12 }}>
          <label style={{ fontSize: 12 }}>
            Reservation hold
            <select
              className="select-input"
              style={{ width: "100%", marginTop: 4 }}
              value={reconcileId}
              onChange={(e) => {
                setReconcileId(e.target.value);
                setReference("");
                setEvidence("");
              }}
            >
              <option value="">Choose an uncertain hold</option>
              {(dashboard?.locks || [])
                .filter((lock) => lock.status === "RECONCILE")
                .map((lock) => (
                  <option key={lock.id} value={lock.id}>
                    {lock.ro_id} · {lock.part_id} · {lock.id}
                  </option>
                ))}
            </select>
          </label>
          <label style={{ fontSize: 12 }}>
            Provider reference
            <input
              className="input-text"
              style={{ marginTop: 4 }}
              value={reference}
              onChange={(e) => setReference(e.target.value)}
            />
          </label>
        </div>
        <label style={{ fontSize: 12, display: "block", marginBottom: 10 }}>
          Verification evidence (min 10 chars)
          <textarea
            className="input-text"
            rows={2}
            style={{ marginTop: 4 }}
            value={evidence}
            onChange={(e) => setEvidence(e.target.value)}
          />
        </label>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button
            className="btn btn-primary btn-sm"
            disabled={reconciling || !managerToken || !reconcileId || !reference || evidence.length < 10}
            onClick={() => reconcile("CONFIRMED")}
          >
            Confirm existing reservation
          </button>
          <button
            className="btn btn-danger btn-sm"
            disabled={reconciling || !managerToken || !reconcileId || !reference || evidence.length < 10}
            onClick={() => reconcile("NOT_RESERVED")}
          >
            Confirm no reservation and release hold
          </button>
        </div>
        {reconcileMessage && <p role="status" style={{ marginTop: 8, fontSize: 12.5 }}>{reconcileMessage}</p>}
      </section>

      {/* Telemetry Charts */}
      <AuditTelemetryCharts auditLogs={dashboard?.audit_logs || []} />

      {/* Concurrency Race-Condition Stress Test */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-header">
          <div>
            <div className="card-eyebrow">Concurrency race-condition stress test (2 bays vs. last 1 unit)</div>
            <div className="card-subtitle">
              Resets BC-902 @ Sister Store #3 to 1 unit and fires two simultaneous backend threads competing under transactional row locking.
            </div>
          </div>
          <button className="btn btn-primary" disabled={loading} onClick={runRaceTest}>
            <Zap size={13} /> Fire Simultaneous Requests (Bay 04 vs Bay 09)
          </button>
        </div>

        {raceResult && (
          <div className="split-2" style={{ marginBottom: 0 }}>
            {raceResult.results.map((r, idx) => (
              <div key={idx} className={r.status === "LOCK_ACQUIRED" ? "card-emerald" : "card-stone"}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                  <strong style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>
                    {r.worker} ({r.ro_id})
                  </strong>
                  <span className={r.status === "LOCK_ACQUIRED" ? "badge badge-emerald" : "badge badge-stone"}>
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

      {/* Chaos Injection Matrix */}
      <GuardrailsMatrix
        guardrailScenarios={guardrailScenarios}
        toneBadgeClass={toneBadgeClass}
        loading={loading}
        runScenario={runScenario}
      />

      {/* Atomic Inventory Locks + Dead-Letter Queue */}
      <div className="split-2">
        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">Atomic inventory locks (10-min ttl)</div>
            <span className="badge badge-accent">
              {activeLocks.length > 6 ? `Top 6 of ${activeLocks.length}` : `${activeLocks.length} Logged`}
            </span>
          </div>
          {activeLocks.length === 0 ? (
            <div style={{ color: "var(--ink-muted)", fontSize: 13 }}>No active locks yet.</div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {activeLocks.slice(0, 6).map((lk) => {
                const ttlPct = Math.min(100, Math.round((lk.live_ttl / 600) * 100));
                return (
                  <div
                    key={lk.id}
                    style={{
                      background: "var(--bg-subtle)",
                      border: "1px solid var(--border-hairline)",
                      borderRadius: 8,
                      padding: "10px 12px",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                      <div>
                        <div style={{ fontFamily: "var(--font-mono)", fontSize: 12, fontWeight: 700 }}>
                          {lk.id} · {lk.part_id} @ {lk.store_id}
                        </div>
                        <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
                          {lk.ro_id} · ${lk.courier_fee} · {lk.eta_minutes}m · Stage: {lk.lifecycle_stage || lk.status} · TTL {formatCountdown(lk.live_ttl)}
                        </div>
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <span
                          className={
                            lk.status === "APPROVED" || lk.status === "RESERVED" || lk.status === "ACTIVE_HOLD"
                              ? "badge badge-emerald"
                              : lk.status === "PENDING_MANAGER" || lk.status === "RECONCILE"
                              ? "badge badge-amber"
                              : "badge badge-crimson"
                          }
                        >
                          {lk.status}
                        </span>
                        {lk.status === "PENDING_MANAGER" && (
                          <>
                            <button className="btn btn-primary btn-sm" onClick={() => handleLockDecision(lk.id, "approve")}>
                              Approve
                            </button>
                            <button className="btn btn-danger btn-sm" onClick={() => handleLockDecision(lk.id, "reject")}>
                              Reject
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                    {(lk.status === "ACTIVE_HOLD" || lk.status === "PENDING_MANAGER") && (
                      <div style={{ height: 4, background: "var(--bg-card)", borderRadius: 99, overflow: "hidden", marginTop: 8 }}>
                        <div
                          style={{
                            width: `${ttlPct}%`,
                            height: "100%",
                            background: lk.status === "PENDING_MANAGER" ? "var(--amber)" : "var(--emerald)",
                          }}
                        />
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">Dead-letter queue &amp; ops alerts</div>
            <span className="badge badge-stone">Retry Policy</span>
          </div>
          {(dashboard?.dead_letter_queue || []).length === 0 ? (
            <div style={{ color: "var(--ink-muted)", fontSize: 13 }}>
              No outage or timeout events queued.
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

      {/* Audit Trail */}
      <div className="card">
        <div className="card-header">
          <div className="card-eyebrow">
            <ShieldCheck size={13} />
            Persisted audit trail (sha-256 chain)
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {["ALL", "RECOVERED", "ESCALATED"].map((f) => (
              <button
                key={f}
                className={`btn btn-sm ${auditFilter === f ? "btn-primary" : ""}`}
                onClick={() => setAuditFilter(f)}
              >
                {f}
              </button>
            ))}
            <a className="btn btn-sm" href={`/api/audit-logs/export?format=csv&token=${encodeURIComponent(managerToken || "")}`} download>
              <Download size={12} /> Export CSV
            </a>
            <a className="btn btn-sm" href={`/api/audit-logs/export?format=json&token=${encodeURIComponent(managerToken || "")}`} download>
              <Download size={12} /> Export JSON
            </a>
          </div>
        </div>
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>Run ID (Ver.)</th>
                <th>RO / Part</th>
                <th>Scenario</th>
                <th>Outcome</th>
                <th>Latency</th>
                <th>Est. Net Capacity</th>
                <th>Approver</th>
              </tr>
            </thead>
            <tbody>
              {filteredAudits.slice(0, 10).map((a) => (
                <tr key={a.id}>
                  <td style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>
                    {a.run_id} <span className="badge badge-stone">v{a.plan_version || 1}</span>
                  </td>
                  <td style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>
                    {a.ro_id} · {a.part_id}
                  </td>
                  <td>{a.scenario_type}</td>
                  <td>
                    <span className={a.net_savings_usd > 0 ? "badge badge-emerald" : "badge badge-crimson"}>
                      {a.outcome}
                    </span>
                  </td>
                  <td style={{ fontFamily: "var(--font-mono)" }}>{a.decision_latency_ms}ms</td>
                  <td style={{ fontFamily: "var(--font-mono)", fontWeight: 700 }}>
                    {a.net_savings_usd >= 0 ? `+$${a.net_savings_usd.toFixed(2)}` : `-$${Math.abs(a.net_savings_usd).toFixed(2)}`}
                  </td>
                  <td style={{ fontSize: 12 }}>{a.approver_id || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
