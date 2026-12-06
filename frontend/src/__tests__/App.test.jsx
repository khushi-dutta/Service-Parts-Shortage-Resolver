import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

function createBaselineDashboard(overrides = {}) {
  return {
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
        technician: { id: "TECH-01", name: "M. Vance", certifications: ["BRAKES", "ADAS"] },
      },
      {
        id: "BAY-09",
        bay_number: 9,
        label: "Bay 09",
        lift_type: "Alignment Rack",
        status: "ACTIVE",
        current_ro_id: "RO #4809",
        technician: { id: "TECH-01", name: "M. Vance", certifications: ["BRAKES", "ADAS"] },
      },
    ],
    inventory: [
      {
        id: 1,
        store_id: "STORE-01",
        part_id: "BC-902",
        part_name: "Front Brake Caliper Assembly",
        cached_qty: 0,
        live_qty: 0,
        reserved_qty: 0,
        available_qty: 0,
        unit_cost: 245,
        safety_critical: false,
      },
      {
        id: 2,
        store_id: "STORE-02",
        part_id: "BC-902",
        part_name: "Front Brake Caliper Assembly",
        cached_qty: 1,
        live_qty: 1,
        reserved_qty: 0,
        available_qty: 1,
        unit_cost: 245,
        safety_critical: false,
      },
      {
        id: 3,
        store_id: "STORE-03",
        part_id: "BC-902",
        part_name: "Front Brake Caliper Assembly",
        cached_qty: 2,
        live_qty: 2,
        reserved_qty: 0,
        available_qty: 2,
        unit_cost: 245,
        safety_critical: false,
      },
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
    fixed_ops_kpis: {
      bay_utilization_pct: 95.0,
      tech_efficiency_pct: 90.5,
      csi_risk_score: "MODERATE",
    },
    ...overrides,
  };
}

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
    guardrail_triggered: `Custom shortage solved (${etaMinutes}m ETA)`,
    decision_latency_ms: 42,
    decision_latency_display: "42ms",
    requires_manager_approval: false,
    lock_id: "LOCK-CUSTOM-1",
    selected_store: {
      store_id: "STORE-03",
      store_name: "Sister Store #3 (Tri-Valley)",
      store_code: "ST-03",
      distance_miles: 6.2,
      courier_fee: 18,
      eta_minutes: Number(etaMinutes),
      live_avail: 2,
    },
    ranked_options: [],
    before_loss_usd: 412,
    gross_recovered_usd: 412,
    courier_cost_usd: 18,
    swap_buffer_usd: 9,
    net_saved_usd: 385,
    schedule_before: [],
    schedule_after: [
      {
        slot: `${fmt(startBase)}–${fmt(startBase + 5)}`,
        ro_id: "RO #4821",
        vehicle: "2024 Audi Q7 · 3.0T",
        state: "PARKED",
        detail: "Parked off-lift",
      },
      {
        slot: `${fmt(startBase + 5)}–${fmt(startBase + 30)}`,
        ro_id: "RO #4833",
        vehicle: "2024 Volvo XC60",
        state: "BACKFILL_RUN",
        detail: "CP-SAT backfill",
      },
      {
        slot: `${fmt(resumeStart)}–${fmt(resumeEnd)}`,
        ro_id: "RO #4821",
        vehicle: "2024 Audi Q7 · 3.0T",
        state: "COMPLETED",
        detail: `Resumed after ${etaMinutes}m ETA`,
      },
    ],
    timeline: [],
    steps: [
      {
        node: "03 · CP-SAT SOLVER",
        title: "CP-SAT Solver",
        status: "COMPLETED",
        inputs: {},
        outputs: {},
        duration_ms: 14,
        summary: `Solved with ${etaMinutes}m ETA`,
      },
    ],
    constraints_checked: [
      "vin_fitment=VIN Verified ✓",
      "engine=OR-Tools CP-SAT (NoOverlap Intervals)",
    ],
    rationale: `Custom recovery solved for ${etaMinutes}m ETA.`,
    customer_sms: {
      status: "READY_TO_SEND",
      recipient: "E. Mercer · 2024 Audi Q7",
      message: "Updated pickup 5:00 PM.",
      pickup_promise: "Same Day · 5:00 PM",
      cta_label: "Simulate Customer Reply",
    },
    solver_telemetry: { engine: "OR-Tools CP-SAT", status: "OPTIMAL" },
    vin_fitment: { fitment_verified: true, fitment_badge: "VIN Verified ✓" },
  };
}

