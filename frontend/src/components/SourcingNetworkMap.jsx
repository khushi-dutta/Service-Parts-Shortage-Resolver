import React from "react";
import { Network, ShieldCheck } from "lucide-react";

export function SourcingNetworkMap({
  resolution,
  storeStats,
  activeBayId,
  activePart,
  activeRoObj,
  selectedRo,
}) {
  const vinFitment = resolution?.vin_fitment;
  const vinVerified = Boolean(vinFitment?.fitment_verified);

  return (
    <div className="card">
      <div className="card-header">
        <div className="card-eyebrow">
          <Network size={13} />
          Sourcing topology &amp; revised slots
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          {vinFitment && (
            <span className={vinVerified ? "badge badge-emerald" : "badge badge-crimson"}>
              <ShieldCheck size={11} />
              {vinFitment.fitment_badge}
            </span>
          )}
          <span className="badge badge-stone">Proposed sourcing route</span>
        </div>
      </div>

      {vinFitment && (
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 6,
            marginBottom: 12,
            padding: "8px 10px",
            borderRadius: 8,
            background: "var(--bg-subtle)",
            border: "1px solid var(--border-hairline)",
            alignItems: "center",
          }}
        >
          {vinFitment.vin && (
            <span className="badge badge-stone" style={{ textTransform: "none" }}>
              VIN: {vinFitment.vin}
            </span>
          )}
          {vinFitment.oem_part_number && (
            <span className="badge badge-stone" style={{ textTransform: "none" }}>
              OEM: {vinFitment.oem_part_number}
            </span>
          )}
          {(vinFitment.core_charge_usd !== undefined && vinFitment.core_charge_usd !== null) ||
          (vinFitment.core_deposit_usd !== undefined && vinFitment.core_deposit_usd !== null) ? (
            <span className="badge badge-amber" style={{ textTransform: "none" }}>
              Core Deposit: ${Number(vinFitment.core_charge_usd ?? vinFitment.core_deposit_usd).toFixed(0)}
            </span>
          ) : null}
          {vinFitment.hazmat_class || vinFitment.hazmat !== undefined ? (
            <span
              className={vinFitment.hazmat ? "badge badge-amber" : "badge badge-stone"}
              style={{ textTransform: "none" }}
            >
              {vinFitment.hazmat_class
                ? `Hazmat: ${vinFitment.hazmat_class}`
                : vinFitment.hazmat
                ? "Hazmat Handling Required"
                : "Non-Hazmat"}
            </span>
          ) : null}
          {vinFitment.notes && (
            <span style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>{vinFitment.notes}</span>
          )}
        </div>
      )}

      <div className="chart-surface" style={{ marginBottom: 14 }}>
        <svg viewBox="0 0 640 155" style={{ width: "100%", height: "auto", display: "block" }}>
          <line
            x1="174"
            y1="78"
            x2="258"
            y2="35"
            stroke={
              resolution?.selected_store?.store_id === "STORE-03"
                ? "var(--emerald)"
                : "var(--border-strong)"
            }
            strokeWidth={resolution?.selected_store?.store_id === "STORE-03" ? 2.5 : 1.5}
            strokeDasharray={resolution?.selected_store?.store_id === "STORE-03" ? "0" : "5 4"}
          />
          <line
            x1="174"
            y1="78"
            x2="258"
            y2="121"
            stroke={
              resolution?.selected_store?.store_id === "STORE-02"
                ? "var(--emerald)"
                : "var(--border-strong)"
            }
            strokeWidth={resolution?.selected_store?.store_id === "STORE-02" ? 2.5 : 1.5}
            strokeDasharray={resolution?.selected_store?.store_id === "STORE-02" ? "0" : "5 4"}
          />
          <line
            x1="174"
            y1="78"
            x2="490"
            y2="78"
            stroke={
              resolution?.outcome === "VENDOR_BACKORDER_HANDOFF"
                ? "var(--crimson)"
                : "var(--border-hairline)"
            }
            strokeWidth={resolution?.outcome === "VENDOR_BACKORDER_HANDOFF" ? 2.5 : 1}
            strokeDasharray="4 4"
          />
          <rect
            x="14"
            y="46"
            width="160"
            height="64"
            rx="8"
            fill="var(--bg-card)"
            stroke="var(--border-strong)"
          />
          <text x="26" y="70" fill="var(--ink-primary)" fontSize="12" fontWeight="700">
            Store #1 · {activeBayId}
          </text>
          <text x="26" y="88" fill="var(--crimson)" fontSize="11" fontFamily="var(--font-mono)">
            {activePart}: {storeStats.localAvail} local
          </text>

          <rect
            x="258"
            y="8"
            width="202"
            height="54"
            rx="8"
            fill={
              resolution?.selected_store?.store_id === "STORE-03"
                ? "var(--emerald-bg)"
                : "var(--bg-card)"
            }
            stroke={
              resolution?.selected_store?.store_id === "STORE-03"
                ? "var(--emerald)"
                : "var(--border-strong)"
            }
          />
          <text x="270" y="30" fill="var(--ink-primary)" fontSize="11.5" fontWeight="700">
            Sister Store #3 ({storeStats.s3.distance} mi)
          </text>
          <text
            x="270"
            y="48"
            fill={storeStats.s3.avail > 0 ? "var(--emerald)" : "var(--crimson)"}
            fontSize="10.5"
            fontFamily="var(--font-mono)"
          >
            ${storeStats.s3.fee} · {storeStats.s3.eta}m ETA · {storeStats.s3.avail} avail
          </text>

          <rect
            x="258"
            y="94"
            width="202"
            height="54"
            rx="8"
            fill={
              resolution?.selected_store?.store_id === "STORE-02"
                ? "var(--emerald-bg)"
                : "var(--bg-card)"
            }
            stroke={
              resolution?.selected_store?.store_id === "STORE-02"
                ? "var(--emerald)"
                : "var(--border-strong)"
            }
          />
          <text x="270" y="116" fill="var(--ink-primary)" fontSize="11.5" fontWeight="700">
            Sister Store #2 ({storeStats.s2.distance} mi)
          </text>
          <text
            x="270"
            y="134"
            fill={storeStats.s2.avail > 0 ? "var(--ink-muted)" : "var(--crimson)"}
            fontSize="10.5"
            fontFamily="var(--font-mono)"
          >
            ${storeStats.s2.fee} · {storeStats.s2.eta}m ETA · {storeStats.s2.avail} avail
          </text>

          <rect
            x="490"
            y="48"
            width="136"
            height="60"
            rx="8"
            fill={
              resolution?.outcome === "VENDOR_BACKORDER_HANDOFF"
                ? "var(--crimson-bg)"
                : "var(--bg-card)"
            }
            stroke={
              resolution?.outcome === "VENDOR_BACKORDER_HANDOFF"
                ? "var(--crimson)"
                : "var(--border-strong)"
            }
          />
          <text x="504" y="72" fill="var(--ink-primary)" fontSize="12" fontWeight="700">
            OEM Fallback
          </text>
          <text x="504" y="90" fill="var(--ink-muted)" fontSize="10.5" fontFamily="var(--font-mono)">
            Next-day 09:00
          </text>
        </svg>
      </div>

      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th>Slot</th>
              <th>RO</th>
              <th>State</th>
              <th>Schedule Action</th>
            </tr>
          </thead>
          <tbody>
            {(resolution?.schedule_after || [
              {
                slot: activeRoObj?.scheduled_window || "10:30–13:00",
                ro_id: selectedRo,
                state: "STALLED",
                detail: `Awaiting recovery run for ${activePart} (0 local stock).`,
              },
            ]).map((row, idx) => (
              <tr key={idx}>
                <td style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>{row.slot}</td>
                <td style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>{row.ro_id}</td>
                <td>
                  <span
                    className={
                      row.state.includes("BACKFILL") ||
                      row.state === "PROPOSED_RESUME" ||
                      row.state === "COMPLETED" ||
                      row.state === "CASCADE_BAY" ||
                      row.state.includes("PRIORITY")
                        ? "badge badge-emerald"
                        : row.state.includes("HOLD") || row.state.includes("STALLED")
                        ? "badge badge-crimson"
                        : "badge badge-stone"
                    }
                  >
                    {row.state}
                  </span>
                </td>
                <td style={{ fontSize: 12.5 }}>{row.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
