from __future__ import annotations

import json
import os
from typing import Any, Callable, Dict, List, Optional

import httpx
from sqlalchemy.orm import Session

from .database import (
    AuditLog,
    DeadLetterEvent,
    InventoryLock,
    PartInventory,
    RepairOrder,
    ServiceBay,
    Store,
)
from .models import CopilotResponse


def _build_tools(db: Session, tools_invoked: List[str], action_holder: Dict[str, Any]) -> Dict[str, Callable[..., Any]]:
    """Create live SQLite-backed tools for both LLM tool-calling and offline retrieval."""

    def query_network_inventory(part_id: str = "BC-902") -> Dict[str, Any]:
        tools_invoked.append(f"query_network_inventory('{part_id}')")
        rows = (
            db.query(PartInventory, Store)
            .join(Store, PartInventory.store_id == Store.id)
            .filter(PartInventory.part_id == part_id)
            .order_by(Store.eta_minutes)
            .all()
        )
        return {
            "part_id": part_id,
            "stores": [
                {
                    "store_id": s.id,
                    "store_name": s.name,
                    "store_code": s.code,
                    "distance_miles": s.distance_miles,
                    "courier_fee": s.courier_fee,
                    "eta_minutes": s.eta_minutes,
                    "cached_qty": inv.cached_qty,
                    "live_qty": inv.live_qty,
                    "reserved_qty": inv.reserved_qty,
                    "available_qty": max(0, inv.live_qty - inv.reserved_qty),
                }
                for inv, s in rows
            ],
        }

    def inspect_bay_and_ro(identifier: str = "RO #4821") -> Dict[str, Any]:
        tools_invoked.append(f"inspect_bay_and_ro('{identifier}')")
        ro = db.query(RepairOrder).filter(RepairOrder.id == identifier).first()
        bay = (
            db.query(ServiceBay).filter(ServiceBay.id == ro.bay_id).first()
            if ro
            else db.query(ServiceBay).filter(ServiceBay.id == identifier).first()
        )
        stalled_bays = [b.label for b in db.query(ServiceBay).filter(ServiceBay.status == "STALLED").all()]
        return {
            "repair_order": {
                "id": ro.id,
                "bay_id": ro.bay_id,
                "vehicle": ro.vehicle,
                "required_part_id": ro.required_part_id,
                "duration_minutes": ro.duration_minutes,
                "labour_rate": ro.labour_rate,
                "priority": ro.priority,
                "status": ro.status,
            }
            if ro
            else None,
            "bay": {
                "id": bay.id,
                "label": bay.label,
                "status": bay.status,
                "lift_type": bay.lift_type,
                "current_ro_id": bay.current_ro_id,
            }
            if bay
            else None,
            "stalled_bays": stalled_bays,
        }

    def get_active_locks_and_dlq() -> Dict[str, Any]:
        tools_invoked.append("get_active_locks_and_dlq()")
        locks = (
            db.query(InventoryLock)
            .filter(InventoryLock.status.in_(["ACTIVE_HOLD", "PENDING_MANAGER"]))
            .all()
        )
        dlq = db.query(DeadLetterEvent).order_by(DeadLetterEvent.id.desc()).limit(5).all()
        return {
            "active_lock_count": len(locks),
            "pending_manager_count": sum(1 for lk in locks if lk.status == "PENDING_MANAGER"),
            "locks": [
                {
                    "id": lk.id,
                    "ro_id": lk.ro_id,
                    "store_id": lk.store_id,
                    "part_id": lk.part_id,
                    "courier_fee": lk.courier_fee,
                    "status": lk.status,
                }
                for lk in locks
            ],
            "dlq_count": db.query(DeadLetterEvent).count(),
            "recent_dlq": [{"id": d.id, "ro_id": d.ro_id, "error": d.error_message} for d in dlq],
        }

    def get_recent_audit_runs(limit: int = 5) -> Dict[str, Any]:
        tools_invoked.append(f"get_recent_audit_runs({limit})")
        audits = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()
        all_audits = db.query(AuditLog).all()
        return {
            "total_runs": len(all_audits),
            "cumulative_net_saved_usd": round(sum(a.net_savings_usd for a in all_audits), 2),
            "recent_runs": [
                {
                    "run_id": a.run_id,
                    "ro_id": a.ro_id,
                    "bay_id": a.bay_id,
                    "part_id": a.part_id,
                    "scenario": a.scenario_type,
                    "outcome": a.outcome,
                    "gross_usd": a.gross_recovered_usd,
                    "courier_usd": a.courier_cost_usd,
                    "swap_usd": a.swap_buffer_usd,
                    "net_usd": a.net_savings_usd,
                    "latency_ms": a.decision_latency_ms,
                }
                for a in audits
            ],
        }

    def propose_recovery_action(ro_id: str = "RO #4821", scenario: str = "bay04_standard") -> Dict[str, Any]:
        tools_invoked.append(f"propose_recovery_action('{ro_id}', '{scenario}')")
        if scenario == "race_test":
            action_holder["action"] = {"type": "race_test", "label": "Run 2-Bay Concurrency Race Test"}
        else:
            action_holder["action"] = {
                "type": "resolve",
                "scenario": scenario,
                "ro_id": ro_id,
                "label": f"Execute Recovery ({ro_id})",
            }
        return {"queued_ui_action": action_holder["action"]}

    return {
        "query_network_inventory": query_network_inventory,
        "inspect_bay_and_ro": inspect_bay_and_ro,
        "get_active_locks_and_dlq": get_active_locks_and_dlq,
        "get_recent_audit_runs": get_recent_audit_runs,
        "propose_recovery_action": propose_recovery_action,
    }


