import { money } from "../presentation";
import React, { useMemo, useState } from "react";

/**
 * 1. Net Recovery Cost Waterfall Chart (Recovery Console)
 * Compares Manual DMS Loss vs. Gross Labor Preserved -> Courier Fee -> Swap Buffer -> Net Recovery
 */
export function NetRecoveryWaterfallChart({ resolution }) {
  const [hovered, setHovered] = useState(null);

  const beforeLoss = resolution?.before_loss_usd ?? 0;
  const gross = resolution?.gross_recovered_usd ?? 0;
  const courier = resolution?.courier_cost_usd ?? 0;
  const swap = resolution?.swap_buffer_usd ?? 0;
  const net = resolution?.net_saved_usd ?? 0;

  const maxVal = Math.max(beforeLoss, gross, courier, swap, Math.abs(net), 100) * 1.15;

  const bars = [
    {
      id: "manual",
      label: "Exposure",
      value: -beforeLoss,
      display: `-$${beforeLoss.toFixed(0)}`,
      heightVal: beforeLoss,
      color: "var(--crimson)",
      detail: "Idle bay lift blockage without rescheduling",
    },
    {
      id: "gross",
      label: "Capacity",
      value: gross,
      display: `+$${gross.toFixed(0)}`,
      heightVal: gross,
      color: "var(--stone)",
      detail: "Billable bay capacity preserved via backfill",
    },
    {
      id: "courier",
      label: "Courier Fee",
      value: -courier,
      display: `-$${courier.toFixed(0)}`,
      heightVal: courier,
      color: "var(--amber)",
      detail: "Inter-store rush transfer dispatch cost",
    },
    {
      id: "swap",
      label: "Swap Buffer",
      value: -swap,
      display: `-$${swap.toFixed(0)}`,
      heightVal: swap,
      color: "var(--accent)",
      detail: "Lift changeover & staging friction buffer",
    },
    {
      id: "net",
      label: "Net Estimate",
      value: net,
      display: money(net),
      heightVal: Math.abs(net),
      color: net > 0 ? "var(--emerald)" : "var(--crimson)",
      detail: net > 0 ? "Estimated capacity value after costs, not profit" : "Estimated costs exceed capacity value",
    },
  ];

  const chartH = 160;
  const baselineY = 148;
  const plotH = 118;

  return (
    <div className="chart-surface">
      <svg viewBox="0 0 520 190" style={{ width: "100%", height: "auto", display: "block" }}>
        {[0, 0.25, 0.5, 0.75, 1].map((ratio, idx) => {
          const y = baselineY - ratio * plotH;
          const tickVal = Math.round(ratio * maxVal);
          return (
            <g key={idx}>
              <line
                x1="44"
                y1={y}
                x2="506"
                y2={y}
                stroke="var(--border-hairline)"
                strokeDasharray={ratio === 0 ? "0" : "3 3"}
              />
              <text
                x="38"
                y={y + 3}
                textAnchor="end"
                fill="var(--ink-faint)"
                fontSize="9.5"
                fontFamily="var(--font-mono)"
              >
                ${tickVal}
              </text>
            </g>
          );
        })}

        {bars.map((b, i) => {
          const colW = 54;
          const gap = 36;
          const x = 62 + i * (colW + gap);
          const barH = Math.max(b.heightVal > 0 ? 4 : 0, (b.heightVal / maxVal) * plotH);
          const y = baselineY - barH;
          const isHov = hovered?.id === b.id;

          return (
            <g
              key={b.id}
              onMouseEnter={() => setHovered({ ...b, x: x + colW / 2 })}
              onMouseLeave={() => setHovered(null)}
              style={{ cursor: "pointer" }}
            >
              <rect
                x={x - 4}
                y={baselineY - plotH - 4}
                width={colW + 8}
                height={plotH + 34}
                rx="6"
                fill={isHov ? "var(--bg-elevated)" : "transparent"}
              />
              <rect
                x={x}
                y={y}
                width={colW}
                height={barH}
                rx="4"
                fill={b.color}
                opacity={isHov ? 1 : 0.88}
              />
              <text
                x={x + colW / 2}
                y={Math.max(16, y - 6)}
                textAnchor="middle"
                fill="var(--ink-primary)"
                fontSize="11"
                fontWeight="700"
                fontFamily="var(--font-mono)"
              >
                {b.display}
              </text>
              <text
                x={x + colW / 2}
                y={chartH + 14}
                textAnchor="middle"
                fill="var(--ink-muted)"
                fontSize="10.5"
                fontFamily="var(--font-sans)"
              >
                {b.label}
              </text>
            </g>
          );
        })}
      </svg>

      {hovered && (
        <div
          className="chart-tooltip"
          style={{
            top: 12,
            right: 14,
          }}
        >
          <div style={{ fontWeight: 700, fontFamily: "var(--font-mono)", fontSize: 11.5 }}>
            {hovered.label}: {hovered.display}
          </div>
          <div style={{ color: "var(--ink-muted)", marginTop: 3, fontSize: 11 }}>
            {hovered.detail}
          </div>
        </div>
      )}

      <div className="chart-legend">
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--crimson)" }} />
          Unmitigated Blockage
        </span>
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--amber)" }} />
          Courier Transfer
        </span>
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--accent)" }} />
          Swap Buffer
        </span>
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--emerald)" }} />
          Net Estimated Capacity
        </span>
      </div>
    </div>
  );
}

