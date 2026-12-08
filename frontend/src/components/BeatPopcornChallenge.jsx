import React, { useEffect, useState } from "react";
import { Award, Swords } from "lucide-react";
import { apiJson } from "../api/client";
import { money } from "../presentation";

export function BeatPopcornChallenge({
  dashboard,
  selectedRo,
  activeScenario,
  importedScenario,
  customPromiseMinutes,
  token,
  role,
}) {
  const isCustomCsv = activeScenario === "custom_shortage" && Boolean(importedScenario?.sandbox_context);
  const [storeId, setStoreId] = useState("STORE-02");
  const [bayId, setBayId] = useState("BAY-04");
  const [techId, setTechId] = useState("TECH-04");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");

  const rawStores = isCustomCsv
    ? importedScenario.sandbox_context.stores || []
    : dashboard?.stores || [];
  const rawBays = isCustomCsv
    ? importedScenario.sandbox_context.bays || []
    : dashboard?.bays || [];
  const rawTechs = isCustomCsv
    ? importedScenario.sandbox_context.technicians || []
    : dashboard?.technicians || [
        { id: "TECH-01", name: "M. Vance", certifications: ["BRAKES", "ADAS", "EV_HV"] },
        { id: "TECH-02", name: "R. Patel", certifications: ["BRAKES", "SUSPENSION", "POWERTRAIN"] },
        { id: "TECH-03", name: "D. Morales", certifications: ["BRAKES", "DIAGNOSTICS", "ALIGNMENT", "ADAS"] },
        { id: "TECH-04", name: "S. Chen", certifications: ["POWERTRAIN", "EV_HV", "DIAGNOSTICS", "BRAKES"] },
      ];

  const stores = rawStores.filter((s) => !s.is_primary);
  const bays = rawBays.slice(0, 10);
  const techs = rawTechs;

  useEffect(() => {
    setResult(null);
    if (isCustomCsv) {
      if (importedScenario.bay_id) setBayId(importedScenario.bay_id);
      if (rawTechs.length > 0 && !rawTechs.some((t) => t.id === techId)) {
        setTechId(rawTechs[rawTechs.length - 1].id);
      }
      if (stores.length > 0 && !stores.some((s) => s.id === storeId)) {
        setStoreId(stores[0].id);
      }
    }
  }, [selectedRo, activeScenario, isCustomCsv, importedScenario]);

  async function runChallenge() {
    setRunning(true);
    setError("");
    try {
      const scenarioToUse = activeScenario || "judge_case";
      const body = {
        ro_id: selectedRo,
        scenario: scenarioToUse,
        judge_store_id: storeId,
        judge_bay_id: bayId,
        judge_tech_id: techId,
      };
      if (isCustomCsv && importedScenario?.sandbox_id) {
        body.sandbox_id = importedScenario.sandbox_id;
      }
      if (scenarioToUse === "custom_shortage") {
        const promiseOverride =
          customPromiseMinutes ??
          (isCustomCsv ? importedScenario?.promised_completion_minutes : null);
        if (promiseOverride) {
          body.promised_completion_minutes = promiseOverride;
        }
      }
      const data = await apiJson("/api/challenge/compare", {
        method: "POST",
        token,
        role,
        body,
      });
      setResult(data);
    } catch (err) {
      setError(err.message || "Challenge evaluation failed");
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="card" style={{ marginBottom: 18 }}>
      <div className="card-header">
        <div>
          <div className="card-eyebrow">
            <Swords size={13} />
            BEAT POPCORN · INTERACTIVE DISPATCH CHALLENGE
          </div>
          <div className="card-subtitle">
            Pick your own supplier, bay, and technician for {selectedRo}. Popcorn scores your plan against CP-SAT using the exact same deadlines &amp; constraints.
          </div>
        </div>
        <button type="button" className="btn btn-primary btn-sm" disabled={running} onClick={runChallenge}>
          <Award size={13} /> {running ? "Scoring..." : "Compare vs Popcorn"}
        </button>
      </div>

      <div className="custom-lab-grid" style={{ marginBottom: result ? 14 : 0 }}>
        <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
          Your Supplier Choice
          <select
            className="select-input"
            style={{ width: "100%", marginTop: 4 }}
            value={storeId}
            onChange={(e) => setStoreId(e.target.value)}
          >
            {(stores.length > 0
              ? stores
              : [
                  { id: "STORE-02", name: "Sister Store #2 (East Bay)", courier_fee: 29, eta_minutes: 65 },
                  { id: "STORE-03", name: "Sister Store #3 (Tri-Valley)", courier_fee: 18, eta_minutes: 45 },
                ]
            ).map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>

        <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
          Your Bay Choice
          <select
            className="select-input"
            style={{ width: "100%", marginTop: 4 }}
            value={bayId}
            onChange={(e) => setBayId(e.target.value)}
          >
            {bays.map((b) => (
              <option key={b.id} value={b.id}>
                {b.label} ({b.lift_type})
              </option>
            ))}
          </select>
        </label>

        <label style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
          Your Technician Choice
          <select
            className="select-input"
            style={{ width: "100%", marginTop: 4 }}
            value={techId}
            onChange={(e) => setTechId(e.target.value)}
          >
            {techs.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name} ({(t.certifications || []).join(", ")})
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && (
        <p role="alert" style={{ color: "var(--crimson)", fontSize: 12, marginTop: 8 }}>
          {error}
        </p>
      )}

      {result && (
        <div>
          <div
            className={
              result.winner === "JUDGE"
                ? "card-emerald"
                : result.winner === "POPCORN"
                ? "card-amber"
                : "card-stone"
            }
            style={{ padding: "10px 12px", borderRadius: 8, marginBottom: 12, fontSize: 13 }}
          >
            <strong>Result ({result.winner}):</strong> {result.verdict}
          </div>

          <div className="split-2">
            <div
              style={{
                padding: "12px 14px",
                borderRadius: 8,
                background: "var(--bg-subtle)",
                border: `1px solid ${result.judge_pick.feasible ? "var(--border-strong)" : "var(--crimson-border)"}`,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                <strong style={{ fontSize: 12.5 }}>YOUR PICK</strong>
                <span className={result.judge_pick.feasible ? "badge badge-emerald" : "badge badge-crimson"}>
                  {result.judge_pick.feasible ? `✓ Holds ${result.promised_clock}` : "✗ Fails Constraints"}
                </span>
              </div>
              <div style={{ fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.55 }}>
                <div>
                  {result.judge_pick.store_name} · {result.judge_pick.bay_label} · {result.judge_pick.tech_name}
                </div>
                <div>
                  Finish: <strong>{result.judge_pick.projected_completion_clock || "Infeasible"}</strong> · Idle
                  recovered: <strong>{result.judge_pick.idle_minutes_recovered}m</strong> · Est. net:{" "}
                  <strong>{money(result.judge_pick.net_capacity_usd)}</strong>
                </div>
                {result.judge_pick.failure_reasons?.length > 0 && (
                  <div style={{ color: "var(--crimson)", marginTop: 4 }}>
                    {result.judge_pick.failure_reasons.join(" ")}
                  </div>
                )}
              </div>
            </div>

            <div
              style={{
                padding: "12px 14px",
                borderRadius: 8,
                background: "var(--emerald-bg)",
                border: "1px solid var(--emerald-border)",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                <strong style={{ fontSize: 12.5 }}>POPCORN CP-SAT OPTIMAL</strong>
                <span className={result.popcorn_pick.feasible ? "badge badge-emerald" : "badge badge-crimson"}>
                  {result.popcorn_pick.feasible ? `✓ Holds ${result.promised_clock}` : "✗ Escalated"}
                </span>
              </div>
              <div style={{ fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.55 }}>
                <div>
                  {result.popcorn_pick.store_name} · {result.popcorn_pick.bay_label} · {result.popcorn_pick.tech_name}
                </div>
                <div>
                  Finish: <strong>{result.popcorn_pick.projected_completion_clock || "Infeasible"}</strong> · Idle
                  recovered: <strong>{result.popcorn_pick.idle_minutes_recovered}m</strong> · Est. net:{" "}
                  <strong>{money(result.popcorn_pick.net_capacity_usd)}</strong>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
