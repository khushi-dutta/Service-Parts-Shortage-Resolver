import React, { useEffect, useRef, useState } from "react";
import { Bot, Cpu, MessagesSquare, Mic, MicOff, Play, Send, X } from "lucide-react";

const COPILOT_PROMPTS = [
  "Why this supplier?",
  "Which commitment becomes impossible if delivery slips?",
  "What changed since approval?",
  "What evidence is missing before we can reserve?",
  "Tech M. Vance called in sick at 1 PM—re-solve Bay 04 with R. Patel",
];

export function CopilotDrawer({
  copilotOpen,
  setCopilotOpen,
  copilotMessages,
  copilotInput,
  setCopilotInput,
  copilotLoading,
  copilotThreadId,
  sendCopilot,
  runScenario,
  setActiveView,
  runRaceTest,
}) {
  const inputRef = useRef(null);
  const recognitionRef = useRef(null);
  const [listening, setListening] = useState(false);
  const [voiceNote, setVoiceNote] = useState("");
  const localThreadRef = useRef(
    copilotThreadId || `copilot-${Math.random().toString(36).slice(2, 10)}`
  );
  const effectiveThreadId = copilotThreadId || localThreadRef.current;

  const speechSupported =
    typeof window !== "undefined" &&
    Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);

  useEffect(() => {
    if (copilotOpen) {
      setTimeout(() => inputRef.current?.focus(), 20);
    }
    return () => {
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop();
        } catch {
          // ignore
        }
      }
    };
  }, [copilotOpen]);

  function toggleVoice() {
    if (!speechSupported) {
      setVoiceNote("Browser voice API unavailable here — type or click a prompt above.");
      return;
    }
    if (listening && recognitionRef.current) {
      recognitionRef.current.stop();
      setListening(false);
      return;
    }
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    const rec = new SpeechRec();
    rec.lang = "en-US";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript || "";
      if (transcript) {
        setCopilotInput(transcript);
        setVoiceNote(`Captured voice: "${transcript}"`);
        sendCopilot(transcript, effectiveThreadId);
      }
      setListening(false);
    };
    rec.onerror = () => {
      setListening(false);
      setVoiceNote("Microphone permission denied or unavailable.");
    };
    rec.onend = () => setListening(false);
    recognitionRef.current = rec;
    setVoiceNote("Listening for shop floor voice command...");
    setListening(true);
    rec.start();
  }

  if (!copilotOpen) return null;

  const userTurns = copilotMessages.filter((m) => m.role === "user").length;

  return (
    <div className="drawer-backdrop" onClick={() => setCopilotOpen(false)}>
      <div
        className="copilot-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="copilot-drawer-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="card-header" style={{ marginBottom: 8 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <Bot size={18} style={{ color: "var(--accent)" }} />
            <strong id="copilot-drawer-title">Service Advisor Assistant</strong>
            <span className="badge badge-stone" style={{ textTransform: "none" }}>
              <MessagesSquare size={10} />
              {userTurns > 1 ? `Multi-Turn (${userTurns})` : "Voice & Text Grounded AI"}
            </span>
          </div>
          <button
            className="btn btn-sm"
            aria-label="Close Copilot"
            onClick={() => setCopilotOpen(false)}
          >
            <X size={14} />
          </button>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10 }}>
          {COPILOT_PROMPTS.map((p) => (
            <button
              key={p}
              className="btn btn-sm"
              disabled={copilotLoading}
              onClick={() => sendCopilot(p, effectiveThreadId)}
            >
              {p}
            </button>
          ))}
        </div>

        <div className="copilot-messages">
          {copilotMessages.map((m, idx) => {
            const hasCpSatReschedule =
              Boolean(m.reschedule) ||
              m.mode?.includes("reschedule") ||
              (m.toolsInvoked || []).some(
                (t) =>
                  t.toLowerCase().includes("reschedule") ||
                  t.toLowerCase().includes("cp_sat") ||
                  t.toLowerCase().includes("cpsat")
              );
            const isMultiTurnMsg = Boolean(m.multiTurn) || (m.turnCount && m.turnCount > 1);

            return (
              <div key={idx} className={`msg-bubble ${m.role === "user" ? "msg-user" : "msg-bot"}`}>
                {m.role === "bot" && (m.mode || isMultiTurnMsg || hasCpSatReschedule) && (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 5, marginBottom: 6 }}>
                    {m.mode && (
                      <span
                        className={
                          m.mode.startsWith("live_llm") ? "badge badge-emerald" : "badge badge-accent"
                        }
                      >
                        {m.mode.startsWith("live_llm")
                          ? m.mode.replace("live_llm_", "LLM: ")
                          : "Grounded Tools"}
                      </span>
                    )}
                    {isMultiTurnMsg && (
                      <span className="badge badge-accent">
                        <MessagesSquare size={10} /> Multi-Turn #{m.turnCount || userTurns}
                      </span>
                    )}
                    {hasCpSatReschedule && (
                      <span className="badge badge-emerald">
                        <Cpu size={10} /> CP-SAT Reschedule ✓
                      </span>
                    )}
                    {(m.toolsInvoked || []).map((t, ti) => (
                      <span key={ti} className="badge badge-stone" style={{ textTransform: "none" }}>
                        {t}
                      </span>
                    ))}
                  </div>
                )}
                <div>{m.text}</div>
                {m.facts?.length > 0 && (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 5, marginTop: 8 }}>
                    {m.facts.map((f, j) => (
                      <span key={j} className="badge badge-stone" style={{ textTransform: "none" }}>
                        {f}
                      </span>
                    ))}
                  </div>
                )}
                {m.action && (
                  <div style={{ marginTop: 8 }}>
                    <button
                      className="btn btn-primary btn-sm"
                      onClick={() => {
                        if (m.action.type === "resolve") {
                          runScenario(m.action.scenario, m.action.ro_id);
                        } else if (m.action.type === "race_test") {
                          setActiveView("diagnostics");
                          runRaceTest();
                        } else if (m.action.type === "reschedule") {
                          setActiveView("console");
                        }
                        setCopilotOpen(false);
                      }}
                    >
                      <Play size={12} /> {m.action.label}
                    </button>
                  </div>
                )}
              </div>
            );
          })}
          {copilotLoading && (
            <div className="msg-bubble msg-bot" style={{ color: "var(--ink-muted)" }}>
              Checking inventory, deadlines &amp; solver state...
            </div>
          )}
        </div>

        {voiceNote && (
          <div style={{ fontSize: 11.5, color: listening ? "var(--emerald)" : "var(--ink-muted)", marginBottom: 6 }}>
            {voiceNote}
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendCopilot(undefined, effectiveThreadId);
          }}
          style={{
            display: "flex",
            gap: 8,
            paddingTop: 10,
            borderTop: "1px solid var(--border-hairline)",
          }}
        >
          <button
            type="button"
            className={`btn ${listening ? "btn-danger" : ""}`}
            onClick={toggleVoice}
            title={speechSupported ? "Hands-free voice command (Web Speech API)" : "Voice command (Chrome/Edge Web Speech API)"}
            aria-label="Voice Command"
          >
            {listening ? <MicOff size={14} /> : <Mic size={14} />}
          </button>
          <input
            ref={inputRef}
            className="input-text"
            aria-label="Ask Service Advisor Assistant"
            placeholder="Ask or speak: Why this store? What if the courier is late?"
            value={copilotInput}
            onChange={(e) => setCopilotInput(e.target.value)}
          />
          <button
            className="btn btn-primary"
            type="submit"
            disabled={copilotLoading}
            aria-label="Send message"
          >
            <Send size={14} />
          </button>
        </form>
      </div>
    </div>
  );
}
