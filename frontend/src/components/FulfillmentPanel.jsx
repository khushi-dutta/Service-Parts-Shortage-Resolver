import React, { useEffect, useState } from "react";
import { Camera, CheckCircle2, ExternalLink, MessageSquare, QrCode, Smartphone, Truck, XCircle } from "lucide-react";
import { apiJson } from "../api/client";
import { Overlay } from "./Overlay";
import { humanStatus, LIFECYCLE_STAGE_LABELS, hasSchedule, integrationModeLabel } from "../presentation";

export function FulfillmentPanel({
  resolution,
  dashboard,
  selectedRo,
  activeRoObj,
  smsConfirmed,
  handleAcknowledgeSms,
  loading,
  token,
  role,
  refreshDashboard,
}) {
  const lockId = resolution?.lock_id;
  const activeLock = (dashboard?.locks || []).find((lk) => lk.id === lockId);
  const initial = activeLock?.demo_fulfillment;
  const [updatedReceipt, setReceipt] = useState(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [showCompanion, setShowCompanion] = useState(false);
  const [qrInfo, setQrInfo] = useState(null);
  const [qrError, setQrError] = useState("");

  const targetRo = resolution?.ro_id || selectedRo;
  const phoneConfirm = dashboard?.companion_confirmations?.[targetRo];

  useEffect(() => {
    setReceipt(null);
    setError("");
  }, [lockId, targetRo]);

  useEffect(() => {
    if (!showCompanion) return;
    let cancelled = false;
    setQrInfo(null);
    setQrError("");
    const qs = new URLSearchParams({ origin: window.location.origin });
    if (resolution?.sandbox_id) {
      qs.set("sandbox_id", resolution.sandbox_id);
    }
    apiJson(`/api/companion/${encodeURIComponent(targetRo)}/qr?${qs.toString()}`, {
      token,
      role,
    })
      .then((data) => {
        if (!cancelled && data?.svg_data_uri) setQrInfo(data);
      })
      .catch((err) => {
        if (!cancelled) setQrError(err?.message || "Unable to generate signed QR link.");
      });
    return () => {
      cancelled = true;
    };
  }, [showCompanion, targetRo, resolution?.run_id, resolution?.sandbox_id, token, role]);

  const receipt = updatedReceipt || initial || {};
  const canFulfill = Boolean(
    lockId &&
      hasSchedule(resolution) &&
      (resolution?.selected_store?.reservation?.reservation_id || resolution?.provider_reference || activeLock?.provider_reference)
  );

  const action = !receipt.courier_id
    ? "book-courier"
    : !receipt.part_delivered && !receipt.message_id
    ? "send-update"
    : receipt.message_id && receipt.message_status !== "DELIVERED"
    ? "deliver-update"
    : !receipt.part_delivered
    ? "mark-delivered"
    : !receipt.repair_completed
    ? "complete-repair"
    : null;

  const actionLabel = {
    "queue-dispatch": "Queue dispatch request",
    "book-courier": "Book demo courier",
    "send-update": "Queue demo customer update",
    "deliver-update": "Simulate delivery receipt",
    "mark-delivered": "Mark part delivered",
    "complete-repair": "Complete repair",
  }[action];

  async function runCancelLock() {
    if (!lockId) return;
    setPending(true);
    setError("");
    try {
      const data = await apiJson(`/api/locks/${encodeURIComponent(lockId)}/cancel`, {
        method: "POST",
        token,
        role,
      });
      setReceipt(data);
      if (refreshDashboard) await refreshDashboard();
    } catch (err) {
      setError(err.message);
    } finally {
      setPending(false);
    }
  }

  async function runFulfillment(targetAction) {
    if (!lockId || !targetAction) return;
    setPending(true);
    setError("");
    try {
      const data = await apiJson(`/api/locks/${encodeURIComponent(lockId)}/demo-fulfillment/${targetAction}`, {
        method: "POST",
        token,
        role,
      });
      setReceipt(data);
      if (refreshDashboard) await refreshDashboard();
    } catch (err) {
      setError(err.message);
    } finally {
      setPending(false);
    }
  }

  const providerRef =
    resolution?.provider_reference ||
    resolution?.selected_store?.reservation?.provider_reference ||
    resolution?.selected_store?.reservation?.reservation_id ||
    activeLock?.provider_reference;

  const currentStage =
    receipt.lifecycle_stage || activeLock?.lifecycle_stage || resolution?.lifecycle_stage || "PROPOSED";
  const companionStep = receipt.repair_completed
    ? 4
    : receipt.part_delivered
    ? 3
    : receipt.courier_id
    ? 2
    : hasSchedule(resolution)
    ? 1
    : 0;

  return (
    <div className="fulfillment-stack">
        <div className="card fulfillment-card">
          <div className="card-header" style={{ marginBottom: 8 }}>
            <div className="card-eyebrow">
              <Truck size={13} />
              Reservation &amp; dispatch
            </div>
            <span className="badge badge-stone">
              {integrationModeLabel(resolution?.integration_mode)}
            </span>
          </div>
          <ol className="dispatch-stepper">
            {[
              { title: "Plan approved", done: ["RESERVED", "DISPATCH_PENDING", "DISPATCHED", "DELIVERED", "COMPLETED"].includes(currentStage), sub: resolution?.requires_manager_approval ? "Awaiting manager approval" : resolution ? "Approval policy checked" : "Evaluate a recovery plan first" },
              { title: "Part reserved", done: ["RESERVED", "DISPATCH_PENDING", "DISPATCHED", "DELIVERED", "COMPLETED"].includes(currentStage), sub: providerRef || "Awaiting provider confirmation" },
              { title: "Courier dispatched", done: ["DISPATCHED", "DELIVERED", "COMPLETED"].includes(currentStage), sub: receipt.courier_id || "Courier not yet booked" },
              { title: "Part received & repair completed", done: currentStage === "COMPLETED", sub: receipt.part_delivered ? "Part received" : "Delivery receipt required" },
            ].map((step, index) => <li key={step.title} className={step.done ? "done" : "pending"}>
              <span className="step-circle">{step.done ? <CheckCircle2 size={14} /> : index + 1}</span>
              <div><strong>{step.title}</strong><small>{step.sub}</small></div>
            </li>)}
          </ol>
          <div className="dispatch-actions">
            {canFulfill && action && <button className="btn btn-primary" disabled={pending} onClick={() => runFulfillment(action)}>{actionLabel}</button>}
            {!canFulfill && <span className="badge badge-stone">{humanStatus(currentStage)}</span>}
            {canFulfill && !receipt.courier_id && receipt.courier_status !== "DISPATCH_PENDING" && <button className="btn btn-sm" disabled={pending} onClick={() => runFulfillment("queue-dispatch")}>Queue dispatch</button>}
            {canFulfill && receipt.courier_id && !receipt.part_delivered && action !== "mark-delivered" && <button className="btn btn-sm" disabled={pending} onClick={() => runFulfillment("mark-delivered")}>Mark part delivered</button>}
            {canFulfill && !receipt.repair_completed && activeLock?.status !== "CANCELLED" && <button className="btn btn-sm" disabled={pending} onClick={runCancelLock}>Cancel reservation</button>}
          </div>
          {lockId && <details className="dispatch-details"><summary>Reservation details</summary>
            <p>Operation: {lockId}<br/>Status: {humanStatus(currentStage)}<br/>Provider: {providerRef || "Pending"}<br/>Courier reference: {receipt.courier_id || "Pending"}<br/>Message: {humanStatus(receipt.message_status)}<br/>Message reference: {receipt.message_id || "Pending"}</p>
          </details>}
          {resolution?.what_changed?.new_plan_version && (
            <div
              style={{
                marginTop: 8,
                padding: "8px 10px",
                borderRadius: 6,
                background: "var(--bg-subtle)",
                fontSize: 12,
                color: "var(--ink-secondary)",
              }}
            >
              <strong>Customer Status Update Draft (Advisor-approved only):</strong> Hi {activeRoObj?.customer_name || "Customer"},
              due to a supplier courier update ({resolution.what_changed.reason}), your updated completion window is{" "}
              <strong>{resolution.what_changed.new_finish_clock || "being confirmed"}</strong>.
            </div>
          )}
          {error && (
            <p role="alert" style={{ color: "var(--crimson)", fontSize: 12, marginTop: 6 }}>
              {error}
            </p>
          )}
        </div>

      {/* Customer communication */}
      <div className="card fulfillment-card">
        <div className="card-header" style={{ marginBottom: 8 }}>
          <div className="card-eyebrow">
            <MessageSquare size={13} />
            Customer update
          </div>
          <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
            <button
              type="button"
              className={`btn btn-sm ${showCompanion ? "btn-primary" : ""}`}
              onClick={() => setShowCompanion((v) => !v)}
            >
              <Smartphone size={12} /> {showCompanion ? "Hide Companion App" : "Customer Companion Preview"}
            </button>
            <span className="badge badge-emerald">
              {smsConfirmed ? "Demo reply recorded" : humanStatus(resolution?.customer_sms?.status || "DRAFT_NOT_SENT")}
            </span>
          </div>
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
            `Customer update draft will be prepared once ${selectedRo} plan is evaluated.`}
        </div>

        {showCompanion && (
          <Overlay title="Customer portal preview" drawer onClose={() => setShowCompanion(false)}>
          <div className="phone-preview">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8, flexWrap: "wrap", gap: 6 }}>
              <span style={{ fontSize: 11.5, fontWeight: 700, color: "var(--accent)" }}>
                Customer portal preview
              </span>
              <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                {phoneConfirm && (
                  <span className="badge badge-emerald">
                     Phone Confirmed: {humanStatus(phoneConfirm.action)}
                  </span>
                )}
                {qrInfo?.companion_path ? (
                  <a
                    href={qrInfo.companion_path}
                    target="_blank"
                    rel="noreferrer"
                    className="btn btn-sm"
                  >
                    <ExternalLink size={11} /> Open Phone View
                  </a>
                ) : qrError ? (
                  <span className="badge badge-crimson">{qrError}</span>
                ) : (
                  <span className="badge badge-stone">Signing customer link...</span>
                )}
              </div>
            </div>

            {qrInfo?.svg_data_uri && (
              <div
                style={{
                  display: "flex",
                  gap: 12,
                  alignItems: "center",
                  padding: "8px 10px",
                  marginBottom: 10,
                  borderRadius: 8,
                  background: "var(--bg-card)",
                  border: "1px solid var(--border-hairline)",
                  flexWrap: "wrap",
                }}
              >
                <img
                  src={qrInfo.svg_data_uri}
                  alt={`QR code for ${targetRo} phone companion`}
                  style={{
                    width: 148,
                    height: 148,
                    borderRadius: 6,
                    background: "#fff",
                    padding: 8,
                    imageRendering: "pixelated",
                  }}
                />
                <div style={{ flex: 1, minWidth: 180, fontSize: 11.5, color: "var(--ink-secondary)", lineHeight: 1.5 }}>
                  <div style={{ fontWeight: 700, color: "var(--ink-primary)", display: "flex", alignItems: "center", gap: 5 }}>
                    <QrCode size={12} style={{ color: "var(--accent)" }} /> Scan on Phone (Same Wi-Fi)
                  </div>
                  <div style={{ fontFamily: "var(--font-mono)", fontSize: 10.5, wordBreak: "break-all", color: "var(--emerald)" }}>
                    Signed customer link · Expires automatically
                  </div>
                  <div style={{ color: "var(--ink-muted)" }}>
                    Dealership status updates &amp; customer confirmations sync live via SSE.
                  </div>
                </div>
              </div>
            )}

            {/* 4-Stage Customer Progress Bar */}
            <div style={{ display: "grid", gridTemplateColumns: "1fr", gap: 6, marginBottom: 10 }}>
              {[
                { step: 1, label: "Part Located" },
                { step: 2, label: "EV Shuttle Transit" },
                { step: 3, label: "Tech Installing" },
                { step: 4, label: "Ready for Pickup" },
              ].map((st) => {
                const done = companionStep >= st.step;
                return (
                  <div
                    key={st.step}
                    style={{
                      padding: "6px 8px",
                      borderRadius: 6,
                      border: `1px solid ${done ? "var(--emerald-border)" : "var(--border-hairline)"}`,
                      background: done ? "var(--emerald-bg)" : "var(--bg-card)",
                      fontSize: 11,
                      fontWeight: done ? 600 : 400,
                      color: done ? "var(--emerald)" : "var(--ink-muted)",
                    }}
                  >
                    {done ? " " : "○ "}
                    {st.label}
                  </div>
                );
              })}
            </div>

            {/* Technician Digital MPI Inspection Photo Preview */}
            <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
              <div
                style={{
                  width: 96,
                  height: 62,
                  borderRadius: 6,
                  border: "1px solid var(--border-strong)",
                  background: "var(--bg-card)",
                  display: "grid",
                  placeItems: "center",
                  flexShrink: 0,
                }}
                title="Technician Multi-Point Inspection Capture"
              >
                <svg viewBox="0 0 96 62" style={{ width: "100%", height: "100%" }}>
                  <rect width="96" height="62" fill="none" />
                  <circle cx="48" cy="31" r="18" fill="none" stroke="var(--accent)" strokeWidth="2.5" />
                  <circle cx="48" cy="31" r="7" fill="var(--crimson-bg)" stroke="var(--crimson)" strokeWidth="2" />
                  <path d="M29 22 C35 12, 55 10, 65 20" fill="none" stroke="var(--emerald)" strokeWidth="2" />
                  <text x="8" y="13" fill="var(--ink-muted)" fontSize="7" fontFamily="monospace">
                    MPI #{resolution?.part_id || "BC-902"}
                  </text>
                </svg>
              </div>
              <div style={{ flex: 1, minWidth: 180, fontSize: 12, color: "var(--ink-secondary)", lineHeight: 1.45 }}>
                <div style={{ fontWeight: 600, color: "var(--ink-primary)", display: "flex", alignItems: "center", gap: 5 }}>
                  <Camera size={12} style={{ color: "var(--accent)" }} />
                  Technician Inspection Note ({activeRoObj?.bay_id || "BAY-04"})
                </div>
                <div>
                  Technician confirmed replacement {resolution?.part_id || activeRoObj?.required_part_id || "BC-902"} on{" "}
                  {activeRoObj?.vehicle || "customer vehicle"} · dispatched via{" "}
                  <strong>{resolution?.sustainability?.courier_mode || "EV Parts Shuttle"}</strong>. Target finish:{" "}
                  <strong>{resolution?.projected_completion_clock || "13:45"} PT</strong>.
                </div>
              </div>
            </div>
          </div>
          </Overlay>
        )}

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
            {resolution?.customer_sms?.pickup_promise || "Same Day Target"}
          </span>
          <button
            className={`btn btn-sm ${smsConfirmed ? "" : "btn-primary"}`}
            disabled={!resolution || smsConfirmed || loading}
            onClick={handleAcknowledgeSms}
          >
            {smsConfirmed ? (
              <>
                <CheckCircle2 size={12} /> Simulated reply recorded
              </>
            ) : (
              "Simulate Customer Reply"
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