TOOL_SCHEMAS = [
    {
        "name": "query_network_inventory",
        "description": "Query live, cached, and reserved inventory counts plus courier fee/ETA across all 3 stores for a part SKU (e.g. BC-902, HV-410, SR-774).",
        "parameters": {
            "type": "object",
            "properties": {
                "part_id": {"type": "string", "description": "Part SKU identifier such as BC-902, HV-410, or SR-774"}
            },
            "required": ["part_id"],
        },
    },
    {
        "name": "inspect_bay_and_ro",
        "description": "Inspect a repair order (e.g. 'RO #4821', 'RO #4840') or bay (e.g. 'BAY-04', 'BAY-07') and list currently stalled bays.",
        "parameters": {
            "type": "object",
            "properties": {
                "identifier": {"type": "string", "description": "RO ID or Bay ID"}
            },
            "required": ["identifier"],
        },
    },
    {
        "name": "get_active_locks_and_dlq",
        "description": "Get active 10-min TTL inventory locks, pending manager approvals (> $75), and Dead-Letter Queue API alerts.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "get_recent_audit_runs",
        "description": "Retrieve recent ISO/IEC 42001 audited recovery runs, net savings math, and session cumulative savings.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Number of recent runs to inspect"}
            },
        },
    },
    {
        "name": "propose_recovery_action",
        "description": "Attach a one-click UI action button for the advisor to execute a recovery scenario or concurrency race test.",
        "parameters": {
            "type": "object",
            "properties": {
                "ro_id": {"type": "string", "description": "Target RO ID, e.g. 'RO #4821' or 'RO #4840'"},
                "scenario": {
                    "type": "string",
                    "description": "Scenario key: bay04_standard, safety_critical_vip, no_stock_sisters, transfer_above_75, or race_test",
                },
            },
            "required": ["ro_id", "scenario"],
        },
    },
]

SYSTEM_PROMPT = (
    "You are the Fixed-Ops Service Advisor Copilot for an automotive dealership network. "
    "Always inspect live database state with your tools before quoting numbers, store availability, "
    "lock counts, or savings math. Keep answers concise, factual, and grounded strictly in tool output."
)


