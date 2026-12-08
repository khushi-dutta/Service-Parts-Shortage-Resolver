import React, { useEffect, useRef, useState } from "react";
import { CarFront, History, Mic, MicOff, RefreshCw, Sparkles } from "lucide-react";
import { apiJson } from "../api/client";

const DEMO_TRANSCRIPTS = [
  "Stock 101 row B space 4 condition minor scratch on rear bumper",
  "Lot 102 row A space 2 condition clean exterior ready for frontline",
  "Stock 104 row C space 1 condition front right tire low pressure",
];

export function LotWalkDesk({ data, mutate, busy, token, role }) {
  const [transcript, setTranscript] = useState(DEMO_TRANSCRIPTS[0]);
  const [listening, setListening] = useState(false);
  const [speechSupported, setSpeechSupported] = useState(false);
  const [speechNote, setSpeechNote] = useState("");
  const [preview, setPreview] = useState(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [editedStock, setEditedStock] = useState("");
  const [editedLocation, setEditedLocation] = useState("");
  const [editedCondition, setEditedCondition] = useState("");
  const recognitionRef = useRef(null);

  useEffect(() => {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    setSpeechSupported(Boolean(SpeechRec));
    return () => {
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop();
        } catch {
          // ignore cleanup errors
        }
      }
    };
  }, []);

  function toggleMic() {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      setSpeechNote("Browser speech recognition is unavailable here; type or use a demo voice transcript below.");
      return;
    }
    if (listening && recognitionRef.current) {
      recognitionRef.current.stop();
      setListening(false);
      return;
    }
    const recognition = new SpeechRec();
    recognition.lang = "en-US";
    recognition.interimResults = true;
    recognition.continuous = true;
    recognition.onresult = (event) => {
      let combined = "";
      for (let i = 0; i < event.results.length; i += 1) {
        combined += event.results[i][0].transcript + " ";
      }
      setTranscript(combined.trim());
    };
    recognition.onerror = (event) => {
      setSpeechNote(`Microphone error: ${event.error || "unavailable"}. You can still type or edit the transcript.`);
      setListening(false);
    };
    recognition.onend = () => {
      setListening(false);
    };
    recognitionRef.current = recognition;
    setSpeechNote("Listening… say e.g. 'Stock 101 row B space 4 condition scratch on rear bumper'.");
    setListening(true);
    recognition.start();
  }

  async function runPreview(textToParse = transcript) {
    setPreviewBusy(true);
    setPreviewError("");
    try {
      const res = await apiJson("/api/operations/lot/preview", {
        method: "POST",
        token,
        role,
        body: { transcript: textToParse },
      });
      setPreview(res);
      setEditedStock(res.stock || "");
      setEditedLocation(res.location || "");
      setEditedCondition(res.condition || "");
    } catch (err) {
      setPreviewError(err.message);
    } finally {
      setPreviewBusy(false);
    }
  }

  const vehicles = data.vehicles || [];
  const lotEvents = data.lot_events || [];
  const matchedVehicle = vehicles.find((v) => v.stock === editedStock);

  async function handleSync(e) {
    e.preventDefault();
    if (!matchedVehicle) {
      setPreviewError("Select or parse a valid stock ID before syncing.");
      return;
    }
    const next = await mutate(
      "/lot/sync",
      {
        stock: matchedVehicle.stock,
        location: editedLocation,
        condition: editedCondition,
        vehicle_version: matchedVehicle.version,
        transcript,
      },
      `Synced ${matchedVehicle.stock} to local inventory.`
    );
    if (next) {
      setPreview(null);
    }
  }

  return (
    <>
      <div className="kpi-strip">
        {[
          ["Lot vehicles", vehicles.length],
          ["Awaiting walk-around", vehicles.filter((v) => v.condition === "Awaiting walk-around").length],
          ["Synced updates", lotEvents.length],
          ["Sync target", "Local inventory"],
        ].map(([label, value]) => (
          <div className="kpi-card" key={label}>
            <div className="kpi-label">{label}</div>
            <div className="kpi-value">{value}</div>
          </div>
        ))}
      </div>

      <div className="card doc-scope-banner">
        <div>
          <strong>Local inventory sync (no live DMS write)</strong>
          <p>
            Voice lot walk updates are persisted to the local dealership inventory table with optimistic version checks.
            Live DMS inventory integration would require additional work.
          </p>
        </div>
        <span className="badge badge-stone">Local workspace sync</span>
      </div>

      <div className="operations-columns">
        <section className="card">
          <div className="card-header">
            <h2><Mic size={20} /> Voice lot walk capture</h2>
            <span className={`badge ${listening ? "badge-crimson" : "badge-stone"}`}>
              {listening ? "Recording…" : speechSupported ? "Mic ready" : "Text fallback"}
            </span>
          </div>

          <div className="toolbar-actions" style={{ marginBottom: 12 }}>
            <button
              className={`btn ${listening ? "btn-danger" : "btn-primary"}`}
              type="button"
              disabled={busy}
              onClick={toggleMic}
            >
              {listening ? <><MicOff size={14} /> Stop microphone</> : <><Mic size={14} /> Start microphone</>}
            </button>
            <button
              className="btn"
              type="button"
              disabled={previewBusy || busy || transcript.trim().length < 5}
              onClick={() => runPreview(transcript)}
            >
              <Sparkles size={14} /> Parse transcript
            </button>
          </div>

          {speechNote && <p className="workspace-note" role="status">{speechNote}</p>}

          <div className="toolbar-actions" style={{ marginBottom: 12 }}>
            {DEMO_TRANSCRIPTS.map((sample, idx) => (
              <button
                key={idx}
                className="btn btn-sm"
                type="button"
                onClick={() => {
                  setTranscript(sample);
                  runPreview(sample);
                }}
              >
                Sample {idx + 1}: {sample.slice(0, 10)}…
              </button>
            ))}
          </div>

          <label className="doc-textarea-label">
            Spoken transcript review
            <textarea
              rows={3}
              value={transcript}
              onChange={(e) => setTranscript(e.target.value)}
              placeholder="Say or type: Stock 101 row B space 4 condition minor scratch on rear bumper"
            />
          </label>

          {previewError && <p className="card-crimson operation-feedback" role="alert">{previewError}</p>}

          {preview && (
            <div className="lot-preview-box">
              <h3>Transcript extraction preview</h3>
              {preview.errors?.length > 0 && (
                <ul className="doc-issues-list">
                  {preview.errors.map((err, i) => (
                    <li key={i}>{err}</li>
                  ))}
                </ul>
              )}
              <form onSubmit={handleSync}>
                <div className="operations-form">
                  <label>
                    Stock ID
                    <select value={editedStock} onChange={(e) => setEditedStock(e.target.value)} required>
                      <option value="">Select stock ID…</option>
                      {vehicles.map((v) => (
                        <option key={v.stock} value={v.stock}>
                          {v.stock} · {v.vehicle}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Parsed location
                    <input
                      required
                      minLength={3}
                      maxLength={80}
                      value={editedLocation}
                      onChange={(e) => setEditedLocation(e.target.value)}
                      placeholder="Row B space 4"
                    />
                  </label>
                </div>
                <label className="doc-textarea-label">
                  Parsed condition note
                  <input
                    required
                    minLength={3}
                    maxLength={500}
                    value={editedCondition}
                    onChange={(e) => setEditedCondition(e.target.value)}
                    placeholder="Minor scratch on rear bumper"
                  />
                </label>
                {matchedVehicle && (
                  <p className="workspace-note">
                    Matched: <strong>{matchedVehicle.vehicle}</strong> (VIN <code>{matchedVehicle.vin}</code>) · Current:{" "}
                    {matchedVehicle.location} · v{matchedVehicle.version}
                  </p>
                )}
                <button className="btn btn-primary" disabled={busy || !matchedVehicle} type="submit">
                  <RefreshCw size={14} /> Sync to local inventory
                </button>
              </form>
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-header">
            <h2><CarFront size={20} /> Local lot inventory</h2>
            <span className="badge badge-stone">{vehicles.length} vehicles</span>
          </div>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Stock ID</th>
                  <th>Vehicle / VIN</th>
                  <th>Location</th>
                  <th>Condition</th>
                </tr>
              </thead>
              <tbody>
                {vehicles.map((v) => (
                  <tr key={v.stock}>
                    <td>
                      <strong>{v.stock}</strong>
                      <small className="table-detail">v{v.version}</small>
                    </td>
                    <td>
                      {v.vehicle}
                      <small className="table-detail">{v.vin}</small>
                    </td>
                    <td>{v.location}</td>
                    <td>{v.condition}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <section className="card">
        <div className="card-header">
          <h2><History size={20} /> Timestamped change history</h2>
          <span className="badge badge-stone">{lotEvents.length} updates</span>
        </div>
        {lotEvents.length === 0 ? (
          <p className="workspace-note">No lot walk updates synced yet. Capture or parse a transcript above to log a change.</p>
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Timestamp</th>
                  <th>Stock</th>
                  <th>Location change</th>
                  <th>Condition change</th>
                  <th>Transcript &amp; status</th>
                </tr>
              </thead>
              <tbody>
                {lotEvents.map((ev) => (
                  <tr key={ev.id}>
                    <td>
                      {new Date(ev.at).toLocaleTimeString()}
                      <small className="table-detail">{ev.actor}</small>
                    </td>
                    <td><strong>{ev.stock}</strong></td>
                    <td>
                      {ev.before?.location} → <strong>{ev.after?.location}</strong>
                    </td>
                    <td>
                      {ev.before?.condition} → <strong>{ev.after?.condition}</strong>
                    </td>
                    <td>
                      <span>“{ev.transcript}”</span>
                      <small className="table-detail">{ev.sync_status}</small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
