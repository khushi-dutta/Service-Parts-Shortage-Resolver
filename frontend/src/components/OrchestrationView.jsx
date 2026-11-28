import React from "react";
import { Database, Play, Wrench } from "lucide-react";
import { BayFloorDonutChart, InventoryStockChart } from "./Charts";

export function OrchestrationView({
  dashboard,
  stepMap,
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
  return (
    <>
      {/* 4-Node LangGraph Pipeline */}
      <div className="pipeline-grid">
        {[
          {
            key: "Stall Detector",
            eyebrow: "01 · STALL DETECTOR",
            inText: "RO ID, ETA, local stock",
            outText: "Confirmed shortage event",
          },
          {
            key: "Sourcing Agent",
            eyebrow: "02 · SOURCING AGENT",
            inText: "Part ID, qty, store geo",
            outText: "Ranked cost & ETA options",
          },
          {
            key: "CP-SAT Solver",
            eyebrow: "03 · CP-SAT SOLVER",
            inText: "Stock, bays, tech certs, SLA",
            outText: "Feasible revised schedule",
          },
          {
            key: "Fallback Agent",
            eyebrow: "04 · FALLBACK AGENT",
            inText: "No viable stock/schedule",
            outText: "Backorder & human handoff",
          },
        ].map((node) => {
          const st = stepMap[node.key];
          return (
            <div
              key={node.key}
              className={`pipeline-card ${
                st?.status === "COMPLETED"
                  ? "active-node"
                  : st?.status === "BLOCKED" || st?.status === "ESCALATED"
                  ? "alert-node"
                  : ""
              }`}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span className="card-eyebrow">{node.eyebrow}</span>
                <span className={st ? "badge badge-emerald" : "badge badge-stone"}>
                  {st ? `${st.duration_ms}ms` : "STANDBY"}
                </span>
              </div>
              <div className="pipeline-io">
                <strong>In:</strong> {node.inText}
              </div>
              <div className="pipeline-io">
                <strong>Out:</strong> {node.outText}
              </div>
              {st && <div style={{ fontSize: 12, color: "var(--ink-secondary)" }}>{st.summary}</div>}
            </div>
          );
        })}
      </div>

      {/* Floor Analytics Row: Bay Utilization Donut + Network Inventory Stock Chart */}
      <div className="split-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-eyebrow">20-BAY CAPACITY DISTRIBUTION</div>
              <div className="card-subtitle">Real-time service lift status breakdown</div>
            </div>
            <span className="badge badge-emerald">Live Floor</span>
          </div>
          <BayFloorDonutChart bays={dashboard?.bays || []} />
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-eyebrow">NETWORK SKU STOCK HEALTH</div>
              <div className="card-subtitle">Live availability vs. TTL locks &amp; cache drift</div>
            </div>
            <span className="badge badge-accent">3 Stores</span>
          </div>
          <InventoryStockChart inventory={dashboard?.inventory || []} />
        </div>
      </div>

      {/* 20-Bay Floor Matrix + Bay Inspector */}
      <div className="split-12">
        <div className="card">
          <div className="card-header">
            <div className="card-eyebrow">
              <Wrench size={13} />
              20-BAY DEALERSHIP FLOOR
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
            <div className="card-eyebrow">BAY INSPECTOR</div>
            <span className="badge badge-accent">{selectedBayDetail?.label || "Bay 04"}</span>
          </div>
          {selectedBayDetail ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div>
                <div className="meta-label">Assigned Repair Order</div>
                <div className="meta-val">{selectedBayDetail.current_ro_id}</div>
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
                    const targetRo =
                      selectedBayDetail.bay_number === 7 ? "RO #4840" : "RO #4821";
                    setSelectedRo(targetRo);
                    setActiveView("console");
                    runScenario(
                      selectedBayDetail.bay_number === 7
                        ? "safety_critical_vip"
                        : "bay04_standard",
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
                    setCustomForm((prev) => ({ ...prev, bayId: selectedBayDetail.id }));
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

      {/* 3-Store Inventory Table */}
      <div className="card">
        <div className="card-header">
          <div className="card-eyebrow">
            <Database size={13} />
            3-STORE NETWORK INVENTORY MATRIX
          </div>
        </div>
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>Part SKU</th>
                <th>Description</th>
                <th>Store</th>
                <th>Cached</th>
                <th>Live</th>
                <th>Reserved</th>
                <th>Available</th>
              </tr>
            </thead>
            <tbody>
              {(dashboard?.inventory || []).map((inv) => (
                <tr key={inv.id}>
                  <td style={{ fontFamily: "var(--font-mono)", fontWeight: 700 }}>{inv.part_id}</td>
                  <td>
                    {inv.part_name}{" "}
                    {inv.safety_critical && (
                      <span className="badge badge-crimson" style={{ marginLeft: 6 }}>
                        SAFETY
                      </span>
                    )}
                  </td>
                  <td style={{ fontFamily: "var(--font-mono)" }}>{inv.store_id}</td>
                  <td style={{ fontFamily: "var(--font-mono)" }}>{inv.cached_qty}</td>
                  <td style={{ fontFamily: "var(--font-mono)" }}>{inv.live_qty}</td>
                  <td style={{ fontFamily: "var(--font-mono)" }}>{inv.reserved_qty}</td>
                  <td>
                    <span
                      className={
                        inv.available_qty > 0 ? "badge badge-emerald" : "badge badge-crimson"
                      }
                    >
                      {inv.available_qty} avail
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
