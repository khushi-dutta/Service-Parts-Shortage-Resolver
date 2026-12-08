import React from "react";

export function NhtsaEvidence({ evidence }) {
  const live = evidence.recall_status === "live";
  const demo = evidence.recall_status === "demo_fallback";
  return (
    <div style={{ fontSize: 12, marginTop: 8 }} aria-label="NHTSA evidence">
      <strong>{evidence.vehicle_label || "Vehicle identity unavailable"}</strong>
      <div>{evidence.fitment_note}</div>
      <div style={{ margin: "8px 0" }}>
        <span className={`badge ${live ? "badge-emerald" : "badge-amber"}`}>
          {live ? "Live model-level data" : demo ? "Demo fallback — Not live recall data" : "Recall status unknown"}
        </span>
      </div>
      <div>{evidence.source}</div>
      {evidence.checked_at && <div>Lookup attempted: {new Date(evidence.checked_at).toLocaleString()}</div>}
      {evidence.recalls_fetched_at && <div>Recall data retrieved: {new Date(evidence.recalls_fetched_at).toLocaleString()}</div>}
      {live && <p>{evidence.potential_campaigns_count} potentially relevant campaign(s); showing {(evidence.recalls_preview || []).length}.</p>}
      {!live && <p>Live campaign count unavailable. This does not mean the vehicle has no recalls.</p>}
      <p>{evidence.recall_note}</p>
      {(evidence.recalls_preview || []).map((item, index) => (
        <div key={`${item.campaign}-${index}`} style={{ borderTop: "1px solid var(--border-hairline)", padding: "8px 0" }}>
          <strong>{item.is_demo ? "Demo fixture: " : "Campaign: "}{item.campaign}</strong>
          <div>{item.component}</div>
          {item.report_received_date && <div>Reported: {item.report_received_date}</div>}
          <div>{item.summary}</div>
          {item.remedy && <details><summary>Manufacturer remedy</summary><p>{item.remedy}</p></details>}
          {!item.is_demo && item.source_url && <a href={item.source_url} target="_blank" rel="noopener noreferrer">View NHTSA campaign record</a>}
        </div>
      ))}
      <a href="https://www.nhtsa.gov/recalls" target="_blank" rel="noopener noreferrer">Verify this VIN on NHTSA</a>
    </div>
  );
}
