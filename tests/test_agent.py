"""Behavior tests for planning, tools, recovery, and mock execution."""

import ast
import json
import time
from pathlib import Path

import pytest

from agent.evaluator import ResultEvaluator
from agent.executor import ToolExecutor
from agent.factory import build_orchestrator
from agent.planner import Planner
from agent.recovery import RecoveryManager
from agent.reporter import render_json, render_markdown
from models.schemas import ExecutionMode, PlanStep, ToolResult, utc_now
from services.errors import AgentError
from services.mock_clients import MockGeminiClient, MockTavilyClient, ScriptedModelClient, mock_plan
from tests.conftest import make_settings
from tools.calculator import calculate
from tools.registry import ToolRegistry
from tools.web_search import WebSearchTool

NUMBERS = "1 2 3 4 5 6 8 9 10 80 120 2.5"


def test_planner_success_and_different_goals():
    planner = Planner(MockGeminiClient())
    research = planner.create_plan("Research tidal energy storage options")
    numeric = planner.create_plan("Compute the percentage change from 80 to 120")
    assert research.steps
    assert research.steps[0].tool_name == "web_search"
    assert research.steps[0].arguments["query"] == "Research tidal energy storage options"
    assert any(step.tool_name == "calculator" for step in numeric.steps)
    assert research.model_dump() != numeric.model_dump()


def test_invalid_planner_json_is_repaired():
    valid = json.dumps(mock_plan("Research tidal energy storage options"))
    client = ScriptedModelClient(["{not-json", valid])
    plan = Planner(client).create_plan("Research tidal energy storage options")
    assert "TASK: repair_plan" in client.prompts[1]
    assert plan.steps[0].tool_name == "web_search"


def test_planner_repair_still_invalid():
    client = ScriptedModelClient(["{not-json", "{still-bad"])
    with pytest.raises(AgentError) as caught:
        Planner(client).create_plan("Research tidal energy storage options")
    assert caught.value.error_type == "invalid_plan"


def test_empty_goal_does_not_call_planner():
    client = ScriptedModelClient([])
    settings = make_settings()
    orchestrator = build_orchestrator(settings, gemini=client, search_client=MockTavilyClient())
    states = list(orchestrator.run("   "))
    assert states[-1].stop_reason == "invalid_goal"
    assert states[-1].tool_calls == []
    assert client.prompts == []


def test_ambiguous_goal_asks_and_skips_tools():
    orchestrator = build_orchestrator(make_settings())
    states = list(orchestrator.run("help me"))
    assert states[0].plan is not None
    assert states[0].plan.needs_clarification
    assert states[0].tool_calls == []
    assert states[-1].stop_reason == "clarification_needed"
    assert states[-1].tool_calls == []


def test_plan_is_visible_before_tools():
    orchestrator = build_orchestrator(make_settings())
    states = list(orchestrator.run("Research community solar project models"))
    assert states[0].plan is not None
    assert states[0].tool_calls == []
    assert states[0].trace.entries[-1] == "Plan ready. No tools have run yet."
    assert states[-1].tool_calls
    assert states[-1].report is not None


def test_registry_lists_both_tools():
    orchestrator = build_orchestrator(make_settings())
    names = orchestrator.executor.registry.names()
    assert names == ["calculator", "web_search"]
    described = {item["name"] for item in orchestrator.executor.registry.descriptions()}
    assert described == {"calculator", "web_search"}


def test_mock_tavily_is_labelled():
    payload = MockTavilyClient().search("community solar", max_results=5)
    assert payload["simulated"] is True
    assert payload["results"]
    assert payload["results"][0]["title"].startswith("[MOCK]")
    assert "SIMULATED" in payload["results"][0]["snippet"]
    assert payload["results"][0]["url"].startswith("https://mock.invalid/")


