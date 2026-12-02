"""Validate arguments, run a tool with a timeout, and return a ToolResult."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from uuid import uuid4

from models.schemas import PlanStep, ToolCall, ToolResult, utc_now
from services.errors import AgentError, classify_api_exception
from tools.context import ToolContext
from tools.registry import ToolRegistry


class ToolExecutor:
    """One consistent path for every tool call."""

    def __init__(self, registry: ToolRegistry, timeout_seconds: int) -> None:
        self.registry = registry
        self.timeout_seconds = timeout_seconds

    def execute(self, step: PlanStep, context: ToolContext | None = None) -> tuple[ToolCall, ToolResult]:
        started = utc_now()
        call = ToolCall(
            call_id=uuid4().hex[:10],
            step_id=step.step_id,
            tool_name=step.tool_name,
            arguments=dict(step.arguments),
            started_at=started,
        )
        validation_error = self._validate(step)
        if validation_error is not None:
            return call, self._failed(call, validation_error)
        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(self.registry.execute, step.tool_name, dict(step.arguments), context)
        try:
            output = future.result(timeout=self.timeout_seconds)
        except FuturesTimeout:
            return call, self._failed(
                call,
                AgentError(
                    f"Tool {step.tool_name} exceeded {self.timeout_seconds} seconds.",
                    "timeout",
                ),
            )
        except AgentError as exc:
            return call, self._failed(call, exc)
        except Exception as exc:
            return call, self._failed(
                call,
                AgentError(f"Tool {step.tool_name} failed: {exc}", classify_api_exception(exc)),
            )
        finally:
            # Do not wait for a stuck call. The SDK timeout should end it.
            pool.shutdown(wait=False, cancel_futures=True)
        simulated = bool(output.get("simulated", False)) if isinstance(output, dict) else False
        return call, ToolResult(
            call_id=call.call_id,
            step_id=step.step_id,
            tool_name=step.tool_name,
            success=True,
            output=output if isinstance(output, dict) else {"value": output},
            simulated=simulated,
            finished_at=utc_now(),
        )

    def _validate(self, step: PlanStep) -> AgentError | None:
        if step.tool_name == "web_search":
            query = str(step.arguments.get("query", "")).strip()
            if len(query) < 2:
                return AgentError("Search query is missing or too short.", "invalid_arguments")
            max_results = step.arguments.get("max_results", 5)
            try:
                parsed = int(max_results)
            except (TypeError, ValueError):
                return AgentError("max_results must be an integer.", "invalid_arguments")
            if parsed < 1 or parsed > 10:
                return AgentError("max_results must be between 1 and 10.", "invalid_arguments")
            return None
        if step.tool_name == "calculator":
            expression = str(step.arguments.get("expression", "")).strip()
            if not expression:
                return AgentError("Calculator expression is missing.", "invalid_arguments")
            return None
        return None

    def _failed(self, call: ToolCall, exc: AgentError) -> ToolResult:
        return ToolResult(
            call_id=call.call_id,
            step_id=call.step_id,
            tool_name=call.tool_name,
            success=False,
            error=str(exc),
            error_type=exc.error_type,
            simulated=exc.simulated,
            finished_at=utc_now(),
        )
