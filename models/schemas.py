"""Structured data models for plans, tool I/O, execution state, and reports."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator


def utc_now() -> datetime:
    """Return the current UTC time for timestamps stored on a run."""
    return datetime.now(timezone.utc)


class ExecutionMode(str, Enum):
    """Whether this run uses real APIs or labelled simulations."""

    MOCK = "MOCK"
    LIVE = "LIVE"


class StepStatus(str, Enum):
    """Lifecycle of one planned step."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class Verdict(str, Enum):
    """Evaluator decision after a tool result."""

    SUFFICIENT = "SUFFICIENT"
    NEEDS_REFINED_SEARCH = "NEEDS_REFINED_SEARCH"
    IRRELEVANT = "IRRELEVANT"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    FAILED = "FAILED"


class PlanStep(BaseModel):
    """One action the planner wants the orchestrator to run."""

    step_id: str
    objective: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    expected_result: str


class AgentPlan(BaseModel):
    """A validated plan produced before any tool runs."""

    goal: str
    summary: str
    steps: list[PlanStep] = Field(default_factory=list)
    needs_clarification: bool = False
    clarification_question: str | None = None

    @field_validator("steps")
    @classmethod
    def known_tools(cls, steps: list[PlanStep]) -> list[PlanStep]:
        allowed = {"web_search", "calculator"}
        seen: set[str] = set()
        for step in steps:
            if step.tool_name not in allowed:
                raise ValueError(f"Unsupported tool: {step.tool_name}")
            if step.tool_name == "web_search" and not str(step.arguments.get("query", "")).strip():
                raise ValueError(f"{step.step_id} is missing a search query.")
            if step.tool_name == "calculator" and not str(step.arguments.get("expression", "")).strip():
                raise ValueError(f"{step.step_id} is missing a calculator expression.")
            if step.step_id in seen:
                raise ValueError(f"Duplicate step id: {step.step_id}")
            seen.add(step.step_id)
        return steps

    @model_validator(mode="after")
    def clarification_or_steps(self) -> AgentPlan:
        if self.needs_clarification and not (self.clarification_question or "").strip():
            raise ValueError("Clarification was requested without a question.")
        if not self.needs_clarification and not self.steps:
            raise ValueError("Plan has no steps and does not ask for clarification.")
        return self


class ToolCall(BaseModel):
    """A recorded attempt to invoke a tool."""

    call_id: str
    step_id: str
    tool_name: str
    arguments: dict[str, Any]
    started_at: datetime


class SourceItem(BaseModel):
    """One web source returned by search. URLs are copied from the tool."""

    title: str
    url: str
    snippet: str
    score: float | None = None
    simulated: bool = False


class ToolResult(BaseModel):
    """Structured output or error from one tool call."""

    call_id: str
    step_id: str
    tool_name: str
    success: bool
    output: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    error_type: str | None = None
    simulated: bool = False
    finished_at: datetime


class Evaluation(BaseModel):
    """Short, user-visible judgment of a tool result."""

    step_id: str
    verdict: Verdict
    explanation: str
    missing_evidence: list[str] = Field(default_factory=list)


class RecoveryEvent(BaseModel):
    """A recorded failure and the recovery action taken."""

    event_id: str
    error_type: str
    recoverable: bool
    action: str
    detail: str
    simulated: bool = False
    timestamp: datetime = Field(default_factory=utc_now)


class Finding(BaseModel):
    """A statement grounded in tool output."""

    statement: str
    source_urls: list[str] = Field(default_factory=list)
    simulated: bool = False


class CalculationRecord(BaseModel):
    """A value produced by the safe calculator."""

    expression: str
    value: float
    explanation: str


class ExecutionTrace(BaseModel):
    """Ordered, user-visible log lines for one run."""

    entries: list[str] = Field(default_factory=list)


class ExecutionState(BaseModel):
    """Independent state for a single agent run. Not stored globally."""

    execution_id: str
    user_goal: str
    execution_mode: ExecutionMode
    model_identifier: str
    plan: AgentPlan | None = None
    step_statuses: dict[str, StepStatus] = Field(default_factory=dict)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_results: list[ToolResult] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    sources: list[SourceItem] = Field(default_factory=list)
    calculations: list[CalculationRecord] = Field(default_factory=list)
    recovery_events: list[RecoveryEvent] = Field(default_factory=list)
    evaluations: list[Evaluation] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    trace: ExecutionTrace = Field(default_factory=ExecutionTrace)
    started_at: datetime = Field(default_factory=utc_now)
    finished_at: datetime | None = None
    stop_reason: str | None = None
    final_conclusion: str | None = None
    clarification_question: str | None = None
    retry_counts: dict[str, int] = Field(default_factory=dict)
    failed_signatures: list[str] = Field(default_factory=list)
    search_attempt_count: int = 0
    steps_executed: int = 0
    report: AgentReport | None = None


class AgentReport(BaseModel):
    """The single object rendered as both Markdown and JSON."""

    execution_id: str
    user_goal: str
    execution_mode: ExecutionMode
    model_used: str
    generated_plan: AgentPlan | None
    completed_steps: list[str]
    failed_steps: list[str]
    tools_used: list[str]
    search_queries: list[str]
    findings: list[Finding]
    sources: list[SourceItem]
    calculations: list[CalculationRecord]
    recovery_events: list[RecoveryEvent]
    limitations: list[str]
    final_conclusion: str
    stop_reason: str
    started_at: datetime
    finished_at: datetime


# ExecutionState refers to AgentReport, which is defined above this line.
ExecutionState.model_rebuild()
