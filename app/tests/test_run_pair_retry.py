from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from aeo.settings import clear_settings_cache


def _init(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "pair_retry.db"))
    monkeypatch.setenv("RUN_AUTO_RETRY_MAX", "1")
    monkeypatch.setenv("RUN_AUTO_RETRY_PAUSE_S", "0")
    monkeypatch.setenv("LLM_CONCURRENCY", "2")
    monkeypatch.setenv("SERP_CONCURRENCY", "1")
    clear_settings_cache()
    from aeo.db import init_db

    init_db()


@pytest.mark.asyncio
async def test_llm_retry_only_missing_engine_pairs(tmp_path, monkeypatch):
    """If perplexity+gemini already exist on root, retry must only call chat_gpt."""
    _init(tmp_path, monkeypatch)

    from aeo.db import (
        db_session,
        finish_run,
        insert_run,
        upsert_llm_response,
        upsert_prompt,
    )
    from aeo.run import run_pipeline

    with db_session() as conn:
        upsert_prompt(conn, prompt_id="p1", cluster="backend", text="query one", ptype="chat")
        insert_run(
            conn,
            "llm-root",
            1,
            mode="llm",
            n_llm_planned=3,
            planned_prompt_ids=["p1"],
            scope="all",
        )
        for engine, model in (("chatgpt", "gpt-4.1"), ("perplexity", "sonar"), ("gemini", "gemini-2.5-flash")):
            if engine == "chatgpt":
                continue  # simulate ChatGPT missing on root
            upsert_llm_response(
                conn,
                {
                    "run_id": "llm-root",
                    "prompt_id": "p1",
                    "cluster": "backend",
                    "engine": engine,
                    "model": model,
                    "prompt": "query one",
                    "snapshot_date": "2026-10-19",
                    "response_text": "ok",
                    "sources": [],
                    "brand_mentioned": 0,
                    "brand_cited": 0,
                    "mention_signal": "none",
                    "competitors": [],
                },
            )
        finish_run(conn, "llm-root", status="partial", n_llm_calls=2)

    called: list[str] = []

    async def fake_llm_response(engine, tasks):
        called.append(engine)
        return {
            "status_code": 20000,
            "tasks": [
                {
                    "id": "t1",
                    "status_code": 20000,
                    "result": [
                        {
                            "model_name": "gpt-4.1",
                            "items": [{"sections": [{"type": "text", "text": "hola"}]}],
                        }
                    ],
                }
            ],
        }

    with (
        patch("aeo.run.DataForSEOClient.ping", new_callable=AsyncMock, return_value={}),
        patch("aeo.run.DataForSEOClient.get_balance_usd", new_callable=AsyncMock, return_value=100.0),
        patch("aeo.run.DataForSEOClient.get_llm_models", new_callable=AsyncMock, return_value=["gpt-4.1", "sonar", "gemini-2.5-flash"]),
        patch("aeo.run.DataForSEOClient.llm_response", new_callable=AsyncMock, side_effect=fake_llm_response),
        patch("aeo.run.DataForSEOClient.aclose", new_callable=AsyncMock),
        patch("aeo.run.check_budget", return_value=0.1),
        patch("aeo.run._ensure_llm_models_available", new_callable=AsyncMock),
    ):
        # resolve_llm_model for gemini/chat needs models list matching; patch covers preflight
        await run_pipeline(
            mode="llm",
            prompt_ids=["p1"],
            source_run_id="llm-root",
            force=True,
            actor="test",
            origin="test",
        )

    assert called == ["chat_gpt"], f"expected only chat_gpt, got {called}"


@pytest.mark.asyncio
async def test_permanent_40501_skipped_on_auto_retry(tmp_path, monkeypatch):
    _init(tmp_path, monkeypatch)
    monkeypatch.setenv("RUN_AUTO_RETRY_MAX", "2")
    clear_settings_cache()

    from aeo.db import db_session, upsert_prompt
    from aeo.dfs_client import DataForSEOApiError
    from aeo.run import run_pipeline

    with db_session() as conn:
        upsert_prompt(conn, prompt_id="p1", cluster="backend", text="query one", ptype="chat")

    calls = {"n": 0}

    async def boom_llm(engine, tasks):
        calls["n"] += 1
        raise DataForSEOApiError(40501, "Invalid Field: 'model_name'.")

    with (
        patch("aeo.run.DataForSEOClient.ping", new_callable=AsyncMock, return_value={}),
        patch("aeo.run.DataForSEOClient.get_balance_usd", new_callable=AsyncMock, return_value=100.0),
        patch("aeo.run.DataForSEOClient.llm_response", new_callable=AsyncMock, side_effect=boom_llm),
        patch("aeo.run.DataForSEOClient.aclose", new_callable=AsyncMock),
        patch("aeo.run.check_budget", return_value=0.1),
        patch("aeo.run._ensure_llm_models_available", new_callable=AsyncMock),
    ):
        await run_pipeline(mode="llm", prompt_ids=["p1"], force=True, actor="test", origin="test")

    # 3 engines × 1 initial pass; permanent failures must not be auto-retried.
    assert calls["n"] == 3, f"expected 3 engine calls once, got {calls['n']}"
