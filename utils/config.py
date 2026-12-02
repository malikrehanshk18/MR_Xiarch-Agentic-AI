"""Load settings from the environment without printing secrets."""

from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = PROJECT_ROOT / ".env"
ENV_EXAMPLE_PATH = PROJECT_ROOT / ".env.example"


class Settings(BaseModel):
    """Runtime configuration. API keys stay on this object and are not logged."""

    gemini_api_key: str = ""
    tavily_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_fallback_model: str = "gemini-3.5-flash-lite"
    max_steps: int = Field(default=8, ge=1, le=20)
    max_retries: int = Field(default=2, ge=0, le=5)
    tool_timeout_seconds: int = Field(default=30, ge=1, le=120)
    failure_injection: str = "none"
    force_mock: bool = False

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key.strip())

    @property
    def tavily_configured(self) -> bool:
        return bool(self.tavily_api_key.strip())

    @property
    def live_ready(self) -> bool:
        return self.gemini_configured and self.tavily_configured and not self.force_mock

    @property
    def execution_mode(self) -> str:
        return "LIVE" if self.live_ready else "MOCK"


def ensure_env_file() -> None:
    """Create .env from the example only when .env is missing."""
    if ENV_PATH.exists() or not ENV_EXAMPLE_PATH.exists():
        return
    ENV_PATH.write_text(ENV_EXAMPLE_PATH.read_text(encoding="utf-8"), encoding="utf-8")


def load_settings(*, force_mock: bool | None = None, failure_injection: str | None = None) -> Settings:
    """Read .env and optional overrides from the UI or tests."""
    ensure_env_file()
    load_dotenv(ENV_PATH, override=False)
    import os

    settings = Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        tavily_api_key=os.getenv("TAVILY_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash") or "gemini-3.8-flash",
        gemini_fallback_model=os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
        or "gemini-3.5-flash-lite",
        max_steps=int(os.getenv("MAX_STEPS", "8")),
        max_retries=int(os.getenv("MAX_RETRIES", "2")),
        tool_timeout_seconds=int(os.getenv("TOOL_TIMEOUT_SECONDS", "30")),
        failure_injection=(failure_injection if failure_injection is not None else os.getenv("FAILURE_INJECTION", "none"))
        or "none",
        force_mock=bool(force_mock) if force_mock is not None else False,
    )
    return settings
