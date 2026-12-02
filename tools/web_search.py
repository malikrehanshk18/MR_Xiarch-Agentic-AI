"""Web search tool. Live mode uses Tavily. Mock mode uses the labelled stand-in."""

from __future__ import annotations

from tools.context import ToolContext
from tools.failure_injection import FailureInjector


class WebSearchTool:
    """Run one search and return titles, URLs, snippets, and scores."""

    name = "web_search"
    description = "Search the public web. Returns titles, URLs, snippets, and relevance scores."
    argument_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "max_results": {"type": "integer"},
        },
        "required": ["query"],
    }

    def __init__(self, client, injector: FailureInjector | None = None) -> None:
        self.client = client
        self.injector = injector or FailureInjector("none")

    def execute(self, arguments: dict, context: ToolContext | None = None) -> dict:
        del context
        # Injection runs before the client so a simulated timeout is not a real outage.
        self.injector.before_search()
        query = str(arguments["query"]).strip()
        max_results = int(arguments.get("max_results") or 5)
        payload = self.client.search(query, max_results=max_results)
        results = []
        for item in payload.get("results") or []:
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            title = str(item.get("title") or "Untitled").strip()
            snippet = str(item.get("snippet") or "").strip()[:500]
            score = item.get("score")
            results.append(
                {
                    "title": title,
                    "url": url,
                    "snippet": snippet,
                    "score": float(score) if isinstance(score, (int, float)) else None,
                }
            )
        return {
            "query": query,
            "results": results,
            "simulated": bool(payload.get("simulated", False)),
        }
