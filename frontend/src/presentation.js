export function money(value = 0) {
  const n = Number(value) || 0;
  return `${n < 0 ? "-" : n > 0 ? "+" : ""}$${Math.abs(n).toFixed(0)}`;
}
export function hasSchedule(r) {
  return Boolean(r && !r.requires_manager_approval && ["AUTONOMOUS_RECOVERED", "MANAGER_APPROVED_DISPATCH", "VIP_SLA_LOCKED"].includes(r.outcome));
}