/**
 * 2. Sourcing Cost vs. Manager Approval Threshold Chart (Recovery Console)
 * Horizontal bar chart comparing ranked stores & OEM fallback against $75 Manager Gate
 */
export function SourcingTradeoffChart({ resolution, dashboard, activePart = "BC-902" }) {
  const [hoveredOpt, setHoveredOpt] = useState(null);

  const isOutage = resolution?.outcome === "ARC_DLQ_FALLBACK";
  const isBackorder = resolution?.outcome === "VENDOR_BACKORDER_HANDOFF";

  const options = useMemo(() => {
    const ranked = resolution?.ranked_options || [];
    if (ranked.length > 0) {
      return ranked.map((opt) => ({
        id: opt.store_id,
        name: opt.store_name,
        fee: Number(opt.courier_fee) || 0,
        eta: Number(opt.eta_minutes) || 0,
        avail: opt.live_avail,
        selected: resolution?.selected_store?.store_id === opt.store_id,
      }));
    }

    const stores = (dashboard?.stores || []).filter((s) => !s.is_primary);
    const inv = dashboard?.inventory || [];
    if (stores.length > 0) {
      return stores
        .map((s) => {
          const item = inv.find((i) => i.store_id === s.id && i.part_id === activePart);
          const liveAvail = isOutage || isBackorder ? 0 : item ? item.available_qty : 0;
          return {
            id: s.id,
            name: s.name,
            fee: Number(s.courier_fee) || 0,
            eta: Number(s.eta_minutes) || 0,
            avail: liveAvail,
            selected: resolution?.selected_store?.store_id === s.id,
          };
        })
        .sort((a, b) => a.eta - b.eta || a.fee - b.fee);
    }

    return [
      {
        id: "STORE-03",
        name: "Sister Store #3",
        fee: resolution?.courier_cost_usd || 18,
        eta: 45,
        avail: isOutage || isBackorder ? 0 : 2,
        selected: resolution?.selected_store?.store_id === "STORE-03",
      },
      {
        id: "STORE-02",
        name: "Sister Store #2",
        fee: 29,
        eta: 65,
        avail: isOutage || isBackorder ? 0 : 1,
        selected: resolution?.selected_store?.store_id === "STORE-02",
      },
    ];
  }, [resolution, dashboard, activePart, isOutage, isBackorder]);

  const rawMax = Math.max(100, ...options.map((o) => o.fee * 1.15));
  const maxFee = Math.ceil(rawMax / 25) * 25;
  const ticks = useMemo(() => {
    const step = maxFee <= 125 ? 25 : maxFee <= 250 ? 50 : 75;
    const arr = [];
    for (let v = 0; v <= maxFee; v += step) arr.push(v);
    if (!arr.includes(75) && 75 <= maxFee) arr.push(75);
    return arr.sort((a, b) => a - b);
  }, [maxFee]);

  const trackX = 148;
  const trackW = 278;
  const gateX = trackX + (75 / maxFee) * trackW;

  return (
    <div className="chart-surface">
      <svg viewBox="0 0 510 148" style={{ width: "100%", height: "auto", display: "block" }}>
        {ticks.map((v) => {
          const x = trackX + (v / maxFee) * trackW;
          return (
            <g key={v}>
              <line
                x1={x}
                y1="14"
                x2={x}
                y2="112"
                stroke={v === 75 ? "var(--amber)" : "var(--border-hairline)"}
                strokeWidth={v === 75 ? 1.5 : 1}
                strokeDasharray={v === 75 ? "4 3" : "2 3"}
              />
              <text
                x={x}
                y="128"
                textAnchor="middle"
                fill={v === 75 ? "var(--amber)" : "var(--ink-faint)"}
                fontSize="9.5"
                fontWeight={v === 75 ? "700" : "400"}
                fontFamily="var(--font-mono)"
              >
                ${v}
              </text>
            </g>
          );
        })}

        <text
          x={gateX}
          y="10"
          textAnchor="middle"
          fill="var(--amber)"
          fontSize="9"
          fontWeight="700"
          fontFamily="var(--font-mono)"
        >
          $75 MGR GATE
        </text>

        {options.slice(0, 3).map((opt, idx) => {
          const y = 24 + idx * 32;
          const barW = Math.max(6, (opt.fee / maxFee) * trackW);
          const aboveGate = opt.fee > 75;
          const color =
            opt.avail === 0
              ? "var(--crimson)"
              : aboveGate
              ? "var(--amber)"
              : opt.selected
              ? "var(--emerald)"
              : "var(--stone)";
          const isHov = hoveredOpt?.id === opt.id;
          const shortName = opt.name.replace(/\s*\(.*?\)/, "");

          return (
            <g
              key={opt.id}
              onMouseEnter={() => setHoveredOpt(opt)}
              onMouseLeave={() => setHoveredOpt(null)}
              style={{ cursor: "pointer" }}
            >
              <text
                x="138"
                y={y + 13}
                textAnchor="end"
                fill={opt.selected ? "var(--ink-primary)" : "var(--ink-muted)"}
                fontSize="11"
                fontWeight={opt.selected ? "700" : "500"}
              >
                {shortName}
              </text>
              <rect
                x={trackX}
                y={y + 2}
                width={trackW}
                height="16"
                rx="4"
                fill="var(--bg-card)"
                stroke="var(--border-hairline)"
              />
              <rect
                x={trackX}
                y={y + 2}
                width={barW}
                height="16"
                rx="4"
                fill={color}
                opacity={isHov ? 1 : 0.88}
              />
              <text
                x={trackX + trackW + 10}
                y={y + 13}
                fill="var(--ink-primary)"
                fontSize="10.5"
                fontFamily="var(--font-mono)"
                fontWeight="600"
              >
                ${opt.fee} · {opt.eta}m
              </text>
            </g>
          );
        })}
      </svg>

      {hoveredOpt && (
        <div className="chart-tooltip" style={{ top: 10, right: 12 }}>
          <div style={{ fontWeight: 700, fontFamily: "var(--font-mono)", fontSize: 11.5 }}>
            {hoveredOpt.name}
          </div>
          <div style={{ color: "var(--ink-muted)", marginTop: 3, fontSize: 11 }}>
            ${hoveredOpt.fee} courier · {hoveredOpt.eta}m ETA ·{" "}
            {isOutage ? "ARC API 503 Outage" : `${hoveredOpt.avail} avail`}
          </div>
        </div>
      )}

      <div className="chart-legend">
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--emerald)" }} />
          Selected Optimal Source
        </span>
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--stone)" }} />
          Ranked Backup
        </span>
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--amber)" }} />
          Exceeds $75 Approval Gate
        </span>
      </div>
    </div>
  );
}

