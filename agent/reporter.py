
"""Build one report object and render it as Markdown or JSON."""

from __future__ import annotations

import json

from models.schemas import AgentReport, ExecutionState


def _plain(text: str) -> str:
    """Escape HTML-sensitive characters in report text."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _link(url: str, label: str) -> str:
    """Create a safe Markdown link for an HTTP(S) URL."""
    if url.startswith(("https://", "http://")):
        safe = url.replace(" ", "%20").replace(")", "%29")
        return f"[{_plain(label)}]({safe})"

    return _plain(label)


def build_report(state: ExecutionState) -> AgentReport:
    """Assemble the report from execution state without inventing evidence."""

    if state.finished_at is None:
        raise ValueError("Cannot report a run that has no finish time.")

    stop = state.stop_reason or (
        "completed"
        if (state.findings or state.calculations)
        else "insufficient_evidence"
    )

    completed = [
        step_id
        for step_id, status in state.step_statuses.items()
        if status.value == "completed"
    ]

    failed = [
        step_id
        for step_id, status in state.step_statuses.items()
        if status.value in {"failed", "skipped"}
    ]

    tools = list(
        dict.fromkeys(call.tool_name for call in state.tool_calls)
    )

    queries = [
        str(call.arguments.get("query"))
        for call in state.tool_calls
        if call.tool_name == "web_search"
        and call.arguments.get("query")
    ]

    limitations = _limitations(state, stop)
    conclusion = _conclusion(state, stop)

    return AgentReport(
        execution_id=state.execution_id,
        user_goal=state.user_goal,
        execution_mode=state.execution_mode,
        model_used=state.model_identifier,
        generated_plan=state.plan,
        completed_steps=completed,
        failed_steps=failed,
        tools_used=tools,
        search_queries=queries,
        findings=list(state.findings),
        sources=list(state.sources),
        calculations=list(state.calculations),
        recovery_events=list(state.recovery_events),
        limitations=limitations,
        final_conclusion=conclusion,
        stop_reason=stop,
        started_at=state.started_at,
        finished_at=state.finished_at,
    )


def _limitations(state: ExecutionState, stop: str) -> list[str]:
    """Describe actual limitations of the current execution."""

    notes = [
        "This is an assessment prototype with a bounded plan, not a production autonomous system.",
        "The calculator accepts only sourced numbers and an allowlisted expression syntax.",
    ]

    if state.execution_mode.value == "MOCK":
        notes.append(
            "Search results and model decisions in this run are MOCK or SIMULATED. "
            "Their URLs are not real citations."
        )

    if (
        not state.sources
        and state.plan
        and any(step.tool_name == "web_search" for step in state.plan.steps)
    ):
        notes.append(
            "No web sources were available to support a research claim."
        )

    if stop not in {"completed", "clarification_needed"}:
        notes.append(
            f"The run stopped early: {stop.replace('_', ' ')}."
        )

    if any(event.simulated for event in state.recovery_events):
        notes.append(
            "At least one recovery event was a SIMULATED failure injection, "
            "not a live outage."
        )

    if state.sources:
        notes.append(
            "Research findings are based on retrieved search-result snippets. "
            "The agent does not independently verify every source or claim."
        )

    if state.tool_calls and all(
        call.tool_name == "web_search" for call in state.tool_calls
    ):
        notes.append(
            "Only web search was used in this run. Other available tools "
            "were not exercised."
        )

    return notes


def _conclusion(state: ExecutionState, stop: str) -> str:
    """Create a concise conclusion grounded in execution state."""

    if stop == "clarification_needed":
        return (
            state.clarification_question
            or "The goal needs a more specific topic or calculation."
        )

    if stop == "invalid_goal":
        return (
            "No research was run because the goal was empty or too long."
        )

    parts: list[str] = []

    if state.execution_mode.value == "MOCK":
        parts.append(
            "MOCK run: model decisions and web rows are SIMULATED, "
            "so this is not live evidence."
        )

    if state.plan:
        total_steps = len(state.plan.steps)
        completed_count = sum(
            1
            for status in state.step_statuses.values()
            if status.value == "completed"
        )

        parts.append(
            f"The agent completed {completed_count} of "
            f"{total_steps} planned step(s)."
        )

    if state.sources:
        real_sources = sum(
            1 for source in state.sources if not source.simulated
        )
        simulated_sources = len(state.sources) - real_sources

        parts.append(
            f"The agent collected {len(state.sources)} source(s), "
            f"including {real_sources} retrieved source(s) and "
            f"{simulated_sources} simulated source(s)."
        )

    if state.findings:
        parts.append(
            f"It recorded {len(state.findings)} finding(s) "
            "from the available tool results. Review the findings "
            "and source links below for the supporting evidence."
        )

    if state.calculations:
        rendered = "; ".join(
            f"{item.expression} = {item.value}"
            for item in state.calculations
        )
        parts.append(f"Calculations: {rendered}.")

    if state.recovery_events:
        parts.append(
            f"Recovery events recorded: {len(state.recovery_events)}."
        )

    if not state.sources and not state.calculations:
        parts.append(
            "The run finished without source-backed findings "
            "or calculations."
        )

    if stop not in {"completed", "clarification_needed"}:
        parts.append(f"Stop reason: {stop}.")

    return " ".join(parts)[:1200]


def render_markdown(report: AgentReport) -> str:
    """Render the same report object used by the JSON output."""

    mode = report.execution_mode.value

    lines = [
        f"# Autonomous AI Research Agent report ({mode})",
        "",
        f"- Execution ID: `{report.execution_id}`",
        f"- Goal: {_plain(report.user_goal)}",
        f"- Mode: **{mode}**",
        f"- Model: `{_plain(report.model_used)}`",
        f"- Stop reason: `{report.stop_reason}`",
        "",
        "## Plan",
    ]

    if report.generated_plan is None:
        lines.append("No plan was produced.")
    else:
        lines.append(_plain(report.generated_plan.summary))

        if report.generated_plan.needs_clarification:
            lines.extend(
                [
                    "",
                    "Clarification: "
                    + _plain(
                        report.generated_plan.clarification_question or ""
                    ),
                ]
            )

        for step in report.generated_plan.steps:
            lines.append(
                f"- `{step.step_id}` {step.tool_name}: "
                f"{_plain(step.objective)} "
                f"args `{json.dumps(step.arguments, default=str)}`"
            )

    lines.extend(
        [
            "",
            "## Execution summary",
            f"- Completed steps: {len(report.completed_steps)}",
            f"- Failed or skipped steps: {len(report.failed_steps)}",
            f"- Tools used: {', '.join(report.tools_used) or 'none'}",
            f"- Findings collected: {len(report.findings)}",
            f"- Sources collected: {len(report.sources)}",
        ]
    )

    lines.extend(["", "## Completed steps"])
    lines.extend(
        f"- `{step_id}`"
        for step_id in report.completed_steps
    ) if report.completed_steps else lines.append("- none")

    lines.extend(["", "## Failed or skipped steps"])
    lines.extend(
        f"- `{step_id}`"
        for step_id in report.failed_steps
    ) if report.failed_steps else lines.append("- none")

    lines.extend(["", "## Search queries"])

    if report.search_queries:
        lines.extend(
            f"- `{_plain(query)}`"
            for query in report.search_queries
        )
    else:
        lines.append("- none")

    lines.extend(["", "## Findings"])

    if report.findings:
        for index, finding in enumerate(report.findings, start=1):
            label = (
                "SIMULATED"
                if finding.simulated
                else "retrieved evidence"
            )

            lines.append(
                f"{index}. **({label})** {_plain(finding.statement)}"
            )

            if finding.source_urls:
                links = [
                    _link(url, url)
                    for url in finding.source_urls
                ]
                lines.append(
                    "   Supporting source(s): " + ", ".join(links)
                )
    else:
        lines.append("- No findings were recorded.")

    lines.extend(["", "## Sources"])

    if report.sources:
        for index, source in enumerate(report.sources, start=1):
            tag = (
                "SIMULATED"
                if source.simulated
                else "retrieved"
            )

            lines.append(
                f"{index}. **({tag})** "
                f"{_link(source.url, source.title)}"
            )

            if source.snippet:
                lines.append(
                    f"   {_plain(source.snippet)}"
                )
    else:
        lines.append("- No sources were collected.")

    lines.extend(["", "## Calculations"])

    if report.calculations:
        for item in report.calculations:
            lines.append(
                f"- `{item.expression}` = {item.value}. "
                f"{_plain(item.explanation)}"
            )
    else:
        lines.append("- No calculations were performed.")

    lines.extend(["", "## Recovery"])

    if report.recovery_events:
        for event in report.recovery_events:
            tag = (
                "SIMULATED"
                if event.simulated
                else "observed"
            )

            lines.append(
                f"- ({tag}) {event.error_type}: "
                f"{_plain(event.detail)} "
                f"Action: {event.action}."
            )
    else:
        lines.append("- No recovery events were recorded.")

    lines.extend(["", "## Limitations"])
    lines.extend(
        f"- {_plain(item)}"
        for item in report.limitations
    )

    lines.extend(
        [
            "",
            "## Conclusion",
            _plain(report.final_conclusion),
            "",
        ]
    )

    return "\n".join(lines)


def render_json(report: AgentReport) -> str:
    """Render the report as structured JSON."""

    return json.dumps(
        report.model_dump(mode="json"),
        indent=2,
    )
