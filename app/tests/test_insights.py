"""Tests for per-run insights (conclusions + actionables) and opportunity seed."""

from __future__ import annotations

import pytest


@pytest.fixture
def insights_db(tmp_path, monkeypatch):
    db = tmp_path / "insights.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import db_session, finish_run, init_db, insert_run, upsert_prompt, upsert_serp_aio

    init_db()
    with db_session() as conn:
        upsert_prompt(conn, prompt_id="p1", cluster="backend", text="mejor plataforma freelance", ptype="serp")
        upsert_prompt(conn, prompt_id="p2", cluster="backend", text="alternativas a rival", ptype="serp")

        insert_run(conn, "serp-prev", 2, mode="serp", n_serp_planned=2)
        for pid, cited in (("p1", 1), ("p2", 1)):
            upsert_serp_aio(
                conn,
                {
                    "run_id": "serp-prev",
                    "prompt_id": pid,
                    "cluster": "backend",
                    "keyword": pid,
                    "snapshot_date": "2026-08-03",
                    "aio_present": 1,
                    "aio_rank_absolute": 1,
                    "aio_text": "text",
                    "references_json": "[]",
                    "brand_cited": cited,
                    "competitors_json": "[]",
                },
            )
        finish_run(conn, "serp-prev", status="ok", n_serp_calls=2, n_llm_calls=0)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-08-03T10:00:00Z", "2026-08-03T09:00:00Z", "serp-prev"),
        )

        # Current run: both prompts lose citation → large visibility drop
        insert_run(conn, "serp-curr", 2, mode="serp", n_serp_planned=2)
        for pid, cited in (("p1", 0), ("p2", 0)):
            upsert_serp_aio(
                conn,
                {
                    "run_id": "serp-curr",
                    "prompt_id": pid,
                    "cluster": "backend",
                    "keyword": pid,
                    "snapshot_date": "2026-08-06",
                    "aio_present": 1,
                    "aio_rank_absolute": 1,
                    "aio_text": "text",
                    "references_json": "[]",
                    "brand_cited": cited,
                    "competitors_json": "[]",
                },
            )
        finish_run(conn, "serp-curr", status="ok", n_serp_calls=2, n_llm_calls=0)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-08-06T10:00:00Z", "2026-08-06T09:00:00Z", "serp-curr"),
        )
    return db


def test_generate_insights_has_conclusion_and_actionables(insights_db):
    from aeo.db import db_session
    from aeo.insights import generate_and_store_run_insights, get_run_insights

    with db_session() as conn:
        result = generate_and_store_run_insights(conn, "serp-curr")
        assert result["available"] is True
        assert result["previous_run_id"] == "serp-prev"
        insights = result["insights"]
        assert insights
        assert any(i["metric_key"] == "brand_visibility_rate" for i in insights)
        vis = next(i for i in insights if i["metric_key"] == "brand_visibility_rate")
        assert vis["delta"] is not None and float(vis["delta"]) < 0
        assert "bajó" in vis["conclusion"] or "Caída" in vis["conclusion"] or "pp" in vis["conclusion"]
        assert len(vis["actionables"]) >= 1
        assert all(a.get("title") for a in vis["actionables"])

        stored = get_run_insights(conn, "serp-curr")
        assert len(stored) == len(insights)


def test_generate_insights_idempotent_replace(insights_db):
    from aeo.db import db_session, fetch_one
    from aeo.insights import generate_and_store_run_insights

    with db_session() as conn:
        generate_and_store_run_insights(conn, "serp-curr")
        generate_and_store_run_insights(conn, "serp-curr")
        row = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM run_insights WHERE run_id = ?",
            ("serp-curr",),
        )
        # Unique per metric_key — no duplicates after regenerate
        n = int((row or {}).get("n") or 0)
        assert n >= 1
        keys = fetch_one(
            conn,
            """
            SELECT COUNT(DISTINCT metric_key) AS k, COUNT(*) AS n
            FROM run_insights WHERE run_id = ?
            """,
            ("serp-curr",),
        )
        assert int(keys["k"]) == int(keys["n"])


