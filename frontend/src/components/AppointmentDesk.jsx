import React, { useState } from "react";
import { CalendarDays, Clock, UserRound, Zap } from "lucide-react";
export const clockTime = minutes => `${String(8 + Math.floor(minutes / 60)).padStart(2,"0")}:${String(minutes % 60).padStart(2,"0")}`;
const offset = time => { const [h, m] = time.split(":").map(Number); return h*60+m-480; };

export function AppointmentDesk({ data, mutate, busy, role }) {
  const [form, setForm] = useState({ customer: "Morgan Ellis", vehicle: "2025 Audi Q5", cert: "BRAKES", duration: 45, arrival: "10:00", promise: "13:00", urgent: false });
  const patch = (key, value) => setForm(prev => ({ ...prev, [key]: value }));
  const event = (action, target="") => mutate("/appointments/event", { action, target, plan_version: data.plan.version }, action === "publish" ? "Dispatch plan published to the local appointment board." : "Schedule automatically replanned.");
  const delayed = data.plan.assignments.filter(a => a.late > 0).length;
  return <>
    <div className="kpi-strip">{[["Booked jobs", data.appointments.filter(a=>a.status==="booked").length], ["Assigned", data.plan.assignments.length], ["Promise risks", delayed], ["Need assignment", data.plan.unscheduled.length]].map(([label,value])=><div className="kpi-card" key={label}><div className="kpi-label">{label}</div><div className="kpi-value">{value}</div></div>)}</div>
    <div className="operations-columns"><section className="card"><div className="card-header"><h2><CalendarDays size={20}/> Appointment intake</h2><span className="badge badge-stone">Demo service day · 08:00–17:00</span></div>
      <form onSubmit={e=>{ e.preventDefault(); mutate("/appointments", { ...form, duration: Number(form.duration), arrival: offset(form.arrival), promise: offset(form.promise) }, "Appointment booked and schedule replanned."); }}>
        <div className="operations-form">
          <label>Customer<input required maxLength={80} value={form.customer} onChange={e=>patch("customer",e.target.value)}/></label>
          <label>Vehicle<input required maxLength={80} value={form.vehicle} onChange={e=>patch("vehicle",e.target.value)}/></label>
          <label>Required certification<select value={form.cert} onChange={e=>patch("cert",e.target.value)}><option>BRAKES</option><option>EV_HV</option><option>DIAGNOSTICS</option></select></label>
          <label>Repair duration (minutes)<input type="number" min="15" max="240" required value={form.duration} onChange={e=>patch("duration",e.target.value)}/></label>
          <label>Arrival time<input type="time" min="08:00" max="16:00" required value={form.arrival} onChange={e=>patch("arrival",e.target.value)}/></label>
          <label>Pickup promise<input type="time" min="08:15" max="17:00" required value={form.promise} onChange={e=>patch("promise",e.target.value)}/></label>
        </div><label className="check-label"><input type="checkbox" checked={form.urgent} onChange={e=>patch("urgent",e.target.checked)}/>Urgent walk-in priority</label>
        <button className="btn btn-primary" disabled={busy} type="submit">Book appointment & optimize</button>
      </form>
      <button className="btn" disabled={busy} onClick={()=>mutate("/appointments", { customer:"Urgent walk-in (demo)", vehicle:"2025 Ioniq 5", cert:"EV_HV", duration:45, arrival:60, promise:150, urgent:true }, "Urgent walk-in inserted; technician and bay assignments replanned.")}><Zap size={14}/>Add demo urgent walk-in</button>
    </section><section className="card"><h2><UserRound size={20}/> Resource availability</h2><p className="card-subtitle">Each pair has a dedicated technician and bay. Changes invalidate published proposals and trigger the agent workflow.</p>
      {data.resources.map(r=><div className="resource-row" key={r.id}><div><strong>{r.technician}</strong><p>{r.bay} · {r.certs.join(" / ")}</p></div><button className={`btn ${r.available ? "" : "btn-danger"}`} disabled={busy} onClick={()=>event("resource_toggle",r.id)}>{r.available ? `Mark ${r.technician} absent` : `Restore ${r.technician}`}</button></div>)}
      <details open><summary>Multi-agent execution trace</summary>{data.plan.trace.map(t=><div className="agent-trace" key={t.agent}><strong>{t.agent}</strong><p>{t.detail}</p></div>)}</details>
    </section></div>
    <section className="card"><div className="card-header"><div><h2><Clock size={20}/> Dispatch board</h2><p className="card-subtitle">Plan v{data.plan.version} · {data.plan.status === "published_locally" ? "Published locally" : "Proposed — awaiting manager publication"} · {data.plan.changed.length} assignments changed</p></div><div className="toolbar-actions"><button className="btn" disabled={busy} onClick={()=>event("replan")}>Re-optimize schedule</button><button className="btn btn-primary" disabled={busy || role !== "MANAGER"} onClick={()=>event("publish")}>Publish dispatch plan</button></div></div>
      {role !== "MANAGER" && <p className="workspace-note">Advisors book and replan; managers publish assignments.</p>}
      <div className="appointment-lanes">{data.resources.map(r=><div className="appointment-lane" key={r.id}><strong>{r.bay}<small>{r.technician}</small></strong><div className="appointment-track">{data.plan.assignments.filter(a=>a.resource_id===r.id).map(a=><div className={`appointment-slot ${a.late ? "late" : ""}`} key={a.id} style={{left:`${a.start/540*100}%`,width:`${(a.end-a.start)/540*100}%`}} title={`${a.id} ${clockTime(a.start)}–${clockTime(a.end)}`}><span>{a.id}</span><small>{clockTime(a.start)}</small></div>)}</div></div>)}</div>
      <div className="table-scroll"><table className="data-table"><thead><tr><th>Appointment</th><th>Customer / vehicle</th><th>Assignment</th><th>Pickup promise</th><th>Status</th><th>Disruptions</th></tr></thead><tbody>{data.appointments.map(a=>{const plan=data.plan.assignments.find(p=>p.id===a.id);return <tr key={a.id}><td>{a.id}{a.urgent && <span className="badge badge-amber">Urgent</span>}</td><td>{a.customer}<small className="table-detail">{a.vehicle} · {a.cert} · {a.duration}m</small></td><td>{plan ? `${plan.bay} · ${plan.technician}` : "Unassigned"}<small className="table-detail">{plan ? `${clockTime(plan.start)}–${clockTime(plan.end)}` : data.plan.unscheduled.find(p=>p.id===a.id)?.reason}</small></td><td>{clockTime(a.promise)}{plan?.late>0 && <span className="badge badge-crimson">{plan.late}m late</span>}</td><td>{a.status.replaceAll("_"," ")}</td><td><div className="toolbar-actions">{a.status==="booked" ? <><button className="btn btn-sm" disabled={busy} onClick={()=>event("no_show",a.id)}>No-show {a.id}</button><button className="btn btn-sm" disabled={busy} onClick={()=>event("parts_delay",a.id)}>Parts +30m {a.id}</button><button className="btn btn-sm" disabled={busy} onClick={()=>event("cancel",a.id)}>Cancel {a.id}</button></> : <button className="btn btn-sm" disabled={busy} onClick={()=>event("restore",a.id)}>Restore {a.id}</button>}</div></td></tr>})}</tbody></table></div>
    </section>
  </>;
}
