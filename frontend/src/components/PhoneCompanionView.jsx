import React, { useCallback, useEffect, useState } from "react";
import { Camera, CheckCircle2, Leaf, PhoneCall, Recycle, RefreshCw, Smartphone } from "lucide-react";

export function PhoneCompanionView({ roId, companionToken: propToken }) {
  const [status, setStatus] = useState(null);
  const [loading, setLoading] = useState(true);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState("");
  const [authFailed, setAuthFailed] = useState(false);
  const [sseLive, setSseLive] = useState(false);

  const decodedRo = decodeURIComponent(roId || "RO #4821");
  const companionToken =
    propToken ||
    (typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("token") || "" : "");

  const fetchStatus = useCallback(async () => {
    if (!companionToken) {
      setError("Signed customer companion link required. Scan the latest QR code from your service advisor.");
      setAuthFailed(true);
      setLoading(false);
      return;
    }
    try {
      const resp = await fetch(
        `/api/companion/${encodeURIComponent(decodedRo)}?token=${encodeURIComponent(companionToken)}`
      );
      if (!resp.ok) {
        let detail = `Status ${resp.status}`;
        try {
          const errJson = await resp.json();
          if (errJson?.detail) detail = errJson.detail;
        } catch {
          // ignore
        }
        if (resp.status === 401 || resp.status === 403 || resp.status === 404) {
          setAuthFailed(true);
        }
        throw new Error(detail);
      }
      const data = await resp.json();
      setStatus(data);
      setError("");
      setAuthFailed(false);
    } catch (err) {
      setError(err.message || "Unable to load repair status");
    } finally {
      setLoading(false);
    }
  }, [companionToken, decodedRo]);

  useEffect(() => {
    fetchStatus();
    if (!companionToken || authFailed) return undefined;
    const timer = setInterval(fetchStatus, 2500);
    return () => clearInterval(timer);
  }, [companionToken, authFailed, fetchStatus]);

  useEffect(() => {
    if (!companionToken || authFailed || typeof EventSource === "undefined") return undefined;
    const es = new EventSource(
      `/api/companion/${encodeURIComponent(decodedRo)}/events?token=${encodeURIComponent(companionToken)}`
    );
    es.onopen = () => setSseLive(true);
    es.onerror = () => setSseLive(false);
    es.onmessage = () => {
      fetchStatus();
    };
    return () => {
      es.close();
      setSseLive(false);
    };
  }, [companionToken, authFailed, decodedRo, fetchStatus]);

  async function sendConfirm(action, note) {
    if (!companionToken) {
      setError("Signed customer companion link required.");
      return;
    }
    setConfirming(true);
    try {
      const resp = await fetch(
        `/api/companion/${encodeURIComponent(decodedRo)}/confirm?token=${encodeURIComponent(companionToken)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action, note }),
        }
      );
      if (!resp.ok) throw new Error(`Confirm failed (${resp.status})`);
      await fetchStatus();
    } catch (err) {
      setError(err.message);
    } finally {
      setConfirming(false);
    }
  }

  const steps = [
    { num: 1, title: "Part Located & Reserved", sub: `${status?.part_id || "Part"} verified at sister store` },
    { num: 2, title: "EV Shuttle In Transit", sub: `${status?.eta_minutes || 45}m ETA · ${status?.courier_mode || "EV Shuttle"}` },
    { num: 3, title: "Technician Installing", sub: `${status?.bay_id || "Bay 04"} installation & torque check` },
    { num: 4, title: "Ready for Pickup", sub: `Final QC complete · Target ${status?.promised_clock || "13:45"} PT` },
  ];

  const currentStep = status?.step_number ?? 0;
  const confirmation = status?.customer_confirmation;

  return (
    <div
      style={{
        minHeight: "100vh",
        background: "var(--bg-canvas)",
        padding: "18px 14px 40px",
        display: "flex",
        justifyContent: "center",
      }}
    >
      <div style={{ width: "100%", maxWidth: 440, display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="card" style={{ padding: "16px 18px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Smartphone size={16} style={{ color: "var(--accent)" }} />
              <strong style={{ fontSize: 13 }}>Popcorn Service Companion</strong>
            </div>
            <span className={sseLive ? "badge badge-emerald" : "badge badge-stone"}>
              {sseLive ? "● LIVE SYNC" : "SYNCING"}
            </span>
          </div>

          {loading && !status ? (
            <div style={{ color: "var(--ink-muted)", fontSize: 13 }}>Loading live vehicle status...</div>
          ) : error && !status ? (
            <div className="card-crimson" style={{ fontSize: 13 }}>{error}</div>
          ) : (
            <>
              <div style={{ fontSize: 18, fontWeight: 700, letterSpacing: "-0.02em" }}>
                {status?.vehicle}
              </div>
              <div style={{ fontSize: 12.5, color: "var(--ink-muted)", marginTop: 2 }}>
                Hi {status?.customer_name} · {status?.ro_id} · Stage: <strong>{status?.lifecycle_label}</strong>
              </div>

              <div
                style={{
                  marginTop: 12,
                  padding: "10px 12px",
                  borderRadius: 8,
                  background: "var(--bg-subtle)",
                  border: "1px solid var(--border-hairline)",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                }}
              >
                <div>
                  <div className="meta-label">Target Completion</div>
                  <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "var(--font-mono)", color: "var(--emerald)" }}>
                    {status?.promised_clock} PT
                  </div>
                </div>
                {status?.co2_avoided_kg > 0 && (
                  <span className="badge badge-emerald">
                    <Leaf size={11} /> -{status.co2_avoided_kg} kg CO₂e
                  </span>
                )}
              </div>
            </>
          )}
        </div>

        {/* Live 4-Step Repair Progress */}
        <div className="card" style={{ padding: "16px 18px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
            <div className="card-eyebrow">LIVE REPAIR TRACKER</div>
            <button type="button" className="btn btn-sm" onClick={fetchStatus} aria-label="Refresh status">
              <RefreshCw size={12} />
            </button>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {steps.map((s) => {
              const done = currentStep >= s.num;
              const active = currentStep === s.num;
              return (
                <div
                  key={s.num}
                  style={{
                    display: "flex",
                    gap: 10,
                    alignItems: "flex-start",
                    padding: "9px 11px",
                    borderRadius: 8,
                    border: `1px solid ${done ? "var(--emerald-border)" : "var(--border-hairline)"}`,
                    background: done ? "var(--emerald-bg)" : "var(--bg-subtle)",
                  }}
                >
                  <span
                    className={done ? "badge badge-emerald" : "badge badge-stone"}
                    style={{ marginTop: 2 }}
                  >
                    {done ? "✓" : s.num}
                  </span>
                  <div>
                    <div style={{ fontWeight: active ? 700 : 600, fontSize: 13 }}>{s.title}</div>
                    <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 2 }}>{s.sub}</div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Technician Digital MPI Media */}
        <div className="card" style={{ padding: "16px 18px" }}>
          <div className="card-eyebrow" style={{ marginBottom: 8 }}>
            <Camera size={12} /> TECHNICIAN DIGITAL INSPECTION
          </div>
          <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
            <div
              style={{
                width: 96,
                height: 62,
                borderRadius: 6,
                border: "1px solid var(--border-strong)",
                background: "var(--bg-subtle)",
                flexShrink: 0,
              }}
            >
              <svg viewBox="0 0 96 62" style={{ width: "100%", height: "100%" }}>
                <circle cx="48" cy="31" r="18" fill="none" stroke="var(--accent)" strokeWidth="2.5" />
                <circle cx="48" cy="31" r="7" fill="var(--crimson-bg)" stroke="var(--crimson)" strokeWidth="2" />
                <path d="M29 22 C35 12, 55 10, 65 20" fill="none" stroke="var(--emerald)" strokeWidth="2" />
                <text x="8" y="13" fill="var(--ink-muted)" fontSize="7" fontFamily="monospace">
                  MPI #{status?.part_id || "BC-902"}
                </text>
              </svg>
            </div>
            <div style={{ fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.45 }}>
              {status?.mpi_note}
            </div>
          </div>
        </div>

        {/* Interactive Customer Actions (Syncs back to Advisor Desk) */}
        <div className="card" style={{ padding: "16px 18px" }}>
          <div className="card-eyebrow" style={{ marginBottom: 8 }}>YOUR CONFIRMATION</div>
          {confirmation ? (
            <div className="card-emerald" style={{ padding: "10px 12px", fontSize: 12.5 }}>
              <CheckCircle2 size={14} style={{ verticalAlign: "middle", marginRight: 6 }} />
              <strong>Confirmed ({confirmation.action}):</strong> {confirmation.note} — synced to advisor desk.
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <button
                type="button"
                className="btn btn-primary"
                disabled={confirming}
                onClick={() => sendConfirm("CONFIRM_ETA", `Customer approved ${status?.promised_clock || "13:45"} PT pickup window`)}
              >
                <CheckCircle2 size={14} /> Confirm {status?.promised_clock || "13:45"} PT Pickup Window
              </button>
              {status?.circular_offer && (
                <button
                  type="button"
                  className="btn"
                  disabled={confirming}
                  onClick={() =>
                    sendConfirm(
                      "OPT_IN_CIRCULAR",
                      `Opted into Certified Circular Reman (-$${status.circular_offer.customer_savings_usd}, 24-mo warranty)`
                    )
                  }
                >
                  <Recycle size={14} style={{ color: "var(--emerald)" }} /> Opt-in Certified Circular Part (-$
                  {status.circular_offer.customer_savings_usd})
                </button>
              )}
              <button
                type="button"
                className="btn btn-ghost"
                disabled={confirming}
                onClick={() => sendConfirm("REQUEST_CALLBACK", "Customer requested quick advisor callback")}
              >
                <PhoneCall size={13} /> Request Advisor Callback
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