/**
 * 3. 20-Bay Floor Utilization Donut Chart (LangGraph & Bays View)
 */
export function BayFloorDonutChart({ bays = [] }) {
  const [hoveredKey, setHoveredKey] = useState(null);

  const counts = useMemo(() => {
    const map = { ACTIVE: 0, RECOVERED: 0, STALLED: 0, LOCKED_VIP: 0 };
    for (const b of bays) {
      if (map[b.status] !== undefined) map[b.status] += 1;
      else map.ACTIVE += 1;
    }
    return map;
  }, [bays]);

  const total = Math.max(1, bays.length || 20);
  const utilPct = (((total - counts.STALLED) / total) * 100).toFixed(0);

  const allSegments = [
    { key: "ACTIVE", label: "Active Standard", count: counts.ACTIVE, color: "var(--stone)" },
    { key: "RECOVERED", label: "AI Recovered", count: counts.RECOVERED, color: "var(--emerald)" },
    { key: "LOCKED_VIP", label: "VIP SLA Lock", count: counts.LOCKED_VIP, color: "var(--accent)" },
    { key: "STALLED", label: "Stalled", count: counts.STALLED, color: "var(--crimson)" },
  ];
  const segments = allSegments.filter((s) => s.count > 0);

  const radius = 54;
  const circumference = 2 * Math.PI * radius;
  let cumulative = 0;

  return (
    <div className="chart-surface" style={{ display: "flex", alignItems: "center", gap: 18, flexWrap: "wrap" }}>
      <svg viewBox="0 0 150 150" style={{ width: 142, height: 142, flexShrink: 0 }}>
        <circle
          cx="75"
          cy="75"
          r={radius}
          fill="none"
          stroke="var(--border-hairline)"
          strokeWidth="16"
        />
        {segments.map((seg) => {
          const frac = seg.count / total;
          const dash = frac * circumference;
          const gap = circumference - dash;
          const offset = -cumulative * circumference;
          cumulative += frac;
          const isHov = hoveredKey === seg.key;

          return (
            <circle
              key={seg.key}
              cx="75"
              cy="75"
              r={radius}
              fill="none"
              stroke={seg.color}
              strokeWidth={isHov ? 19 : 16}
              strokeDasharray={`${dash} ${gap}`}
              strokeDashoffset={offset}
              transform="rotate(-90 75 75)"
              onMouseEnter={() => setHoveredKey(seg.key)}
              onMouseLeave={() => setHoveredKey(null)}
              style={{ cursor: "pointer", transition: "stroke-width 0.15s ease" }}
            />
          );
        })}
        <text
          x="75"
          y="71"
          textAnchor="middle"
          fill="var(--ink-primary)"
          fontSize="21"
          fontWeight="700"
          fontFamily="var(--font-mono)"
        >
          {utilPct}%
        </text>
        <text
          x="75"
          y="89"
          textAnchor="middle"
          fill="var(--ink-muted)"
          fontSize="9.5"
          fontFamily="var(--font-mono)"
        >
          UTILIZED
        </text>
      </svg>

      <div style={{ flex: 1, minWidth: 160, display: "flex", flexDirection: "column", gap: 8 }}>
        {allSegments.map((seg) => (
          <div
            key={seg.key}
            onMouseEnter={() => setHoveredKey(seg.key)}
            onMouseLeave={() => setHoveredKey(null)}
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              padding: "5px 8px",
              borderRadius: 6,
              background: hoveredKey === seg.key ? "var(--bg-elevated)" : "transparent",
              fontSize: 12.5,
              cursor: "pointer",
            }}
          >
            <span style={{ display: "inline-flex", alignItems: "center", gap: 8, color: "var(--ink-secondary)" }}>
              <span className="chart-legend-swatch" style={{ background: seg.color }} />
              {seg.label}
            </span>
            <strong style={{ fontFamily: "var(--font-mono)" }}>
              {seg.count} / {total}
            </strong>
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * 4. Network Inventory Stock Health Chart (LangGraph & Bays View)
 * Compares Available vs Reserved vs Cached across SKUs
 */
export function InventoryStockChart({ inventory = [] }) {
  const byPart = useMemo(() => {
    const map = {};
    for (const item of inventory) {
      if (!map[item.part_id]) {
        map[item.part_id] = {
          part_id: item.part_id,
          part_name: item.part_name,
          available: 0,
          reserved: 0,
          cached_delta: 0,
        };
      }
      map[item.part_id].available += item.available_qty || 0;
      map[item.part_id].reserved += item.reserved_qty || 0;
      map[item.part_id].cached_delta += Math.max(0, (item.cached_qty || 0) - (item.live_qty || 0));
    }
    return Object.values(map);
  }, [inventory]);

  const maxTotal = Math.max(4, ...byPart.map((p) => p.available + p.reserved + p.cached_delta));

  return (
    <div className="chart-surface">
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        {byPart.map((p) => {
          const availPct = (p.available / maxTotal) * 100;
          const resPct = (p.reserved / maxTotal) * 100;
          const stalePct = (p.cached_delta / maxTotal) * 100;
          return (
            <div key={p.part_id}>
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 4 }}>
                <span>
                  <strong style={{ fontFamily: "var(--font-mono)" }}>{p.part_id}</strong>{" "}
                  <span style={{ color: "var(--ink-muted)" }}>· {p.part_name}</span>
                </span>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: 11.5, color: "var(--ink-secondary)" }}>
                  {p.available} avail · {p.reserved} locked
                  {p.cached_delta > 0 ? ` · ${p.cached_delta} stale` : ""}
                </span>
              </div>
              <div
                style={{
                  height: 10,
                  background: "var(--bg-card)",
                  border: "1px solid var(--border-hairline)",
                  borderRadius: 99,
                  overflow: "hidden",
                  display: "flex",
                }}
              >
                <div style={{ width: `${availPct}%`, background: "var(--emerald)" }} />
                <div style={{ width: `${resPct}%`, background: "var(--accent)" }} />
                <div style={{ width: `${stalePct}%`, background: "var(--crimson)" }} />
              </div>
            </div>
          );
        })}
      </div>

      <div className="chart-legend">
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--emerald)" }} />
          Live Available
        </span>
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--accent)" }} />
          Atomic Locked (TTL)
        </span>
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--crimson)" }} />
          Stale Cache Drift
        </span>
      </div>
    </div>
  );
}

