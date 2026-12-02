
"""Turn a natural-language goal into a validated plan before any tool runs."""

from __future__ import annotations

import json
import re

from pydantic import ValidationError

from models.schemas import AgentPlan
from services.errors import AgentError


PLAN_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "goal": {"type": "string"},
        "summary": {"type": "string"},
        "needs_clarification": {"type": "boolean"},
        "clarification_question": {"type": ["string", "null"]},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "step_id": {"type": "string"},
                    "objective": {"type": "string"},
                    "tool_name": {
                        "type": "string",
                        "enum": ["web_search", "calculator"],
                    },
                    "arguments": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string"},
                            "max_results": {"type": "integer"},
                            "expression": {"type": "string"},
                            "explanation": {"type": "string"},
                        },
                    },
                    "expected_result": {"type": "string"},
                },
                "required": [
                    "step_id",
                    "objective",
                    "tool_name",
                    "arguments",
                    "expected_result",
                ],
            },
        },
    },
    "required": [
        "goal",
        "summary",
        "needs_clarification",
        "steps",
    ],
}


EXPRESSION_SCHEMA: dict = {
    "type": "object",
    "properties": {"expression": {"type": "string"}},
    "required": ["expression"],
}


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def build_plan_prompt(goal: str) -> str:
    """Create a structured planning prompt for the LLM."""

    return f"""TASK: create_plan
GOAL: {_one_line(goal)}

You are an autonomous research agent planner.

Available tools:

1. web_search
   Required arguments:
   - query: a non-empty search query string
   - max_results: an integer between 1 and 10

   Example:
   {{
     "tool_name": "web_search",
     "arguments": {{
       "query": "AI agent applications in software development",
       "max_results": 5
     }}
   }}

2. calculator
   Required arguments:
   - expression: a non-empty mathematical expression
   - explanation: a short explanation

   Example:
   {{
     "tool_name": "calculator",
     "arguments": {{
       "expression": "120 - 80",
       "explanation": "Calculate the difference"
     }}
   }}

IMPORTANT VALIDATION RULES:
- Every web_search step MUST contain arguments.query.
- Every web_search query MUST be a non-empty string.
- Every calculator step MUST contain arguments.expression.
- Never return empty arguments for a tool.
- Do not put tool arguments outside the arguments object.
- Do not invent search results, numbers, or URLs.
- Use web_search for research and information gathering.
- Use calculator only when a mathematical operation is required.
- Create a logical sequence of steps for the user's goal.
- If clarification is genuinely necessary, set needs_clarification to true,
  provide one clarification_question, and return an empty steps list.

Return valid JSON only with these keys:
goal, summary, needs_clarification, clarification_question, steps.

Each step must contain:
step_id, objective, tool_name, arguments, expected_result.

Do not include hidden reasoning.
"""


def build_repair_prompt(goal: str, invalid_output: str, error: str) -> str:
    """Ask the LLM to correct a plan using the validation error."""

    clipped = invalid_output[:3000]

    return f"""TASK: repair_plan

GOAL: {_one_line(goal)}

VALIDATION ERROR:
{_one_line(error)}

INVALID PLAN:
{_one_line(clipped)}

Correct the plan and return valid JSON only.

STRICT TOOL ARGUMENT REQUIREMENTS:

For web_search:
arguments MUST contain:
- query: non-empty string
- max_results: integer between 1 and 10

For calculator:
arguments MUST contain:
- expression: non-empty string
- explanation: non-empty string

Example of a valid research step:
{{
  "step_id": "step_1",
  "objective": "Find relevant research information",
  "tool_name": "web_search",
  "arguments": {{
    "query": "autonomous AI agents in software development",
    "max_results": 5
  }},
  "expected_result": "Relevant sources and search findings"
}}

Do not return empty arguments.
Do not remove required fields.
Do not invent URLs or search results.
Preserve the user's original goal.

Return the complete corrected JSON plan only.
"""


def build_expression_prompt(
    goal: str,
    objective: str,
    allowed_numbers_text: str,
) -> str:
    return f"""TASK: resolve_expression
GOAL: {_one_line(goal)}
OBJECTIVE: {_one_line(objective)}
ALLOWED_NUMBERS: {allowed_numbers_text}

Return JSON {{"expression": "..."}} using only ALLOWED_NUMBERS
and the calculator operations.
Do not invent numbers.
"""


def _strip_fence(raw: str) -> str:
    text = raw.strip()

    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()

    return text


class Planner:
    """Generate a plan and attempt one LLM-based repair if validation fails."""

    def __init__(self, client) -> None:
        self.client = client

    def create_plan(self, goal: str) -> AgentPlan:
        prompt = build_plan_prompt(goal)
        raw = self.client.generate_json(prompt, PLAN_SCHEMA)

        try:
            return self._parse(raw, goal)

        except ValueError as first_error:
            repaired = self.client.generate_json(
                build_repair_prompt(
                    goal,
                    str(raw),
                    str(first_error),
                ),
                PLAN_SCHEMA,
            )

            try:
                return self._parse(repaired, goal)

            except ValueError as exc:
                raise AgentError(
                    f"Planner output was invalid after repair: {exc}",
                    "invalid_plan",
                ) from exc

    def resolve_expression(
        self,
        goal: str,
        objective: str,
        allowed_text: str,
    ) -> str:
        numbers = " ".join(
            re.findall(r"-?\d+(?:\.\d+)?", allowed_text)
        )

        raw = self.client.generate_json(
            build_expression_prompt(goal, objective, numbers),
            EXPRESSION_SCHEMA,
        )

        try:
            payload = json.loads(_strip_fence(str(raw)))

        except json.JSONDecodeError as exc:
            raise AgentError(
                "Expression resolver returned invalid JSON.",
                "invalid_arguments",
            ) from exc

        expression = str(payload.get("expression") or "").strip()

        if not expression:
            raise AgentError(
                "Expression resolver did not return an expression.",
                "invalid_arguments",
            )

        return expression

    def _parse(self, raw: str, goal: str) -> AgentPlan:
        try:
            payload = json.loads(_strip_fence(str(raw)))

        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Planner JSON could not be parsed: {exc}"
            ) from exc

        if not isinstance(payload, dict):
            raise ValueError("Planner JSON must be an object.")

        payload["goal"] = goal

        try:
            return AgentPlan.model_validate(payload)

        except ValidationError as exc:
            raise ValueError(str(exc)) from exc
