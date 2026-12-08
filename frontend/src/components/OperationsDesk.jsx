import React, { useCallback, useEffect, useState } from "react";
import { apiJson } from "../api/client";
import { AppointmentDesk } from "./AppointmentDesk";
import { DocumentDesk } from "./DocumentDesk";
import { LotWalkDesk } from "./LotWalkDesk";

export function OperationsDesk({ section, token, role }) {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const refresh = useCallback(async () => {
    try { setData(await apiJson("/api/operations", { token, role })); }
    catch (e) { setError(e.message); }
  }, [token, role]);
  useEffect(() => { refresh(); }, [refresh]);
  async function mutate(path, body, message) {
    setBusy(true); setError(""); setNotice("");
    try {
      const next = await apiJson(`/api/operations${path}`, { method: "POST", token, role, body });
      setData(next); setNotice(message || "Saved successfully."); return next;
    } catch (e) { setError(e.message); return null; }
    finally { setBusy(false); }
  }
  return <div className="operations-desk">
    <div className="card operations-banner"><div><strong>Theme 1 operations sandbox</strong><p>Persistent local workspace shared by your dealership roles. Appointment resources are separate from the recovery demo; no external DMS or DMV writes.</p></div>
      <button className="btn" disabled={busy} onClick={refresh}>Refresh operations</button>
      {role === "MANAGER" && <button className="btn" disabled={busy} onClick={() => { if (window.confirm("Reset appointments, document reviews, and lot updates in this demo workspace?")) mutate("/reset", undefined, "Theme 1 demo reset."); }}>Reset operations demo</button>}
    </div>
    {error && <p className="card-crimson operation-feedback" role="alert">{typeof error === "string" ? error : JSON.stringify(error)}</p>}
    {notice && <p className="card-emerald operation-feedback" role="status">{notice}</p>}
    {!data ? <p>Loading operations workspace…</p> : <>
      {section === "appointments" && <AppointmentDesk data={data} mutate={mutate} busy={busy} role={role} />}
      {section === "documents" && <DocumentDesk data={data} mutate={mutate} busy={busy} role={role} />}
      {section === "lot" && <LotWalkDesk data={data} mutate={mutate} busy={busy} token={token} role={role} />}
      <details className="card operation-history"><summary>Operations activity · {data.events.length} events</summary>{data.events.slice(0, 12).map((event, i) => <p key={i}><time>{new Date(event.at).toLocaleTimeString()}</time> · {event.action} <span className="meta-label">{event.role}</span></p>)}</details>
    </>}
  </div>;
}
