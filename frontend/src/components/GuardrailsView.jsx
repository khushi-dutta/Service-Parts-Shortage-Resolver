import React, { useMemo, useState } from "react";
import { Download, ShieldCheck, Zap } from "lucide-react";
import { AuditTelemetryCharts } from "./Charts";
import { GuardrailsMatrix } from "./GuardrailsMatrix";

export function GuardrailsView({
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
  async function reconcile(outcome) {
    setReconciling(true);
    try {
      const response = await fetch(`/api/locks/${encodeURIComponent(reconcileId)}/reconcile`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${managerToken || ""}` },
        body: JSON.stringify({ outcome, provider_reference: reference, evidence }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || "Reconciliation failed");
      setReconcileMessage(result.next_action);
      await refreshDashboard();
    } catch (error) { setReconcileMessage(error.message); }
    finally { setReconciling(false); }
  }
  const [auditFilter, setAuditFilter] = useState("ALL");

  const filteredAudits = useMemo(() => {
    const logs = dashboard?.audit_logs || [];
    if (auditFilter === "RECOVERED") return logs.filter((a) => a.net_savings_usd > 0);
    if (auditFilter === "ESCALATED") return logs.filter((a) => a.net_savings_usd <= 0);
    return logs;
  }, [dashboard, auditFilter]);

  return (
    <>
      <section className="card">
        <h3>Resolve an uncertain reservation</h3>
        <p>Check the DMS using the lock ID. Record the provider reference and what you verified before releasing or confirming the hold.</p>
        <label>Reservation hold
          <select value={reconcileId} onChange={e => { setReconcileId(e.target.value); setReference(""); setEvidence(""); }}>
            <option value="">Choose an uncertain hold</option>
            {(dashboard?.locks || []).filter(lock => lock.status === "RECONCILE").map(lock =>
              <option key={lock.id} value={lock.id}>{lock.ro_id} · {lock.part_id} · {lock.id}</option>
            )}
          </select>
        </label>
        <label>Provider reference<input value={reference} onChange={e => setReference(e.target.value)} /></label>
        <label>Verification evidence<textarea value={evidence} onChange={e => setEvidence(e.target.value)} /></label>
        <button disabled={reconciling || !managerToken || !reconcileId || !reference || evidence.length < 10} onClick={() => reconcile("CONFIRMED")}>Confirm existing reservation</button>
        <button disabled={reconciling || !managerToken || !reconcileId || !reference || evidence.length < 10} onClick={() => reconcile("NOT_RESERVED")}>Confirm no reservation and release hold</button>
        <p role="status">{reconcileMessage}</p>
      </section>
      {/* Telemetry Charts */}
      <AuditTelemetryCharts auditLogs={dashboard?.audit_logs || []} />

      {/* Concurrency Race-Condition Stress Test */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-header">
          <div>
            <div className="card-eyebrow">
              CONCURRENCY RACE-CONDITION STRESS TEST (2 BAYS VS. LAST 1 UNIT)
            </div>
            <div className="card-subtitle">
              Resets BC-902 @ Sister Store #3 to 1 unit and fires two simultaneous backend threads
              competing under SQLite BEGIN IMMEDIATE row locking.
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
                className={r.status === "LOCK_ACQUIRED" ? "card-emerald" : "card-stone"}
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
                      r.status === "LOCK_ACQUIRED" ? "badge badge-emerald" : "badge badge-stone"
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

      {/* Enterprise Failure Handling & Guardrail Matrix */}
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
            <div className="card-eyebrow">ATOMIC INVENTORY LOCKS (10-MIN TTL)</div>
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
                    <div
                      style={{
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
                    {(lk.status === "ACTIVE_HOLD" || lk.status === "PENDING_MANAGER") && (
                      <div
                        style={{
                          height: 4,
                          background: "var(--bg-card)",
                          borderRadius: 99,
                          overflow: "hidden",
                          marginTop: 8,
                        }}
                      >
                        <div
                          style={{
                            width: `${ttlPct}%`,
                            height: "100%",
                            background:
                              lk.status === "PENDING_MANAGER" ? "var(--amber)" : "var(--emerald)",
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
            <div className="card-eyebrow">DEAD-LETTER QUEUE &amp; OPS ALERTS</div>
            <span className="badge badge-stone">Retry Policy</span>
          </div>
          {(dashboard?.dead_letter_queue || []).length === 0 ? (
            <div style={{ color: "var(--ink-muted)", fontSize: 13 }}>
              No API outage events queued. Trigger &ldquo;ARC API 503 Outage&rdquo; to verify
              exponential retry + dead-letter persistence.
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {dashboard.dead_letter_queue.map((d) => (
                <div
                  key={d.id}
                  className="card-crimson"
                  style={{ padding: "11px 13px", fontSize: 12.5 }}
                >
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

      {/* Exportable ISO/IEC 42001 Audit Trail */}
      <div className="card">
        <div className="card-header">
          <div className="card-eyebrow">
            <ShieldCheck size={13} />
            ISO/IEC 42001 AUDIT TRAIL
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
            <a className="btn btn-sm" href="/api/audit-logs/export?format=csv" download>
              <Download size={12} /> Export CSV
            </a>
            <a className="btn btn-sm" href="/api/audit-logs/export?format=json" download>
              <Download size={12} /> Export JSON
            </a>
          </div>
        </div>
        <div className="table-scroll">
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
              {filteredAudits.slice(0, 10).map((a) => (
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
      </div>
    </>
  );
}
