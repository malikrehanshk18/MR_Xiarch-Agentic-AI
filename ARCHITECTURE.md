# System Architecture

## Autonomous AI Research Agent

The application follows a modular architecture. The Streamlit interface accepts a goal, the planner creates an execution plan, and the orchestrator coordinates tool execution, evaluation, recovery, and report generation.

## Architecture Diagram

```mermaid
flowchart TD
    A[User] --> B[Streamlit UI - app.py]
    B --> C[Configuration and Settings]
    B --> D[Research Orchestrator]

    D --> E[Planner]
    E --> F[Execution Plan]
    F --> G[Tool Executor]

    G --> H[Tool Registry]
    H --> I[Web Search Tool]
    H --> J[Safe Calculator Tool]

    I --> K[Tavily Client]
    J --> L[Safe Expression Evaluator]

    K --> M[Tool Results]
    L --> M

    M --> N[Result Evaluator]
    N --> O{Sufficient?}

    O -->|No| P[Recovery Manager]
    P -->|Retry or Refine| G
    P -->|Stop| Q[Report Generator]

    O -->|Yes| Q
    Q --> R[Markdown / JSON Report]
    R --> B

    S[Gemini Client] --> E
    S --> N
    T[Mock Clients] -.-> E
    T -.-> N
    T -.-> K
```

## Main Components

| Component | Responsibility |
|---|---|
| Streamlit UI | Accepts goals and displays plans, progress, and reports |
| Planner | Converts a natural-language goal into structured steps |
| Orchestrator | Coordinates the overall execution workflow |
| Tool Executor | Validates and executes registered tools |
| Tool Registry | Manages available tools |
| Web Search Tool | Retrieves research results through the search client |
| Calculator Tool | Evaluates safe mathematical expressions |
| Result Evaluator | Determines whether tool output is sufficient |
| Recovery Manager | Handles retries, refinement, and failure limits |
| Report Generator | Produces structured Markdown and JSON reports |
| Mock Clients | Provide clearly labelled simulated responses for testing |

## Execution Sequence

1. The user enters a natural-language goal.
2. The planner generates a structured execution plan.
3. The application displays the plan before executing tools.
4. The orchestrator sends each step to the tool executor.
5. The executor invokes a registered tool.
6. The evaluator checks the returned result.
7. If a recoverable failure occurs, the recovery manager decides whether to retry or refine.
8. The report generator prepares the final structured report.
9. The Streamlit interface displays the result and execution history.

## Safety and Reliability

- Tool execution is restricted to registered tools.
- The calculator uses an allowlisted expression evaluator rather than arbitrary Python execution.
- Execution has configured step, retry, and timeout limits.
- Failure injection supports controlled recovery testing.
- Mock outputs are labelled to prevent confusion with live evidence.
- API credentials are kept in local environment configuration.