def test_seed_opportunities_from_insights_idempotent(insights_db):
    from aeo.db import db_session, fetch_one
    from aeo.insights import generate_and_store_run_insights

    with db_session() as conn:
        r1 = generate_and_store_run_insights(conn, "serp-curr")
        seeded1 = int(r1.get("opportunities_seeded") or 0)
        r2 = generate_and_store_run_insights(conn, "serp-curr")
        # Second run should reuse open opps; seeded count is resolved list size (created+existing)
        assert int(r2.get("opportunities_seeded") or 0) >= 0
        total = fetch_one(conn, "SELECT COUNT(*) AS n FROM opportunities", ())
        n = int((total or {}).get("n") or 0)
        # Regenerating must not explode row count
        generate_and_store_run_insights(conn, "serp-curr")
        total2 = fetch_one(conn, "SELECT COUNT(*) AS n FROM opportunities", ())
        assert int((total2 or {}).get("n") or 0) == n
        # At least one actionable with prompt should create/reuse an opp when drops exist
        if seeded1 > 0:
            assert n >= 1


def test_ensure_insights_lazy_generate(insights_db):
    from aeo.db import db_session
    from aeo.insights import ensure_insights_for_run, get_run_insights

    with db_session() as conn:
        assert get_run_insights(conn, "serp-curr") == []
        insights = ensure_insights_for_run(conn, "serp-curr")
        assert insights
        assert get_run_insights(conn, "serp-curr")


def test_low_coverage_adds_retry_actionable(tmp_path, monkeypatch):
    db = tmp_path / "cov.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import db_session, finish_run, init_db, insert_run, upsert_prompt, upsert_serp_aio
    from aeo.insights import generate_and_store_run_insights
    from aeo.sql_dialect import json_db_value

    init_db()
    with db_session() as conn:
        upsert_prompt(conn, prompt_id="a", cluster="c", text="a", ptype="serp")
        upsert_prompt(conn, prompt_id="b", cluster="c", text="b", ptype="serp")
        upsert_prompt(conn, prompt_id="c", cluster="c", text="c", ptype="serp")
        upsert_prompt(conn, prompt_id="d", cluster="c", text="d", ptype="serp")

        insert_run(conn, "prev", 4, mode="serp", n_serp_planned=4)
        for pid in ("a", "b", "c", "d"):
            upsert_serp_aio(
                conn,
                {
                    "run_id": "prev",
                    "prompt_id": pid,
                    "cluster": "c",
                    "keyword": pid,
                    "snapshot_date": "2026-08-01",
                    "aio_present": 1,
                    "aio_rank_absolute": 1,
                    "aio_text": "t",
                    "references_json": "[]",
                    "brand_cited": 1,
                    "competitors_json": "[]",
                },
            )
        finish_run(conn, "prev", status="ok", n_serp_calls=4)
        conn.execute(
            "UPDATE runs SET finished_at=?, started_at=?, planned_prompt_ids=? WHERE run_id=?",
            (
                "2026-08-01T10:00:00Z",
                "2026-08-01T09:00:00Z",
                json_db_value(["a", "b", "c", "d"]),
                "prev",
            ),
        )

        # Only 2/4 prompts ingested → coverage 50%
        insert_run(conn, "curr", 4, mode="serp", n_serp_planned=4)
        for pid, cited in (("a", 0), ("b", 0)):
            upsert_serp_aio(
                conn,
                {
                    "run_id": "curr",
                    "prompt_id": pid,
                    "cluster": "c",
                    "keyword": pid,
                    "snapshot_date": "2026-08-06",
                    "aio_present": 1,
                    "aio_rank_absolute": 1,
                    "aio_text": "t",
                    "references_json": "[]",
                    "brand_cited": cited,
                    "competitors_json": "[]",
                },
            )
        finish_run(conn, "curr", status="partial", n_serp_calls=2)
        conn.execute(
            "UPDATE runs SET finished_at=?, started_at=?, planned_prompt_ids=? WHERE run_id=?",
            (
                "2026-08-06T10:00:00Z",
                "2026-08-06T09:00:00Z",
                json_db_value(["a", "b", "c", "d"]),
                "curr",
            ),
        )

        result = generate_and_store_run_insights(conn, "curr")
        titles = [
            a.get("title")
            for i in result.get("insights") or []
            for a in (i.get("actionables") or [])
        ]
        assert any(t and "Reintentar" in t for t in titles)
