import React, { useState } from "react";
import { FileSpreadsheet, Play, Upload, X } from "lucide-react";
import { apiJson } from "../api/client";

export function CsvImportModal({
  open,
  onClose,
  token,
  role,
  onImported,
}) {
  const [csvText, setCsvText] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [summary, setSummary] = useState(null);

  if (!open) return null;

  async function loadSample() {
    setError("");
    try {
      const data = await apiJson("/api/scenarios/sample-csv", { token, role });
      setCsvText(data.csv_text || "");
    } catch (err) {
      setError(err.message);
    }
  }

  function handleFile(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => setCsvText(String(reader.result || ""));
    reader.readAsText(file);
  }

  async function submitCsv() {
    if (!csvText.trim()) return;
    setLoading(true);
    setError("");
    setSummary(null);
    try {
      const data = await apiJson("/api/scenarios/import-csv", {
        method: "POST",
        token,
        role,
        body: { csv_text: csvText, auto_solve: true },
      });
      setSummary(data);
      if (onImported) await onImported(data);
    } catch (err) {
      setError(err.message || "CSV validation failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div
        className="copilot-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="Import Dealership CSV"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="card-header" style={{ marginBottom: 8 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <FileSpreadsheet size={17} style={{ color: "var(--accent)" }} />
            <strong>Import Dealership Scenario (CSV)</strong>
          </div>
          <button className="btn btn-sm" onClick={onClose} aria-label="Close CSV Modal">
            <X size={14} />
          </button>
        </div>

        <p style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 0 }}>
          Upload or paste a CSV containing <code>TECH</code>, <code>INVENTORY</code>, and <code>RO</code> rows.
          Popcorn validates schema &amp; constraints, imports into SQLite, and runs OR-Tools CP-SAT live.
        </p>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
          <button type="button" className="btn btn-sm" onClick={loadSample}>
            Load Sample Custom EV Dealership CSV
          </button>
          <label className="btn btn-sm" style={{ cursor: "pointer" }}>
            <Upload size={12} /> Upload .CSV File
            <input type="file" accept=".csv,text/csv" style={{ display: "none" }} onChange={handleFile} />
          </label>
        </div>

        <textarea
          className="input-text"
          rows={11}
          style={{ fontFamily: "var(--font-mono)", fontSize: 11, width: "100%", marginBottom: 10 }}
          placeholder="Click 'Load Sample Custom EV Dealership CSV' or paste CSV rows here..."
          value={csvText}
          onChange={(e) => setCsvText(e.target.value)}
        />

        {error && (
          <div className="card-crimson" role="alert" style={{ padding: "8px 10px", fontSize: 12, marginBottom: 10 }}>
            <strong>Validation Error:</strong> {error}
          </div>
        )}

        {summary && (
          <div className="card-emerald" style={{ padding: "8px 10px", fontSize: 12, marginBottom: 10 }}>
            Imported {summary.imported_counts.technicians} tech(s), {summary.imported_counts.inventory_rows} inventory row(s),{" "}
            {summary.imported_counts.repair_orders} RO(s). Solved <strong>{summary.primary_stalled_ro_id}</strong> ({summary.resolution?.outcome}).
          </div>
        )}

        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Close
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={loading || !csvText.trim()}
            onClick={submitCsv}
          >
            <Play size={13} /> {loading ? "Validating & Solving..." : "Validate & Solve CSV"}
          </button>
        </div>
      </div>
    </div>
  );
}
