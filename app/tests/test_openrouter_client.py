from __future__ import annotations

import json

import httpx
import pytest

from aeo.openrouter_client import OpenRouterClient, OpenRouterError


@pytest.mark.asyncio
async def test_openrouter_chat_completion_ok(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    from aeo.settings import get_settings

    get_settings.cache_clear()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer sk-test"
        body = json.loads(request.content)
        assert body["model"]
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"chat": "hola", "serp": "kw"}'}}]},
        )

    transport = httpx.MockTransport(handler)

    class FakeClient(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("aeo.openrouter_client.httpx.AsyncClient", FakeClient)
    client = OpenRouterClient(api_key="sk-test")
    text = await client.chat_completion([{"role": "user", "content": "hi"}])
    assert "chat" in text


@pytest.mark.asyncio
async def test_openrouter_falls_back_on_error(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    monkeypatch.setenv("OPENROUTER_MODEL_CHEAP", "cheap/model")
    monkeypatch.setenv("OPENROUTER_MODEL_DEFAULT", "paid/model")
    from aeo.settings import get_settings

    get_settings.cache_clear()
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body["model"])
        if body["model"] == "cheap/model":
            return httpx.Response(429, text="rate limited")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "fallback-ok"}}]},
        )

    transport = httpx.MockTransport(handler)

    class FakeClient(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("aeo.openrouter_client.httpx.AsyncClient", FakeClient)
    client = OpenRouterClient(api_key="sk-test")
    text = await client.chat_completion([{"role": "user", "content": "hi"}], prefer_cheap=True)
    assert text == "fallback-ok"
    assert calls == ["cheap/model", "paid/model"]


@pytest.mark.asyncio
async def test_openrouter_requires_key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    from aeo.settings import get_settings

    get_settings.cache_clear()
    client = OpenRouterClient(api_key="")
    with pytest.raises(OpenRouterError, match="not configured"):
        await client.chat_completion([{"role": "user", "content": "x"}])
