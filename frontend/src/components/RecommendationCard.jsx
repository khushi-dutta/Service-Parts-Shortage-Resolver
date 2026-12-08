import React, { useState } from "react";
import {
  ArrowRightLeft,
  CheckCircle2,
  Clock,
  FileCheck2,
  GitCompare,
  Leaf,
  PackageX,
  Play,
  Recycle,
  ShieldCheck,
  UserX,
} from "lucide-react";
import {
  LIFECYCLE_STAGES,
  LIFECYCLE_STAGE_LABELS,
  hasSchedule,
  money,
  timezoneAbbrev,
} from "../presentation";

export function RecommendationCard({
  resolution,
  dashboard,
  selectedRo,
  activeRoObj,
  activePart,
  activeBayId,
  storeStats,
  loading,
  userRole = "MANAGER",
  onRunDefault,
  onLockDecision,
  onReplanDelay,
  onDisrupt,
  onRescueCircular,
  onCheckProviderStatus,
  onRetryReserve,
  onGoToDiagnostics,
  onOpenCustomLab,
}) {
  const [showAlternatives, setShowAlternatives] = useState(false);

  const isStandby = !resolution;
  const isHold = Boolean(resolution?.requires_manager_approval);
  const isReconcile = resolution?.lifecycle_stage === "RECONCILE";
  const isInfeasible = resolution && !hasSchedule(resolution) && !isHold && !isReconcile;

  const tzLabel = timezoneAbbrev(resolution?.store_timezone || dashboard?.store_timezone || "America/Los_Angeles");
  const bayLabel = activeRoObj?.bay_id?.replace("BAY-", "Bay ") || activeBayId.replace("BAY-", "Bay ");
  const storeName = resolution?.selected_store?.store_name || storeStats.s3.name;
  const etaMin = resolution?.selected_store?.eta_minutes ?? storeStats.s3.eta;
  const courierCost =
    resolution?.selected_store?.courier_fee ?? resolution?.courier_cost_usd ?? storeStats.s3.fee;
  const backfillJobs = resolution?.backfill_jobs_count ?? 0;
  const backfillMins = resolution?.backfill_minutes ?? 0;
  const finishClock = resolution?.projected_completion_clock;
  const promisedClock = resolution?.promised_clock || "17:00";
  const sustainability = resolution?.sustainability;
  const circularOpt = sustainability?.circular_option;

  let headline = `${bayLabel} is blocked waiting on ${activePart}`;
  if (isHold && finishClock) {
    headline = `${bayLabel} can finish by ${finishClock} ${tzLabel} (Manager approval required)`;
  } else if (isReconcile) {
    headline = `Reservation unconfirmed — stock held on ${resolution.operation_id || resolution.lock_id}`;
  } else if (isInfeasible) {
    headline = `No safe plan meets ${promisedClock} ${tzLabel} — existing schedule preserved`;
  } else if (resolution && finishClock) {
    headline = `${bayLabel} can finish by ${finishClock} ${tzLabel}`;
  }

  const currentStage = resolution?.lifecycle_stage || "PROPOSED";
  const stageIndex = LIFECYCLE_STAGES.indexOf(currentStage);

  const plans = resolution?.supplier_plans || [];
  const altPlans = resolution?.alternative_plans || [];
  const infeasOpts = resolution?.infeasibility_options || [];
  const decisionEvidence = resolution?.decision_evidence || [];
  const whatChanged = resolution?.what_changed;
  const canReplan = Boolean(
    resolution?.run_id &&
      !isReconcile &&
      currentStage !== "COMPLETED" &&
      currentStage !== "DELIVERED" &&
      onReplanDelay
  );

  return (
    <section
      className={`card ${
        isStandby || isInfeasible ? "banner-critical" : isHold || isReconcile ? "banner-hold" : ""
      }`}
      style={{
        marginBottom: 18,
        borderLeftWidth: 4,
        borderLeftColor:
          isStandby || isInfeasible
            ? "var(--crimson)"
            : isHold || isReconcile
            ? "var(--amber)"
            : "var(--emerald)",
      }}
    >
      {/* Top status, version & fitment strip */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 8,
          marginBottom: 10,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span
            className={
              isStandby || isInfeasible
                ? "badge badge-crimson"
                : isHold || isReconcile
                ? "badge badge-amber"
                : "badge badge-emerald"
            }
          >
            {isStandby || isInfeasible ? "⚠ " : isHold || isReconcile ? "⏳ " : "✓ "}
            {resolution?.outcome || "BLOCKED · AWAITING PLAN"}
          </span>
          {resolution?.plan_version && (
            <span className="badge badge-accent">Plan v{resolution.plan_version}</span>
          )}
          <span style={{ fontFamily: "var(--font-mono)", fontSize: 11.5, color: "var(--ink-muted)" }}>
            {selectedRo} · {activeRoObj?.vehicle || "2024 Audi Q7 · 3.0T"} · Part {activePart} ({storeStats.localAvail} local)
          </span>
          {resolution?.vin_fitment && (
            <span className="badge badge-stone">
              <ShieldCheck size={11} /> {resolution.vin_fitment.fitment_badge}
            </span>
          )}
          {sustainability && sustainability.total_co2_saved_kg > 0 && (
            <span className="badge badge-emerald" title="Theme 4: EV Shuttle & Circular Sustainability">
              <Leaf size={11} /> -{sustainability.total_co2_saved_kg} kg CO₂e · {sustainability.courier_mode}
            </span>
          )}
        </div>

        {/* 8-State Lifecycle Progression Pills (never color-only) */}
        <div style={{ display: "flex", alignItems: "center", gap: 4, flexWrap: "wrap" }}>
          {LIFECYCLE_STAGES.map((stage, idx) => {
            const active = currentStage === stage;
            const reached = stageIndex > idx && !isReconcile && !isInfeasible;
            const label = LIFECYCLE_STAGE_LABELS[stage] || stage;
            return (
              <span
                key={stage}
                title={`${stage} (${label})`}
                className={
                  active
                    ? "badge badge-emerald"
                    : reached
                    ? "badge badge-accent"
                    : "badge badge-stone"
                }
                style={{ opacity: active || reached ? 1 : 0.45, fontSize: 10 }}
              >
                {reached ? "✓ " : active ? "● " : ""}
                {label}
              </span>
            );
          })}
        </div>
      </div>

      {/* Main Decision Answer */}
      <h2 style={{ margin: "0 0 8px", fontSize: "1.32rem", letterSpacing: "-0.02em" }}>{headline}</h2>

      {isStandby ? (
        <p style={{ margin: "0 0 14px", fontSize: 14, color: "var(--ink-secondary)", lineHeight: 1.55 }}>
          <strong>What is blocked:</strong> {selectedRo} needs {activePart} (0 in local bin).{" "}
          <strong>Recommended check:</strong> {storeStats.s3.name} shows {storeStats.s3.avail} available
          ({storeStats.s3.eta}m ETA, ${storeStats.s3.fee} transfer). Click{" "}
          <strong>Plan recovery</strong> or choose a scenario below to evaluate suppliers and bay timing.
        </p>
      ) : isReconcile ? (
        <p style={{ margin: "0 0 14px", fontSize: 14, color: "var(--ink-secondary)", lineHeight: 1.55 }}>
          {resolution.rationale} Do not create a second reservation until provider status is confirmed.
        </p>
      ) : isInfeasible ? (
        <div style={{ margin: "0 0 14px", fontSize: 14, color: "var(--ink-secondary)", lineHeight: 1.55 }}>
          <p style={{ margin: "0 0 10px" }}>{resolution.rationale}</p>
          {infeasOpts.length > 0 && (
            <div
              style={{
                background: "var(--bg-subtle)",
                border: "1px solid var(--crimson-border)",
                borderRadius: 8,
                padding: "10px 12px",
              }}
            >
              <div className="meta-label" style={{ color: "var(--crimson)", marginBottom: 6 }}>
                CONSTRUCTIVE RECOVERY OPTIONS (EXISTING SCHEDULE PRESERVED)
              </div>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                {infeasOpts.map((opt) => (
                  <li key={opt.action_key} style={{ marginBottom: 4 }}>
                    <strong>{opt.title}:</strong> {opt.detail}
                  </li>
                ))}
              </ul>
              {onOpenCustomLab && (
                <div style={{ marginTop: 8, display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <button type="button" className="btn btn-sm" onClick={onOpenCustomLab}>
                    Relax Promise / Constraints in Custom Lab
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        <div style={{ fontSize: 14, color: "var(--ink-secondary)", lineHeight: 1.6, marginBottom: 14 }}>
          <div>
            Reserve <strong>{resolution.part_id}</strong>{" "}
            {sustainability?.part_condition === "OEM_REMAN_CIRCULAR" && (
              <span className="badge badge-emerald" style={{ marginRight: 6 }}>
                <Recycle size={11} /> Certified Circular Reman (-${sustainability.customer_part_savings_usd})
              </span>
            )}
            from <strong>{storeName}</strong>. Estimated arrival: <strong>{etaMin} minutes</strong>
            {resolution.eta_uncertainty_minutes > 0 ? ` (±${resolution.eta_uncertainty_minutes}m uncertainty)` : ""}.
            {resolution.cascaded_to_bay ? ` Cascade repair to ${resolution.cascaded_to_bay}.` : ""}
          </div>
          <div>
            {backfillJobs > 0 ? (
              <>
                During the wait, schedule <strong>{backfillJobs} ready job(s)</strong> totaling{" "}
                <strong>{backfillMins} minutes</strong> on {bayLabel}.
              </>
            ) : (
              "No primary-bay backfill jobs scheduled during transit."
            )}
          </div>
          <div>
            Transfer cost: <strong>${Number(courierCost).toFixed(0)}</strong> · Estimated net capacity value:{" "}
            <strong>{money(resolution.net_saved_usd)}</strong>{" "}
            <span style={{ color: "var(--ink-muted)", fontSize: 12.5 }}>
              (capacity estimate only, not realized profit).
            </span>{" "}
            {isHold && <strong style={{ color: "var(--amber)" }}>Manager approval required (&gt; $75).</strong>}
          </div>
        </div>
      )}

      {/* Theme 4 Circular Parts Marketplace Rescue Callout when new OEM sister stock is exhausted */}
      {isInfeasible && circularOpt && onRescueCircular && (
        <div
          className="card-emerald"
          style={{
            marginBottom: 14,
            padding: "12px 14px",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 12,
            flexWrap: "wrap",
          }}
        >
          <div>
            <div className="meta-label" style={{ color: "var(--emerald)", marginBottom: 4 }}>
              <Recycle size={12} style={{ verticalAlign: "middle", marginRight: 5 }} />
              THEME 4 · CIRCULAR PARTS MARKETPLACE RESCUE AVAILABLE
            </div>
            <div style={{ fontSize: 13, color: "var(--ink-primary)" }}>
              <strong>{circularOpt.store_name}</strong> holds 1{" "}
              <strong>{circularOpt.certification}</strong> unit ({circularOpt.eta_minutes}m ETA, ${circularOpt.courier_fee} transfer).
              Saves customer <strong>${circularOpt.customer_savings_usd}</strong> (${circularOpt.circular_price_usd} vs ${circularOpt.new_oem_price_usd} new)
              and avoids <strong>{circularOpt.total_co2_saved_kg} kg CO₂e</strong>.
            </div>
          </div>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={loading}
            onClick={onRescueCircular}
          >
            <Recycle size={13} /> Rescue Same-Day via Circular Reman
          </button>
        </div>
      )}

      {/* Explicit "What changed?" Diff Panel after post-approval ETA delay replanning */}
      {whatChanged && whatChanged.new_plan_version && (
        <div
          className="card-amber"
          style={{
            marginBottom: 14,
            padding: "11px 14px",
            borderRadius: 8,
            border: "1px solid var(--amber-border)",
            background: "var(--amber-bg)",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, marginBottom: 6 }}>
            <strong style={{ fontSize: 13, display: "flex", alignItems: "center", gap: 6 }}>
              <GitCompare size={14} /> What changed? (v{whatChanged.previous_plan_version} → v
              {whatChanged.new_plan_version})
            </strong>
            {whatChanged.renewed_approval_required && (
              <span className="badge badge-amber">⚠ Renewed approval required</span>
            )}
          </div>
          <div style={{ fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.5 }}>
            Trigger: <strong>{whatChanged.reason}</strong> · Finish:{" "}
            <strong>{whatChanged.previous_finish_clock || "—"}</strong> →{" "}
            <strong>{whatChanged.new_finish_clock || "Infeasible"} {tzLabel}</strong> · Transfer delta:{" "}
            <strong>
              {whatChanged.cost_delta_usd >= 0
                ? `+$${whatChanged.cost_delta_usd.toFixed(2)}`
                : `-$${Math.abs(whatChanged.cost_delta_usd).toFixed(2)}`}
            </strong>{" "}
            · Supplier switched: <strong>{whatChanged.supplier_changed ? "YES" : "NO"}</strong> · Preserved jobs:{" "}
            <strong>{(whatChanged.preserved_jobs || []).join(", ") || "None"}</strong>
            {(whatChanged.changed_jobs || []).length > 0 && (
              <>
                {" "}
                · Changed jobs:{" "}
                <strong>
                  {whatChanged.changed_jobs.map((c) => `${c.ro_id} (${c.change})`).join(", ")}
                </strong>
              </>
            )}
          </div>
        </div>
      )}

      {/* Priority 4: "Why this decision?" Solver Evidence Panel */}
      {decisionEvidence.length > 0 && (
        <div
          style={{
            marginBottom: 14,
            padding: "11px 14px",
            borderRadius: 8,
            background: "var(--bg-subtle)",
            border: "1px solid var(--border-hairline)",
          }}
        >
          <div className="meta-label" style={{ marginBottom: 8, display: "flex", alignItems: "center", gap: 6 }}>
            <FileCheck2 size={13} style={{ color: "var(--accent)" }} />
            WHY THIS DECISION? (SOLVER CONSTRAINT &amp; INPUT EVIDENCE)
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))", gap: 8 }}>
            {decisionEvidence.map((ev, idx) => (
              <div
                key={idx}
                style={{
                  padding: "8px 10px",
                  borderRadius: 6,
                  background: "var(--bg-card)",
                  border: `1px solid ${
                    ev.status === "REJECTED"
                      ? "var(--crimson-border)"
                      : ev.status === "PASS"
                      ? "var(--emerald-border)"
                      : "var(--border-hairline)"
                  }`,
                  fontSize: 12,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 3, gap: 6 }}>
                  <strong style={{ fontSize: 11.5 }}>{ev.title}</strong>
                  <span
                    className={
                      ev.status === "REJECTED"
                        ? "badge badge-crimson"
                        : ev.status === "PASS"
                        ? "badge badge-emerald"
                        : "badge badge-stone"
                    }
                    style={{ fontSize: 9.5 }}
                  >
                    {ev.status}
                  </span>
                </div>
                <div style={{ color: "var(--ink-secondary)", lineHeight: 1.4 }}>{ev.statement}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 4 Key Advisor Question Summary Strip */}
      <div
        className="summary-4-grid"
        style={{
          padding: "12px 14px",
          background: "var(--bg-subtle)",
          border: "1px solid var(--border-hairline)",
          borderRadius: 8,
          marginBottom: 14,
        }}
      >
        <div>
          <div className="meta-label">What is blocked?</div>
          <div className="meta-val">
            {bayLabel} · {activePart} ({storeStats.localAvail} local)
          </div>
        </div>
        <div>
          <div className="meta-label">Recommended source</div>
          <div className="meta-val">
            {resolution?.selected_store
              ? `${resolution.selected_store.store_code} · ${etaMin}m ETA`
              : `${storeStats.s3.name.replace("Sister ", "")} (est.)`}
          </div>
        </div>
        <div>
          <div className="meta-label">Transfer / Est. Net</div>
          <div className="meta-val">
            {resolution
              ? `$${Number(resolution.courier_cost_usd || 0).toFixed(0)} / ${money(resolution.net_saved_usd)}`
              : `$${storeStats.s3.fee} est.`}
          </div>
        </div>
        <div>
          <div className="meta-label">Customer promise ({tzLabel})</div>
          <div
            className="meta-val"
            style={{
              color: isStandby
                ? "var(--amber)"
                : resolution?.promise_preserved
                ? "var(--emerald)"
                : "var(--crimson)",
            }}
          >
            {isStandby
              ? "At risk"
              : resolution?.promise_preserved
              ? resolution.promise_preserved_under_uncertainty
                ? `✓ Holds (${finishClock} ≤ ${promisedClock})`
                : `~ Holds (${finishClock}; tight if late)`
              : `⚠ Escalated (${promisedClock})`}
          </div>
        </div>
      </div>

      {/* Primary Action Buttons */}
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
        {isStandby && (
          <button className="btn btn-primary" disabled={loading} onClick={onRunDefault}>
            <Play size={13} /> Plan recovery ({selectedRo})
          </button>
        )}

        {isHold && resolution?.lock_id && (
          <>
            <button
              className="btn btn-primary"
              disabled={loading}
              onClick={() => onLockDecision(resolution.lock_id, "approve")}
              title={
                userRole !== "MANAGER"
                  ? "Server requires Service Manager role to approve transfers above $75"
                  : "Approve transfer and submit provider reservation"
              }
            >
              <CheckCircle2 size={13} /> Approve dispatch (${Number(resolution.courier_cost_usd).toFixed(0)})
            </button>
            <button
              className="btn btn-danger"
              disabled={loading}
              onClick={() => onLockDecision(resolution.lock_id, "reject")}
            >
              Reject &amp; hold
            </button>
            {userRole !== "MANAGER" && (
              <span style={{ fontSize: 11.5, color: "var(--amber)" }}>
                Signed in as Advisor — server enforces Service Manager approval (&gt;$75). Use Topbar Role Switch to approve.
              </span>
            )}
          </>
        )}

        {isReconcile && resolution?.lock_id && (
          <>
            <button
              className="btn btn-primary"
              disabled={loading}
              onClick={() => onCheckProviderStatus(resolution.lock_id)}
            >
              Check provider status
            </button>
            <button
              className="btn"
              disabled={loading}
              onClick={() => onRetryReserve(resolution.lock_id)}
            >
              Safe retry / reconcile
            </button>
            <button className="btn btn-ghost" onClick={onGoToDiagnostics}>
              Manual reconciliation in Diagnostics
            </button>
          </>
        )}

        {canReplan && (
          <div style={{ display: "inline-flex", gap: 5, alignItems: "center", flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn"
              disabled={loading}
              onClick={() => onReplanDelay(25)}
              title="Simulate courier arriving +25m late and compute minimal disruption replan"
            >
              <Clock size={13} /> Report +25m delay &amp; replan
            </button>
            {[10, 45].map((mins) => (
              <button
                key={mins}
                type="button"
                className="btn btn-sm"
                disabled={loading}
                onClick={() => onReplanDelay(mins)}
                title={`Simulate +${mins}m courier delay`}
              >
                +{mins}m
              </button>
            ))}
            {onDisrupt && (
              <>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={loading}
                  onClick={() => onDisrupt({ disruption_type: "tech_absence" })}
                  title="Inject primary technician absence and cascade to certified spillover bay"
                >
                  <UserX size={12} /> Tech Absent
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={loading}
                  onClick={() =>
                    onDisrupt({
                      disruption_type: "stockout",
                      stockout_store_id: resolution?.selected_store?.store_id || "STORE-03",
                    })
                  }
                  title="Inject live stockout at selected supplier and reroute"
                >
                  <PackageX size={12} /> Store Stockout
                </button>
              </>
            )}
          </div>
        )}

        {plans.length > 0 && (
          <button
            type="button"
            className="btn"
            onClick={() => setShowAlternatives((v) => !v)}
          >
            <ArrowRightLeft size={13} />{" "}
            {showAlternatives ? "Hide alternatives" : `Compare alternatives (${plans.length})`}
          </button>
        )}
      </div>

      {/* 3 Strategy Alternatives + Joint Sourcing & Scheduling Table */}
      {showAlternatives && plans.length > 0 && (
        <div style={{ marginTop: 16, paddingTop: 14, borderTop: "1px solid var(--border-hairline)" }}>
          {altPlans.length > 0 && (
            <>
              <div className="meta-label" style={{ marginBottom: 8 }}>
                MEANINGFUL RECOVERY STRATEGIES (NOT JUST RAW SUPPLIER QUOTES)
              </div>
              <div className="alt-plan-grid">
                {altPlans.map((alt) => (
                  <div
                    key={alt.strategy_key}
                    style={{
                      padding: "10px 12px",
                      borderRadius: 8,
                      border: "1px solid var(--border-strong)",
                      background: "var(--bg-subtle)",
                      fontSize: 12,
                    }}
                  >
                    <div style={{ fontWeight: 700, marginBottom: 4 }}>{alt.strategy_label}</div>
                    {alt.feasible ? (
                      <div style={{ color: "var(--ink-secondary)", lineHeight: 1.5 }}>
                        <div>
                          <strong>{alt.store_name}</strong> · ${Number(alt.courier_cost_usd).toFixed(0)} · Finishes{" "}
                          <strong>{alt.projected_completion_clock}</strong>
                        </div>
                        <div>
                          Backfill: {alt.backfill_minutes}m · Changes: {alt.changed_assignments_count ?? 0} · Est. net:{" "}
                          <strong>{money(alt.net_capacity_value_usd)}</strong>
                        </div>
                        {alt.total_co2_saved_kg > 0 && (
                          <div style={{ color: "var(--emerald)", fontSize: 11, marginTop: 2 }}>
                            {alt.courier_mode} · -{alt.total_co2_saved_kg} kg CO₂e
                          </div>
                        )}
                      </div>
                    ) : (
                      <div style={{ color: "var(--crimson)" }}>{alt.selection_reason}</div>
                    )}
                  </div>
                ))}
              </div>
            </>
          )}

          <div className="meta-label" style={{ marginBottom: 8 }}>
            JOINT SUPPLIER + SCHEDULE EVALUATION (FRESHNESS · MARGIN · SUSTAINABILITY · REJECTION REASONS)
          </div>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Supplier &amp; Sustainability</th>
                  <th>Stock</th>
                  <th>ETA (±uncert.)</th>
                  <th>Cost</th>
                  <th>Projected Finish</th>
                  <th>Backfill / Changes</th>
                  <th>Promise</th>
                  <th>Est. Net Capacity</th>
                  <th>Decision / Rejection Reason</th>
                </tr>
              </thead>
              <tbody>
                {plans.map((p) => (
                  <tr key={p.store_id}>
                    <td>
                      <strong>{p.store_name}</strong>
                      <div style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                        {p.stock_freshness || "Verified"} · {p.staging_requirements}
                      </div>
                      {p.courier_mode && (
                        <div style={{ fontSize: 10.5, color: "var(--emerald)", marginTop: 2 }}>
                          {p.courier_mode} ({p.total_co2_saved_kg ?? p.co2_avoided_kg ?? 0} kg CO₂e avoided)
                        </div>
                      )}
                    </td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>{p.reservable_stock} live</td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>
                      {p.eta_minutes}m (worst {p.worst_case_eta_minutes}m)
                    </td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>${Number(p.courier_cost_usd).toFixed(0)}</td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>
                      {p.projected_completion_clock || "Infeasible"}
                    </td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>
                      {p.backfill_minutes}m / {p.changed_assignments_count ?? 0} chg
                    </td>
                    <td>
                      <span className={p.promise_preserved ? "badge badge-emerald" : "badge badge-crimson"}>
                        {p.promise_preserved ? `✓ Holds (≤ ${p.promised_clock})` : "⚠ Misses"}
                      </span>
                    </td>
                    <td style={{ fontFamily: "var(--font-mono)" }}>
                      {p.feasible ? money(p.net_capacity_value_usd) : "—"}
                    </td>
                    <td style={{ fontSize: 12 }}>
                      {p.selected ? (
                        <span className="badge badge-emerald">✓ Recommended</span>
                      ) : (
                        <span style={{ color: "var(--ink-muted)" }}>{p.selection_reason || p.infeasible_reason}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