def _run_openai_tool_loop(
    question: str,
    ro_id: str,
    tools: Dict[str, Callable[..., Any]],
) -> Optional[str]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
    from langchain_openai import ChatOpenAI

    model_name = os.getenv("COPILOT_OPENAI_MODEL", "gpt-4o-mini")
    llm = ChatOpenAI(model=model_name, api_key=api_key, temperature=0.1, timeout=12)
    openai_tools = [{"type": "function", "function": s} for s in TOOL_SCHEMAS]
    bound = llm.bind_tools(openai_tools)
    messages: List[Any] = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=f"Active RO context: {ro_id}. User question: {question}"),
    ]
    for _ in range(4):
        ai_msg = bound.invoke(messages)
        messages.append(ai_msg)
        if not getattr(ai_msg, "tool_calls", None):
            return str(ai_msg.content)
        for tc in ai_msg.tool_calls:
            fn = tools.get(tc["name"])
            result = fn(**(tc.get("args") or {})) if fn else {"error": f"Unknown tool {tc['name']}"}
            messages.append(ToolMessage(content=json.dumps(result), tool_call_id=tc["id"]))
    return None


def _run_anthropic_tool_loop(
    question: str,
    ro_id: str,
    tools: Dict[str, Callable[..., Any]],
) -> Optional[str]:
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        return None
    import anthropic

    client = anthropic.Anthropic(api_key=api_key, timeout=12.0)
    anth_tools = [
        {
            "name": s["name"],
            "description": s["description"],
            "input_schema": s["parameters"],
        }
        for s in TOOL_SCHEMAS
    ]
    messages: List[Dict[str, Any]] = [
        {"role": "user", "content": f"Active RO context: {ro_id}. User question: {question}"}
    ]
    model_name = os.getenv("COPILOT_ANTHROPIC_MODEL", "claude-3-5-haiku-latest")
    for _ in range(4):
        resp = client.messages.create(
            model=model_name,
            max_tokens=512,
            system=SYSTEM_PROMPT,
            tools=anth_tools,
            messages=messages,
        )
        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        if not tool_uses:
            text_parts = [b.text for b in resp.content if b.type == "text"]
            return "\n".join(text_parts).strip() or None
        messages.append({"role": "assistant", "content": resp.content})
        tool_results = []
        for tu in tool_uses:
            fn = tools.get(tu.name)
            result = fn(**(tu.input or {})) if fn else {"error": f"Unknown tool {tu.name}"}
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": json.dumps(result),
                }
            )
        messages.append({"role": "user", "content": tool_results})
    return None


def _run_gemini_tool_loop(
    question: str,
    ro_id: str,
    tools: Dict[str, Callable[..., Any]],
) -> Optional[str]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model_name = os.getenv("COPILOT_GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
    contents: List[Dict[str, Any]] = [
        {"role": "user", "parts": [{"text": f"Active RO context: {ro_id}. User question: {question}"}]}
    ]
    payload_base = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "tools": [{"functionDeclarations": TOOL_SCHEMAS}],
    }
    for _ in range(4):
        resp = httpx.post(
            url,
            params={"key": api_key},
            json={**payload_base, "contents": contents},
            timeout=12.0,
        )
        resp.raise_for_status()
        data = resp.json()
        cand = (data.get("candidates") or [{}])[0]
        parts = (cand.get("content") or {}).get("parts") or []
        fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]
        if not fn_calls:
            texts = [p.get("text", "") for p in parts if "text" in p]
            return "\n".join(texts).strip() or None
        contents.append({"role": "model", "parts": parts})
        fn_responses = []
        for fc in fn_calls:
            fn = tools.get(fc["name"])
            result = fn(**(fc.get("args") or {})) if fn else {"error": f"Unknown tool {fc['name']}"}
            fn_responses.append(
                {
                    "functionResponse": {
                        "name": fc["name"],
                        "response": result,
                    }
                }
            )
        contents.append({"role": "user", "parts": fn_responses})
    return None


