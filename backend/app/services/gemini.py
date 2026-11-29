"""Gemini REST client for sentiment classification.

Only the feedback text is sent. Phone numbers, agent names and report ids are not.
Use a key from a Google Cloud project with billing enabled: Google's terms for the
free tier allow it to use submitted content to improve its products.
"""

import httpx

from app.core.config import Settings
from app.services.sentiment import (
    PROMPT_VERSION,
    RESPONSE_SCHEMA,
    SYSTEM_PROMPT,
    build_user_prompt,
)

_BLOCKING_FINISH_REASONS = {
    "SAFETY",
    "PROHIBITED_CONTENT",
    "BLOCKLIST",
    "SPII",
    "IMAGE_SAFETY",
}


class ProviderRetryable(Exception):
    """A temporary problem: busy, rate limited, timed out, or an unusable answer."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class ProviderBlocked(Exception):
    """The provider refused this content on safety grounds. Retrying will not help."""


class ProviderRejected(Exception):
    """The provider rejected this particular request. Retrying will not help."""


class ProviderMisconfigured(Exception):
    """Wrong key, wrong model name or no permission. Affects every job, not one."""


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


class GeminiClassifier:
    def __init__(self, settings: Settings, http: httpx.AsyncClient):
        self._s = settings
        self._http = http

    @property
    def model_label(self) -> str:
        """Stored with each result so every label can be traced to a model and prompt."""
        return f"{self._s.gemini_model}|{PROMPT_VERSION}"

    async def classify(self, description: str) -> str:
        """Return the model's raw JSON text for one piece of feedback."""
        return await self.generate_json(
            system_prompt=SYSTEM_PROMPT,
            user_text=build_user_prompt(description),
            schema=RESPONSE_SCHEMA,
        )

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_text: str,
        schema: dict,
        model: str | None = None,
        max_output_tokens: int = 1024,
    ) -> str:
        """Ask the model for JSON that follows `schema`. Returns the raw JSON text."""
        model_name = model or self._s.gemini_model
        url = f"{self._s.gemini_base_url.rstrip('/')}/models/{model_name}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_text}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "maxOutputTokens": max_output_tokens,
            },
        }
        try:
            response = await self._http.post(
                url,
                json=body,
                headers={"x-goog-api-key": self._s.gemini_api_key},
                timeout=self._s.gemini_timeout_seconds,
            )
        except httpx.HTTPError as exc:
            raise ProviderRetryable(f"network problem ({type(exc).__name__})") from exc

        self._check_status(response)
        return self._extract_text(response.json())

    @staticmethod
    def _check_status(response: httpx.Response) -> None:
        status = response.status_code
        if status == 200:
            return
        if status == 429 or status >= 500 or status == 408:
            raise ProviderRetryable(f"provider returned HTTP {status}", _retry_after(response))
        if status in (401, 403, 404):
            raise ProviderMisconfigured(
                f"provider returned HTTP {status}; check GEMINI_API_KEY and GEMINI_MODEL"
            )
        if status == 400:
            text = response.text.lower()
            if "api key" in text or "api_key_invalid" in text:
                raise ProviderMisconfigured("provider rejected the API key; check GEMINI_API_KEY")
            raise ProviderRejected("provider rejected the request (HTTP 400)")
        raise ProviderRejected(f"provider returned HTTP {status}")

    @staticmethod
    def _extract_text(data: dict) -> str:
        feedback = data.get("promptFeedback") or {}
        if feedback.get("blockReason"):
            raise ProviderBlocked("the provider blocked the input")

        candidates = data.get("candidates") or []
        if not candidates:
            raise ProviderRetryable("the provider returned no answer")
        candidate = candidates[0]

        finish = candidate.get("finishReason")
        if finish in _BLOCKING_FINISH_REASONS:
            raise ProviderBlocked("the provider blocked the answer")
        if finish not in (None, "STOP"):
            raise ProviderRetryable(f"the provider stopped early ({finish})")

        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text.strip():
            raise ProviderRetryable("the provider returned an empty answer")
        return text
