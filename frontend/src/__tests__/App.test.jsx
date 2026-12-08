import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

function createBaselineDashboard(overrides = {}) {
  return {
    integration_mode: "simulated",
    stores: [
      {
        id: "STORE-01",
        name: "Tekion Flagship Store #1 (Local)",
        code: "ST-01",
        is_primary: true,
        distance_miles: 0,
        courier_fee: 0,
        eta_minutes: 0,
        city: "San Ramon, CA",
      },
      {
        id: "STORE-02",
        name: "Sister Store #2 (East Bay)",
        code: "ST-02",
        is_primary: false,
        distance_miles: 11.8,
        courier_fee: 29,
        eta_minutes: 65,
        city: "Walnut Creek, CA",
      },
      {
        id: "STORE-03",
        name: "Sister Store #3 (Tri-Valley)",
        code: "ST-03",
        is_primary: false,
        distance_miles: 6.2,
        courier_fee: 18,
        eta_minutes: 45,
        city: "Dublin, CA",
      },
    ],
    bays: [
      {
        id: "BAY-04",
        bay_number: 4,
        label: "Bay 04",
        lift_type: "Heavy Two-Post Lift",
        status: "STALLED",
        current_ro_id: "RO #4821",
        technician: { id: "TECH-04", name: "S. Chen", certifications: ["BRAKES", "DIAGNOSTICS"] },
      },
    ],
    inventory: [
      { id: 1, store_id: "STORE-01", part_id: "BC-902", part_name: "Front Brake Caliper Assembly", cached_qty: 0, live_qty: 0, reserved_qty: 0, available_qty: 0, unit_cost: 245, safety_critical: false },
      { id: 2, store_id: "STORE-02", part_id: "BC-902", part_name: "Front Brake Caliper Assembly", cached_qty: 1, live_qty: 1, reserved_qty: 0, available_qty: 1, unit_cost: 245, safety_critical: false },
      { id: 3, store_id: "STORE-03", part_id: "BC-902", part_name: "Front Brake Caliper Assembly", cached_qty: 2, live_qty: 2, reserved_qty: 0, available_qty: 2, unit_cost: 245, safety_critical: false },
    ],
    repair_orders: [
      {
        id: "RO #4821",
        bay_id: "BAY-04",
        vehicle: "2024 Audi Q7 · 3.0T",
        vin: "WA1VAAF77RD018421",
        customer_name: "E. Mercer",
        required_part_id: "BC-902",
        required_qty: 1,
        required_cert: "BRAKES",
        duration_minutes: 150,
        scheduled_window: "10:30–13:00",
        priority: "STANDARD",
        same_day_sla: true,
        status: "STALLED",
        labour_rate: 165,
        notes: "",
      },
    ],
    locks: [],
    audit_logs: [],
    dead_letter_queue: [],
    cumulative_net_saved_usd: 0,
    total_audit_runs: 0,
    audit_chain_valid: true,
    fixed_ops_kpis: { bay_utilization_pct: 95.0, tech_efficiency_pct: 90.5, csi_risk_score: "MODERATE" },
    ...overrides,
  };
}

const SCENARIO_CATALOG = {
  scenarios: [
    {
      scenario: "transfer_above_75",
      roId: "RO #4821",
      label: "Expensive transfer (> $75)",
      badge: "MGR GATE",
      tone: "amber",
      category: "approval",
      short: "$92 transfer · Manager Gate",
      response: "Hold reservation & require Service Manager approval",
    },
  ],
};

