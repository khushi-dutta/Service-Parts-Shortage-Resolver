import React from "react";
import { Database } from "lucide-react";
import { BayFloorDonutChart, InventoryStockChart } from "./Charts";
import { BayFloorGrid } from "./BayFloorGrid";

export function OrchestrationView({
  dashboard,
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
      <BayFloorGrid repairOrders={dashboard?.repair_orders || []}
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
      <div className="split-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-eyebrow">20-bay capacity distribution</div>
              <div className="card-subtitle">Current service bay status across the shop</div>
            </div>
            <span className="badge badge-emerald">Shop Floor</span>
          </div>
          <BayFloorDonutChart bays={dashboard?.bays || []} />
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-eyebrow">Network part availability</div>
              <div className="card-subtitle">Available stock vs. held units and stale cache counts</div>
            </div>
            <span className="badge badge-accent">3 Stores</span>
          </div>
          <InventoryStockChart inventory={dashboard?.inventory || []} />
        </div>
      </div>



      <div className="card">
        <div className="card-header">
          <div className="card-eyebrow">
            <Database size={13} />
            3-store network inventory matrix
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
                        Safety
                      </span>
                    )}
                  </td>
                  <td style={{ fontFamily: "var(--font-mono)" }}>{inv.store_id}</td>
                  <td style={{ fontFamily: "var(--font-mono)" }}>{inv.cached_qty}</td>
                  <td style={{ fontFamily: "var(--font-mono)" }}>{inv.live_qty}</td>
                  <td style={{ fontFamily: "var(--font-mono)" }}>{inv.reserved_qty}</td>
                  <td>
                    <span className={inv.available_qty > 0 ? "badge badge-emerald" : "badge badge-crimson"}>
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
