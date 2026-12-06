import React, { useEffect, useRef } from "react";
import { Bot, Cpu, MessagesSquare, Play, Send, X } from "lucide-react";

const COPILOT_PROMPTS = [
  "Why did we reject Store #2?",
  "Explain the latest net savings math",
  "How do atomic 10-min TTL locks stop races?",
  "Resolve VIP RO #4840 on Bay 07",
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
  const localThreadRef = useRef(
    copilotThreadId || `copilot-${Math.random().toString(36).slice(2, 10)}`
  );
  const effectiveThreadId = copilotThreadId || localThreadRef.current;

  useEffect(() => {
    if (copilotOpen) {
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [copilotOpen]);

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
            <strong id="copilot-drawer-title">Service Advisor Copilot</strong>
            <span className="badge badge-stone" style={{ textTransform: "none" }}>
              <MessagesSquare size={10} />
              {userTurns > 1 ? `Multi-Turn (${userTurns})` : "Thread"} ·{" "}
              {effectiveThreadId.slice(0, 12)}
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
                          setActiveView("guardrails");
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
              Querying live store inventory &amp; audit state...
            </div>
          )}
        </div>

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
