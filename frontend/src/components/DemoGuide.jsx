import React from "react";
import { Overlay } from "./Overlay";
import { ArrowRight, Database, Play } from "lucide-react";

export function DemoGuide({ role, dashboard, loading, onClose, onLoad, onLaunch }) {
  const manager = role === "MANAGER";
  const live = dashboard?.integration_mode === "live";
  const cards = [
    ["Recovery and schedule", "Run a real solver plan, expand evidence, compare suppliers, and test courier delays.", "scenario", manager ? "judge_case" : "bay04_standard"],
    ["Manager approval", manager ? "Approve the $92 transfer, book a demo courier, send an update, and complete the repair." : "See a transfer above $75 pause for manager authorization. Switch roles to approve.", "scenario", "transfer_above_75"],
    ["Reservation reconciliation", "Create an uncertain reservation, then open Diagnostics to verify and release the hold.", "scenario", "uncertain_reservation"],
    ["Shop floor and stock", "Inspect all 20 bays and their repair orders, filter statuses, and explore three-store inventory.", "view", "floor"],
    ["Capacity model", "Compare small, flagship, and large dealership presets; adjust sliders to update the charts.", "view", "economics"],
    ["Diagnostics and history", "Inspect solver JSON, audit history, synthetic alert examples, and sourced Tekion evidence.", "view", "diagnostics"],
    ["Custom shortage lab", "Change delivery time, technician availability, customer promise, and VIN evidence.", "tool", "custom"],
    ["Beat Popcorn", "Compare your manual supplier and job choices with the solver using the current scenario.", "tool", "challenge"],
    ["CSV dealership import", manager ? "Load the sample EV dealership CSV and solve it in an isolated sandbox." : "Import is manager-only. Explore the custom lab or switch to manager to import.", "tool", manager ? "csv" : "custom"],
    ["Tekion APC contracts", "Inspect the integration request and response examples for the selected repair order.", "tool", "apc"],
    ["Advisor assistant", "Ask why a supplier was chosen or how a delay affects the pickup promise.", "assistant", ""],
    ["Customer journey", "Run a routine plan, then open Customer Companion Preview to test the signed phone link and pickup confirmation.", "scenario", "bay04_standard"],
  ];
  return <Overlay title="Judge demo guide" wide onClose={onClose}>
    <p>Signed in as <strong>{manager ? "Service manager" : "Service advisor"}</strong>. Fixtures are synthetic; solver runs and role checks use the working application.</p>
    <div className="demo-dataset">
      <Database size={22} /><div><strong>{dashboard?.demo_showcase_loaded ? "Showcase dataset loaded" : "Prepare your dealership showcase"}</strong>
      <p>20 bay records, repair-order details, 18 extra stock rows, 24 historical runs, and 3 alert examples. Existing operational data is preserved.</p>
      {manager && !live ? <button className="btn btn-primary" disabled={loading} onClick={onLoad}>{loading ? "Loading…" : "Load showcase data"}</button> : <p>{live ? "Demo data loading is unavailable in live mode." : "A manager can load the shared dataset. All viewing and advisor workflows below are available now."}</p>}</div>
    </div>
    <p className="workspace-note">For a repeatable fresh run, use Reset in the workspace, then load the showcase again. Reservations and stock changes persist between scenarios. Customer messages and courier actions are simulated.</p>
    <div className="demo-guide-grid">{cards.map(([title, description, kind, value]) => <article className="demo-guide-card" key={title}>
      <h3>{title}</h3><p>{description}</p><button className="btn" disabled={loading || (live && kind === "scenario")} onClick={() => onLaunch(kind, value)}><Play size={13} />Explore {title}<ArrowRight size={13} /></button>
    </article>)}</div>
  </Overlay>;
}
