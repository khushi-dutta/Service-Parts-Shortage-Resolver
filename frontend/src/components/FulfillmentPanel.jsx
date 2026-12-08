import React, { useState } from "react";
import { MessageSquare, Truck, XCircle } from "lucide-react";
import { apiJson } from "../api/client";
import { LIFECYCLE_STAGE_LABELS, hasSchedule, integrationModeLabel } from "../presentation";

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

  return (
    <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* Fulfillment & Provider Reference Section */}
      {canFulfill && (
        <div
          style={{
            paddingBottom: 12,
            borderBottom: "1px solid var(--border-hairline)",
          }}
        >
          <div className="card-header" style={{ marginBottom: 8 }}>
            <div className="card-eyebrow">
              <Truck size={13} />
              RESERVATION &amp; DISPATCH LIFECYCLE
            </div>
            <span className="badge badge-stone">
              {integrationModeLabel(resolution?.integration_mode)}
            </span>
          </div>
          <div style={{ fontSize: 12.5, color: "var(--ink-secondary)", display: "flex", flexDirection: "column", gap: 4, marginBottom: 10 }}>
            <div>
              Operation ID: <strong style={{ fontFamily: "var(--font-mono)" }}>{lockId}</strong>
              {providerRef && (
                <>
                  {" "}· Provider ref: <strong style={{ fontFamily: "var(--font-mono)" }}>{providerRef}</strong>
                </>
              )}
            </div>
            {receipt.courier_id && (
              <div>
                Courier reference <strong style={{ fontFamily: "var(--font-mono)" }}>{receipt.courier_id}</strong> ·{" "}
                <span className="badge badge-accent">{receipt.courier_status || "DISPATCHED"}</span>
              </div>
            )}
            {receipt.message_id && (
              <div>
                Message reference <strong style={{ fontFamily: "var(--font-mono)" }}>{receipt.message_id}</strong> ·{" "}
                <strong>{receipt.message_status}</strong>
              </div>
            )}
            {receipt.repair_completed && (
              <div>
                <span className="badge badge-emerald">REPAIR COMPLETED</span>
              </div>
            )}
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            {action && (
              <button className="btn btn-primary btn-sm" disabled={pending} onClick={() => runFulfillment(action)}>
                {actionLabel}
              </button>
            )}
            {!receipt.courier_id && receipt.courier_status !== "DISPATCH_PENDING" && (
              <button className="btn btn-sm" disabled={pending} onClick={() => runFulfillment("queue-dispatch")}>
                Queue dispatch (Pending)
              </button>
            )}
            {receipt.courier_id && !receipt.part_delivered && action !== "mark-delivered" && (
              <button className="btn btn-sm" disabled={pending} onClick={() => runFulfillment("mark-delivered")}>
                Mark part delivered
              </button>
            )}
            {!receipt.repair_completed && activeLock?.status !== "CANCELLED" && (
              <button className="btn btn-danger btn-sm" disabled={pending} onClick={runCancelLock}>
                <XCircle size={12} /> Cancel reservation
              </button>
            )}
            <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>
              Stage:{" "}
              <strong>
                {LIFECYCLE_STAGE_LABELS[receipt.lifecycle_stage || activeLock?.lifecycle_stage || resolution?.lifecycle_stage] ||
                  resolution?.lifecycle_stage}
              </strong>
              {!receipt.part_delivered && " · Delivery receipt required before repair completion"}
            </span>
          </div>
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
      )}

      {/* Customer SMS Draft Preview */}
      <div>
        <div className="card-header" style={{ marginBottom: 8 }}>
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
            `Customer update draft will be prepared once ${selectedRo} plan is evaluated.`}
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
            {resolution?.customer_sms?.pickup_promise || "Same Day Target"}
          </span>
          <button
            className={`btn btn-sm ${smsConfirmed ? "" : "btn-primary"}`}
            disabled={!resolution || smsConfirmed || loading}
            onClick={handleAcknowledgeSms}
          >
            {smsConfirmed ? "Simulated reply recorded ✓" : "Simulate Customer Reply"}
          </button>
        </div>
      </div>
    </div>
  );
}