function buildCustomResolution(etaMinutes = 45, durationMinutes = 150) {
  const startBase = 10 * 60 + 30;
  const fmt = (mins) =>
    `${String(Math.floor(mins / 60)).padStart(2, "0")}:${String(mins % 60).padStart(2, "0")}`;
  const resumeStart = startBase + Number(etaMinutes);
  const resumeEnd = resumeStart + Number(durationMinutes);
  return {
    run_id: `RUN-CUSTOM-${etaMinutes}`,
    ro_id: "RO #4821",
    bay_id: "BAY-04",
    part_id: "BC-902",
    scenario: "custom_shortage",
    outcome: "AUTONOMOUS_RECOVERED",
    lifecycle_stage: "RESERVED",
    guardrail_triggered: `Custom shortage solved (${etaMinutes}m ETA)`,
    decision_latency_ms: 42,
    decision_latency_display: "42ms",
    requires_manager_approval: false,
    lock_id: "LOCK-CUSTOM-1",
    operation_id: "LOCK-CUSTOM-1",
    provider_reference: "SIM-RES-LOCK-CUSTOM-1",
    integration_mode: "simulated",
    projected_completion_clock: fmt(resumeEnd),
    promised_clock: "17:00",
    promise_preserved: true,
    promise_preserved_under_uncertainty: true,
    backfill_minutes: 25,
    backfill_jobs_count: 1,
    eta_uncertainty_minutes: 15,
    selected_store: {
      store_id: "STORE-03",
      store_name: "Sister Store #3 (Tri-Valley)",
      store_code: "ST-03",
      distance_miles: 6.2,
      courier_fee: 18,
      eta_minutes: Number(etaMinutes),
      live_avail: 2,
      reservation: { reservation_id: "SIM-RES-LOCK-CUSTOM-1", provider_reference: "SIM-RES-LOCK-CUSTOM-1" },
    },
    ranked_options: [],
    supplier_plans: [
      {
        store_id: "STORE-03",
        store_name: "Sister Store #3 (Tri-Valley)",
        store_code: "ST-03",
        reservable_stock: 2,
        eta_minutes: Number(etaMinutes),
        worst_case_eta_minutes: Number(etaMinutes) + 15,
        courier_cost_usd: 18,
        feasible: true,
        projected_completion_clock: fmt(resumeEnd),
        promised_clock: "17:00",
        promise_preserved: true,
        backfill_minutes: 25,
        staging_requirements: "Stage 5m",
        net_capacity_value_usd: 41.75,
        selected: true,
        selection_reason: "Fastest feasible source.",
      },
    ],
    before_loss_usd: 412,
    gross_recovered_usd: 68.75,
    courier_cost_usd: 18,
    swap_buffer_usd: 13.75,
    net_saved_usd: 37,
    schedule_before: [],
    schedule_after: [
      { slot: `${fmt(startBase)}–${fmt(startBase + 5)}`, ro_id: "RO #4821", vehicle: "2024 Audi Q7 · 3.0T", state: "PARKED", detail: "Stage off-lift" },
      { slot: `${fmt(startBase + 5)}–${fmt(startBase + 30)}`, ro_id: "RO #4833", vehicle: "2024 Volvo XC60", state: "BACKFILL_RUN", detail: "Proposed backfill" },
      { slot: `${fmt(resumeStart)}–${fmt(resumeEnd)}`, ro_id: "RO #4821", vehicle: "2024 Audi Q7 · 3.0T", state: "PROPOSED_RESUME", detail: `Proposed resume after ${etaMinutes}m ETA` },
    ],
    timeline: [],
    steps: [{ node: "03 · CP-SAT SOLVER", title: "CP-SAT Solver", status: "COMPLETED", inputs: {}, outputs: {}, duration_ms: 14, summary: `Solved with ${etaMinutes}m ETA` }],
    constraints_checked: ["vin_fitment=Demo catalog match (not OEM verified)", "engine=OR-Tools CP-SAT (NoOverlap Intervals)"],
    rationale: `Custom recovery solved for ${etaMinutes}m ETA.`,
    customer_sms: { status: "DRAFT_NOT_SENT", recipient: "E. Mercer · 2024 Audi Q7", message: "Updated pickup target.", pickup_promise: "Same Day · 5:00 PM Target" },
    solver_telemetry: { engine: "OR-Tools CP-SAT", status: "OPTIMAL", wall_time_ms: 4.2, num_branches: 10, num_conflicts: 0 },
    vin_fitment: { fitment_verified: false, demo_match: true, fitment_badge: "Demo catalog match (not OEM verified)" },
  };
}

class MockEventSource {
  constructor(url) {
    this.url = url;
    this.onopen = null;
    this.onerror = null;
    this.onmessage = null;
    setTimeout(() => { if (this.onopen) this.onopen(); }, 0);
  }
  close() {}
}

