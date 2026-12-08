import React from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AppointmentDesk } from "../components/AppointmentDesk";
import { DocumentDesk } from "../components/DocumentDesk";
import { LotWalkDesk } from "../components/LotWalkDesk";

const BASE_DATA = {
  version: 1,
  resources: [
    { id: "PAIR-1", technician: "Maya Chen", bay: "Demo bay A", certs: ["BRAKES", "DIAGNOSTICS"], available: true },
  ],
  appointments: [
    { id: "APT-001", customer: "Jordan Lee", vehicle: "Audi Q7", cert: "BRAKES", duration: 60, arrival: 0, promise: 120, urgent: false, status: "booked" },
  ],
  plan: {
    version: 1,
    status: "proposal",
    changed: ["APT-001"],
    unscheduled: [],
    trace: [{ agent: "Dispatch optimizer", detail: "1 scheduled" }],
    assignments: [{ id: "APT-001", resource_id: "PAIR-1", technician: "Maya Chen", bay: "Demo bay A", start: 0, end: 60, late: 0 }],
  },
  documents: [
    {
      id: "DOC-11111111",
      kind: "insurance",
      expected_vin: "WA1VAAF77RD018421",
      expected_owner: "Jordan Lee",
      state: "CA",
      source: "browser_ocr",
      confidence: 72,
      reviewed: false,
      issues: ["VIN does not match the deal vehicle.", "OCR confidence is low or unavailable; inspect and correct extracted text."],
      fields: {
        vin: "WA1VAAF77RD018429",
        owner: "Jordan Lee",
        state: "CA",
        policy: "CA-123",
        effective: "2026-01-01",
        expiration: "2027-01-01",
        coverage: "$30,000 / $60,000 / $15,000",
      },
    },
  ],
  vehicles: [
    { stock: "LOT-101", vehicle: "2024 Audi Q7", vin: "WA1VAAF77RD018421", location: "Row A space 1", condition: "Awaiting walk-around", version: 0 },
  ],
  lot_events: [
    {
      id: "LOT-EVT-1",
      at: "2026-12-08T10:00:00Z",
      actor: "MANAGER",
      stock: "LOT-101",
      before: { location: "Row A space 1", condition: "Awaiting walk-around" },
      after: { location: "Row B space 4", condition: "Minor scratch" },
      transcript: "Stock 101 row B space 4 condition minor scratch",
      sync_status: "Synced to local inventory",
    },
  ],
  events: [],
};

describe("Theme 1 Operations Modules", () => {
  it("renders AppointmentDesk and triggers urgent walk-in and manager publish", async () => {
    const user = userEvent.setup();
    const mutate = vi.fn().mockResolvedValue(BASE_DATA);
    render(<AppointmentDesk data={BASE_DATA} mutate={mutate} busy={false} role="MANAGER" />);

    expect(screen.getByText(/Dispatch board/i)).toBeVisible();
    await user.click(screen.getByRole("button", { name: /Add demo urgent walk-in/i }));
    expect(mutate).toHaveBeenCalledWith("/appointments", expect.objectContaining({ urgent: true }), expect.any(String));

    await user.click(screen.getByRole("button", { name: /Publish dispatch plan/i }));
    expect(mutate).toHaveBeenCalledWith("/appointments/event", expect.objectContaining({ action: "publish" }), expect.any(String));
  });

  it("renders DocumentDesk with CA-only screening, blocks mismatched review, and allows field editing", async () => {
    const user = userEvent.setup();
    const mutate = vi.fn().mockResolvedValue(BASE_DATA);
    render(<DocumentDesk data={BASE_DATA} mutate={mutate} busy={false} role="MANAGER" />);

    expect(screen.getByText(/California-only document screening/i)).toBeVisible();
    expect(screen.getByRole("link", { name: /CA DMV Insurance Rules/i })).toHaveAttribute(
      "href",
      "https://www.dmv.ca.gov/portal/vehicle-registration/insurance-requirements/"
    );

    const markBtn = screen.getByRole("button", { name: /Mark reviewed/i });
    expect(markBtn).toBeDisabled();

    await user.click(screen.getByRole("button", { name: /Edit extracted fields/i }));
    await user.click(screen.getByRole("button", { name: /Save & re-validate/i }));
    expect(mutate).toHaveBeenCalledWith("/documents/update", expect.objectContaining({ document_id: "DOC-11111111" }), expect.any(String));
  });

  it("renders LotWalkDesk with local inventory sync label, vehicle table, and change history", () => {
    const mutate = vi.fn().mockResolvedValue(BASE_DATA);
    render(<LotWalkDesk data={BASE_DATA} mutate={mutate} busy={false} token="tok" role="MANAGER" />);

    expect(screen.getByText(/Local inventory sync \(no live DMS write\)/i)).toBeVisible();
    expect(screen.getAllByText("LOT-101").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/Synced to local inventory/i)).toBeVisible();
  });
});
