"""Per-execution logs with secret redaction."""

import logging
import re
from pathlib import Path

from utils.config import PROJECT_ROOT

LOG_DIR = PROJECT_ROOT / "logs"

_SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"tvly-[A-Za-z0-9\-_]{8,}"),
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)(\S+)"),
    re.compile(r"(?i)(authorization\s*[=:]\s*bearer\s+)(\S+)"),
]


def redact(text: str, extra_secrets: list[str] | None = None) -> str:
    """Remove API keys and other supplied secrets from a log line."""
    cleaned = text
    for secret in extra_secrets or []:
        if secret and len(secret) >= 6:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2:
            cleaned = pattern.sub(r"\1[REDACTED]", cleaned)
        else:
            cleaned = pattern.sub("[REDACTED]", cleaned)
    return cleaned


class ExecutionLogger:
    """Write one log file per execution id."""

    def __init__(self, execution_id: str, secrets: list[str] | None = None) -> None:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.execution_id = execution_id
        self.secrets = [item for item in (secrets or []) if item]
        self.path = LOG_DIR / f"{execution_id}.log"
        self._logger = logging.getLogger(f"agent.{execution_id}")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        if not self._logger.handlers:
            handler = logging.FileHandler(self.path, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s | %(message)s"))
            self._logger.addHandler(handler)

    def log(self, message: str) -> None:
        self._logger.info(redact(message, self.secrets))
        for handler in self._logger.handlers:
            handler.flush()

    def read_text(self) -> str:
        if not self.path.exists():
            return ""
        return self.path.read_text(encoding="utf-8")
