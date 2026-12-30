"""Tests for live prompt test planning."""

from __future__ import annotations

import pytest

from aeo.db import db_session, init_db, upsert_prompt
from aeo.live_test import prepare_live_test
from aeo.run import LLM_ENGINES


@pytest.fixture
def live_db(tmp_path, monkeypatch):
    db = tmp_path / "live.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    init_db()
    with db_session() as conn:
        upsert_prompt(
            conn,
            prompt_id="be_001",
            cluster="backend",
            text="¿Cómo contratar backend developers?",
            ptype="both",
            status="active",
        )
    return db


def test_prepare_live_existing_prompt(live_db):
    with db_session() as conn:
        prepared = prepare_live_test(conn, prompt_id="be_001")
    assert prepared["prompt_id"] == "be_001"
    assert prepared["created"] is False
    assert prepared["mode"] == "all"
    assert prepared["plan"].n_serp == 1
    assert prepared["plan"].n_llm == len(LLM_ENGINES)


def test_prepare_live_adhoc_text(live_db):
    with db_session() as conn:
        prepared = prepare_live_test(
            conn,
            text="¿Mejores plataformas freelance en España?",
            ptype="serp",
            cluster="backend",
            save_as="candidate",
        )
    assert prepared["created"] is True
    assert prepared["prompt_id"].startswith("live_")
    assert prepared["mode"] == "serp"
    with db_session() as conn:
        from aeo.db import fetch_one

        row = fetch_one(conn, "SELECT status, source FROM prompts WHERE prompt_id = ?", (prepared["prompt_id"],))
    assert row["status"] == "candidate"
    assert row["source"] == "live_test"


def test_prepare_live_discard_stays_candidate(live_db):
    """save_as=discard must never leave an active prompt behind (recurring cost)."""
    with db_session() as conn:
        prepared = prepare_live_test(
            conn,
            text="¿Consultoras de IA generativa en España?",
            ptype="both",
            cluster="backend",
            save_as="discard",
        )
    with db_session() as conn:
        from aeo.db import fetch_one

        row = fetch_one(conn, "SELECT status FROM prompts WHERE prompt_id = ?", (prepared["prompt_id"],))
    assert row["status"] == "candidate"
