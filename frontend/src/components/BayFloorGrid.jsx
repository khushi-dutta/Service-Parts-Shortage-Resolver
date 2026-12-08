import React from "react";
import { Play, Wrench } from "lucide-react";

export function BayFloorGrid({
  repairOrders = [],
  bayFilter,
  setBayFilter,
  filteredBays,
  selectedBayDetail,
  setSelectedBayDetail,
  setSelectedRo,
  setActiveView,
  runScenario,
  setCustomForm,
  setCustomOpen,
}) {
  const order = repairOrders.find((ro) => ro.id === selectedBayDetail?.current_ro_id);
  return (
    <div className="split-12">
      <div className="card">
        <div className="card-header">
          <div className="card-eyebrow">
            <Wrench size={13} />
            20-bay dealership floor
          </div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {["ALL", "ACTIVE", "STALLED", "RECOVERED", "LOCKED_VIP"].map((f) => (
              <button
                key={f}
                className={`btn btn-sm ${bayFilter === f ? "btn-primary" : ""}`}
                onClick={() => setBayFilter(f)}
              >
                {f}
              </button>
            ))}
          </div>
        </div>

        <div className="bay-grid">
          {filteredBays.map((bay) => (
            <button
              type="button"
              key={bay.id}
              aria-pressed={selectedBayDetail?.id === bay.id}
              className={[
                "bay-tile",
                bay.status === "STALLED"
                  ? "bay-stalled"
                  : bay.status === "RECOVERED"
                  ? "bay-recovered"
                  : bay.status === "LOCKED_VIP"
                  ? "bay-vip"
                  : "",
                selectedBayDetail?.id === bay.id ? "bay-selected" : "",
              ].join(" ")}
              onClick={() => setSelectedBayDetail(bay)}
            >
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
                <strong style={{ fontFamily: "var(--font-mono)" }}>{bay.label}</strong>
                <span
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: 9.5,
                    color:
                      bay.status === "STALLED"
                        ? "var(--crimson)"
                        : bay.status === "RECOVERED"
                        ? "var(--emerald)"
                        : bay.status === "LOCKED_VIP"
                        ? "var(--accent)"
                        : "var(--ink-faint)",
                    fontWeight: 700,
                  }}
                >
                  {bay.status}
                </span>
              </div>
              <div style={{ fontSize: 11.5 }}>{bay.current_ro_id}</div>
              <div style={{ fontSize: 10.5, color: "var(--ink-faint)", marginTop: 2 }}>
                {bay.technician?.name}
              </div>
            </button>
          ))}
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <div className="card-eyebrow">Bay inspector</div>
          <span className="badge badge-accent">{selectedBayDetail?.label || "Bay 04"}</span>
        </div>
        {selectedBayDetail ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div>
              <div className="meta-label">Assigned Repair Order</div>
              <div className="meta-val">{selectedBayDetail.current_ro_id}</div>
              {order && <div style={{ fontSize: 13, lineHeight: 1.7, marginTop: 8 }}><strong>{order.vehicle}</strong><br/>{order.customer_name}<br/>{order.required_part_id} · {order.duration_minutes}m · {order.scheduled_window}<p>{order.notes}</p></div>}
            </div>
            <div>
              <div className="meta-label">Lift Hardware</div>
              <div style={{ fontSize: 13.5 }}>{selectedBayDetail.lift_type}</div>
            </div>
            <div>
              <div className="meta-label">Technician &amp; Certifications</div>
              <div style={{ fontSize: 13.5, marginBottom: 6 }}>
                {selectedBayDetail.technician?.name}
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                {(selectedBayDetail.technician?.certifications || []).map((cert) => (
                  <span key={cert} className="badge badge-emerald">
                    {cert}
                  </span>
                ))}
              </div>
            </div>
            {selectedBayDetail.bay_number === 4 || selectedBayDetail.bay_number === 7 ? (
              <button
                className="btn btn-primary"
                onClick={() => {
                  const targetRo = selectedBayDetail.bay_number === 7 ? "RO #4840" : "RO #4821";
                  setSelectedRo(targetRo);
                  setActiveView("console");
                  runScenario(
                    selectedBayDetail.bay_number === 7 ? "safety_critical_vip" : "bay04_standard",
                    targetRo
                  );
                }}
              >
                <Play size={13} /> Simulate Recovery on {selectedBayDetail.label}
              </button>
            ) : (
              <button
                className="btn"
                onClick={() => {
                  if (order) setSelectedRo(order.id);
                  setCustomForm((prev) => ({ ...prev, bayId: selectedBayDetail.id, durationMinutes: order?.duration_minutes || 150, labourRate: order?.labour_rate || 165, vin: order?.vin || "" }));
                  setCustomOpen(true);
                  setActiveView("console");
                }}
              >
                <Play size={13} /> Open Custom Lab for {selectedBayDetail.label}
              </button>
            )}
          </div>
        ) : (
          <div style={{ color: "var(--ink-muted)", fontSize: 13 }}>
            Click any bay tile to inspect certifications and active repair order.
          </div>
        )}
      </div>
    </div>
  );
}