class MockEventSource {
  constructor(url) {
    this.url = url;
    this.onopen = null;
    this.onerror = null;
    this.onmessage = null;
    setTimeout(() => {
      if (this.onopen) this.onopen();
    }, 0);
  }
  close() {}
}

describe("App Dashboard, Chaos Manager Gate, Custom Shortage Lab & Dynamic Gantt", () => {
  beforeEach(() => {
    vi.stubGlobal("EventSource", MockEventSource);
  });

  it("renders baseline, executes Manager Gate approval, and updates Gantt proportionally for Custom Shortage Lab 90m ETA", async () => {
    const user = userEvent.setup();
    let dashboardState = createBaselineDashboard();
    const recordedCalls = [];

    const fetchMock = vi.fn(async (url, init = {}) => {
      const method = (init.method || "GET").toUpperCase();
      const body = init.body ? JSON.parse(init.body) : null;
      recordedCalls.push({ url, method, headers: init.headers || {}, body });

      if (url === "/api/dashboard") {
        return new Response(JSON.stringify(dashboardState), { status: 200 });
      }
      if (url === "/api/auth/manager-session" && method === "POST") {
        return new Response(
          JSON.stringify({
            access_token: "jwt-manager-4090",
            token_type: "bearer",
            role: "MANAGER",
            approver_id: "MGR-T1-409 (K. Dutta)",
          }),
          { status: 200 }
        );
      }
      if (url === "/api/economics" && method === "POST") {
        return new Response(
          JSON.stringify({
            exposure_min_usd: 19800,
            exposure_max_usd: 31680,
            recoverable_min_usd: 12870,
            recoverable_max_usd: 23760,
            recoverable_mid_usd: 18315,
          }),
          { status: 200 }
        );
      }
      if (url === "/api/resolve" && method === "POST") {
        if (body?.scenario === "transfer_above_75") {
          dashboardState = createBaselineDashboard({
            locks: [
              {
                id: "LOCK-TEST-75",
                ro_id: "RO #4821",
                store_id: "STORE-03",
                part_id: "BC-902",
                qty: 1,
                courier_fee: 92,
                eta_minutes: 45,
                status: "PENDING_MANAGER",
                requires_manager: true,
                ttl_remaining_seconds: 590,
                created_at: new Date().toISOString(),
              },
            ],
          });
          return new Response(
            JSON.stringify({
              run_id: "RUN-HOLD-75",
              ro_id: "RO #4821",
              bay_id: "BAY-04",
              part_id: "BC-902",
              scenario: "transfer_above_75",
              outcome: "PENDING_MANAGER_APPROVAL",
              guardrail_triggered: "Transfer > $75 requires Manager Gate",
              decision_latency_ms: 28,
              decision_latency_display: "28ms",
              requires_manager_approval: true,
              lock_id: "LOCK-TEST-75",
              selected_store: {
                store_id: "STORE-03",
                store_name: "Sister Store #3 (Tri-Valley)",
                store_code: "ST-03",
                distance_miles: 6.2,
                courier_fee: 92,
                eta_minutes: 45,
                live_avail: 2,
              },
              ranked_options: [],
              before_loss_usd: 412,
              gross_recovered_usd: 412,
              courier_cost_usd: 92,
              swap_buffer_usd: 9,
              net_saved_usd: 311,
              schedule_before: [],
              schedule_after: [],
              timeline: [],
              steps: [],
              constraints_checked: ["vin_fitment=VIN Verified ✓"],
              rationale: "Hold transfer > $75 for Service Manager authorization.",
              customer_sms: {},
              solver_telemetry: { engine: "LangGraph SqliteSaver", status: "INTERRUPTED" },
              vin_fitment: { fitment_verified: true, fitment_badge: "VIN Verified ✓" },
            }),
            { status: 200 }
          );
        }

        if (body?.scenario === "custom_shortage") {
          const customRes = buildCustomResolution(
            body.custom_eta_minutes ?? 45,
            body.custom_duration_minutes ?? 150
          );
          dashboardState = createBaselineDashboard({
            cumulative_net_saved_usd: 385,
            total_audit_runs: 2,
          });
          return new Response(JSON.stringify(customRes), { status: 200 });
        }
      }

      if (url === "/api/locks/LOCK-TEST-75/approve" && method === "POST") {
        dashboardState = createBaselineDashboard({
          cumulative_net_saved_usd: 311,
          total_audit_runs: 1,
        });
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
              requires_manager_approval: false,
              approver_id: "MGR-T1-409 (K. Dutta)",
              courier_cost_usd: 92,
              net_saved_usd: 311,
            },
          }),
          { status: 200 }
        );
      }

      return new Response(JSON.stringify({}), { status: 200 });
    });

    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<App />);

    // 1. Renders baseline dashboard
    await waitFor(() => {
      expect(screen.getByText(/Service Bay Recovery Console · RO #4821/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Sister Store #3 \(Tri-Valley\)/i)).toBeInTheDocument();
    expect(screen.getByText(/STANDBY · CLICK RUN RESOLVER TO COMPUTE RECOVERY SCHEDULE/i)).toBeInTheDocument();

    await user.type(screen.getByLabelText("Manager PIN"), "test-manager-pin");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    // Wait for manager-session token fetch to resolve
    await waitFor(() => {
      expect(
        recordedCalls.some((c) => c.url === "/api/auth/manager-session" && c.method === "POST")
      ).toBe(true);
    });

    // 2. Trigger Chaos scenario chip "Courier Cost > $75" -> Manager Gate appears -> Approve Dispatch
    await user.click(screen.getByRole("button", { name: /Courier Cost > \$75/i }));

    const approveBtn = await screen.findByRole("button", { name: /Approve Dispatch \(\$92\)/i });
    expect(approveBtn).toBeInTheDocument();

    await user.click(approveBtn);

    await waitFor(() => {
      expect(screen.getByText(/MANAGER_APPROVED_DISPATCH/i)).toBeInTheDocument();
    });
    const approveCall = recordedCalls.find((c) => c.url === "/api/locks/LOCK-TEST-75/approve");
    expect(approveCall).toBeDefined();
    expect(approveCall.headers["X-Role"]).toBe("MANAGER");
    expect(approveCall.headers["Authorization"]).toBe("Bearer jwt-manager-4090");

    // 3. Open Custom Shortage Lab, submit 90m ETA, and verify dynamic Gantt segments update proportionally
    await user.click(screen.getByRole("button", { name: /Custom Shortage Lab/i }));
    const etaInput = screen.getByLabelText(/ETA \(min\)/i);
    await user.clear(etaInput);
    await user.type(etaInput, "90");

    await user.click(screen.getByRole("button", { name: /Solve Custom/i }));

    await waitFor(() => {
      expect(screen.getByText(/240m horizon · 90m courier ETA/i)).toBeInTheDocument();
    });

    // For 10:30-10:35 (5m PARK), 10:35-11:00 (25m #4833), 11:00-12:00 (60m COURIER WAIT), 12:00-14:30 (150m #4821 DONE)
    // Total span = 240m -> COURIER WAIT (60m) = 25%, #4821 DONE (150m) = 62.5%
    const courierWaitSeg = screen.getByText(/COURIER WAIT \(60m\)/i);
    expect(courierWaitSeg).toBeInTheDocument();
    expect(courierWaitSeg.style.width).toBe("25%");

    const completedSeg = container.querySelector(".gantt-seg.seg-emerald:last-child");
    expect(completedSeg).not.toBeNull();
    expect(completedSeg.textContent).toContain("#4821 DONE");
    expect(completedSeg.style.width).toBe("62.5%");
  }, 15000);
});
