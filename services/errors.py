"""Errors the agent can classify and, when appropriate, recover from."""


class AgentError(Exception):
    """A failure with a stable error type the recovery module understands."""

    def __init__(self, message: str, error_type: str, simulated: bool = False) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.simulated = simulated


def classify_api_exception(exc: Exception) -> str:
    """Map an SDK or network exception to a recovery category."""
    text = f"{type(exc).__name__} {exc}".lower()
    status = str(getattr(exc, "status_code", "") or getattr(exc, "code", ""))
    if "429" in text or status == "429" or "resource_exhausted" in text or "rate limit" in text:
        return "rate_limit"
    if "timeout" in text or "timed out" in text or "deadline" in text:
        return "timeout"
    if "not_found" in text or "not found" in text or "404" in text or "model" in text and "invalid" in text:
        return "model_unavailable"
    if any(token in text for token in ("connection", "network", "unavailable", "dns", "reset")):
        return "network"
    return "api_error"
