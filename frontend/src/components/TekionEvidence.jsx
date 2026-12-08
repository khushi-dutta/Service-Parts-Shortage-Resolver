import React from "react";

export function TekionEvidence() {
  return (
    <section className="card" style={{ marginBottom: 18 }} aria-label="Tekion customer story connection">
      <div className="card-eyebrow">Tekion customer story · May 9, 2024</div>
      <h3>From digital service workflows to disruption recovery</h3>
      <p>Tekion’s Stevens Creek Volkswagen story describes online scheduling, mobile check-in,
        and direct communication between technicians and service advisors.</p>
      <p><strong>Popcorn’s proposed extension:</strong> when a missing part threatens pickup,
        jointly evaluate sourcing and workshop schedules, explain the recovery plan,
        and keep the customer informed.</p>
      <a href="https://tekion.com/testimonials/scvw-tekion-dealer-management-system-review" target="_blank" rel="noopener noreferrer">Read the official Tekion customer story</a>
      <p style={{ fontSize: 12, color: "var(--ink-muted)" }}>Industry context, not Popcorn validation:
        this dealership has not tested Popcorn. No Tekion endorsement or live production integration is claimed.</p>
    </section>
  );
}
