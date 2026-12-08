import { money, hasSchedule } from "../presentation";
import React, { useMemo } from "react";

function parseTimeToMins(hhmm) {
  const [h, m] = (hhmm || "").split(":").map(Number);
  if (Number.isNaN(h) || Number.isNaN(m)) return null;
  return h * 60 + m;
}

function formatMins(mins) {
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

function segmentTone(state) {
  if (!state) return "seg-stone";
  if (
    state.includes("BACKFILL") ||
    state === "PROPOSED_RESUME" ||
    state === "COMPLETED" ||
    state === "RESUMED" ||
    state === "CASCADE_BAY"
  ) {
    return "seg-emerald";
  }
  if (state.includes("SPILLOVER") || state.includes("VIP") || state.includes("PRIORITY")) {
    return "seg-accent";
  }
  if (state.includes("SLA_LOCKED") || state.includes("WAIT") || state.includes("PENDING")) {
    return "seg-amber";
  }
  if (state.includes("HOLD") || state.includes("STALLED")) {
    return "seg-crimson";
  }
  return "seg-stone";
}

function shortSegLabel(row) {
  if (row.state === "PARKED" || row.state === "PARKED_WAIT") return "STAGE";
  if (row.state === "BACKFILL_RUN") return row.ro_id.replace("RO ", "");
  if (row.state === "SPILLOVER_BAY") return `${row.ro_id.replace("RO ", "")} SPILL`;
  if (row.state === "CASCADE_BAY") {
    return `${row.ro_id.replace("RO ", "")} → ${row.bay_label || "CASCADE"}`;
  }
  if (row.state === "SLA_LOCKED") return "SLA LOCK";
  if (row.state === "PRIORITY_ACTIVE") return `${row.ro_id} PRIORITY`;
  if (row.state === "PENDING_MANAGER") return "HOLD · >$75 MGR GATE";
  if (row.state === "PROPOSED_RESUME" || row.state === "COMPLETED" || row.state === "RESUMED") {
    return `${row.ro_id} PROJECTED`;
  }
  if (row.state === "PRESERVED_HOLD" || row.state === "BACKORDER_HOLD") return "PRESERVED / HOLD";
  return row.ro_id;
}

export function GanttTimeline({ resolution, selectedRo, baselineExposure }) {
  const isStandby = !resolution;
  const etaMinutes = resolution?.selected_store?.eta_minutes ?? null;
  const showProposed = Boolean(
    resolution && (hasSchedule(resolution) || resolution.requires_manager_approval) && (resolution.schedule_after || []).length > 0
  );

  const ganttData = useMemo(() => {
    const rows = resolution?.schedule_after || [];
    const parsed = rows
      .map((row) => {
        const parts = (row.slot || "").split(/[–-]/);
        const start = parseTimeToMins(parts[0]?.trim());
        const end = parseTimeToMins(parts[1]?.trim());
        return { row, start, end };
      })
      .filter((x) => x.start !== null && x.end !== null && x.end > x.start);

    if (parsed.length === 0) {
      return {
        ticks: ["10:30", "11:15", "12:00", "13:00", "14:00"],
        afterSegments: [],
        spilloverSegments: [],
        spanMinutes: 210,
      };
    }

    const spilloverItems = parsed
      .filter((p) => p.row.state === "SPILLOVER_BAY")
      .sort((a, b) => a.start - b.start || a.end - b.end);
    const primaryRaw = parsed.filter((p) => p.row.state !== "SPILLOVER_BAY");
    const primaryItems = (primaryRaw.length > 0 ? primaryRaw : parsed).sort(
      (a, b) => a.start - b.start || a.end - b.end
    );

    const minStart = Math.min(...parsed.map((p) => p.start));
    const maxScheduleEnd = Math.max(...parsed.map((p) => p.end));
    const etaEnd =
      etaMinutes && showProposed ? minStart + Number(etaMinutes) : minStart;
    const maxEnd = Math.max(maxScheduleEnd, etaEnd);
    const span = Math.max(1, maxEnd - minStart);

    const ticks = [0, 0.25, 0.5, 0.75, 1].map((r) => formatMins(Math.round(minStart + r * span)));

    const afterSegments = [];
    let cursor = minStart;

    for (const p of primaryItems) {
      if (p.start > cursor) {
        const gapDur = p.start - cursor;
        afterSegments.push({
          label: `COURIER WAIT (${gapDur}m)`,
          title: `${formatMins(cursor)}–${formatMins(p.start)} · Courier transit wait (${gapDur}m${
            etaMinutes ? ` · Store ETA ${etaMinutes}m` : ""
          })`,
          dur: gapDur,
          pct: (gapDur / span) * 100,
          cls: "seg-amber",
        });
      }

      const effStart = Math.max(cursor, p.start);
      const dur = Math.max(0, p.end - effStart);
      if (dur > 0) {
        afterSegments.push({
          label: shortSegLabel(p.row),
          title: `${p.row.slot} · ${p.row.ro_id}: ${p.row.detail}`,
          dur,
          pct: (dur / span) * 100,
          cls: segmentTone(p.row.state),
        });
        cursor = Math.max(cursor, p.end);
      }
    }

    if (cursor < maxEnd) {
      const tailGap = maxEnd - cursor;
      afterSegments.push({
        label: `COURIER WAIT (${tailGap}m)`,
        title: `${formatMins(cursor)}–${formatMins(maxEnd)} · Courier transit wait (${tailGap}m${
          etaMinutes ? ` · Store ETA ${etaMinutes}m` : ""
        })`,
        dur: tailGap,
        pct: (tailGap / span) * 100,
        cls: "seg-amber",
      });
    }

    const spilloverSegments = spilloverItems.map((p) => {
      const dur = p.end - p.start;
      return {
        label: shortSegLabel(p.row),
        title: `${p.row.slot} · ${p.row.ro_id}: ${p.row.detail}`,
        offsetPct: ((p.start - minStart) / span) * 100,
        pct: (dur / span) * 100,
        cls: segmentTone(p.row.state),
      };
    });

    return { ticks, afterSegments, spilloverSegments, spanMinutes: span };
  }, [resolution, etaMinutes, showProposed]);

  return (
    <div className="card">
      <div className="card-header">
        <div>
          <div className="card-eyebrow">BEFORE VS. AFTER TIMELINE (PROPOSED)</div>
          <div className="card-subtitle">
            Waiting idle vs. proposed recovery schedule
            {resolution?.selected_store?.eta_minutes
              ? ` · ${ganttData.spanMinutes}m horizon · ${resolution.selected_store.eta_minutes}m courier ETA`
              : "."}
          </div>
        </div>
        <span className={hasSchedule(resolution) ? "badge badge-emerald" : "badge badge-stone"}>
          {resolution
            ? `Cap. $${resolution.gross_recovered_usd.toFixed(0)} − $${resolution.courier_cost_usd.toFixed(0)} − $${resolution.swap_buffer_usd.toFixed(0)} = ${
                money(resolution.net_saved_usd)
              }`
            : `Exposure: -$${baselineExposure}`}
        </span>
      </div>

      <div className="gantt-wrap">
        <div className="gantt-axis">
          <span>TIMELINE</span>
          {ganttData.ticks.map((t, idx) => (
            <span key={idx}>{t}</span>
          ))}
        </div>

        <div className="gantt-row">
          <div style={{ fontSize: 12, fontWeight: 600, color: "var(--crimson)" }}>
            Wait without plan
            <div style={{ fontSize: 10.5, fontWeight: 400, color: "var(--ink-faint)" }}>
              -${resolution?.before_loss_usd?.toFixed(0) ?? baselineExposure} exposure
            </div>
          </div>
          <div className="gantt-track">
            <div
              className="gantt-seg seg-crimson"
              style={{ width: "76%" }}
              title="Bay remains idle waiting on part"
            >
              {resolution?.ro_id || selectedRo} STALLED ON LIFT (IDLE BAY)
            </div>
            <div className="gantt-seg seg-stone" style={{ width: "24%" }}>
              DELAYED
            </div>
          </div>
        </div>

        <div className="gantt-row">
          <div
            style={{
              fontSize: 12,
              fontWeight: 600,
              color: hasSchedule(resolution) ? "var(--emerald)" : "var(--amber)",
            }}
          >
            {resolution?.requires_manager_approval ? "Proposed (Pending Approval)" : "Proposed Schedule"}
            <div style={{ fontSize: 10.5, fontWeight: 400, color: "var(--ink-faint)" }}>
              {isStandby
                ? "Standby"
                : showProposed
                ? `${money(resolution.net_saved_usd)} est. net capacity`
                : "Existing schedule preserved"}
            </div>
          </div>
          <div className="gantt-track">
            {isStandby ? (
              <div className="gantt-seg seg-stone" style={{ width: "100%" }}>
                STANDBY · CLICK PLAN RECOVERY TO EVALUATE SCHEDULE
              </div>
            ) : showProposed && ganttData.afterSegments.length > 0 ? (
              ganttData.afterSegments.map((seg, idx) => (
                <div
                  key={idx}
                  className={`gantt-seg ${seg.cls}`}
                  style={{ width: `${seg.pct}%`, minWidth: 28 }}
                  title={seg.title}
                >
                  {seg.label}
                </div>
              ))
            ) : (
              <div className="gantt-seg seg-amber" style={{ width: "100%" }}>
                NO SAFE PLAN · EXISTING SCHEDULE PRESERVED
              </div>
            )}
          </div>
        </div>

        {!isStandby && showProposed && ganttData.spilloverSegments.length > 0 && (
          <div className="gantt-row">
            <div style={{ fontSize: 12, fontWeight: 600, color: "var(--accent)" }}>
              Spillover Bay
              <div style={{ fontSize: 10.5, fontWeight: 400, color: "var(--ink-faint)" }}>
                Parallel job
              </div>
            </div>
            <div className="gantt-track">
              {ganttData.spilloverSegments.map((seg, idx) => (
                <div
                  key={idx}
                  className={`gantt-seg ${seg.cls}`}
                  style={{
                    marginLeft: idx === 0 && seg.offsetPct > 0 ? `${seg.offsetPct}%` : undefined,
                    width: `${seg.pct}%`,
                    minWidth: 28,
                  }}
                  title={seg.title}
                >
                  {seg.label}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
