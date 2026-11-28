import React, { useEffect, useRef } from "react";
import { Bot, Play, Send, X } from "lucide-react";

const COPILOT_PROMPTS = [
  "Why did we reject Store #2?",
  "Explain the latest net savings math",
  "How do atomic 10-min TTL locks stop races?",
  "Resolve VIP RO #4840 on Bay 07",
];

export function CopilotDrawer({
  copilotOpen,
  setCopilotOpen,
  copilotMessages,
  copilotInput,
  setCopilotInput,
  copilotLoading,
  sendCopilot,
  runScenario,
  setActiveView,
  runRaceTest,
}) {
  const inputRef = useRef(null);

  useEffect(() => {
    if (copilotOpen) {
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [copilotOpen]);

  if (!copilotOpen) return null;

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
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Bot size={18} style={{ color: "var(--accent)" }} />
            <strong id="copilot-drawer-title">Service Advisor Copilot</strong>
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
              onClick={() => sendCopilot(p)}
            >
              {p}
            </button>
          ))}
        </div>

        <div className="copilot-messages">
          {copilotMessages.map((m, idx) => (
            <div key={idx} className={`msg-bubble ${m.role === "user" ? "msg-user" : "msg-bot"}`}>
              {m.role === "bot" && m.mode && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: 5, marginBottom: 6 }}>
                  <span
                    className={
                      m.mode.startsWith("live_llm") ? "badge badge-emerald" : "badge badge-accent"
                    }
                  >
                    {m.mode.startsWith("live_llm") ? m.mode.replace("live_llm_", "LLM: ") : "Grounded Tools"}
                  </span>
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
                        setActiveView("guardrails");
                        runRaceTest();
                      }
                      setCopilotOpen(false);
                    }}
                  >
                    <Play size={12} /> {m.action.label}
                  </button>
                </div>
              )}
            </div>
          ))}
          {copilotLoading && (
            <div className="msg-bubble msg-bot" style={{ color: "var(--ink-muted)" }}>
              Querying live store inventory &amp; audit state...
            </div>
          )}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendCopilot();
          }}
          style={{
            display: "flex",
            gap: 8,
            paddingTop: 10,
            borderTop: "1px solid var(--border-hairline)",
          }}
        >
          <input
            ref={inputRef}
            className="input-text"
            aria-label="Ask Service Advisor Copilot"
            placeholder="Ask about Store #3, math, atomic locks, DLQ, or RO #4821..."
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
