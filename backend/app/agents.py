from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from .copilot_llm import run_copilot_agent
from .models import CopilotResponse
from .simulation import run_autopilot_tick, run_concurrent_race_test
from .workflow import (
    APP_GRAPH,
    CHECKPOINT_DB_PATH,
    ResolverState,
    _expire_stale_locks,
    replan_shortage_workflow,
    resume_manager_gate_workflow,
    run_resolver_pipeline,
)


def answer_copilot_query(
    db: Session,
    question: str,
    ro_id: str = "RO #4821",
    thread_id: Optional[str] = None,
) -> CopilotResponse:
    """Delegate Copilot queries to the optional AI assistant with offline grounded fallback."""
    return run_copilot_agent(db=db, question=question, ro_id=ro_id, thread_id=thread_id)


__all__ = [
    "APP_GRAPH",
    "CHECKPOINT_DB_PATH",
    "ResolverState",
    "_expire_stale_locks",
    "answer_copilot_query",
    "replan_shortage_workflow",
    "resume_manager_gate_workflow",
    "run_autopilot_tick",
    "run_concurrent_race_test",
    "run_resolver_pipeline",
]
