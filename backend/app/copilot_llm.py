from __future__ import annotations

import json
import operator
import os
import threading
from typing import Annotated, Any, Callable, Dict, List, Optional, TypedDict

import httpx
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from sqlalchemy.orm import Session

from .copilot_grounded import run_offline_grounded
from .copilot_tools import TOOL_SCHEMAS, build_tools
from .models import CopilotResponse

_COPILOT_LOCK = threading.Lock()
_COPILOT_CHECKPOINTER = MemorySaver()


class CopilotGraphState(TypedDict, total=False):
    messages: Annotated[List[Dict[str, str]], operator.add]
    ro_id: str
    question: str
    answer: str
    cited_facts: List[str]
    suggested_action: Optional[Dict[str, Any]]
    mode: str
    tools_invoked: List[str]
    last_reschedule: Optional[Dict[str, Any]]
    last_intent: Optional[str]
    last_part_id: Optional[str]
    last_bay_id: Optional[str]
    last_ro_id: Optional[str]


SYSTEM_PROMPT = (
    "You are the optional Service Advisor Assistant for an automotive dealership recovery console. "
    "Always inspect live database state with your tools (get_bay_state, get_store_inventory, get_latest_audit, "
    "get_active_locks_and_dlq) before quoting numbers, store availability, lock counts, or capacity estimates. "
    "Refer to computed financial numbers as estimated capacity value, never realized profit or ROI. "
    "Distinguish proposed schedules, confirmed reservations, courier dispatch, and repair completion. "
    "When the user asks to re-solve, reschedule, or handle a technician call-out/replacement or time shift, "
    "translate the request into structured parameters and call trigger_cp_sat_reschedule(...)."
)


def _run_openai_tool_loop(
    question: str,
    ro_id: str,
    tools: Dict[str, Callable[..., Any]],
    history: List[Dict[str, str]],
) -> Optional[str]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
    from langchain_openai import ChatOpenAI

    model_name = os.getenv("COPILOT_OPENAI_MODEL", "gpt-4o-mini")
    llm = ChatOpenAI(model=model_name, api_key=api_key, temperature=0.1, timeout=12)
    openai_tools = [{"type": "function", "function": s} for s in TOOL_SCHEMAS]
    bound = llm.bind_tools(openai_tools)

    messages: List[Any] = [SystemMessage(content=SYSTEM_PROMPT)]
    for turn in history[-8:]:
        if turn.get("role") == "assistant":
            messages.append(AIMessage(content=turn.get("content", "")))
        elif turn.get("role") == "user":
            messages.append(HumanMessage(content=turn.get("content", "")))
    messages.append(HumanMessage(content=f"Active RO context: {ro_id}. User question: {question}"))

    for _ in range(5):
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
    history: List[Dict[str, str]],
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
    messages: List[Dict[str, Any]] = []
    for turn in history[-8:]:
        role = turn.get("role")
        if role in ("user", "assistant"):
            messages.append({"role": role, "content": turn.get("content", "")})
    messages.append({"role": "user", "content": f"Active RO context: {ro_id}. User question: {question}"})

    model_name = os.getenv("COPILOT_ANTHROPIC_MODEL", "claude-3-5-haiku-latest")
    for _ in range(5):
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
    history: List[Dict[str, str]],
) -> Optional[str]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model_name = os.getenv("COPILOT_GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
    contents: List[Dict[str, Any]] = []
    for turn in history[-8:]:
        role = "model" if turn.get("role") == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": turn.get("content", "")}]})
    contents.append(
        {"role": "user", "parts": [{"text": f"Active RO context: {ro_id}. User question: {question}"}]}
    )
    payload_base = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "tools": [{"functionDeclarations": TOOL_SCHEMAS}],
    }
    for _ in range(5):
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


def _reason_node(state: CopilotGraphState, config: RunnableConfig) -> Dict[str, Any]:
    configurable = config.get("configurable") or {}
    db: Session = configurable["db"]
    tools: Dict[str, Callable[..., Any]] = configurable["tools"]
    tools_invoked: List[str] = configurable["tools_invoked"]
    action_holder: Dict[str, Any] = configurable["action_holder"]

    question = state.get("question", "")
    ro_id = state.get("ro_id", "RO #4821")
    all_messages = state.get("messages") or []
    prior_history = all_messages[:-1] if all_messages else []

    for provider_name, runner in (
        ("live_llm_gemini", _run_gemini_tool_loop),
        ("live_llm_openai", _run_openai_tool_loop),
        ("live_llm_anthropic", _run_anthropic_tool_loop),
    ):
        try:
            answer = runner(question, ro_id, tools, prior_history)
            if answer:
                return {
                    "messages": [{"role": "assistant", "content": answer}],
                    "answer": answer,
                    "cited_facts": tools_invoked or ["Live LLM grounded session"],
                    "suggested_action": action_holder.get("action"),
                    "mode": provider_name,
                    "tools_invoked": list(tools_invoked),
                }
        except Exception:
            continue

    offline = run_offline_grounded(
        db=db,
        question=question,
        ro_id=ro_id,
        tools=tools,
        action_holder=action_holder,
        prior_state={**state, "messages": prior_history},
    )
    return {
        "messages": [{"role": "assistant", "content": offline["answer"]}],
        "answer": offline["answer"],
        "cited_facts": offline["cited_facts"],
        "suggested_action": offline.get("suggested_action"),
        "mode": offline["mode"],
        "tools_invoked": list(tools_invoked),
        "last_reschedule": offline.get("last_reschedule", state.get("last_reschedule")),
        "last_intent": offline.get("last_intent", state.get("last_intent")),
        "last_part_id": offline.get("last_part_id", state.get("last_part_id")),
        "last_bay_id": offline.get("last_bay_id", state.get("last_bay_id")),
        "last_ro_id": offline.get("last_ro_id", state.get("last_ro_id")),
    }


def _build_copilot_graph():
    graph = StateGraph(CopilotGraphState)
    graph.add_node("reason_node", _reason_node)
    graph.set_entry_point("reason_node")
    graph.add_edge("reason_node", END)
    return graph.compile(checkpointer=_COPILOT_CHECKPOINTER)


COPILOT_GRAPH = _build_copilot_graph()


def run_copilot_agent(
    db: Session,
    question: str,
    ro_id: str = "RO #4821",
    thread_id: Optional[str] = None,
) -> CopilotResponse:
    """
    Execute the optional AI assistant with live LLM tool-calling when configured
    and deterministic SQLite + OR-Tools CP-SAT fallback for offline reliability.
    """
    resolved_thread_id = thread_id or f"copilot-{ro_id}"
    tools_invoked: List[str] = []
    action_holder: Dict[str, Any] = {}
    tools = build_tools(db, tools_invoked, action_holder)

    config: RunnableConfig = {
        "configurable": {
            "thread_id": resolved_thread_id,
            "db": db,
            "tools": tools,
            "tools_invoked": tools_invoked,
            "action_holder": action_holder,
        }
    }
    input_state: CopilotGraphState = {
        "messages": [{"role": "user", "content": question}],
        "ro_id": ro_id,
        "question": question,
    }
    with _COPILOT_LOCK:
        final_state = COPILOT_GRAPH.invoke(input_state, config=config)

    return CopilotResponse(
        answer=final_state.get("answer", ""),
        cited_facts=final_state.get("cited_facts", []),
        suggested_action=final_state.get("suggested_action"),
        mode=final_state.get("mode", "offline_grounded"),
        tools_invoked=final_state.get("tools_invoked", tools_invoked),
    )
