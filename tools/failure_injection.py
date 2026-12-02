"""Deliberate, labelled failures used to demonstrate recovery."""

from services.errors import AgentError


class FailureInjector:
    """Applies FAILURE_INJECTION without pretending a real network failed."""

    def __init__(self, mode: str = "none") -> None:
        self.mode = mode if mode in {"none", "timeout_first_search"} else "none"
        self.search_attempts = 0

    def before_search(self) -> None:
        self.search_attempts += 1
        if self.mode == "timeout_first_search" and self.search_attempts == 1:
            raise AgentError(
                "SIMULATED timeout on the first web search. "
                "This is failure injection, not a network outage.",
                "timeout",
                simulated=True,
            )
