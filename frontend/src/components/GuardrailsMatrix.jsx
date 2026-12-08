import React from "react";
import { Zap } from "lucide-react";

export function GuardrailsMatrix({ guardrailScenarios, toneBadgeClass, loading, runScenario }) {
  return (
    <div className="card" style={{ marginBottom: 18 }}>
      <div className="card-header">
        <div className="card-eyebrow">Enterprise failure handling &amp; guardrail matrix</div>
        <span className="badge badge-stone">Live Chaos Injection</span>
      </div>
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th>Failure / Edge Scenario</th>
              <th>Automated System Response</th>
              <th>Guardrail</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {guardrailScenarios.map((g) => (
              <tr key={g.scenario}>
                <td style={{ fontWeight: 600, color: "var(--ink-primary)" }}>{g.label}</td>
                <td>{g.response}</td>
                <td>
                  <span className={toneBadgeClass(g.tone)}>{g.badge}</span>
                </td>
                <td>
                  <button
                    className="btn btn-sm"
                    disabled={loading}
                    onClick={() => runScenario(g.scenario, g.roId)}
                  >
                    <Zap size={12} /> Trigger
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
