import React from "react";
import { Database } from "lucide-react";
import { BayFloorDonutChart, InventoryStockChart } from "./Charts";
import { BayFloorGrid } from "./BayFloorGrid";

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
      <BayFloorGrid
        bayFilter={bayFilter}
        setBayFilter={setBayFilter}
        filteredBays={filteredBays}
        selectedBayDetail={selectedBayDetail}
        setSelectedBayDetail={setSelectedBayDetail}
        setSelectedRo={setSelectedRo}
        setActiveView={setActiveView}
        runScenario={runScenario}
        setCustomForm={setCustomForm}
        setCustomOpen={setCustomOpen}
      />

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
