import React, { useState } from "react";
import { ArrowRight, KeyRound, ShieldCheck, UserRound, Workflow } from "lucide-react";

export function AuthGate({ onAuthenticated, authError, loading }) {
  const [role, setRole] = useState("MANAGER");
  const [pin, setPin] = useState("");
  function launch(demoRole) {
    setRole(demoRole);
    onAuthenticated(demoRole, demoRole === "MANAGER" ? "popcorn-demo-2026" : "advisor-demo-2026");
  }
  return <main className="auth-page">
    <form className="auth-card" onSubmit={(e) => { e.preventDefault(); if (pin.trim()) onAuthenticated(role, pin.trim()); }}>
      <div className="auth-brand"><span className="brand-mark"><Workflow size={22} /></span><div><strong>Popcorn</strong><span>Designed for Tekion ARC & APC</span></div></div>
      <h1>Fixed-ops recovery desk</h1>
      <p className="auth-description">Orchestrate bay recovery, inter-store parts transfers, and customer promises.</p>
      <label className="form-label">Workspace role<select className="select-input" aria-label="Sign-in Role" value={role} onChange={(e) => setRole(e.target.value)}>
        <option value="MANAGER">Service manager</option><option value="ADVISOR">Service advisor</option></select></label>
      <label className="form-label">{role === "MANAGER" ? "Manager PIN" : "Advisor PIN"}<div className="auth-input"><KeyRound size={16}/><input className="input-text" type="password" aria-label="Session PIN" placeholder="Enter your workspace PIN" autoComplete="current-password" value={pin} onChange={(e) => setPin(e.target.value)} /></div></label>
      <p className="workspace-note" style={{ marginTop: 4, marginBottom: 10 }}>Demo PINs — Manager: <code>popcorn-demo-2026</code> · Advisor: <code>advisor-demo-2026</code></p>
      {authError && <p className="auth-error" role="alert">{authError}</p>}
      <button type="submit" className="btn btn-primary auth-submit" disabled={loading || !pin.trim()}>{loading ? "Signing in…" : "Sign in"}<ArrowRight size={16}/></button>
      <div className="auth-divider"><span>Or launch an instant demo</span></div>
      <button type="button" className="demo-role" disabled={loading} onClick={() => launch("MANAGER")} aria-label="Launch Judge Demo">
        <ShieldCheck size={20}/><span><strong>Service manager</strong><small>Approve transfers over $75 and reconcile holds</small></span><ArrowRight size={16}/>
      </button>
      <button type="button" className="demo-role" disabled={loading} onClick={() => launch("ADVISOR")}>
        <UserRound size={20}/><span><strong>Service advisor</strong><small>Plan recovery and coordinate customer updates</small></span><ArrowRight size={16}/>
      </button>
      <div className="auth-footer"><span className="pulse-dot"/>Simulation environment · Local dealer catalog</div>
    </form>
    <p className="auth-footnote">A Popcorn prototype for connected service operations.</p>
  </main>;
}
