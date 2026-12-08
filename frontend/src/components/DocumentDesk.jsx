import React, { useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, ExternalLink, FileScan, ShieldAlert, Upload } from "lucide-react";

const FIELD_KEYS = [
  ["vin", "VIN (17 chars)"],
  ["owner", "Owner / Named insured"],
  ["state", "Issuing / coverage state"],
  ["expiration", "Expiration (YYYY-MM-DD)"],
  ["effective", "Effective (YYYY-MM-DD)"],
  ["policy", "Policy number"],
  ["coverage", "Liability limits"],
  ["title_number", "Title number"],
  ["lienholder", "Lienholder"],
  ["plate", "License plate"],
];

const RELEVANT_FIELDS = {
  insurance: ["vin", "owner", "state", "policy", "effective", "expiration", "coverage"],
  registration: ["vin", "owner", "state", "plate", "expiration"],
  title: ["vin", "owner", "state", "title_number", "lienholder"],
};

const LABEL_REGEXES = {
  vin: /^\s*(?:VIN|VEHICLE IDENTIFICATION NUMBER)\s*[:#]\s*(.+?)\s*$/im,
  owner: /^\s*(?:OWNER|REGISTERED OWNER|NAMED INSURED|INSURED)\s*[:#]\s*(.+?)\s*$/im,
  expiration: /^\s*(?:EXPIRATION|EXPIRES|EXPIRY|POLICY END)\s*[:#]\s*(.+?)\s*$/im,
  effective: /^\s*(?:EFFECTIVE|POLICY START)\s*[:#]\s*(.+?)\s*$/im,
  policy: /^\s*(?:POLICY(?: NUMBER| NO)?)\s*[:#]\s*(.+?)\s*$/im,
  title_number: /^\s*(?:TITLE NUMBER|TITLE NO)\s*[:#]\s*(.+?)\s*$/im,
  plate: /^\s*(?:PLATE|LICENSE PLATE)\s*[:#]\s*(.+?)\s*$/im,
  state: /^\s*(?:STATE)\s*[:#]\s*(.+?)\s*$/im,
  coverage: /^\s*(?:LIABILITY|COVERAGE)\s*[:#]\s*(.+?)\s*$/im,
  lienholder: /^\s*(?:LIENHOLDER)\s*[:#]\s*(.+?)\s*$/im,
};

function parseTextFields(text) {
  const out = {};
  for (const [key, rx] of Object.entries(LABEL_REGEXES)) {
    const match = (text || "").match(rx);
    out[key] = match ? match[1].trim() : "";
  }
  if (out.vin) out.vin = out.vin.toUpperCase().replace(/\s+/g, "");
  return out;
}

const DEMO_PRESETS = {
  insurance_valid: {
    kind: "insurance",
    expected_vin: "WA1VAAF77RD018421",
    expected_owner: "Jordan Lee",
    state: "CA",
    text: [
      "CALIFORNIA AUTO INSURANCE ID CARD",
      "NAMED INSURED: Jordan Lee",
      "VIN: WA1VAAF77RD018421",
      "STATE: CA",
      "POLICY NUMBER: CA-992841-AUTO",
      "EFFECTIVE: 2026-01-01",
      "EXPIRATION: 2027-06-30",
      "LIABILITY: $30,000 / $60,000 / $15,000",
    ].join("\n"),
  },
  registration_mismatch: {
    kind: "registration",
    expected_vin: "WA1VAAF77RD018421",
    expected_owner: "Jordan Lee",
    state: "CA",
    text: [
      "CALIFORNIA DMV REGISTRATION CARD",
      "REGISTERED OWNER: Jordan A. Lee-Mismatch",
      "VIN: WA1VAAF77RD018429",
      "STATE: CA",
      "PLATE: 9ABC123",
      "EXPIRATION: 2024-03-15",
    ].join("\n"),
  },
  title_valid: {
    kind: "title",
    expected_vin: "WA1VAAF77RD018421",
    expected_owner: "Jordan Lee",
    state: "CA",
    text: [
      "CALIFORNIA CERTIFICATE OF TITLE",
      "OWNER: Jordan Lee",
      "VIN: WA1VAAF77RD018421",
      "STATE: CA",
      "TITLE NUMBER: CA-TTL-7741209",
      "LIENHOLDER: NONE",
    ].join("\n"),
  },
};

function QueuedDocumentCard({ doc, mutate, busy, role }) {
  const [editing, setEditing] = useState(false);
  const [draftFields, setDraftFields] = useState(() => ({ ...doc.fields }));
  const [expectedVin, setExpectedVin] = useState(doc.expected_vin);
  const [expectedOwner, setExpectedOwner] = useState(doc.expected_owner);
  const [docState, setDocState] = useState(doc.state || "CA");

  useEffect(() => {
    setDraftFields({ ...doc.fields });
    setExpectedVin(doc.expected_vin);
    setExpectedOwner(doc.expected_owner);
    setDocState(doc.state || "CA");
  }, [doc]);

  const blocked = doc.issues.length > 0;
  const visibleKeys = RELEVANT_FIELDS[doc.kind] || Object.keys(doc.fields || {});

  return (
    <div className={`doc-queue-item ${blocked ? "doc-blocked" : doc.reviewed ? "doc-reviewed" : "doc-ready"}`}>
      <div className="doc-queue-head">
        <div>
          <strong>{doc.id}</strong> · <span className="doc-kind">{doc.kind}</span> ·{" "}
          <span className="meta-label">{doc.source}{doc.confidence != null ? ` (${Math.round(doc.confidence)}% OCR)` : ""}</span>
        </div>
        <div className="toolbar-actions">
          {doc.reviewed ? (
            <span className="badge badge-emerald"><CheckCircle2 size={12} /> Reviewed</span>
          ) : blocked ? (
            <span className="badge badge-crimson"><ShieldAlert size={12} /> Blocked ({doc.issues.length} {doc.issues.length === 1 ? "flag" : "flags"})</span>
          ) : (
            <span className="badge badge-amber">Ready for manager review</span>
          )}
        </div>
      </div>

      <p className="doc-meta-line">
        Deal record: <code>{doc.expected_vin}</code> · {doc.expected_owner} · State {doc.state}
      </p>

      {blocked && (
        <ul className="doc-issues-list" aria-label={`Validation flags for ${doc.id}`}>
          {doc.issues.map((issue, idx) => (
            <li key={idx}><AlertTriangle size={13} /> {issue}</li>
          ))}
        </ul>
      )}

      {editing ? (
        <form
          className="doc-edit-form"
          onSubmit={async (e) => {
            e.preventDefault();
            const res = await mutate(
              "/documents/update",
              {
                document_id: doc.id,
                fields: draftFields,
                expected_vin: expectedVin,
                expected_owner: expectedOwner,
                state: docState,
              },
              `Re-validated ${doc.id} against California screening rules.`
            );
            if (res) setEditing(false);
          }}
        >
          <div className="operations-form">
            <label>
              Expected VIN
              <input required minLength={17} maxLength={17} value={expectedVin} onChange={(e) => setExpectedVin(e.target.value.toUpperCase())} />
            </label>
            <label>
              Expected Owner
              <input required minLength={2} maxLength={80} value={expectedOwner} onChange={(e) => setExpectedOwner(e.target.value)} />
            </label>
            <label>
              Deal State (CA only)
              <input required minLength={2} maxLength={2} value={docState} onChange={(e) => setDocState(e.target.value.toUpperCase())} />
            </label>
            {visibleKeys.map((key) => {
              const label = FIELD_KEYS.find(([k]) => k === key)?.[1] || key;
              return (
                <label key={key}>
                  {label}
                  <input
                    value={draftFields[key] || ""}
                    onChange={(e) => setDraftFields((prev) => ({ ...prev, [key]: e.target.value }))}
                  />
                </label>
              );
            })}
          </div>
          <div className="toolbar-actions">
            <button className="btn btn-primary btn-sm" disabled={busy} type="submit">Save &amp; re-validate</button>
            <button className="btn btn-sm" type="button" onClick={() => setEditing(false)}>Cancel</button>
          </div>
        </form>
      ) : (
        <div className="doc-fields-grid">
          {visibleKeys.map((key) => (
            <div className="doc-field-chip" key={key}>
              <span>{FIELD_KEYS.find(([k]) => k === key)?.[1] || key}</span>
              <strong>{doc.fields?.[key] || "—"}</strong>
            </div>
          ))}
        </div>
      )}

      <div className="doc-queue-actions">
        {!editing && (
          <button className="btn btn-sm" disabled={busy} onClick={() => setEditing(true)}>
            Edit extracted fields
          </button>
        )}
        {!doc.reviewed && (
          <button
            className="btn btn-primary btn-sm"
            disabled={busy || blocked || role !== "MANAGER"}
            title={
              blocked
                ? "Resolve all mismatches before marking reviewed"
                : role !== "MANAGER"
                ? "Manager approval required"
                : "Approve document screening"
            }
            onClick={() =>
              mutate(
                "/documents/review",
                { document_id: doc.id },
                `Marked ${doc.id} reviewed (human verification still required for deal finalization).`
              )
            }
          >
            Mark reviewed
          </button>
        )}
        {doc.reviewed && doc.reviewed_by && (
          <span className="meta-label">
            Approved by {doc.reviewed_by} at {new Date(doc.reviewed_at).toLocaleTimeString()}
          </span>
        )}
      </div>
    </div>
  );
}

export function DocumentDesk({ data, mutate, busy, role }) {
  const [kind, setKind] = useState("insurance");
  const [expectedVin, setExpectedVin] = useState("WA1VAAF77RD018421");
  const [expectedOwner, setExpectedOwner] = useState("Jordan Lee");
  const [stateCode, setStateCode] = useState("CA");
  const [rawText, setRawText] = useState(DEMO_PRESETS.insurance_valid.text);
  const [fields, setFields] = useState(() => parseTextFields(DEMO_PRESETS.insurance_valid.text));
  const [source, setSource] = useState("demo_text");
  const [confidence, setConfidence] = useState(null);
  const [previewUrl, setPreviewUrl] = useState("");
  const [ocrStatus, setOcrStatus] = useState("");
  const [ocrRunning, setOcrRunning] = useState(false);

  const docs = data.documents || [];
  const blockedCount = docs.filter((d) => d.issues.length > 0).length;
  const readyCount = docs.filter((d) => d.issues.length === 0 && !d.reviewed).length;
  const reviewedCount = docs.filter((d) => d.reviewed).length;

  const visibleIntakeKeys = useMemo(() => RELEVANT_FIELDS[kind] || [], [kind]);

  async function runImageOcr(file) {
    if (!file) return;
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    const url = URL.createObjectURL(file);
    setPreviewUrl(url);
    setOcrRunning(true);
    setOcrStatus("Initializing local Tesseract OCR engine…");
    try {
      const { createWorker } = await import("tesseract.js");
      const worker = await createWorker("eng", 1, {
        workerPath: "/ocr/worker.min.js",
        corePath: "/ocr",
        langPath: "/ocr",
        gzip: true,
        logger: (m) => {
          if (m.status === "recognizing text") {
            setOcrStatus(`Running local OCR… ${Math.round((m.progress || 0) * 100)}%`);
          }
        },
      });
      const result = await worker.recognize(file);
      await worker.terminate();
      const text = (result?.data?.text || "").trim();
      const conf = typeof result?.data?.confidence === "number" ? result.data.confidence : null;
      setRawText(text || "No text detected in image.");
      setFields(parseTextFields(text));
      setSource("browser_ocr");
      setConfidence(conf);
      setOcrStatus(
        conf != null
          ? `Local OCR complete (${Math.round(conf)}% confidence). Inspect & edit fields below before screening.`
          : "Local OCR complete. Inspect & edit fields below."
      );
    } catch (err) {
      setOcrStatus(`OCR failed: ${err?.message || "Could not process image."}`);
    } finally {
      setOcrRunning(false);
    }
  }

  function applyPreset(presetKey) {
    const p = DEMO_PRESETS[presetKey];
    setKind(p.kind);
    setExpectedVin(p.expected_vin);
    setExpectedOwner(p.expected_owner);
    setStateCode(p.state);
    setRawText(p.text);
    setFields(parseTextFields(p.text));
    setSource("demo_text");
    setConfidence(null);
    setOcrStatus("Loaded demo document text. You can edit any extracted field before screening.");
  }

  function generateSampleScanAndOcr() {
    const canvas = document.createElement("canvas");
    canvas.width = 900;
    canvas.height = 420;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#111827";
    ctx.font = "bold 24px monospace";
    const lines = DEMO_PRESETS.insurance_valid.text.split("\n");
    lines.forEach((line, idx) => {
      ctx.fillText(line, 36, 52 + idx * 42);
    });
    canvas.toBlob((blob) => {
      if (blob) {
        const file = new File([blob], "sample-ca-insurance.png", { type: "image/png" });
        runImageOcr(file);
      }
    }, "image/png");
  }

  return (
    <>
      <div className="kpi-strip">
        {[
          ["Queued documents", docs.length],
          ["Blocked mismatches", blockedCount],
          ["Ready for manager", readyCount],
          ["Manager reviewed", reviewedCount],
        ].map(([label, value]) => (
          <div className="kpi-card" key={label}>
            <div className="kpi-label">{label}</div>
            <div className="kpi-value">{value}</div>
          </div>
        ))}
      </div>

      <div className="card doc-scope-banner">
        <div>
          <strong>California-only document screening</strong>
          <p>
            Applies limited California DMV title, registration, and standard liability ($30k/$60k/$15k) rules.
            Full nationwide compliance, lien payoffs, and live DMV verification require additional work and human sign-off.
          </p>
        </div>
        <div className="toolbar-actions">
          <a className="btn btn-sm" href="https://www.dmv.ca.gov/portal/vehicle-registration/insurance-requirements/" target="_blank" rel="noreferrer">
            CA DMV Insurance Rules <ExternalLink size={12} />
          </a>
          <a className="btn btn-sm" href="https://www.dmv.ca.gov/portal/vehicle-registration/titles/title-transfers-and-changes/" target="_blank" rel="noreferrer">
            CA DMV Title Rules <ExternalLink size={12} />
          </a>
        </div>
      </div>

      <div className="operations-columns">
        <section className="card">
          <div className="card-header">
            <h2><FileScan size={20} /> Document intake &amp; local OCR</h2>
            <span className="badge badge-stone">Tesseract.js · In-browser</span>
          </div>

          <div className="doc-upload-box">
            <label className="btn btn-primary">
              <Upload size={14} /> Upload scanned image (PNG/JPG)
              <input
                type="file"
                accept="image/*"
                hidden
                disabled={ocrRunning || busy}
                onChange={(e) => runImageOcr(e.target.files?.[0])}
              />
            </label>
            <button className="btn" type="button" disabled={ocrRunning || busy} onClick={generateSampleScanAndOcr}>
              Test real OCR on sample scan
            </button>
          </div>

          {ocrStatus && <p className="workspace-note" role="status">{ocrStatus}</p>}
          {previewUrl && (
            <div className="doc-preview-wrap">
              <img src={previewUrl} alt="Uploaded document scan preview" className="doc-preview-img" />
            </div>
          )}

          <div className="toolbar-actions" style={{ marginBottom: 12 }}>
            <button className="btn btn-sm" type="button" onClick={() => applyPreset("insurance_valid")}>Demo: Valid CA insurance</button>
            <button className="btn btn-sm" type="button" onClick={() => applyPreset("registration_mismatch")}>Demo: Mismatched registration</button>
            <button className="btn btn-sm" type="button" onClick={() => applyPreset("title_valid")}>Demo: Valid CA title</button>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              mutate(
                "/documents",
                {
                  kind,
                  text: rawText,
                  expected_vin: expectedVin,
                  expected_owner: expectedOwner,
                  state: stateCode,
                  source,
                  confidence,
                  fields,
                },
                `Screened ${kind} document against California rules.`
              );
            }}
          >
            <div className="operations-form">
              <label>
                Document type
                <select value={kind} onChange={(e) => setKind(e.target.value)}>
                  <option value="insurance">Insurance card / binder</option>
                  <option value="registration">Registration card</option>
                  <option value="title">Vehicle title</option>
                </select>
              </label>
              <label>
                Deal state (CA only)
                <input required minLength={2} maxLength={2} value={stateCode} onChange={(e) => setStateCode(e.target.value.toUpperCase())} />
              </label>
              <label>
                Expected deal VIN
                <input required minLength={17} maxLength={17} value={expectedVin} onChange={(e) => setExpectedVin(e.target.value.toUpperCase())} />
              </label>
              <label>
                Expected owner / insured
                <input required minLength={2} maxLength={80} value={expectedOwner} onChange={(e) => setExpectedOwner(e.target.value)} />
              </label>
            </div>

            <label className="doc-textarea-label">
              OCR / extracted raw text
              <textarea
                rows={6}
                required
                minLength={10}
                value={rawText}
                onChange={(e) => {
                  const next = e.target.value;
                  setRawText(next);
                  setFields(parseTextFields(next));
                  setSource("pasted_text");
                  setConfidence(null);
                }}
              />
            </label>

            <h3 className="doc-subhead">Editable extracted fields</h3>
            <div className="operations-form">
              {visibleIntakeKeys.map((key) => {
                const label = FIELD_KEYS.find(([k]) => k === key)?.[1] || key;
                return (
                  <label key={key}>
                    {label}
                    <input
                      value={fields[key] || ""}
                      onChange={(e) => {
                        const val = e.target.value;
                        setFields((prev) => ({ ...prev, [key]: val }));
                        setSource("human_edited");
                      }}
                    />
                  </label>
                );
              })}
            </div>

            <button className="btn btn-primary" disabled={busy || ocrRunning} type="submit">
              Run CA compliance screening
            </button>
          </form>
        </section>

        <section className="card">
          <div className="card-header">
            <h2><ShieldAlert size={20} /> Compliance review queue</h2>
            <span className="badge badge-stone">{docs.length} in queue</span>
          </div>
          <p className="card-subtitle">
            Unresolved VIN, owner, expiration, or California rule mismatches block manager approval until corrected and re-validated.
          </p>
          {role !== "MANAGER" && (
            <p className="workspace-note">Advisors can scan, edit fields, and re-validate; managers approve clean documents.</p>
          )}
          {docs.length === 0 ? (
            <p className="workspace-note">No documents screened yet. Upload a scan or run a demo preset on the left.</p>
          ) : (
            <div className="doc-queue-list">
              {docs.map((doc) => (
                <QueuedDocumentCard key={doc.id} doc={doc} mutate={mutate} busy={busy} role={role} />
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}
