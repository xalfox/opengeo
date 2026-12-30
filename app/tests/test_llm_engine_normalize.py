"""Regression: DFS uses chat_gpt; storage uses chatgpt — coverage must treat them equal."""

from __future__ import annotations

from aeo.settings import clear_settings_cache


def _init(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "engine.db"))
    clear_settings_cache()
    from aeo.db import init_db

    init_db()


def test_normalize_llm_engine_aliases():
    from aeo.llm_responses import normalize_llm_engine

    assert normalize_llm_engine("chat_gpt") == "chatgpt"
    assert normalize_llm_engine("chatgpt") == "chatgpt"
    assert normalize_llm_engine("perplexity") == "perplexity"
    assert normalize_llm_engine("gemini") == "gemini"


def test_get_run_coverage_recognizes_stored_chatgpt(tmp_path, monkeypatch):
    _init(tmp_path, monkeypatch)
    from aeo.db import db_session, finish_run, insert_run, upsert_llm_response, upsert_prompt
    from aeo.run import LLM_ENGINES
    from aeo.sov import get_run_coverage

    with db_session() as conn:
        upsert_prompt(conn, prompt_id="c1", cluster="brand", text="chat one", ptype="chat")
        n_llm = len(LLM_ENGINES)
        insert_run(
            conn,
            "all-week",
            1,
            mode="all",
            n_serp_planned=0,
            n_llm_planned=n_llm,
            planned_prompt_ids=["c1"],
            scope="all",
        )
        # Simulate parse_llm_response storage alias (chat_gpt → chatgpt).
        for engine in ("chatgpt", "perplexity", "gemini"):
            upsert_llm_response(
                conn,
                {
                    "run_id": "all-week",
                    "prompt_id": "c1",
                    "cluster": "brand",
                    "engine": engine,
                    "model": "x",
                    "prompt": "chat one",
                    "snapshot_date": "2026-08-09",
                    "response_text": "ok",
                    "sources_json": "[]",
                    "brand_mentioned": 0,
                    "brand_cited": 0,
                    "mention_signal": "none",
                    "competitors": [],
                },
            )
        finish_run(conn, "all-week", status="partial", n_llm_calls=n_llm)

        cov = get_run_coverage(conn, "all-week")
        assert cov["missing_count"] == 0
        assert cov["missing_llm_prompt_ids"] == []
        assert cov["llm_coverage"]["done"] == n_llm
        assert cov["llm_coverage"]["planned"] == n_llm


def test_refresh_root_marks_ok_when_chatgpt_rows_complete(tmp_path, monkeypatch):
    _init(tmp_path, monkeypatch)
    from aeo.db import (
        db_session,
        finish_run,
        get_run,
        insert_run,
        refresh_root_run_coverage,
        upsert_llm_response,
        upsert_prompt,
    )
    from aeo.run import LLM_ENGINES

    with db_session() as conn:
        upsert_prompt(conn, prompt_id="c1", cluster="brand", text="chat one", ptype="chat")
        n_llm = len(LLM_ENGINES)
        insert_run(
            conn,
            "2026-W99",
            1,
            mode="all",
            n_serp_planned=0,
            n_llm_planned=n_llm,
            planned_prompt_ids=["c1"],
            scope="all",
        )
        for engine in ("chatgpt", "perplexity", "gemini"):
            upsert_llm_response(
                conn,
                {
                    "run_id": "2026-W99",
                    "prompt_id": "c1",
                    "cluster": "brand",
                    "engine": engine,
                    "model": "x",
                    "prompt": "chat one",
                    "snapshot_date": "2026-08-09",
                    "response_text": "ok",
                    "sources_json": "[]",
                    "brand_mentioned": 0,
                    "brand_cited": 0,
                    "mention_signal": "none",
                    "competitors": [],
                },
            )
        finish_run(
            conn,
            "2026-W99",
            status="partial",
            n_llm_calls=n_llm,
            error_summary="27 still missing",
        )

        cov = refresh_root_run_coverage(conn, "2026-W99")
        assert cov["missing_count"] == 0
        row = get_run(conn, "2026-W99")
        assert row["status"] == "ok"
        assert row["error_summary"] is None


def test_progress_clamped_at_100_percent():
    from aeo.run_controller import run_status_payload

    payload = run_status_payload(
        {
            "run_id": "child",
            "status": "running",
            "n_serp_calls": 9,
            "n_serp_planned": 9,
            "n_llm_calls": 221,
            "n_llm_planned": 81,
            "planned_prompt_ids": "[]",
        },
        include_errors=False,
    )
    assert payload["progress"] == 1.0
    assert payload["llm_progress"] == 1.0
