"""Shared settings for tests. API keys are never required."""

from utils.config import Settings, load_settings


def make_settings(**overrides) -> Settings:
    """Mock-mode settings unless a test explicitly overrides them."""
    settings = load_settings(force_mock=True)
    if overrides:
        settings = settings.model_copy(update=overrides)
    return settings
