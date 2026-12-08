import React from "react";
import { Activity, CalendarDays, FileScan, Mic, ShieldCheck, TrendingUp, Wrench } from "lucide-react";

export function CommandRail({ activeView, setActiveView, dashboard, pendingApprovals }) {
  const tabs = [
    ["console", "Recovery workspace", Activity],
    ["floor", "Shop floor & stock", Wrench],
    ["appointments", "Appointments", CalendarDays],
    ["documents", "Document OCR", FileScan],
    ["lot", "Lot walk", Mic],
    ["economics", "Capacity model", TrendingUp],
    ["diagnostics", "Diagnostics", ShieldCheck],
  ];
  return <nav className="workspace-tabs" aria-label="Workspace navigation">
    {tabs.map(([key, label, Icon]) => <button key={key} className={`workspace-tab ${activeView === key ? "active" : ""}`}
      aria-current={activeView === key ? "page" : undefined} onClick={() => setActiveView(key)}>
      <Icon size={15} /><span>{label}</span>
      {key === "floor" && <span className="nav-count">{dashboard?.bays?.length ?? 20}</span>}
      {key === "diagnostics" && pendingApprovals > 0 && <span className="nav-count">{pendingApprovals}</span>}
    </button>)}
  </nav>;
}
