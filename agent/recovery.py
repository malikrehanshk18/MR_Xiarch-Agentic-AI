"""Classify failures and choose a bounded recovery action."""

from __future__ import annotations

import json
from dataclasses import dataclass

from models.schemas import Evaluation, ToolResult, Verdict

REFINE_MARKER = "key facts and primary sources"
_RETRYABLE = {"timeout", "network", "rate_limit", "api_error"}
_REFINE_VERDICTS = {
    Verdict.NEEDS_REFINED_SEARCH,
    Verdict.IRRELEVANT,
    Verdict.INSUFFICIENT_EVIDENCE,
}


@dataclass
class RecoveryDecision:
    """What the orchestrator should do after a weak or failed step."""

    error_type: str
    recoverable: bool
    action: str
    detail: str


def action_signature(tool_name: str, arguments: dict) -> str:
    """Stable identity of a tool call, used to block identical repeats."""
    return tool_name + "|" + json.dumps(arguments, sort_keys=True, default=str)


def refine_search_query(query: str, goal: str) -> str | None:
    """Return a more specific query, or None when this query was already refined."""
    current = (query or "").strip()
    if REFINE_MARKER in current:
        return None
    base = current or goal.strip()
    if not base:
        return None
    return f"{base} {REFINE_MARKER}"[:350]


class RecoveryManager:
    """Decide retry, refine, continue, or stop. It does not call tools itself."""

    def decide(
        self,
        *,
        result: ToolResult | None,
        evaluation: Evaluation | None,
        attempt: int,
        max_retries: int,
        refined_once: bool,
        duplicate: bool,
    ) -> RecoveryDecision:
        if duplicate:
            return RecoveryDecision(
                error_type="duplicate_action",
                recoverable=False,
                action="stop",
                detail="Stopped because this exact failed action was already repeated.",
            )
        if result is not None and not result.success:
            error_type = result.error_type or "api_error"
            if error_type == "unsupported_tool":
                return RecoveryDecision(
                    error_type="unsupported_tool",
                    recoverable=False,
                    action="stop",
                    detail="Stopped because the plan selected a tool that is not registered.",
                )
            if error_type == "invalid_plan":
                return RecoveryDecision(
                    error_type="invalid_plan",
                    recoverable=False,
                    action="stop",
                    detail="Stopped because the planner output stayed invalid.",
                )
            if error_type == "invalid_arguments":
                if not refined_once:
                    return RecoveryDecision(
                        error_type="invalid_arguments",
                        recoverable=True,
                        action="refine",
                        detail="The arguments were rejected, so the agent will try to repair them once.",
                    )
                return RecoveryDecision(
                    error_type="invalid_arguments",
                    recoverable=False,
                    action="continue",
                    detail="The arguments were still invalid after one repair, so this step was skipped.",
                )
            if error_type in _RETRYABLE and attempt <= max_retries:
                label = "SIMULATED timeout" if result.simulated and error_type == "timeout" else error_type
                return RecoveryDecision(
                    error_type=error_type,
                    recoverable=True,
                    action="retry",
                    detail=f"Recorded a {label} and will retry this action.",
                )
            if error_type in _RETRYABLE:
                return RecoveryDecision(
                    error_type="retry_exhaustion",
                    recoverable=False,
                    action="stop",
                    detail="Stopped because the retry limit was reached.",
                )
            return RecoveryDecision(
                error_type=error_type,
                recoverable=False,
                action="continue",
                detail=f"The step failed with {error_type} and will not be retried.",
            )
        verdict = evaluation.verdict if evaluation else Verdict.FAILED
        if verdict in _REFINE_VERDICTS and not refined_once:
            return RecoveryDecision(
                error_type=verdict.value.lower(),
                recoverable=True,
                action="refine",
                detail="The evidence was weak, so the agent will refine the search once.",
            )
        if verdict in _REFINE_VERDICTS:
            return RecoveryDecision(
                error_type="insufficient_evidence",
                recoverable=False,
                action="continue",
                detail="A refined search still lacked evidence, so the agent moved on.",
            )
        if verdict == Verdict.FAILED and attempt <= max_retries:
            return RecoveryDecision(
                error_type="failed",
                recoverable=True,
                action="retry",
                detail="The result failed the check and will be retried.",
            )
        return RecoveryDecision(
            error_type="failed",
            recoverable=False,
            action="continue",
            detail="The step did not produce usable evidence.",
        )
