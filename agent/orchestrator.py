
"""Run one goal: show the plan, then tools, evaluation, and recovery."""

from __future__ import annotations

from collections.abc import Iterator
from uuid import uuid4

from agent.evaluator import ResultEvaluator
from agent.executor import ToolExecutor
from agent.planner import Planner
from agent.recovery import RecoveryDecision, RecoveryManager, action_signature, refine_search_query
from agent.reporter import build_report
from models.schemas import (
    CalculationRecord,
    ExecutionMode,
    ExecutionState,
    Finding,
    PlanStep,
    RecoveryEvent,
    SourceItem,
    StepStatus,
    ToolResult,
    Verdict,
    utc_now,
)
from services.errors import AgentError
from tools.context import ToolContext
from utils.config import Settings
from utils.logger import ExecutionLogger


class ResearchOrchestrator:
    """Bounded controller. Each run owns its own ExecutionState."""

    def __init__(
        self,
        settings: Settings,
        planner: Planner,
        executor: ToolExecutor,
        evaluator: ResultEvaluator,
        recovery: RecoveryManager,
        mode: ExecutionMode,
    ) -> None:
        self.settings = settings
        self.planner = planner
        self.executor = executor
        self.evaluator = evaluator
        self.recovery = recovery
        self.mode = mode

    def run(self, goal: str) -> Iterator[ExecutionState]:
        execution_id = uuid4().hex[:12]
        logger = ExecutionLogger(
            execution_id,
            secrets=[self.settings.gemini_api_key, self.settings.tavily_api_key],
        )
        state = ExecutionState(
            execution_id=execution_id,
            user_goal=goal or "",
            execution_mode=self.mode,
            model_identifier=getattr(self.planner.client, "model_name", "unspecified"),
        )
        logger.log(f"Execution {execution_id} | mode {self.mode.value} | model {state.model_identifier}")
        logger.log(f"Goal: {goal or ''}")

        if not goal or not goal.strip():
            state.errors.append("The goal is empty.")
            state.stop_reason = "invalid_goal"
            state.trace.entries.append("Stopped before planning because the goal is empty.")
            yield self._finalize(state, logger)
            return

        if len(goal) > 2000:
            state.errors.append("The goal is longer than 2000 characters.")
            state.stop_reason = "invalid_goal"
            state.trace.entries.append("Stopped before planning because the goal is too long.")
            yield self._finalize(state, logger)
            return

        try:
            plan = self.planner.create_plan(goal.strip())
        except AgentError as exc:
            state.errors.append(str(exc))
            state.stop_reason = "invalid_plan"
            state.trace.entries.append("Planning failed and no tool was called.")
            logger.log(f"Planning failed: {exc}")
            yield self._finalize(state, logger)
            return

        state.plan = plan
        state.user_goal = goal.strip()

        for step in plan.steps:
            state.step_statuses[step.step_id] = StepStatus.PENDING

        state.trace.entries.append("Plan ready. No tools have run yet.")
        logger.log("Plan: " + plan.model_dump_json())

        # The UI and tests observe the plan from this snapshot, before the loop below.
        yield state.model_copy(deep=True)

        if plan.needs_clarification:
            state.clarification_question = plan.clarification_question
            state.stop_reason = "clarification_needed"
            state.final_conclusion = plan.clarification_question
            state.trace.entries.append("Asked for clarification instead of calling tools.")
            logger.log("Clarification requested.")
            yield self._finalize(state, logger)
            return

        yield from self._execute_plan(state, logger)
        yield self._finalize(state, logger)

    def _execute_plan(
        self,
        state: ExecutionState,
        logger: ExecutionLogger,
    ) -> Iterator[ExecutionState]:
        assert state.plan is not None

        active_steps = list(state.plan.steps)
        refined_ids: set[str] = set()
        index = 0
        guard = 0

        while index < len(active_steps):
            guard += 1

            if (
                state.steps_executed >= self.settings.max_steps
                or guard > self.settings.max_steps * 4
            ):
                state.stop_reason = "max_steps"
                state.errors.append("Stopped because the step limit was reached.")
                state.trace.entries.append("Stopped at the step limit.")
                logger.log("Stopped at max steps.")
                break

            step = active_steps[index]
            resolved = self._resolve_calculator(state, step)

            if resolved is None:
                index += 1
                yield state.model_copy(deep=True)
                continue

            step = resolved
            active_steps[index] = step

            signature = action_signature(step.tool_name, step.arguments)
            tries = state.retry_counts.get(signature, 0)
            duplicate = (
                signature in state.failed_signatures
                and tries > self.settings.max_retries
            )

            if duplicate:
                decision = self.recovery.decide(
                    result=None,
                    evaluation=None,
                    attempt=tries,
                    max_retries=self.settings.max_retries,
                    refined_once=True,
                    duplicate=True,
                )
                self._record_recovery(state, decision, simulated=False)
                state.step_statuses[step.step_id] = StepStatus.SKIPPED
                logger.log(f"Duplicate action skipped: {signature}")
                index += 1
                yield state.model_copy(deep=True)
                continue

            state.step_statuses[step.step_id] = StepStatus.RUNNING

            context = ToolContext(
                allowed_text=self._allowed_text(state),
                prior_values=[item.value for item in state.calculations],
            )

            call, result = self.executor.execute(step, context)
            state.tool_calls.append(call)
            state.tool_results.append(result)
            state.steps_executed += 1
            state.retry_counts[signature] = tries + 1

            if step.tool_name == "web_search":
                state.search_attempt_count += 1

            logger.log(
                f"Tool {call.tool_name} success={result.success} "
                f"error_type={result.error_type} simulated={result.simulated}"
            )

            if not result.success and result.error:
                state.errors.append(result.error)

                if signature not in state.failed_signatures:
                    state.failed_signatures.append(signature)

            # Preserve successful search evidence even if it only partially
            # satisfies the overall research goal.
            if result.success and result.tool_name == "web_search":
                self._absorb(state, result)

            evaluation = self.evaluator.evaluate(state.user_goal, step, result)
            state.evaluations.append(evaluation)

            state.trace.entries.append(
                f"{step.step_id} {evaluation.verdict.value}: "
                f"{evaluation.explanation}"
            )
            logger.log(
                f"Evaluation {evaluation.verdict.value}: "
                f"{evaluation.explanation}"
            )

            if result.success and evaluation.verdict == Verdict.SUFFICIENT:
                # Search results were already absorbed above.
                # Other successful tool results, such as calculations,
                # are absorbed here.
                if result.tool_name != "web_search":
                    self._absorb(state, result)

                state.step_statuses[step.step_id] = StepStatus.COMPLETED
                index += 1
                yield state.model_copy(deep=True)
                continue

            decision = self.recovery.decide(
                result=result,
                evaluation=evaluation,
                attempt=state.retry_counts[signature],
                max_retries=self.settings.max_retries,
                refined_once=step.step_id in refined_ids,
                duplicate=False,
            )

            self._record_recovery(
                state,
                decision,
                simulated=result.simulated,
            )
            logger.log(f"Recovery {decision.action}: {decision.detail}")

            if decision.action == "retry":
                yield state.model_copy(deep=True)
                continue

            if decision.action == "refine":
                updated = self._refine(state, step)

                if updated is not None:
                    active_steps[index] = updated
                    refined_ids.add(step.step_id)
                    yield state.model_copy(deep=True)
                    continue

                decision = RecoveryDecision(
                    error_type="insufficient_evidence",
                    recoverable=False,
                    action="continue",
                    detail=(
                        "No different query or expression was available, "
                        "so this step was skipped."
                    ),
                )
                self._record_recovery(
                    state,
                    decision,
                    simulated=result.simulated,
                )

            if decision.action == "stop":
                state.step_statuses[step.step_id] = StepStatus.FAILED
                state.stop_reason = decision.error_type
                state.trace.entries.append(decision.detail)
                yield state.model_copy(deep=True)
                break

            state.step_statuses[step.step_id] = StepStatus.FAILED
            index += 1
            yield state.model_copy(deep=True)

    def _resolve_calculator(
        self,
        state: ExecutionState,
        step: PlanStep,
    ) -> PlanStep | None:
        expression = str(step.arguments.get("expression", ""))

        if step.tool_name != "calculator" or expression != "USE_CONTEXT":
            return step

        try:
            resolved = self.planner.resolve_expression(
                state.user_goal,
                step.objective,
                self._allowed_text(state),
            )
        except AgentError as exc:
            state.errors.append(str(exc))
            state.step_statuses[step.step_id] = StepStatus.FAILED
            state.trace.entries.append(
                f"{step.step_id} could not resolve a sourced expression."
            )

            failed = ToolResult(
                call_id="unresolved",
                step_id=step.step_id,
                tool_name="calculator",
                success=False,
                error=str(exc),
                error_type="invalid_arguments",
                simulated=self.mode == ExecutionMode.MOCK,
                finished_at=utc_now(),
            )
            state.tool_results.append(failed)
            return None

        arguments = dict(step.arguments)
        arguments["expression"] = resolved

        return step.model_copy(update={"arguments": arguments})

    def _refine(
        self,
        state: ExecutionState,
        step: PlanStep,
    ) -> PlanStep | None:
        if step.tool_name == "web_search":
            revised = refine_search_query(
                str(step.arguments.get("query", "")),
                state.user_goal,
            )

            if not revised:
                return None

            arguments = dict(step.arguments)
            arguments["query"] = revised
            state.trace.entries.append(
                f"Refined search query for {step.step_id}."
            )

            return step.model_copy(update={"arguments": arguments})

        if step.tool_name == "calculator":
            try:
                resolved = self.planner.resolve_expression(
                    state.user_goal,
                    step.objective,
                    self._allowed_text(state),
                )
            except AgentError:
                return None

            if resolved == step.arguments.get("expression"):
                return None

            arguments = dict(step.arguments)
            arguments["expression"] = resolved
            state.trace.entries.append(
                f"Repaired the calculator expression for {step.step_id}."
            )

            return step.model_copy(update={"arguments": arguments})

        return None

    def _absorb(self, state: ExecutionState, result: ToolResult) -> None:
        if result.tool_name == "web_search":
            simulated = bool(
                result.simulated or result.output.get("simulated")
            )

            for item in result.output.get("results") or []:
                url = str(item.get("url") or "").strip()

                if not url or any(source.url == url for source in state.sources):
                    continue

                title = str(item.get("title") or "Untitled")
                snippet = str(item.get("snippet") or "")
                score = item.get("score")

                row_simulated = (
                    simulated
                    or "[MOCK]" in title
                    or "SIMULATED" in snippet
                )

                state.sources.append(
                    SourceItem(
                        title=title,
                        url=url,
                        snippet=snippet,
                        score=(
                            float(score)
                            if isinstance(score, (int, float))
                            else None
                        ),
                        simulated=row_simulated,
                    )
                )

                state.findings.append(
                    Finding(
                        statement=f"{title}: {snippet}",
                        source_urls=[url],
                        simulated=row_simulated,
                    )
                )

        if result.tool_name == "calculator" and "value" in result.output:
            state.calculations.append(
                CalculationRecord(
                    expression=str(result.output.get("expression") or ""),
                    value=float(result.output["value"]),
                    explanation=str(
                        result.output.get("explanation") or ""
                    ),
                )
            )

    def _record_recovery(
        self,
        state: ExecutionState,
        decision: RecoveryDecision,
        *,
        simulated: bool,
    ) -> None:
        event = RecoveryEvent(
            event_id=uuid4().hex[:10],
            error_type=decision.error_type,
            recoverable=decision.recoverable,
            action=decision.action,
            detail=decision.detail,
            simulated=simulated,
        )

        state.recovery_events.append(event)
        state.trace.entries.append(decision.detail)

    def _allowed_text(self, state: ExecutionState) -> str:
        parts = [state.user_goal]

        for source in state.sources:
            parts.append(source.title)
            parts.append(source.snippet)

        for item in state.calculations:
            parts.append(str(item.value))

        return "\n".join(parts)

    def _finalize(
        self,
        state: ExecutionState,
        logger: ExecutionLogger,
    ) -> ExecutionState:
        state.finished_at = utc_now()

        if not state.stop_reason:
            state.stop_reason = (
                "completed"
                if (state.findings or state.calculations)
                else "insufficient_evidence"
            )

        report = build_report(state)
        state.report = report
        state.final_conclusion = report.final_conclusion
        state.stop_reason = report.stop_reason

        logger.log(f"Final status: {state.stop_reason}")
        logger.log(f"Conclusion: {state.final_conclusion}")

        return state.model_copy(deep=True)
