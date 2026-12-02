
"""Judge a tool result against its current step in a multi-step goal."""

from __future__ import annotations

import json
import re

from models.schemas import Evaluation, ExecutionMode, PlanStep, ToolResult, Verdict
from services.errors import AgentError
from services.mock_clients import _content_words

EVAL_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string"},
        "explanation": {"type": "string"},
        "missing_evidence": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "explanation"],
}


def _one_sentence(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return "The evaluator did not explain its decision."
    if "." in cleaned:
        return cleaned.split(".", 1)[0].strip() + "."
    return cleaned


def build_eval_prompt(goal: str, step: PlanStep, result: ToolResult) -> str:
    output = json.dumps(result.output, default=str)[:4000]
    return (
        "TASK: evaluate one tool result in a multi-step autonomous research workflow.\n"
        f"OVERALL GOAL: {re.sub(r'\\s+', ' ', goal).strip()}\n"
        f"CURRENT STEP: {re.sub(r'\\s+', ' ', step.objective).strip()}\n"
        f"TOOL: {result.tool_name}\n"
        f"SUCCESS: {str(result.success).lower()}\n"
        f"OUTPUT: {output}\n"
        "IMPORTANT EVALUATION RULES:\n"
        "1. Evaluate the output against the CURRENT STEP, not the entire overall goal.\n"
        "2. This is a multi-step workflow. Other steps may collect evidence for other parts of the goal.\n"
        "3. For web_search, if the output contains one or more relevant results with titles, URLs, "
        "or useful snippets, mark the step SUFFICIENT as a useful evidence contribution.\n"
        "4. Do not require one search result to answer every part of the overall goal.\n"
        "5. Use NEEDS_REFINED_SEARCH when the search has no useful relevant results or needs a better query.\n"
        "6. Use IRRELEVANT when the results do not relate to the current step.\n"
        "7. Never invent sources, URLs, facts, or evidence.\n"
        "8. For calculator, judge whether the requested calculation was successfully completed.\n"
        "Return JSON with verdict, explanation, and missing_evidence. "
        "verdict must be SUFFICIENT, NEEDS_REFINED_SEARCH, IRRELEVANT, "
        "INSUFFICIENT_EVIDENCE, or FAILED. Keep explanation to one sentence.\n"
    )


class ResultEvaluator:
    """Use the model when evidence exists. Hard failures stay local and conservative."""

    def __init__(self, client, mode: ExecutionMode) -> None:
        self.client = client
        self.mode = mode

    def evaluate(self, goal: str, step: PlanStep, result: ToolResult) -> Evaluation:
        forced = self._forced(step, result)
        if forced is not None:
            return forced
        try:
            raw = self.client.generate_json(build_eval_prompt(goal, step, result), EVAL_SCHEMA)
            return self._from_model(step.step_id, raw, result)
        except (AgentError, ValueError, json.JSONDecodeError) as exc:
            return self._fallback(step, result, str(exc))

    def _forced(self, step: PlanStep, result: ToolResult) -> Evaluation | None:
        if not result.success:
            return self._decision(
                step.step_id,
                Verdict.FAILED,
                "The tool failed, so this step does not count as evidence.",
                [result.error or "tool failure"],
            )

        if result.tool_name == "web_search":
            results = result.output.get("results") or []
            if not results:
                return self._decision(
                    step.step_id,
                    Verdict.NEEDS_REFINED_SEARCH,
                    "The search returned no sources, so the query should be refined.",
                    ["web sources"],
                )

        if result.tool_name == "calculator" and "value" not in result.output:
            return self._decision(
                step.step_id,
                Verdict.FAILED,
                "The calculator did not return a numeric value.",
                ["numeric result"],
            )

        return None

    def _from_model(self, step_id: str, raw: str, result: ToolResult) -> Evaluation:
        text = str(raw).strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?", "", text).strip()
            text = re.sub(r"```$", "", text).strip()

        payload = json.loads(text)
        if not isinstance(payload, dict):
            raise ValueError("Evaluator JSON must be an object.")

        try:
            verdict = Verdict(str(payload.get("verdict", "")).strip().upper())
        except ValueError as exc:
            raise ValueError("Evaluator returned an unknown verdict.") from exc

        results = result.output.get("results") or []
        if verdict == Verdict.SUFFICIENT and result.tool_name == "web_search" and not results:
            verdict = Verdict.NEEDS_REFINED_SEARCH

        missing = payload.get("missing_evidence") or []
        if not isinstance(missing, list):
            missing = [str(missing)]

        return self._decision(
            step_id,
            verdict,
            _one_sentence(str(payload.get("explanation") or "")),
            [str(item) for item in missing],
        )

    def _fallback(self, step: PlanStep, result: ToolResult, error: str) -> Evaluation:
        """Used only when the model call itself fails. Never invents sources."""
        del error

        if result.tool_name == "calculator" and "value" in result.output:
            return self._decision(
                step.step_id,
                Verdict.SUFFICIENT,
                "The evaluator model was unavailable, so a local check accepted the calculator result.",
                [],
            )

        results = result.output.get("results") or []
        words = _content_words(step.objective)
        blob = " ".join(
            f"{item.get('title', '')} {item.get('snippet', '')}" for item in results
        ).lower()

        if results and any(word in blob for word in words):
            return self._decision(
                step.step_id,
                Verdict.SUFFICIENT,
                "The evaluator model was unavailable, so a local keyword check accepted these sources.",
                [],
            )

        return self._decision(
            step.step_id,
            Verdict.INSUFFICIENT_EVIDENCE,
            "The evaluator model was unavailable and the evidence is incomplete.",
            ["model evaluation"],
        )

    def _decision(
        self,
        step_id: str,
        verdict: Verdict,
        explanation: str,
        missing: list[str],
    ) -> Evaluation:
        text = _one_sentence(explanation)

        if self.mode == ExecutionMode.MOCK and "MOCK" not in text and "SIMULATED" not in text:
            text = f"SIMULATED decision. {text}"

        return Evaluation(
            step_id=step_id,
            verdict=verdict,
            explanation=text[:300],
            missing_evidence=missing,
        )
