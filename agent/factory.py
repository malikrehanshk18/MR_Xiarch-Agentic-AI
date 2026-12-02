"""Wire the agent. Live clients are created only when both API keys exist."""

from __future__ import annotations

from agent.evaluator import ResultEvaluator
from agent.executor import ToolExecutor
from agent.orchestrator import ResearchOrchestrator
from agent.planner import Planner
from agent.recovery import RecoveryManager
from models.schemas import ExecutionMode
from services.mock_clients import MockGeminiClient, MockTavilyClient
from tools.calculator import CalculatorTool
from tools.failure_injection import FailureInjector
from tools.registry import ToolRegistry
from tools.web_search import WebSearchTool
from utils.config import Settings


def build_orchestrator(
    settings: Settings,
    *,
    gemini=None,
    search_client=None,
) -> ResearchOrchestrator:
    """Return a ready orchestrator. Missing keys select mock clients."""
    if settings.live_ready and gemini is None and search_client is None:
        from services.gemini_client import GeminiClient
        from services.tavily_client import TavilySearchClient

        gemini = GeminiClient(settings)
        search_client = TavilySearchClient(settings)
        mode = ExecutionMode.LIVE
    else:
        if gemini is None:
            gemini = MockGeminiClient()
        if search_client is None:
            search_client = MockTavilyClient()
        mode = ExecutionMode.LIVE if settings.live_ready else ExecutionMode.MOCK

    registry = ToolRegistry()
    registry.register(WebSearchTool(search_client, FailureInjector(settings.failure_injection)))
    registry.register(CalculatorTool())
    return ResearchOrchestrator(
        settings=settings,
        planner=Planner(gemini),
        executor=ToolExecutor(registry, settings.tool_timeout_seconds),
        evaluator=ResultEvaluator(gemini, mode),
        recovery=RecoveryManager(),
        mode=mode,
    )
