import React, { useState } from "react";
import { Copy, CheckCircle2 } from "lucide-react";
import { humanStatus } from "../presentation";

export function DecisionInspector({ resolution }) {
  const [copyState, setCopyState] = useState("");
  const json = JSON.stringify(resolution || {}, null, 2);
  const tokens = json.split(/("(?:\\.|[^"\\])*"\s*:|"(?:\\.|[^"\\])*"|\btrue\b|\bfalse\b|\bnull\b|-?\d+(?:\.\d+)?)/g);
  async function copy() {
    try { await navigator.clipboard.writeText(json); setCopyState("Copied"); }
    catch { setCopyState("Copy unavailable. Select the JSON to copy manually."); }
  }
  return <section className="card" aria-label="Decision inspector">
    <div className="card-header"><div><h2>Decision inspector</h2><p className="card-subtitle">Follow the reasoning alongside the original solver response.</p></div>
      <button className="btn btn-sm" disabled={!resolution} onClick={copy}><Copy size={14} />Copy JSON</button></div>
    <div className="decision-inspector"><div>
      {!resolution && <p>Run a recovery plan to inspect its evidence.</p>}
      {(resolution?.steps || []).map((step, i) => <div className="evidence-check" key={i}><CheckCircle2 size={16} /><div><strong>{humanStatus(step.node)}</strong><p>{step.summary}</p><span className="meta-label">{humanStatus(step.status)} · {step.duration_ms}ms</span></div></div>)}
    </div><div><pre aria-label="Solver response JSON"><code>{tokens.map((token, i) => <span key={i} className={token.trim().endsWith(":") ? "json-key" : "json-value"}>{token}</span>)}</code></pre><p role="status">{copyState}</p></div></div>
  </section>;
}
