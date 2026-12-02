"""Live Tavily search client.

Results keep the title, URL, snippet, and score returned by the API.
This client does not invent sources when the API fails or returns nothing.
"""

from __future__ import annotations

from tavily import TavilyClient

from services.errors import AgentError, classify_api_exception
from utils.config import Settings


class TavilySearchClient:
    """Thin wrapper around tavily.TavilyClient.search."""

    def __init__(self, settings: Settings) -> None:
        if not settings.tavily_api_key.strip():
            raise AgentError("Tavily API key is not configured.", "invalid_arguments")
        self._client = TavilyClient(api_key=settings.tavily_api_key)
        self._timeout = float(settings.tool_timeout_seconds)

    def search(self, query: str, max_results: int = 5) -> dict:
        try:
            raw = self._client.search(
                query=query,
                max_results=max_results,
                search_depth="basic",
                include_answer=False,
                timeout=self._timeout,
            )
        except Exception as exc:
            raise AgentError(f"Tavily search failed: {exc}", classify_api_exception(exc)) from exc

        results = []
        for item in raw.get("results") or []:
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            score = item.get("score")
            results.append(
                {
                    "title": str(item.get("title") or "Untitled"),
                    "url": url,
                    "snippet": str(item.get("content") or "").strip(),
                    "score": float(score) if isinstance(score, (int, float)) else None,
                }
            )
        return {"query": query, "results": results, "simulated": False}