def test_calculator_operations():
    assert calculate("1+2", NUMBERS) == 3
    assert calculate("5-2", NUMBERS) == 3
    assert calculate("2*3", NUMBERS) == 6
    assert calculate("8/2", NUMBERS) == 4
    assert calculate("2**3", NUMBERS) == 8
    assert calculate("8%3", NUMBERS) == 2
    assert calculate("(2+3)*4", NUMBERS) == 20
    assert calculate("sum(1, 2, 3)", NUMBERS) == 6
    assert calculate("mean(2, 4, 6)", NUMBERS) == 4
    assert calculate("median(1, 5, 9)", NUMBERS) == 5
    assert calculate("min(3, 1)", NUMBERS) == 1
    assert calculate("max(3, 9)", NUMBERS) == 9
    assert calculate("round(2.5, 0)", NUMBERS) == 2
    assert calculate("abs(-4)", "value -4") == 4
    assert calculate("pct_change(80, 120)", NUMBERS) == 50


def test_calculator_rejects_unsafe_expressions():
    source = Path("tools/calculator.py").read_text(encoding="utf-8")
    assert "eval(" not in source
    assert "exec(" not in source
    for expression in ["__import__('os')", "(1).__class__", "eval('1+1')", "open('x')"]:
        with pytest.raises(AgentError):
            calculate(expression, NUMBERS)
    with pytest.raises(SyntaxError):
        ast.parse("import os", mode="eval")


def test_calculator_division_by_zero_and_unknown_number():
    with pytest.raises(AgentError) as divide:
        calculate("10/0", "10 and 0")
    assert "division by zero" in str(divide.value)
    with pytest.raises(AgentError) as unknown:
        calculate("999+1", "10 and 20")
    assert unknown.value.error_type == "invalid_arguments"


def test_executor_success_and_invalid_arguments():
    client = MockTavilyClient()
    registry = ToolRegistry()
    registry.register(WebSearchTool(client))
    executor = ToolExecutor(registry, timeout_seconds=5)
    step = PlanStep(
        step_id="s1",
        objective="Search",
        tool_name="web_search",
        arguments={"query": "community solar", "max_results": 3},
        expected_result="sources",
    )
    _call, result = executor.execute(step)
    assert result.success is True
    assert result.output["results"]
    short = step.model_copy(update={"arguments": {"query": "a"}})
    _call, failed = executor.execute(short)
    assert failed.success is False
    assert failed.error_type == "invalid_arguments"
    assert client.calls == ["community solar"]


def test_executor_unsupported_tool():
    executor = ToolExecutor(ToolRegistry(), timeout_seconds=5)
    step = PlanStep(
        step_id="s1",
        objective="Look through a telescope",
        tool_name="telescope",
        arguments={},
        expected_result="an image",
    )
    _call, result = executor.execute(step)
    assert result.success is False
    assert result.error_type == "unsupported_tool"


def test_empty_search_is_refined_once():
    client = MockTavilyClient(empty=True)
    settings = make_settings()
    orchestrator = build_orchestrator(settings, search_client=client)
    state = list(orchestrator.run("Research community solar project models"))[-1]
    assert client.calls[0] == "Research community solar project models"
    assert len(client.calls) == 2
    assert "key facts and primary sources" in client.calls[1]
    assert state.sources == []
    assert any(event.action == "refine" for event in state.recovery_events)
    assert state.report is not None


def test_timeout_and_failure_injection_then_success():
    client = MockTavilyClient()
    settings = make_settings(failure_injection="timeout_first_search")
    orchestrator = build_orchestrator(settings, search_client=client)
    state = list(orchestrator.run("Research community solar project models"))[-1]
    assert client.calls == ["Research community solar project models"]
    assert any(event.error_type == "timeout" and event.simulated for event in state.recovery_events)
    assert any(event.action == "retry" for event in state.recovery_events)
    assert state.sources
    assert state.sources[0].simulated is True
    assert state.stop_reason == "completed"


