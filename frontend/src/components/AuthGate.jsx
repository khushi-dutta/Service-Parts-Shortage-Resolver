import React, { useState } from "react";
import { KeyRound, ShieldCheck } from "lucide-react";

export function AuthGate({ onAuthenticated, authError, loading }) {
  const [role, setRole] = useState("MANAGER");
  const [pin, setPin] = useState("");

  function submit(e) {
    e.preventDefault();
    if (!pin.trim()) return;
    onAuthenticated(role, pin.trim());
  }

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "grid",
        placeItems: "center",
        padding: 24,
        background: "var(--bg-canvas)",
      }}
    >
      <form
        onSubmit={submit}
        className="card"
        style={{ maxWidth: 420, width: "100%", padding: "24px 26px" }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
          <div className="brand-mark">SR</div>
          <div>
            <h1 style={{ margin: 0, fontSize: "1.15rem" }}>Service Parts Shortage Resolver</h1>
            <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
              Sign in to access dealership recovery workspace
            </div>
          </div>
        </div>

        <p style={{ fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.5, marginBottom: 16 }}>
          Server-enforced session access. Service Advisors can plan recoveries and inspect options;
          Service Managers can approve transfers above $75, reconcile holds, and reset the simulation.
        </p>

        <label style={{ display: "block", fontSize: 12, marginBottom: 12 }}>
          Role
          <select
            className="select-input"
            aria-label="Sign-in Role"
            style={{ width: "100%", marginTop: 4 }}
            value={role}
            onChange={(e) => setRole(e.target.value)}
          >
            <option value="MANAGER">Service Manager</option>
            <option value="ADVISOR">Service Advisor</option>
          </select>
        </label>

        <label style={{ display: "block", fontSize: 12, marginBottom: 14 }}>
          {role === "MANAGER" ? "Manager PIN" : "Advisor PIN"}
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 4 }}>
            <KeyRound size={14} style={{ color: "var(--accent)", flexShrink: 0 }} />
            <input
              type="password"
              className="input-text"
              aria-label="Session PIN"
              placeholder="Enter configured server PIN"
              value={pin}
              onChange={(e) => setPin(e.target.value)}
            />
          </div>
        </label>

        {authError && (
          <div className="card-crimson" role="alert" style={{ padding: "8px 11px", fontSize: 12, marginBottom: 12 }}>
            {authError}
          </div>
        )}

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="submit" className="btn btn-primary" disabled={loading || !pin.trim()}>
            <ShieldCheck size={14} /> Sign in
          </button>
          <button
            type="button"
            className="btn"
            disabled={loading}
            title="Use local demo PIN (popcorn-demo-2026)"
            onClick={() => {
              setPin("popcorn-demo-2026");
              onAuthenticated(role, "popcorn-demo-2026");
            }}
          >
            Demo PIN
          </button>
        </div>
      </form>
    </div>
  );
}