def run_copilot_agent(db: Session, question: str, ro_id: str = "RO #4821") -> CopilotResponse:
    """
    Execute live LLM tool-calling Copilot when an API key is configured,
    with seamless deterministic SQLite tool-backed fallback for offline reliability.
    """
    tools_invoked: List[str] = []
    action_holder: Dict[str, Any] = {}
    tools = _build_tools(db, tools_invoked, action_holder)

    for provider_name, runner in (
        ("live_llm_gemini", _run_gemini_tool_loop),
        ("live_llm_openai", _run_openai_tool_loop),
        ("live_llm_anthropic", _run_anthropic_tool_loop),
    ):
        try:
            answer = runner(question, ro_id, tools)
            if answer:
                return CopilotResponse(
                    answer=answer,
                    cited_facts=tools_invoked or ["Live LLM grounded session"],
                    suggested_action=action_holder.get("action"),
                    mode=provider_name,
                    tools_invoked=tools_invoked,
                )
        except Exception:
            continue

    # Deterministic offline grounded tool-calling fallback
    q = question.lower().strip()
    audit_data = tools["get_recent_audit_runs"](5)
    lock_data = tools["get_active_locks_and_dlq"]()
    recent = audit_data["recent_runs"]
    latest = recent[0] if recent else None
    active_part = "HV-410" if "hv-410" in q else ("SR-774" if ("sr-774" in q or "4840" in q or "vip" in q) else (latest["part_id"] if latest else "BC-902"))

    if any(k in q for k in ("store 2", "store #2", "store 3", "store #3", "why", "reject", "rank", "sourcing")):
        inv_data = tools["query_network_inventory"](active_part)
        facts = [
            f"{s['store_name']}: {s['available_qty']} avail, {s['distance_miles']} mi, ${s['courier_fee']:.0f} courier, {s['eta_minutes']}m ETA"
            for s in inv_data["stores"]
        ]
        sisters = [s for s in inv_data["stores"] if s["store_id"] != "STORE-01"]
        if len(sisters) >= 2:
            s_best, s_alt = sisters[0], sisters[1]
            answer = (
                f"Sourcing Agent ranked {s_best['store_name']} (#1) ahead of {s_alt['store_name']} (#2) for {active_part} "
                f"because {s_best['store_code']} is closer ({s_best['distance_miles']} mi vs {s_alt['distance_miles']} mi), "
                f"faster ({s_best['eta_minutes']}m vs {s_alt['eta_minutes']}m ETA), and cheaper "
                f"(${s_best['courier_fee']:.0f} vs ${s_alt['courier_fee']:.0f})."
            )
        else:
            answer = f"Live network inventory for {active_part} across connected rooftops is listed below."
        tools["propose_recovery_action"](ro_id, "bay04_standard")
        return CopilotResponse(
            answer=answer,
            cited_facts=facts or [f"Part checked: {active_part}"],
            suggested_action=action_holder.get("action"),
            mode="offline_grounded",
            tools_invoked=tools_invoked,
        )

    if any(k in q for k in ("math", "saving", "412", "385", "cost", "roi", "net", "margin")):
        if latest:
            return CopilotResponse(
                answer=(
                    f"Latest run ({latest['run_id']} · {latest['ro_id']} on {latest['bay_id']}) recovered "
                    f"${latest['gross_usd']:.0f} gross labor minus ${latest['courier_usd']:.0f} courier and "
                    f"${latest['swap_usd']:.0f} swap buffer = +${latest['net_usd']:.0f} net saved "
                    f"(session cumulative: +${audit_data['cumulative_net_saved_usd']:.0f} across {audit_data['total_runs']} runs)."
                ),
                cited_facts=[
                    f"Run: {latest['run_id']} ({latest['outcome']})",
                    f"Gross recovered: ${latest['gross_usd']:.0f}",
                    f"Courier fee: -${latest['courier_usd']:.0f}",
                    f"Swap buffer: -${latest['swap_usd']:.0f}",
                    f"Net saved: +${latest['net_usd']:.0f}",
                ],
                mode="offline_grounded",
                tools_invoked=tools_invoked,
            )
        bay_info = tools["inspect_bay_and_ro"](ro_id)
        tools["propose_recovery_action"]("RO #4821", "bay04_standard")
        return CopilotResponse(
            answer=(
                "Baseline exposure for RO #4821 on Bay 04 is 2.5h × $165/h = $412.50 (rounded $412). "
                "Run Resolver to execute OR-Tools CP-SAT backfill and compute exact net savings."
            ),
            cited_facts=[
                "Baseline exposure: 2.5h × $165/h = $412",
                f"Stalled bays: {', '.join(bay_info['stalled_bays']) or 'None'}",
            ],
            suggested_action=action_holder.get("action"),
            mode="offline_grounded",
            tools_invoked=tools_invoked,
        )

    if any(k in q for k in ("dlq", "dead", "outage", "503", "api", "fallback", "hv-410", "backorder")):
        bay_info = tools["inspect_bay_and_ro"](ro_id)
        tools["propose_recovery_action"]("RO #4821", "no_stock_sisters")
        return CopilotResponse(
            answer=(
                f"There are {lock_data['dlq_count']} dead-letter queue events logged. When sister stores have 0 stock "
                f"(e.g., HV-410) or ARC returns 503, the Fallback Agent executes exponential backoff, writes a DLQ alert "
                f"or OEM vendor quote, and preserves the existing bay schedule."
            ),
            cited_facts=[
                f"DLQ events logged: {lock_data['dlq_count']}",
                f"Stalled bays right now: {len(bay_info['stalled_bays'])}",
                f"Latest outcome: {latest['outcome'] if latest else 'BASELINE_STALLED'}",
            ],
            suggested_action=action_holder.get("action"),
            mode="offline_grounded",
            tools_invoked=tools_invoked,
        )

    if any(k in q for k in ("lock", "atomic", "ttl", "duplicate", "race", "hold", "manager", "75")):
        tools["propose_recovery_action"](ro_id, "race_test")
        return CopilotResponse(
            answer=(
                f"There are currently {lock_data['active_lock_count']} active 10-minute TTL inventory locks "
                f"({lock_data['pending_manager_count']} pending manager approval). Each lock uses SQLite BEGIN IMMEDIATE "
                "to prevent double-booking, and transfers above $75 pause the LangGraph thread at the Manager Gate."
            ),
            cited_facts=[
                f"Active TTL holds: {lock_data['active_lock_count']}",
                f"Pending manager (> $75): {lock_data['pending_manager_count']}",
                "Isolation: BEGIN IMMEDIATE row lock",
            ],
            suggested_action=action_holder.get("action"),
            mode="offline_grounded",
            tools_invoked=tools_invoked,
        )

    if any(k in q for k in ("resolve", "fix", "stuck", "bay", "4821", "4840", "vip", "sr-774", "status")):
        target_ro = "RO #4840" if ("4840" in q or "vip" in q or "bay 07" in q or "sr-774" in q) else ro_id
        scen = "safety_critical_vip" if target_ro == "RO #4840" else "bay04_standard"
        bay_info = tools["inspect_bay_and_ro"](target_ro)
        tools["propose_recovery_action"](target_ro, scen)
        stalled_str = ", ".join(bay_info["stalled_bays"]) if bay_info["stalled_bays"] else "None"
        return CopilotResponse(
            answer=(
                f"Ready to trigger the stateful LangGraph + OR-Tools CP-SAT pipeline for {target_ro}. "
                f"Currently stalled bays: {stalled_str}."
            ),
            cited_facts=[
                f"Target RO: {target_ro}",
                f"Scenario: {scen}",
                f"Stalled bays: {stalled_str}",
            ],
            suggested_action=action_holder.get("action"),
            mode="offline_grounded",
            tools_invoked=tools_invoked,
        )

    bay_info = tools["inspect_bay_and_ro"](ro_id)
    return CopilotResponse(
        answer=(
            f"Latest state: {latest['run_id'] + ' (' + latest['outcome'] + ')' if latest else 'Baseline (Bay 04 STALLED)'}. "
            f"Session savings: +${audit_data['cumulative_net_saved_usd']:.0f} across {audit_data['total_runs']} runs. "
            "Ask about Store #3 vs #2 ranking, net savings math, atomic TTL locks, DLQ/HV-410 fallback, or recovery actions."
        ),
        cited_facts=[
            f"Active atomic locks: {lock_data['active_lock_count']}",
            f"Stalled bays: {len(bay_info['stalled_bays'])}",
            f"DLQ alerts: {lock_data['dlq_count']}",
            f"Total audit runs: {audit_data['total_runs']}",
        ],
        mode="offline_grounded",
        tools_invoked=tools_invoked,
    )
