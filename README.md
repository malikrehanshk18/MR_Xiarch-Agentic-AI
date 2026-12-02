# Autonomous AI Research Agent

An assessment prototype that accepts a natural-language research or calculation goal, creates an execution plan, displays the plan before running tools, and produces a structured report.

## Features

- Natural-language goal input
- Planning before tool execution
- Web search and safe calculator tools
- Tool execution with timeout handling
- Retry and recovery mechanism
- Structured Markdown and JSON reports
- Mock mode for testing without API credentials
- Execution logs and recovery history

## Technology Stack

- Python 3.13
- Streamlit
- Google Gemini API
- Tavily Search API
- Pydantic
- Pytest

## Project Structure

```text
MR_Xiarch_AgenticAI/
├── agent/
├── models/
├── services/
├── tests/
├── tools/
├── utils/
├── .streamlit/
├── app.py
├── requirements.txt
├── pytest.ini
├── .env.example
└── README.md
```

## Setup

### 1. Open the project folder

```powershell
cd D:\MR_Xiarch_AgenticAI
```

### 2. Create and activate a virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```powershell
pip install -r requirements.txt
```

### 4. Configure environment variables

Use `.env.example` as a reference and configure the required API credentials in your local `.env` file.

Never commit `.env` or share API keys publicly.

Without credentials, the application can run in mock mode.

## Run the Application

```powershell
python -m streamlit run app.py
```

Open the local URL displayed by Streamlit, usually:

`http://localhost:8501`

## Run Tests

```powershell
python -m pytest -v
```

The current automated test suite contains 21 tests, all of which passed during development.

## Example Goals

**Research goal**

Research community solar project models.

**Calculation goal**

Calculate the percentage increase from 80 to 120.

## Failure Recovery Demonstration

The application supports a configurable failure injection:

`timeout_first_search`

This deliberately simulates a timeout on the first web search. The recovery manager records the failure and retries the operation.

This is a controlled simulation, not a real network outage.

## Execution Modes

**MOCK mode:** Uses mock model and search clients. Simulated results are explicitly labelled `MOCK` or `SIMULATED`.

**LIVE mode:** Uses configured external API clients when the required credentials are available.

Mock output must not be treated as live research or real citations.

## Limitations

- This is an assessment prototype, not a production autonomous agent.
- Planning and execution are bounded by configured step and retry limits.
- The calculator accepts only allowlisted expressions.
- Mock search results are simulated and are not real sources.
- Live research depends on external API availability and credentials.

## Assessment Demonstrations

The following application runs were executed in mock mode:

1. Research goal using the web search tool.
2. Simulated first-search timeout followed by successful retry.
3. Percentage calculation using the calculator tool, returning `50.0`.

These demonstrations are execution records, not live research evidence.