describe("Advisor Recovery Workspace, Auth Gate, Manager Gate & Dynamic Gantt", () => {
  beforeEach(() => {
    sessionStorage.clear();
    vi.stubGlobal("EventSource", MockEventSource);
  });

  it("requires sign-in, executes Manager Gate approval, shows alternatives, and updates Gantt proportionally for 90m ETA", async () => {
    const user = userEvent.setup();
    let dashboardState = createBaselineDashboard();
    const recordedCalls = [];

    const fetchMock = vi.fn(async (url, init = {}) => {
      const method = (init.method || "GET").toUpperCase();
      const body = init.body ? JSON.parse(init.body) : null;
      recordedCalls.push({ url, method, headers: init.headers || {}, body });

      if (url === "/api/auth/session" && method === "POST") {
        return new Response(
          JSON.stringify({ access_token: "jwt-manager-4090", token_type: "bearer", role: "MANAGER", approver_id: "MGR-T1-409 (K. Dutta)" }),
          { status: 200 }
        );
      }
      if (url === "/api/dashboard") return new Response(JSON.stringify(dashboardState), { status: 200 });
      if (url === "/api/scenarios") return new Response(JSON.stringify(SCENARIO_CATALOG), { status: 200 });
      if (url === "/api/economics" && method === "POST") {
        return new Response(
          JSON.stringify({ exposure_min_usd: 19800, exposure_max_usd: 31680, recoverable_min_usd: 12870, recoverable_max_usd: 23760, recoverable_mid_usd: 18315 }),
          { status: 200 }
        );
      }
      if (url === "/api/resolve" && method === "POST") {
        if (body?.scenario === "transfer_above_75") {
          return new Response(
            JSON.stringify({
              ...buildCustomResolution(45, 150),
              run_id: "RUN-HOLD-75",
              scenario: "transfer_above_75",
              outcome: "PENDING_MANAGER_APPROVAL",
              lifecycle_stage: "PENDING_APPROVAL",
              requires_manager_approval: true,
              lock_id: "LOCK-TEST-75",
              courier_cost_usd: 92,
              net_saved_usd: 4.25,
              projected_completion_clock: "13:45",
              selected_store: { store_id: "STORE-03", store_name: "Sister Store #3 (Tri-Valley)", store_code: "ST-03", distance_miles: 6.2, courier_fee: 92, eta_minutes: 45, live_avail: 2 },
            }),
            { status: 200 }
          );
        }
        if (body?.scenario === "custom_shortage") {
          return new Response(JSON.stringify(buildCustomResolution(body.custom_eta_minutes ?? 45, body.custom_duration_minutes ?? 150)), { status: 200 });
        }
      }
      if (url === "/api/locks/LOCK-TEST-75/approve" && method === "POST") {
        return new Response(
          JSON.stringify({
            status: "APPROVED",
            lock_id: "LOCK-TEST-75",
            outcome: "MANAGER_APPROVED_DISPATCH",
            approver_id: "MGR-T1-409 (K. Dutta)",
            resolution: {
              ...buildCustomResolution(45, 150),
              run_id: "RUN-HOLD-75",
              outcome: "MANAGER_APPROVED_DISPATCH",
              lifecycle_stage: "RESERVED",
              requires_manager_approval: false,
              courier_cost_usd: 92,
              net_saved_usd: 4.25,
              projected_completion_clock: "13:45",
            },
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    vi.stubGlobal("fetch", fetchMock);
    const { container } = render(<App />);

    // 1. Auth gate shown initially -> Sign in
    await user.type(screen.getByLabelText("Session PIN"), "test-manager-pin");
    await user.click(screen.getByRole("button", { name: /Sign in/i }));

    await waitFor(() => {
      expect(screen.getByText(/Protect every pickup promise./i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Sister Store #3 \(Tri-Valley\)/i)).toBeInTheDocument();

    // 2. Trigger >$75 scenario -> Manager approval button -> Approve
    await user.click(screen.getByRole("button", { name: /Expensive transfer/i }));
    const approveBtn = await screen.findByRole("button", { name: /Approve dispatch \(\$92\)/i });
    await user.click(approveBtn);

    await waitFor(() => {
      expect(screen.getByText(/Approved for dispatch/i)).toBeInTheDocument();
    });
    const approveCall = recordedCalls.find((c) => c.url === "/api/locks/LOCK-TEST-75/approve");
    expect(approveCall.headers.Authorization).toBe("Bearer jwt-manager-4090");

    // 3. Toggle Compare alternatives table
    await user.click(screen.getByRole("button", { name: /Compare alternatives/i }));
    expect(screen.getByText(/Supplier and schedule comparison/i)).toBeInTheDocument();

    // 4. Open Custom Shortage Lab, submit 90m ETA, verify dynamic Gantt
    await user.click(screen.getByText("Workspace tools"));
    await user.click(screen.getByRole("button", { name: /Custom Shortage Lab/i }));
    const etaInput = screen.getByLabelText(/ETA \(min\)/i);
    await user.clear(etaInput);
    await user.type(etaInput, "90");
    await user.click(screen.getByRole("button", { name: /Solve Custom/i }));

    await waitFor(() => {
      expect(screen.getByText(/240m horizon · 90m courier ETA/i)).toBeInTheDocument();
    });
    const courierWaitSeg = screen.getByText(/COURIER WAIT \(60m\)/i);
    expect(courierWaitSeg.style.width).toBe("25%");
    const completedSeg = container.querySelector(".gantt-seg.seg-emerald:last-child");
    expect(completedSeg.textContent).toContain("#4821 projected");
    expect(completedSeg.style.width).toBe("62.5%");
  }, 15000);
});
