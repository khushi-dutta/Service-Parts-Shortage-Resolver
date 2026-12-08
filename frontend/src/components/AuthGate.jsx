import React, { useState } from "react";
import { KeyRound, Play, ShieldCheck, Sparkles } from "lucide-react";

export function AuthGate({ onAuthenticated, authError, loading }) {
  const [role, setRole] = useState("MANAGER");
  const [pin, setPin] = useState("");

  function submit(e) {
    e.preventDefault();
    if (!pin.trim()) return;
    onAuthenticated(role, pin.trim());
  }

  function launchJudgeDemo() {
    const demoPin = role === "ADVISOR" ? "advisor-demo-2026" : "popcorn-demo-2026";
    setPin(demoPin);
    onAuthenticated(role, demoPin);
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
        style={{ maxWidth: 460, width: "100%", padding: "26px 28px" }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 10 }}>
          <div className="brand-mark">P</div>
          <div>
            <h1 style={{ margin: 0, fontSize: "1.18rem" }}>Popcorn · Service Parts &amp; Bay Recovery</h1>
            <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
              Autonomous Recovery Agent designed for Tekion ARC &amp; APC
            </div>
          </div>
        </div>

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 14 }}>
          <span className="badge badge-emerald">OR-Tools CP-SAT</span>
          <span className="badge badge-accent">LangGraph HITL (&gt;$75)</span>
          <span className="badge badge-stone">Circular + Companion</span>
        </div>

        <p style={{ fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.5, marginBottom: 16 }}>
          Server-enforced JWT session access. Service Advisors plan recoveries and coordinate customer updates;
          Service Managers authorize transfers above $75 and reconcile holds.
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
            <option value="MANAGER">Service Manager (Full Approval &amp; Reconcile)</option>
            <option value="ADVISOR">Service Advisor (Plan &amp; Customer Updates)</option>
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

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <button type="submit" className="btn btn-primary" disabled={loading || !pin.trim()}>
            <ShieldCheck size={14} /> Sign in
          </button>
          <button
            type="button"
            className="btn"
            disabled={loading}
            title="Launch Judge Demo with local demo credentials"
            onClick={launchJudgeDemo}
          >
            <Play size={13} /> Launch Judge Demo
          </button>
        </div>

        <div
          style={{
            marginTop: 14,
            paddingTop: 12,
            borderTop: "1px solid var(--border-hairline)",
            fontSize: 11.5,
            color: "var(--ink-muted)",
            display: "flex",
            alignItems: "center",
            gap: 6,
          }}
        >
          <Sparkles size={12} style={{ color: "var(--accent)", flexShrink: 0 }} />
          <span>Demo PINs: Manager (`popcorn-demo-2026`) · Advisor (`advisor-demo-2026`)</span>
        </div>
      </form>
    </div>
  );
}
