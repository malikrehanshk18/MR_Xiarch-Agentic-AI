"""Streamlit UI for the autonomous research agent."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

from agent.factory import build_orchestrator
from agent.reporter import render_json, render_markdown
from utils.config import load_settings
from utils.logger import ExecutionLogger

st.set_page_config(page_title="AUTONOMOUS AI RESEARCH AGENT", layout="wide")
st.markdown(
    """
    <style>
    .block-container {padding-top: 1.4rem; max-width: 1100px;}
    </style>
    """,
    unsafe_allow_html=True,
)

EXAMPLES = [
    "Research current applications of agentic AI in cybersecurity and summarize important use cases with reliable sources.",
    "Compare three widely used Python AI agent frameworks, their capabilities, strengths, and limitations.",
    "Research current industry applications of autonomous AI agents and identify five important use cases.",
    "Compute the percentage change from 80 to 120 and the mean of 10, 20, and 30.",
]


def _status_label(ready: bool) -> str:
    return "Configured" if ready else "Not configured"


def _render_plan(plan) -> None:
    st.subheader("Execution plan")
    st.write(plan.summary)
    if plan.needs_clarification:
        st.warning(plan.clarification_question)
        return
    for step in plan.steps:
        st.markdown(f"**{step.step_id} · {step.tool_name}**")
        st.write(step.objective)
        st.caption(f"Arguments: `{step.arguments}`")
        st.caption(f"Expected: {step.expected_result}")


def _render_result(state) -> None:
    if state.plan is not None:
        _render_plan(state.plan)
    if state.clarification_question and state.stop_reason == "clarification_needed":
        st.info(state.clarification_question)
    st.subheader("Step progress")
    if state.step_statuses:
        for step_id, status in state.step_statuses.items():
            st.write(f"{step_id}: {status.value}")
    else:
        st.write("No steps ran.")
    st.subheader("Tool activity")
    if state.tool_calls:
        for call, result in zip(state.tool_calls, state.tool_results):
            label = "success" if result.success else f"failed ({result.error_type})"
            simulated = " · SIMULATED" if result.simulated else ""
            st.write(f"{call.tool_name} — {label}{simulated}")
            st.caption(str(call.arguments))
            if result.error:
                st.error(result.error)
    else:
        st.write("No tool has run yet." if state.plan else "Tools were not called.")
    st.subheader("Decision summaries")
    if state.evaluations:
        for item in state.evaluations:
            st.write(f"{item.step_id} · {item.verdict.value}: {item.explanation}")
    else:
        st.write("No decisions yet.")
    st.subheader("Findings")
    if state.findings:
        for finding in state.findings:
            tag = "SIMULATED" if finding.simulated else "Retrieved"
            st.write(f"{tag}: {finding.statement}")
    else:
        st.write("No findings.")
    st.subheader("Sources")
    if state.sources:
        for source in state.sources:
            tag = "SIMULATED" if source.simulated else "Retrieved"
            st.markdown(f"- {tag}: [{source.title}]({source.url})")
            st.caption(source.snippet)
    else:
        st.write("No sources.")
    st.subheader("Calculations")
    if state.calculations:
        for item in state.calculations:
            st.write(f"`{item.expression}` = {item.value}")
            st.caption(item.explanation)
    else:
        st.write("No calculations.")
    st.subheader("Recovery events")
    if state.recovery_events:
        for event in state.recovery_events:
            tag = "SIMULATED" if event.simulated else "Observed"
            st.write(f"{tag} · {event.error_type} · {event.action}: {event.detail}")
    else:
        st.write("No recovery events.")
    st.subheader("Final conclusion")
    st.write(state.final_conclusion or "The run has not finished.")
    if state.report is not None:
        markdown = render_markdown(state.report)
        payload = render_json(state.report)
        st.subheader("Markdown report")
        st.markdown(markdown)
        st.download_button(
            "Download JSON report",
            data=payload,
            file_name=f"{state.execution_id}.json",
            mime="application/json",
        )
        st.download_button(
            "Download Markdown report",
            data=markdown,
            file_name=f"{state.execution_id}.md",
            mime="text/markdown",
        )
    st.subheader("Execution logs")
    log_text = ExecutionLogger(state.execution_id).read_text()
    st.code(log_text or "\n".join(state.trace.entries) or "No log lines.")
    if state.errors:
        st.subheader("Errors")
        for error in state.errors:
            st.write(error)


def main() -> None:
    st.title("AUTONOMOUS AI RESEARCH AGENT")
    st.write(
        "Give the agent a research or calculation goal. It writes a plan, shows that plan, "
        "and only then searches or calculates. This is an assessment prototype, not a production system."
    )
    with st.sidebar:
        st.header("Run settings")
        force_mock = st.checkbox("Force mock mode", value=False)
        injection = st.selectbox(
            "Failure injection",
            options=["none", "timeout_first_search"],
            help="timeout_first_search simulates a timeout on the first search, then retries.",
        )
        draft = load_settings(force_mock=force_mock, failure_injection=injection)
        mode = draft.execution_mode
        if mode == "MOCK":
            st.warning("Execution mode: MOCK")
        else:
            st.success("Execution mode: LIVE")
        st.write(f"Gemini: {_status_label(draft.gemini_configured)}")
        st.write(f"Tavily: {_status_label(draft.tavily_configured)}")
        st.caption(f"Model setting: {draft.gemini_model}")
        st.caption(f"Fallback: {draft.gemini_fallback_model}")
        st.caption(f"Max steps {draft.max_steps} · Max retries {draft.max_retries}")
        if mode == "MOCK":
            st.caption("Mock search rows and model text are labelled MOCK or SIMULATED.")

    if "goal_text" not in st.session_state:
        st.session_state.goal_text = ""
    example = st.selectbox("Example goals", options=["(write your own)"] + EXAMPLES)
    if example != "(write your own)" and st.button("Use this example"):
        st.session_state.goal_text = example
    goal = st.text_area("Research goal", key="goal_text", height=120)
    if st.button("Run Agent", type="primary"):
        settings = load_settings(force_mock=force_mock, failure_injection=injection)
        orchestrator = build_orchestrator(settings)
        plan_box = st.empty()
        progress = st.status("Planning. Tools have not started.", expanded=True)
        last = None
        shown_plan = False
        try:
            for snapshot in orchestrator.run(goal):
                last = snapshot
                if snapshot.plan is not None and not shown_plan:
                    with plan_box.container():
                        st.info("Plan ready. Tool execution starts after this plan is shown.")
                        _render_plan(snapshot.plan)
                    shown_plan = True
                    progress.write("Plan displayed. Starting tools.")
                elif snapshot.trace.entries:
                    progress.write(snapshot.trace.entries[-1])
        except Exception as exc:  # noqa: BLE001
            progress.update(label="Run failed", state="error")
            st.error(f"The run stopped with an unexpected error: {exc}")
            return
        progress.update(label="Run finished", state="complete")
        st.session_state.last_state = last.model_dump(mode="json") if last else None
        st.session_state.last_object = last
    last = st.session_state.get("last_object")
    if last is not None:
        st.divider()
        mode = last.execution_mode.value
        st.write(f"Showing saved run `{last.execution_id}` in **{mode}** mode.")
        _render_result(last)


if __name__ == "__main__":
    main()
else:
    main()
