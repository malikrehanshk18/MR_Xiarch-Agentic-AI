"""Google Gemini client using the official google-genai SDK.

The client asks for JSON, retries a rate limit in a bounded way, and switches
to the configured fallback model only when the primary model is unavailable.
It never substitutes a mock answer for a failed live call.
"""

from __future__ import annotations

import time
from typing import Any

from google import genai
from google.genai import types

from services.errors import AgentError, classify_api_exception
from utils.config import Settings


class GeminiClient:
    """Live Gemini JSON generator."""

    def __init__(self, settings: Settings) -> None:
        if not settings.gemini_api_key.strip():
            raise AgentError("Gemini API key is not configured.", "invalid_arguments")
        self.settings = settings
        self.model_name = settings.gemini_model
        timeout_ms = max(settings.tool_timeout_seconds, 30) * 1000
        self._client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
        self._rate_limit_attempts = 0

    def generate_json(self, prompt: str, schema: dict[str, Any]) -> str:
        """Return a JSON string from the primary model, or the fallback model."""
        models = [self.settings.gemini_model]
        fallback = self.settings.gemini_fallback_model
        if fallback and fallback not in models:
            models.append(fallback)

        last_error: AgentError | None = None
        for index, model in enumerate(models):
            try:
                text = self._generate_with_rate_limit(model, prompt, schema)
            except AgentError as exc:
                last_error = exc
                if exc.error_type == "model_unavailable" and index < len(models) - 1:
                    continue
                raise
            self.model_name = model
            return text
        if last_error is None:
            raise AgentError("Gemini did not return a response.", "api_error")
        raise last_error

    def _generate_with_rate_limit(self, model: str, prompt: str, schema: dict[str, Any]) -> str:
        try:
            return self._call_model(model, prompt, schema)
        except AgentError as exc:
            if exc.error_type != "rate_limit" or self._rate_limit_attempts >= self.settings.max_retries:
                raise
            self._rate_limit_attempts += 1
            time.sleep(1)
            return self._call_model(model, prompt, schema)

    def _call_model(self, model: str, prompt: str, schema: dict[str, Any]) -> str:
        try:
            response = self._request(model, prompt, schema, use_schema=True)
        except AgentError as exc:
            if exc.error_type != "invalid_arguments":
                raise
            response = self._request(model, prompt, schema, use_schema=False)
        text = getattr(response, "text", None)
        if not text or not str(text).strip():
            raise AgentError(f"Gemini model {model} returned an empty response.", "api_error")
        return str(text)

    def _request(self, model: str, prompt: str, schema: dict[str, Any], *, use_schema: bool) -> Any:
        config_kwargs: dict[str, Any] = {
            "temperature": 0.2,
            "response_mime_type": "application/json",
        }
        if use_schema:
            config_kwargs["response_json_schema"] = schema
        try:
            return self._client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(**config_kwargs),
            )
        except Exception as exc:
            error_type = classify_api_exception(exc)
            message = str(exc).lower()
            if use_schema and any(token in message for token in ("schema", "invalid_argument", "invalid argument")):
                error_type = "invalid_arguments"
            raise AgentError(f"Gemini request failed for model {model}: {exc}", error_type) from exc
