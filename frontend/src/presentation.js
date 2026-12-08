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
  if (mode === "sandbox") return "LOCAL PROVIDER SIMULATOR (HTTP)";
  if (mode === "live") return "LIVE HTTP DMS";
  if (mode === "local_simulator") return "LOCAL PROVIDER SIMULATOR (IN-PROCESS)";
  return "SIMULATED LOCAL DATA";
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
