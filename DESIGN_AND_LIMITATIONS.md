# Design and Limitations

## 1. Project Overview

The Autonomous AI Research Agent is a modular prototype designed to accept natural-language research and calculation goals, generate an execution plan, execute suitable tools, handle failures, and produce a structured report.

The main design objective is to make the agent's actions visible and understandable rather than executing tools without showing the user what it intends to do.

## 2. Design Decisions

### Modular Architecture

The application separates planning, execution, evaluation, recovery, and reporting into independent components. This makes the system easier to test, maintain, and extend.

### Plan Before Execution

The planner creates a structured plan from the user's goal. The application displays this plan before any tool executes, allowing the user to inspect the intended actions.

### Tool-Based Execution

The tool registry currently provides two tools:

- Web Search: retrieves research information through the configured search client.
- Calculator: evaluates supported mathematical expressions using a restricted syntax.

### Controlled Recovery

The recovery manager handles recoverable tool failures. It can retry an operation or refine a search, subject to configured limits.

### Safe Calculator

The calculator uses Python's Abstract Syntax Tree (AST) to validate expressions against an allowlist. It does not execute arbitrary user-provided Python code.

### Mock and Live Modes

Mock mode supports development and testing without external API credentials. Simulated model responses and search results are labelled clearly.

Live mode is intended to use configured Gemini and Tavily clients. Live output depends on valid credentials and external service availability.

## 3. Failure Handling

The prototype includes timeout handling, retry limits, invalid argument handling, unsupported tool detection, and controlled failure injection.

During testing, the `timeout_first_search` option deliberately caused the first web search to fail. The recovery manager recorded the timeout, retried the operation, and the second search succeeded in mock mode.

This demonstrates the recovery workflow under a controlled simulated failure. It does not establish that every real-world network failure will recover successfully.

## 4. Testing and Validation

The automated test suite contains 21 tests covering:

- Planning and invalid planner response repair
- Ambiguous and empty goals
- Plan visibility before tool execution
- Tool registration and execution
- Calculator operations and unsafe expression rejection
- Timeout handling
- Retry and recovery behaviour
- Structured report generation
- Mock-mode labelling

The test suite completed successfully with 21 passed tests during development.

## 5. Known Limitations

1. The prototype has a bounded execution plan and does not support unlimited autonomous task execution.
2. Mock search results are simulated and cannot be used as factual research evidence.
3. Live execution requires valid Gemini and Tavily API credentials.
4. External API availability, rate limits, and response quality can affect live runs.
5. The calculator supports only a restricted set of expressions and functions.
6. Recovery is limited by the configured retry count and supported recovery strategies.
7. The prototype has not undergone production-scale load, security, or reliability testing.
8. Human review is necessary before using generated research reports for important decisions.

## 6. Future Improvements

- Add more registered tools with strict input validation.
- Improve source quality checks and citation verification.
- Add persistent execution history and monitoring.
- Expand integration and live API tests.
- Add user approval for sensitive or consequential actions.
- Evaluate reliability with a larger set of real-world goals.

## 7. Conclusion

The project demonstrates a transparent agent workflow with planning, tool execution, evaluation, recovery, and structured reporting. Its modular design and automated tests provide a foundation for further development, while its current limitations make clear that it is an assessment prototype rather than a production-ready autonomous system.