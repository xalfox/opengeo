"""OpenRouter chat client for research LLM tasks (not run ingestion)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from aeo.settings import get_settings

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_S = 60.0
MAX_RETRIES = 1


class OpenRouterError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class OpenRouterClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else settings.openrouter_api_key).strip()
        self.base_url = (base_url or settings.openrouter_base_url or "https://openrouter.ai/api/v1").rstrip(
            "/"
        )
        self.timeout_s = timeout_s

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://opengeo.example",
            "X-Title": "OpenGEO Research",
        }

    async def chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 800,
        prefer_cheap: bool = True,
    ) -> str:
        """Return assistant text. Tries cheap model first when prefer_cheap=True."""
        text, _usage = await self.chat_completion_usage(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            prefer_cheap=prefer_cheap,
        )
        return text

    async def chat_completion_usage(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 800,
        prefer_cheap: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        """Return assistant text and the provider usage object."""
        if not self.api_key:
            raise OpenRouterError("OPENROUTER_API_KEY is not configured")

        settings = get_settings()
        primary = model or (
            settings.openrouter_model_cheap if prefer_cheap else settings.openrouter_model_default
        )
        fallback = settings.openrouter_model_default
        models = [primary]
        if prefer_cheap and fallback and fallback != primary:
            models.append(fallback)

        last_exc: Exception | None = None
        for model_name in models:
            try:
                return await self._complete_once(
                    messages,
                    model=model_name,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            except OpenRouterError as exc:
                last_exc = exc
                logger.warning("OpenRouter model %s failed: %s", model_name, exc)
                continue
        raise OpenRouterError(str(last_exc or "OpenRouter completion failed"))

    async def _complete_once(
        self,
        messages: list[dict[str, str]],
        *,
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> tuple[str, dict[str, Any]]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        url = f"{self.base_url}/chat/completions"
        from aeo.ssrf import fetch_public_url_async

        last_exc: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = await fetch_public_url_async(
                    url,
                    method="POST",
                    timeout=self.timeout_s,
                    headers=self._headers(),
                    json=payload,
                )
                if resp.status_code >= 400:
                    detail = resp.text[:400]
                    raise OpenRouterError(
                        f"HTTP {resp.status_code}: {detail}",
                        status_code=resp.status_code,
                    )
                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    raise OpenRouterError("Empty choices in OpenRouter response")
                message = choices[0].get("message") or {}
                content = message.get("content")
                if isinstance(content, list):
                    # Some models return content parts
                    parts = [
                        p.get("text", "") if isinstance(p, dict) else str(p) for p in content
                    ]
                    content = "".join(parts)
                text = (content or "").strip()
                if not text:
                    raise OpenRouterError("Empty content in OpenRouter response")
                usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
                return text, usage
            except OpenRouterError:
                raise
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(1.0)
                    continue
                raise OpenRouterError(f"Request failed: {exc}") from exc
        raise OpenRouterError(str(last_exc or "OpenRouter request failed"))


async def cheap_json_completion(system: str, user: str, *, max_tokens: int = 800) -> str:
    """Convenience: cheap model, system+user messages."""
    client = OpenRouterClient()
    return await client.chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        prefer_cheap=True,
        max_tokens=max_tokens,
    )