/**
 * 5. Audit Telemetry Charts: Latency vs 2000ms SLA & Cumulative Net Recovery (Guardrails View)
 */
export function AuditTelemetryCharts({ auditLogs = [] }) {
  const [hoveredIdx, setHoveredIdx] = useState(null);

  const ordered = useMemo(() => {
    const list = [...auditLogs].reverse().slice(-10);
    let running = 0;
    return list.map((a, idx) => {
      running += a.net_savings_usd || 0;
      return {
        ...a,
        idx,
        shortRun: a.run_id?.replace("RUN-", "") || `#${idx + 1}`,
        cumulative: running,
      };
    });
  }, [auditLogs]);

  const maxLat = Math.max(600, ...ordered.map((d) => d.decision_latency_ms || 0));
  const maxCum = Math.max(500, ...ordered.map((d) => d.cumulative || 0)) * 1.12;
  const hoveredItem = hoveredIdx !== null ? ordered[hoveredIdx] : null;

  if (ordered.length === 0) {
    return (
      <div className="chart-surface" style={{ color: "var(--ink-muted)", fontSize: 12.5 }}>
        Run scenarios to populate telemetry charts.
      </div>
    );
  }

  return (
    <div className="split-2" style={{ marginBottom: 18 }}>
      {/* Latency Bar Chart */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-eyebrow">SOLVER DECISION LATENCY (MS)</div>
            <div className="card-subtitle">Execution time across recent pipeline runs (SLA &lt; 2,000 ms)</div>
          </div>
          <span className="badge badge-emerald">Sub-Second Target</span>
        </div>
        <div className="chart-surface">
          <svg viewBox="0 0 460 155" style={{ width: "100%", height: "auto", display: "block" }}>
            {[0, 0.5, 1].map((r, i) => {
              const y = 122 - r * 95;
              return (
                <g key={i}>
                  <line
                    x1="40"
                    y1={y}
                    x2="446"
                    y2={y}
                    stroke="var(--border-hairline)"
                    strokeDasharray={r === 0 ? "0" : "3 3"}
                  />
                  <text
                    x="34"
                    y={y + 3}
                    textAnchor="end"
                    fill="var(--ink-faint)"
                    fontSize="9"
                    fontFamily="var(--font-mono)"
                  >
                    {Math.round(r * maxLat)}
                  </text>
                </g>
              );
            })}

            {ordered.map((d, i) => {
              const slotW = 400 / ordered.length;
              const barW = Math.min(28, slotW * 0.56);
              const x = 48 + i * slotW + (slotW - barW) / 2;
              const h = Math.max(4, ((d.decision_latency_ms || 0) / maxLat) * 95);
              const y = 122 - h;
              const color =
                d.net_savings_usd > 0
                  ? "var(--emerald)"
                  : d.outcome?.includes("DLQ")
                  ? "var(--crimson)"
                  : "var(--amber)";

              return (
                <g
                  key={d.id || i}
                  onMouseEnter={() => setHoveredIdx(i)}
                  onMouseLeave={() => setHoveredIdx(null)}
                  style={{ cursor: "pointer" }}
                >
                  <rect
                    x={x}
                    y={y}
                    width={barW}
                    height={h}
                    rx="3"
                    fill={color}
                    opacity={hoveredIdx === i ? 1 : 0.84}
                  />
                  <text
                    x={x + barW / 2}
                    y={y - 5}
                    textAnchor="middle"
                    fill="var(--ink-secondary)"
                    fontSize="9"
                    fontFamily="var(--font-mono)"
                  >
                    {d.decision_latency_ms}
                  </text>
                  <text
                    x={x + barW / 2}
                    y="140"
                    textAnchor="middle"
                    fill="var(--ink-faint)"
                    fontSize="8.5"
                    fontFamily="var(--font-mono)"
                  >
                    {d.shortRun.slice(0, 5)}
                  </text>
                </g>
              );
            })}
          </svg>
          {hoveredItem && (
            <div className="chart-tooltip" style={{ top: 10, right: 12 }}>
              <div style={{ fontWeight: 700, fontFamily: "var(--font-mono)", fontSize: 11.5 }}>
                {hoveredItem.run_id} · {hoveredItem.decision_latency_ms}ms
              </div>
              <div style={{ color: "var(--ink-muted)", marginTop: 2, fontSize: 11 }}>
                {hoveredItem.ro_id} · {hoveredItem.outcome}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Cumulative Net Savings Area Chart */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-eyebrow">CUMULATIVE ESTIMATED NET CAPACITY ($)</div>
            <div className="card-subtitle">Running modeled capacity estimate across audited runs</div>
          </div>
          <span className="badge badge-accent">
            +${ordered[ordered.length - 1]?.cumulative?.toFixed(0) || "0"} Total
          </span>
        </div>
        <div className="chart-surface">
          <svg viewBox="0 0 460 155" style={{ width: "100%", height: "auto", display: "block" }}>
            {[0, 0.5, 1].map((r, i) => {
              const y = 122 - r * 95;
              return (
                <g key={i}>
                  <line
                    x1="44"
                    y1={y}
                    x2="446"
                    y2={y}
                    stroke="var(--border-hairline)"
                    strokeDasharray={r === 0 ? "0" : "3 3"}
                  />
                  <text
                    x="38"
                    y={y + 3}
                    textAnchor="end"
                    fill="var(--ink-faint)"
                    fontSize="9"
                    fontFamily="var(--font-mono)"
                  >
                    ${Math.round(r * maxCum)}
                  </text>
                </g>
              );
            })}

            {(() => {
              const pts = ordered.map((d, i) => {
                const x = ordered.length === 1 ? 245 : 54 + (i / (ordered.length - 1)) * 384;
                const y = 122 - (d.cumulative / maxCum) * 95;
                return { x, y, d };
              });
              const linePath = pts.map((p, idx) => `${idx === 0 ? "M" : "L"} ${p.x} ${p.y}`).join(" ");
              const areaPath =
                pts.length > 1
                  ? `${linePath} L ${pts[pts.length - 1].x} 122 L ${pts[0].x} 122 Z`
                  : "";

              return (
                <>
                  {areaPath && (
                    <path d={areaPath} fill="var(--emerald-bg)" />
                  )}
                  {pts.length > 1 && (
                    <path
                      d={linePath}
                      fill="none"
                      stroke="var(--emerald)"
                      strokeWidth="2.2"
                      strokeLinejoin="round"
                    />
                  )}
                  {pts.map((p, idx) => (
                    <g
                      key={idx}
                      onMouseEnter={() => setHoveredIdx(idx)}
                      onMouseLeave={() => setHoveredIdx(null)}
                      style={{ cursor: "pointer" }}
                    >
                      <circle
                        cx={p.x}
                        cy={p.y}
                        r={11}
                        fill="transparent"
                      />
                      <circle
                        cx={p.x}
                        cy={p.y}
                        r={hoveredIdx === idx ? 5.5 : 3.8}
                        fill="var(--bg-card)"
                        stroke="var(--emerald)"
                        strokeWidth="2"
                      />
                      <text
                        x={p.x}
                        y="140"
                        textAnchor="middle"
                        fill="var(--ink-faint)"
                        fontSize="8.5"
                        fontFamily="var(--font-mono)"
                      >
                        {p.d.shortRun.slice(0, 5)}
                      </text>
                    </g>
                  ))}
                </>
              );
            })()}
          </svg>
          {hoveredItem && (
            <div className="chart-tooltip" style={{ top: 10, left: 52 }}>
              <div style={{ fontWeight: 700, fontFamily: "var(--font-mono)", fontSize: 11.5 }}>
                {hoveredItem.run_id} · +${hoveredItem.cumulative.toFixed(0)}
              </div>
              <div style={{ color: "var(--emerald)", marginTop: 2, fontSize: 11 }}>
                Run net: +${(hoveredItem.net_savings_usd || 0).toFixed(0)}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * 6. 12-Month Dealership ROI Projection Chart (Economics View)
 * Dynamically plots Cumulative Exposure vs Cumulative Recovered Savings over 12 months
 */
export function EconomicsProjectionChart({ econOutput }) {
  const [hoverMonth, setHoverMonth] = useState(null);

  const months = useMemo(() => {
    const expMid = (econOutput.expMin + econOutput.expMax) / 2;
    const recMid = econOutput.recMid;
    return Array.from({ length: 12 }, (_, idx) => {
      const m = idx + 1;
      return {
        month: `M${m}`,
        cumExposure: Math.round((expMid * m) / 1000),
        cumRecovered: Math.round((recMid * m) / 1000),
      };
    });
  }, [econOutput]);

  const maxY = Math.max(50, months[11]?.cumExposure || 100) * 1.1;

  return (
    <div className="chart-surface">
      <svg viewBox="0 0 600 205" style={{ width: "100%", height: "auto", display: "block" }}>
        {[0, 0.25, 0.5, 0.75, 1].map((r, i) => {
          const y = 165 - r * 135;
          return (
            <g key={i}>
              <line
                x1="48"
                y1={y}
                x2="582"
                y2={y}
                stroke="var(--border-hairline)"
                strokeDasharray={r === 0 ? "0" : "3 3"}
              />
              <text
                x="42"
                y={y + 3}
                textAnchor="end"
                fill="var(--ink-faint)"
                fontSize="9.5"
                fontFamily="var(--font-mono)"
              >
                ${Math.round(r * maxY)}K
              </text>
            </g>
          );
        })}

        {months.map((m, i) => {
          const slotW = 524 / 12;
          const x = 56 + i * slotW;
          const barW = 14;
          const hExp = (m.cumExposure / maxY) * 135;
          const hRec = (m.cumRecovered / maxY) * 135;
          const isHov = hoverMonth?.month === m.month;

          return (
            <g
              key={m.month}
              onMouseEnter={() => setHoverMonth(m)}
              onMouseLeave={() => setHoverMonth(null)}
              style={{ cursor: "pointer" }}
            >
              <rect
                x={x}
                y={22}
                width={slotW - 4}
                height={155}
                rx="4"
                fill={isHov ? "var(--bg-elevated)" : "transparent"}
              />
              <rect
                x={x + 5}
                y={165 - hExp}
                width={barW}
                height={hExp}
                rx="3"
                fill="var(--crimson)"
                opacity={isHov ? 0.9 : 0.55}
              />
              <rect
                x={x + 5 + barW + 3}
                y={165 - hRec}
                width={barW}
                height={hRec}
                rx="3"
                fill="var(--emerald)"
                opacity={isHov ? 1 : 0.9}
              />
              <text
                x={x + slotW / 2 - 2}
                y="184"
                textAnchor="middle"
                fill="var(--ink-muted)"
                fontSize="9.5"
                fontFamily="var(--font-mono)"
              >
                {m.month}
              </text>
            </g>
          );
        })}
      </svg>

      {hoverMonth && (
        <div
          className="chart-tooltip"
          style={
            Number(hoverMonth.month.slice(1)) <= 6
              ? { top: 12, right: 14 }
              : { top: 12, left: 60 }
          }
        >
          <div style={{ fontWeight: 700, fontFamily: "var(--font-mono)" }}>
            Month {hoverMonth.month.slice(1)} Cumulative
          </div>
          <div style={{ color: "var(--crimson)", marginTop: 3 }}>
            Exposure: ${hoverMonth.cumExposure}K
          </div>
          <div style={{ color: "var(--emerald)" }}>
            Recovered: +${hoverMonth.cumRecovered}K
          </div>
        </div>
      )}

      <div className="chart-legend">
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--crimson)", opacity: 0.7 }} />
          Unmitigated Idle-Bay Exposure
        </span>
        <span className="chart-legend-item">
          <span className="chart-legend-swatch" style={{ background: "var(--emerald)" }} />
          Cumulative Recoverable Capacity
        </span>
      </div>
    </div>
  );
}
