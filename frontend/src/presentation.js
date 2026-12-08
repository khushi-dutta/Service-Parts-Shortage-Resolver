export function money(value = 0) {
  const n = Number(value) || 0;
  const formatted = Number.isInteger(n) ? Math.abs(n).toFixed(0) : Math.abs(n).toFixed(2);
  return `${n < 0 ? "-" : n > 0 ? "+" : ""}$${formatted}`;
}

export function moneyExact(value = 0) {
  const n = Number(value) || 0;
  return `${n < 0 ? "-" : n > 0 ? "+" : ""}$${Math.abs(n).toFixed(2)}`;
}

export function hasSchedule(r) {
  return Boolean(
    r &&
      !r.requires_manager_approval &&
      ["AUTONOMOUS_RECOVERED", "MANAGER_APPROVED_DISPATCH", "VIP_SLA_LOCKED"].includes(r.outcome)
  );
}

export function integrationModeLabel(mode) {
  if (mode === "sandbox") return "Local provider simulator (HTTP)";
  if (mode === "live") return "Live HTTP DMS";
  if (mode === "local_simulator") return "Local provider simulator";
  return "Simulated data";
}

export function timezoneAbbrev(tzName = "America/Los_Angeles") {
  if (tzName === "America/Los_Angeles") return "PT";
  if (tzName === "America/New_York") return "ET";
  if (tzName === "America/Chicago") return "CT";
  return tzName;
}

export const LIFECYCLE_STAGES = [
  "PROPOSED",
  "PENDING_APPROVAL",
  "RESERVATION_PENDING",
  "RESERVED",
  "DISPATCH_PENDING",
  "DISPATCHED",
  "DELIVERED",
  "COMPLETED",
];

export const LIFECYCLE_STAGE_LABELS = {
  PROPOSED: "Proposed",
  PENDING_APPROVAL: "Awaiting approval",
  RESERVATION_PENDING: "Reservation pending",
  RESERVED: "Reserved",
  DISPATCH_PENDING: "Dispatch pending",
  DISPATCHED: "Dispatched",
  DELIVERED: "Part received",
  COMPLETED: "Repair completed",
  CANCELLED: "Cancelled",
  REJECTED: "Rejected",
  EXPIRED: "Expired",
  RECONCILE: "Reconcile",
};


export function humanStatus(value) {
  const labels = {
    AUTONOMOUS_RECOVERED: "Recovery plan ready", MANAGER_APPROVED_DISPATCH: "Approved for dispatch",
    MANAGER_GATE: "Manager approval required", MANAGER_APPROVAL_REQUIRED: "Manager approval required",
    MANAGER_REJECTED: "Transfer declined", VIP_SLA_LOCKED: "Priority promise protected",
    VENDOR_BACKORDER_HANDOFF: "Vendor follow-up needed", DRAFT_NOT_SENT: "Draft — Not sent",
    RECONCILE: "Reservation needs review", NO_SAFE_PLAN: "No feasible plan", STANDBY: "Awaiting plan",
    PASS: "Passed", REJECTED: "Rejected", CONFIRM_ETA: "Pickup time confirmed", APPROVE_REMAN: "Reman approved",
  };
  if (!value) return "Awaiting update";
  const text = String(value);
  return labels[text] || text.charAt(0).toUpperCase() + text.slice(1).toLowerCase().replaceAll("_", " ");
}
