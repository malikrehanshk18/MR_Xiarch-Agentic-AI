"""Deterministic stand-ins used when API keys are missing and in tests.

Every payload is labelled MOCK or SIMULATED. These clients are not used to
hide a failed live API call.
"""

from __future__ import annotations

import json
import re
from typing import Any

from services.errors import AgentError

_STOPWORDS = {
    "a", "an", "the", "and", "or", "to", "of", "for", "in", "on", "with",
    "me", "my", "please", "about", "some", "something", "stuff", "it", "this",
    "that", "do", "help", "want", "need", "tell", "give", "make",
}


def _content_words(goal: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9']+", goal.lower())
    return [word for word in words if word not in _STOPWORDS]


def goal_is_ambiguous(goal: str) -> bool:
    """True when the goal does not name a concrete topic or calculation."""
    return len(_content_words(goal)) < 2


def _numbers(text: str) -> list[str]:
    return re.findall(r"-?\d+(?:\.\d+)?", text)


def _wants_calculation(goal: str) -> bool:
    lowered = goal.lower()
    keywords = (
        "calculate", "calculation", "average", "mean", "median", "percent",
        "percentage", "sum", "total", "ratio", "difference", "rank",
        "maximum", "minimum", "highest", "lowest",
    )
    if any(word in lowered for word in keywords):
        return True
    return bool(re.search(r"\d+(?:\.\d+)?\s*[\+\-\*/%]\s*\d+", goal))


def _wants_research(goal: str) -> bool:
    lowered = goal.lower()
    keywords = (
        "research", "compare", "comparison", "summarize", "summary", "source",
        "application", "use case", "framework", "versus", " vs ", "report",
        "find", "latest", "current",
    )
    return any(word in lowered for word in keywords)


def mock_plan(goal: str) -> dict[str, Any]:
    """Build a goal-specific plan. The queries are the user's own words."""
    if goal_is_ambiguous(goal):
        return {
            "goal": goal,
            "summary": "MOCK plan: the goal is too vague to choose tools.",
            "needs_clarification": True,
            "clarification_question": (
                "Which topic, items, or numbers should the agent research or calculate?"
            ),
            "steps": [],
        }

    steps: list[dict[str, Any]] = []
    research = _wants_research(goal) or not _wants_calculation(goal)
    numeric = _wants_calculation(goal)
    if research:
        steps.append(
            {
                "step_id": "s1",
                "objective": f"Search for evidence about: {goal}",
                "tool_name": "web_search",
                "arguments": {"query": goal, "max_results": 5},
                "expected_result": "Relevant sources with titles, URLs, and snippets.",
            }
        )
        lowered = goal.lower()
        if any(token in lowered for token in ("compare", "comparison", "versus", " vs ", "strength", "limitation")):
            steps.append(
                {
                    "step_id": "s2",
                    "objective": "Search for strengths, limitations, and comparisons.",
                    "tool_name": "web_search",
                    "arguments": {"query": f"{goal} strengths limitations", "max_results": 5},
                    "expected_result": "Comparison sources with URLs.",
                }
            )
    if numeric:
        steps.append(
            {
                "step_id": f"s{len(steps) + 1}",
                "objective": "Calculate the number requested by the goal using sourced values.",
                "tool_name": "calculator",
                "arguments": {"expression": _expression_from_goal(goal)},
                "expected_result": "A numeric result and a short explanation.",
            }
        )
    return {
        "goal": goal,
        "summary": f"MOCK plan with {len(steps)} step(s) chosen from the goal wording.",
        "needs_clarification": False,
        "clarification_question": None,
        "steps": steps,
    }


def _expression_from_goal(goal: str) -> str:
    arithmetic = re.search(r"(\d+(?:\.\d+)?(?:\s*[\+\-\*/%]\s*\d+(?:\.\d+)?)+)", goal)
    if arithmetic and "percent" not in goal.lower():
        return arithmetic.group(1).replace(" ", "")
    numbers = _numbers(goal)
    lowered = goal.lower()
    if "percent" in lowered and len(numbers) >= 2:
        return f"pct_change({numbers[0]}, {numbers[1]})"
    if "median" in lowered and len(numbers) >= 2:
        return "median(" + ", ".join(numbers) + ")"
    if any(word in lowered for word in ("average", "mean")) and len(numbers) >= 2:
        return "mean(" + ", ".join(numbers) + ")"
    if any(word in lowered for word in ("maximum", "highest", "rank")) and len(numbers) >= 2:
        return "max(" + ", ".join(numbers) + ")"
    if any(word in lowered for word in ("minimum", "lowest")) and len(numbers) >= 2:
        return "min(" + ", ".join(numbers) + ")"
    if "difference" in lowered and len(numbers) >= 2:
        return f"({numbers[0]})-({numbers[1]})"
    if any(word in lowered for word in ("sum", "total")) and len(numbers) >= 2:
        return "sum(" + ", ".join(numbers) + ")"
    return "USE_CONTEXT"


def _field(prompt: str, label: str) -> str:
    match = re.search(rf"^{label}:\s*(.*)$", prompt, flags=re.MULTILINE)
    return match.group(1).strip() if match else ""


class MockGeminiClient:
    """Goal-sensitive fake Gemini. The model name says SIMULATED."""

    def __init__(self) -> None:
        self.model_name = "mock-gemini (SIMULATED)"

    def generate_json(self, prompt: str, schema: dict[str, Any] | None = None) -> str:
        del schema
        task = _field(prompt, "TASK")
        if task == "repair_plan":
            return json.dumps(mock_plan(_field(prompt, "GOAL")))
        if task == "create_plan":
            return json.dumps(mock_plan(_field(prompt, "GOAL")))
        if task == "evaluate":
            return json.dumps(_mock_evaluation(prompt))
        if task == "resolve_expression":
            return json.dumps({"expression": _mock_expression(prompt)})
        raise AgentError(f"MOCK model received an unknown task: {task or 'missing'}", "invalid_plan")


def _mock_evaluation(prompt: str) -> dict[str, Any]:
    success = _field(prompt, "SUCCESS").lower() == "true"
    output = _field(prompt, "OUTPUT")
    tool = _field(prompt, "TOOL")
    if '"results": []' in output:
        return {
            "verdict": "NEEDS_REFINED_SEARCH",
            "explanation": "MOCK evaluation: the search returned no sources, so the query should be refined.",
            "missing_evidence": ["web sources"],
        }
    if not success:
        return {
            "verdict": "FAILED",
            "explanation": "MOCK evaluation: the tool did not return usable evidence.",
            "missing_evidence": ["usable tool evidence"],
        }
    if tool == "calculator":
        return {
            "verdict": "SUFFICIENT",
            "explanation": "MOCK evaluation: the calculator returned a sourced numeric result.",
            "missing_evidence": [],
        }
    if tool == "web_search":
        return {
            "verdict": "SUFFICIENT",
            "explanation": "MOCK evaluation: the search returned labelled simulated sources.",
            "missing_evidence": [],
        }
    return {
        "verdict": "FAILED",
        "explanation": "MOCK evaluation: the tool output could not be judged.",
        "missing_evidence": ["recognizable tool output"],
    }


def _mock_expression(prompt: str) -> str:
    numbers = _numbers(_field(prompt, "ALLOWED_NUMBERS"))
    objective = (_field(prompt, "OBJECTIVE") + " " + _field(prompt, "GOAL")).lower()
    if len(numbers) < 2:
        raise AgentError("No sourced numbers are available for this calculation.", "invalid_arguments")
    if "percent" in objective:
        return f"pct_change({numbers[0]}, {numbers[1]})"
    if "average" in objective or "mean" in objective:
        return "mean(" + ", ".join(numbers[:8]) + ")"
    return "sum(" + ", ".join(numbers[:8]) + ")"


class ScriptedModelClient:
    """Returns queued JSON strings, or raises queued exceptions. Used by tests."""

    def __init__(self, responses: list[str | Exception]) -> None:
        self._responses = list(responses)
        self.model_name = "scripted-mock (SIMULATED)"
        self.prompts: list[str] = []

    def generate_json(self, prompt: str, schema: dict[str, Any] | None = None) -> str:
        del schema
        self.prompts.append(prompt)
        if not self._responses:
            raise AgentError("Scripted model has no remaining responses.", "api_error")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class MockTavilyClient:
    """Search stand-in. Snippets are generic and every row is marked simulated."""

    def __init__(self, *, empty: bool = False, fail_with: AgentError | None = None) -> None:
        self.empty = empty
        self.fail_with = fail_with
        self.calls: list[str] = []

    def search(self, query: str, max_results: int = 5) -> dict:
        self.calls.append(query)
        if self.fail_with is not None:
            raise self.fail_with
        if self.empty or "NO_RESULTS" in query:
            return {"query": query, "results": [], "simulated": True}
        slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")[:48] or "topic"
        results = []
        for index in range(1, min(max_results, 3) + 1):
            results.append(
                {
                    "title": f"[MOCK] Simulated source {index} for the query",
                    "url": f"https://mock.invalid/simulated/{slug}-{index}",
                    "snippet": (
                        "SIMULATED snippet only. This is not a live web page. "
                        f"The query was: {query}"
                    ),
                    "score": round(0.9 - (index * 0.1), 2),
                }
            )
        return {"query": query, "results": results, "simulated": True}