def test_executor_timeout():
    class SlowTool:
        name = "slow"
        description = "sleeps"
        argument_schema = {}

        def execute(self, arguments, context):
            del arguments, context
            time.sleep(2)
            return {"ok": True}

    registry = ToolRegistry()
    registry.register(SlowTool())
    executor = ToolExecutor(registry, timeout_seconds=1)
    step = PlanStep(
        step_id="s1",
        objective="Wait",
        tool_name="slow",
        arguments={},
        expected_result="nothing",
    )
    started = time.perf_counter()
    _call, result = executor.execute(step)
    elapsed = time.perf_counter() - started
    assert result.success is False
    assert result.error_type == "timeout"
    assert result.simulated is False
    assert elapsed < 1.8


def test_recovery_retry_and_exhaustion_and_duplicate():
    manager = RecoveryManager()
    failed = ToolResult(
        call_id="c1",
        step_id="s1",
        tool_name="web_search",
        success=False,
        error="SIMULATED timeout on the first web search.",
        error_type="timeout",
        simulated=True,
        finished_at=utc_now(),
    )
    retry = manager.decide(
        result=failed,
        evaluation=None,
        attempt=1,
        max_retries=2,
        refined_once=False,
        duplicate=False,
    )
    assert retry.action == "retry"
    assert retry.recoverable is True
    exhausted = manager.decide(
        result=failed,
        evaluation=None,
        attempt=3,
        max_retries=2,
        refined_once=False,
        duplicate=False,
    )
    assert exhausted.action == "stop"
    assert exhausted.error_type == "retry_exhaustion"
    duplicate = manager.decide(
        result=failed,
        evaluation=None,
        attempt=3,
        max_retries=2,
        refined_once=True,
        duplicate=True,
    )
    assert duplicate.action == "stop"
    assert duplicate.error_type == "duplicate_action"


def test_orchestrator_stops_after_retry_limit():
    client = MockTavilyClient(fail_with=AgentError("network down", "network"))
    settings = make_settings(max_retries=2, max_steps=8)
    state = list(
        build_orchestrator(settings, search_client=client).run("Research community solar project models")
    )[-1]
    assert len(client.calls) == 3
    assert state.stop_reason == "retry_exhaustion"
    assert state.sources == []


def test_evaluator_does_not_accept_empty_success():
    client = ScriptedModelClient(['{"verdict":"SUFFICIENT","explanation":"Looks good."}'])
    evaluator = ResultEvaluator(client, ExecutionMode.LIVE)
    step = PlanStep(
        step_id="s1",
        objective="Search for rockets",
        tool_name="web_search",
        arguments={"query": "rockets"},
        expected_result="sources",
    )
    result = ToolResult(
        call_id="c1",
        step_id="s1",
        tool_name="web_search",
        success=True,
        output={"results": []},
        finished_at=utc_now(),
    )
    decision = evaluator.evaluate("Research rockets", step, result)
    assert decision.verdict.value == "NEEDS_REFINED_SEARCH"
    assert client.prompts == []


def test_mock_mode_report_uses_one_object_and_labels_simulation():
    state = list(build_orchestrator(make_settings()).run("Research community solar project models"))[-1]
    assert state.execution_mode == ExecutionMode.MOCK
    assert state.model_identifier.startswith("mock-gemini")
    report = state.report
    assert report is not None
    markdown = render_markdown(report)
    payload = json.loads(render_json(report))
    assert payload["execution_id"] == report.execution_id
    assert payload["execution_id"] in markdown
    assert payload["findings"][0]["statement"] in markdown
    assert "SIMULATED" in markdown
    assert "MOCK" in markdown
    assert all(source["simulated"] for source in payload["sources"])
    assert "AIza" not in markdown
    assert "tvly-" not in render_json(report)


def test_numeric_goal_uses_the_calculator():
    state = list(
        build_orchestrator(make_settings()).run("Compute the percentage change from 80 to 120")
    )[-1]
    assert state.calculations
    assert state.calculations[0].expression == "pct_change(80, 120)"
    assert state.calculations[0].value == 50
    assert state.tool_calls[0].tool_name == "calculator"
