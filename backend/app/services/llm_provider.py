"""Isolated LLM provider abstraction with Google Gemini REST client."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

from fastapi import status
import httpx

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


@dataclass(frozen=True)
class LLMMessage:
    """Normalized message passed to an LLM provider."""

    role: Literal["user", "model"]
    text: str


@dataclass(frozen=True)
class LLMResponse:
    """Normalized completion payload returned by an LLM provider."""

    text: str
    model: str
    finish_reason: str | None = None


class LLMProviderError(AppError):
    """Base error raised when an LLM provider cannot fulfill a request."""


class LLMNotConfiguredError(LLMProviderError):
    """Raised when AI assistant is disabled or missing API credentials."""

    def __init__(self, message: str, code: str = "AI_PROVIDER_NOT_CONFIGURED") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code=code,
        )


class LLMTimeoutError(LLMProviderError):
    """Raised when the upstream AI provider times out."""

    def __init__(self, message: str = "AI provider timed out while generating a response.") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            code="AI_PROVIDER_TIMEOUT",
        )


class LLMRateLimitError(LLMProviderError):
    """Raised when the upstream AI provider returns HTTP 429."""

    def __init__(
        self, message: str = "AI provider rate limit reached. Please wait a moment and retry."
    ) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="AI_PROVIDER_RATE_LIMITED",
        )


class LLMUpstreamError(LLMProviderError):
    """Raised on upstream AI provider failures without leaking credentials."""

    def __init__(
        self, message: str = "AI provider is temporarily unavailable. Please try again later."
    ) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="AI_PROVIDER_UNAVAILABLE",
        )


class BaseLLMProvider(ABC):
    """Replaceable abstraction for generative explanation providers."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Configured model identifier."""

    @property
    @abstractmethod
    def is_enabled(self) -> bool:
        """Whether the assistant feature flag is enabled."""

    @property
    @abstractmethod
    def is_configured(self) -> bool:
        """Whether provider credentials are present."""

    @abstractmethod
    def generate_reply(
        self,
        system_instruction: str,
        messages: list[LLMMessage],
    ) -> LLMResponse:
        """Generate a grounded completion from system instruction and conversation turns."""


class GeminiHTTPProvider(BaseLLMProvider):
    """Google Gemini Developer API provider using a pooled httpx.Client.

    Uses `x-goog-api-key` header (never URL query parameters) and strict timeouts.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._client: httpx.Client | None = None

    @property
    def model_name(self) -> str:
        raw = (self._settings.gemini_model or "gemini-2.5-flash").strip()
        return raw.removeprefix("models/")

    @property
    def is_enabled(self) -> bool:
        return bool(self._settings.ai_assistant_enabled)

    @property
    def is_configured(self) -> bool:
        return bool(self._settings.gemini_api_key and self._settings.gemini_api_key.strip())

    def _get_client(self) -> httpx.Client:
        if self._client is None or self._client.is_closed:
            timeout_s = max(1.0, float(self._settings.ai_assistant_timeout_seconds))
            self._client = httpx.Client(
                timeout=httpx.Timeout(timeout_s, connect=min(5.0, timeout_s)),
            )
        return self._client

    def generate_reply(
        self,
        system_instruction: str,
        messages: list[LLMMessage],
    ) -> LLMResponse:
        if not self.is_enabled:
            raise LLMNotConfiguredError(
                "MediSync Intelligence Assistant is currently disabled by server configuration.",
                code="AI_ASSISTANT_DISABLED",
            )
        if not self.is_configured:
            raise LLMNotConfiguredError(
                "Google Gemini API key is not configured on the backend. "
                "Set GEMINI_API_KEY in the server environment to enable AI explanations.",
                code="AI_PROVIDER_NOT_CONFIGURED",
            )

        url = f"{GEMINI_API_BASE}/{self.model_name}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": [
                {"role": m.role, "parts": [{"text": m.text}]}
                for m in messages
            ],
            "generationConfig": {
                "temperature": 0.15,
                "maxOutputTokens": 900,
            },
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._settings.gemini_api_key.strip(),
        }

        try:
            response = self._get_client().post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError() from exc
        except httpx.RequestError as exc:
            raise LLMUpstreamError(
                "Unable to reach Google Gemini service. Check backend network connectivity."
            ) from exc

        if response.status_code == 429:
            raise LLMRateLimitError()
        if response.status_code in (401, 403):
            raise LLMUpstreamError(
                "Google Gemini authentication was rejected. Check GEMINI_API_KEY configuration."
            )
        if response.status_code >= 400:
            raise LLMUpstreamError(
                f"Google Gemini returned an upstream error (HTTP {response.status_code})."
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise LLMUpstreamError("Google Gemini returned an invalid JSON payload.") from exc

        candidates = data.get("candidates") or []
        if not candidates:
            raise LLMUpstreamError("Google Gemini returned no response candidates.")

        first = candidates[0]
        parts = (first.get("content") or {}).get("parts") or []
        text = "".join(
            part.get("text", "") for part in parts if isinstance(part, dict)
        ).strip()
        if not text:
            raise LLMUpstreamError("Google Gemini returned an empty response.")

        return LLMResponse(
            text=text,
            model=self.model_name,
            finish_reason=first.get("finishReason"),
        )


_provider_singleton: GeminiHTTPProvider | None = None
_provider_key_signature: tuple | None = None


def get_llm_provider() -> BaseLLMProvider:
    """Return a reusable configured LLM provider instance (refreshed if Settings change)."""
    global _provider_singleton, _provider_key_signature
    settings = get_settings()
    sig = (
        settings.ai_assistant_enabled,
        settings.gemini_model,
        settings.gemini_api_key,
        settings.ai_assistant_timeout_seconds,
    )
    if _provider_singleton is None or _provider_key_signature != sig:
        _provider_singleton = GeminiHTTPProvider(settings=settings)
        _provider_key_signature = sig
    return _provider_singleton
