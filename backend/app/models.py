from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator

ScenarioType = Literal[
    "bay04_standard",
    "judge_case",
    "no_stock_sisters",
    "outdated_inventory",
    "duplicate_reservation",
    "transfer_above_75",
    "safety_critical_vip",
    "no_feasible_schedule",
    "arc_api_unavailable",
    "custom_shortage",
]


class BusyInterval(BaseModel):
    start_minutes: int = Field(ge=0, le=389)
    end_minutes: int = Field(ge=1, le=390)

    @model_validator(mode="after")
    def ordered(self):
        if self.end_minutes <= self.start_minutes:
            raise ValueError("End must follow start")
        return self


class ResolveRequest(BaseModel):
    ro_id: str = Field(default="RO #4821", min_length=2, max_length=32, description="Target repair order ID")
    part_id: Optional[str] = Field(default=None, min_length=2, max_length=32, description="Override part SKU")
    qty: int = Field(default=1, ge=1, le=10)
    scenario: ScenarioType = Field(default="bay04_standard")
    vin: Optional[str] = Field(default=None, max_length=32)
    primary_bay_blocked: bool = False
    unavailable_intervals: List[BusyInterval] = Field(default_factory=list, max_length=50)
    promised_completion_minutes: int = Field(default=390, ge=1, le=390)
    custom_bay_id: Optional[str] = Field(default=None, pattern=r"^BAY-\d{2}$")
    custom_duration_minutes: Optional[int] = Field(default=None, ge=30, le=480)
    custom_labour_rate: Optional[float] = Field(default=None, ge=50.0, le=500.0)
    custom_courier_fee: Optional[float] = Field(default=None, ge=0.0, le=300.0)
    custom_eta_minutes: Optional[int] = Field(default=None, ge=10, le=240)


class ManagerAuthRequest(BaseModel):
    pin: str = Field(..., min_length=1, max_length=64)
    approver_id: str = Field(default="MGR-T1-409 (K. Dutta)", min_length=2, max_length=64)


class ManagerDecisionRequest(BaseModel):
    approver_id: str = Field(default="MGR-T1-409 (K. Dutta)", min_length=2, max_length=64)
    comment: Optional[str] = Field(default=None, max_length=300)


class CopilotRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=600)
    ro_id: str = Field(default="RO #4821", min_length=2, max_length=32)
    thread_id: Optional[str] = Field(default=None, max_length=64)


class CopilotResponse(BaseModel):
    answer: str
    cited_facts: List[str]
    suggested_action: Optional[Dict[str, Any]] = None
    mode: str = "offline_grounded"
    tools_invoked: List[str] = []


class EconomicsParams(BaseModel):
    active_bays: int = Field(default=20, ge=1, le=100)
    events_per_bay_min: float = Field(default=2.5, ge=0.5, le=15.0)
    events_per_bay_max: float = Field(default=4.0, ge=0.5, le=15.0)
    avg_idle_hours: float = Field(default=2.4, ge=0.5, le=10.0)
    labour_rate: float = Field(default=165.0, ge=50.0, le=500.0)
    recovery_rate_min: float = Field(default=0.65, ge=0.1, le=1.0)
    recovery_rate_max: float = Field(default=0.75, ge=0.1, le=1.0)


class CustomerSmsAckRequest(BaseModel):
    ro_id: str = Field(..., min_length=2, max_length=32)
    run_id: Optional[str] = Field(default=None, max_length=48)


class AgentStepTrace(BaseModel):
    node: str
    title: str
    status: str  # COMPLETED, WARNING, ESCALATED, BLOCKED, SKIPPED
    inputs: Dict[str, Any]
    outputs: Dict[str, Any]
    duration_ms: int
    summary: str


class ResolutionResult(BaseModel):
    run_id: str
    ro_id: str
    bay_id: str
    part_id: str
    scenario: str
    outcome: str
    guardrail_triggered: str
    decision_latency_ms: int
    decision_latency_display: str
    requires_manager_approval: bool
    lock_id: Optional[str] = None
    lock_ttl_seconds: Optional[int] = None
    selected_store: Optional[Dict[str, Any]] = None
    ranked_options: List[Dict[str, Any]] = []
    before_loss_usd: float
    gross_recovered_usd: float
    courier_cost_usd: float
    swap_buffer_usd: float
    net_saved_usd: float
    estimate_only: bool = True
    dispatch_status: str = "NOT_DISPATCHED"
    economics_basis: str = "Scheduled primary-bay backfill during transit, valued at labor rate, minus courier and 5-minute staging estimate. Not realized revenue or profit."
    schedule_before: List[Dict[str, Any]]
    schedule_after: List[Dict[str, Any]]
    timeline: List[Dict[str, Any]]
    steps: List[AgentStepTrace]
    rationale: str
    constraints_checked: List[str]
    approver_id: Optional[str] = None
    dlq_event_id: Optional[int] = None
    customer_sms: Dict[str, Any] = {}
    solver_telemetry: Dict[str, Any] = {}
    thread_id: Optional[str] = None
    interrupted: bool = False
    vin_fitment: Optional[Dict[str, Any]] = None
    cascaded_to_bay: Optional[str] = None


class ReconcileRequest(BaseModel):
    outcome: Literal["CONFIRMED", "NOT_RESERVED"]
    evidence: str = Field(min_length=10, max_length=1000)
    provider_reference: str = Field(min_length=1, max_length=128)
