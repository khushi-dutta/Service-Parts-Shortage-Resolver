import React from "react";
import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { NhtsaEvidence } from "../components/NhtsaEvidence";
import { TekionEvidence } from "../components/TekionEvidence";

describe("Evidence provenance", () => {
  it("marks fallback campaigns as demo without official campaign links", () => {
    render(<NhtsaEvidence evidence={{ recall_status: "demo_fallback", recalls_preview: [{ campaign: "Fixture", is_demo: true }] }} />);
    expect(screen.getByText(/Demo fallback .* Not live recall data/i)).toBeVisible();
    expect(screen.getByText(/Live campaign count unavailable/)).toBeVisible();
    expect(screen.queryByText("View NHTSA campaign record")).not.toBeInTheDocument();
  });
  it("shows the full count independently from the preview and links its evidence", () => {
    render(<NhtsaEvidence evidence={{ recall_status: "live", potential_campaigns_count: 5, recalls_preview: [{ campaign: "24V001", source_url: "https://api.nhtsa.gov/recalls/campaignNumber?campaignNumber=24V001" }] }} />);
    expect(screen.getByText("5 potentially relevant campaign(s); showing 1.")).toBeVisible();
    expect(screen.getByRole("link", { name: "View NHTSA campaign record" })).toHaveAttribute("href", "https://api.nhtsa.gov/recalls/campaignNumber?campaignNumber=24V001");
  });
  it("attributes the customer story without claiming a Popcorn pilot", () => {
    render(<TekionEvidence />);
    expect(screen.getByRole("link", { name: /official Tekion customer story/ })).toHaveAttribute("href", "https://tekion.com/testimonials/scvw-tekion-dealer-management-system-review");
    expect(screen.getByText(/this dealership has not tested Popcorn/)).toBeVisible();
  });
});
