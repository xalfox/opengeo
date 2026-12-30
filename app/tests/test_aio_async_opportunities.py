"""AIO async_pending must never become presence=0 / false recuperar_caida."""

from __future__ import annotations

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "aio_async.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("OPP_LLM_ENRICH", "0")
    from aeo.db import db_session, init_db, migrate_db
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    migrate_db()
    with db_session() as c:
        yield c
    clear_settings_cache()


def test_parse_async_aio_empty_is_unknown():
    from aeo.serp_aio import AIO_STATUS_ASYNC_PENDING, parse_serp_response

    api_response = {
        "tasks": [
            {
                "result": [
                    {
                        "items": [
                            {
                                "type": "ai_overview",
                                "rank_absolute": 1,
                                "asynchronous_ai_overview": True,
                                "markdown": "",
                                "text": "",
                                "references": [],
                                "items": [],
                            }
                        ]
                    }
                ]
            }
        ]
    }
    row = parse_serp_response(
        api_response,
        run_id="r1",
        prompt={
            "prompt_id": "p1",
            "cluster": "backend",
            "text": "que es platform engineering",
            "ai_search_volume": 50,
        },
    )
    assert row["aio_present"] == 1
    assert row["aio_content_status"] == AIO_STATUS_ASYNC_PENDING
    assert row["brand_cited"] is None
    assert row["mention_signal"] == "aio_async_unknown"
    assert row["references"] == []


def test_parse_async_aio_with_content_is_ok():
    from aeo.serp_aio import AIO_STATUS_OK, parse_serp_response

    api_response = {
        "tasks": [
            {
                "result": [
                    {
                        "items": [
                            {
                                "type": "ai_overview",
                                "rank_absolute": 1,
                                "asynchronous_ai_overview": True,
                                "markdown": "Acme es una plataforma",
                                "references": [
                                    {"url": "https://acme.example", "domain": "acme.example"}
                                ],
                            }
                        ]
                    }
                ]
            }
        ]
    }
    row = parse_serp_response(
        api_response,
        run_id="r1",
        prompt={
            "prompt_id": "p1",
            "cluster": "backend",
            "text": "platform engineering",
            "ai_search_volume": 50,
        },
    )
    assert row["aio_content_status"] == AIO_STATUS_OK
    assert row["brand_cited"] == 1


def test_async_pending_excluded_from_presence_map(conn):
    from aeo.db import execute, upsert_serp_aio
    from aeo.sov import _prompt_presence_map_for_run

    execute(
        conn,
        """
        INSERT INTO prompts (prompt_id, cluster, text, type, status)
        VALUES ('async_p', 'backend', 'platform engineering', 'both', 'active')
        """,
    )
    execute(
        conn,
        """
        INSERT INTO runs (run_id, started_at, finished_at, status, mode, n_serp_calls)
        VALUES ('run-async', datetime('now'), datetime('now'), 'ok', 'all', 1)
        """,
    )
    upsert_serp_aio(
        conn,
        {
            "run_id": "run-async",
            "prompt_id": "async_p",
            "cluster": "backend",
            "keyword": "platform engineering",
            "snapshot_date": "2026-08-10",
            "aio_present": 1,
            "aio_rank_absolute": 1,
            "aio_text": "",
            "references": [],
            "brand_cited": None,
            "competitors": [],
            "aio_content_status": "async_pending",
        },
    )
    pmap = _prompt_presence_map_for_run(
        conn, serp_run_id="run-async", llm_run_id=None
    )
    assert "async_p" not in pmap


def test_single_shot_drop_does_not_create_recuperar_caida(conn):
    """One -100pp transition without prior sustained drop → no recuperar_caida."""
    from aeo.db import execute
    from aeo.opportunity_engine import collect_rule_candidates

    execute(
        conn,
        """
        INSERT INTO prompts (prompt_id, cluster, text, type, status, ai_search_volume)
        VALUES ('drop_p', 'backend', 'platform engineering', 'both', 'active', 100)
        """,
    )
    for rid, cited, day in (
        ("run-a", 1, "2026-08-01"),
        ("run-b", 0, "2026-08-08"),
    ):
        execute(
            conn,
            """
            INSERT INTO runs (run_id, started_at, finished_at, status, mode, n_serp_calls, n_llm_calls)
            VALUES (?, ?, ?, 'ok', 'all', 1, 1)
            """,
            (rid, f"{day}T10:00:00Z", f"{day}T11:00:00Z"),
        )
        execute(
            conn,
            """
            INSERT INTO serp_aio (
              run_id, prompt_id, cluster, snapshot_date, aio_present,
              brand_cited, aio_content_status
            ) VALUES (?, 'drop_p', 'backend', ?, 1, ?, 'ok')
            """,
            (rid, day, cited),
        )

    cands = collect_rule_candidates(conn, run_id="run-b", limit=20)
    assert all(c.get("opportunity_type") != "recuperar_caida" for c in cands)


def test_plateau_after_one_drop_not_recuperar_caida(conn):
    from aeo.db import execute
    from aeo.opportunity_engine import collect_rule_candidates

    execute(
        conn,
        """
        INSERT INTO prompts (prompt_id, cluster, text, type, status, ai_search_volume)
        VALUES ('drop2', 'backend', 'platform engineering', 'both', 'active', 200)
        """,
    )
    # 1 → 0 → 0: only one drop transition → no recuperar_caida
    for rid, cited, day in (
        ("run-1", 1, "2026-07-01"),
        ("run-2", 0, "2026-07-15"),
        ("run-3", 0, "2026-08-01"),
    ):
        execute(
            conn,
            """
            INSERT INTO runs (run_id, started_at, finished_at, status, mode, n_serp_calls, n_llm_calls)
            VALUES (?, ?, ?, 'ok', 'all', 1, 1)
            """,
            (rid, f"{day}T10:00:00Z", f"{day}T11:00:00Z"),
        )
        execute(
            conn,
            """
            INSERT INTO serp_aio (
              run_id, prompt_id, cluster, snapshot_date, aio_present,
              brand_cited, aio_content_status
            ) VALUES (?, 'drop2', 'backend', ?, 1, ?, 'ok')
            """,
            (rid, day, cited),
        )

    cands = collect_rule_candidates(conn, run_id="run-3", limit=20)
    assert all(c.get("opportunity_type") != "recuperar_caida" for c in cands)


def test_two_consecutive_delta_drops_create_recuperar_caida(conn):
    from aeo.db import execute
    from aeo.opportunity_engine import collect_rule_candidates

    execute(
        conn,
        """
        INSERT INTO prompts (prompt_id, cluster, text, type, status, ai_search_volume)
        VALUES ('drop3', 'backend', 'platform engineering', 'both', 'active', 200)
        """,
    )
    # Presence 1.0 → 0.5 → 0.0 (two consecutive drops ≤ -0.15)
    for rid, serp_cited, llm_vis, day in (
        ("r1", 1, 1, "2026-07-01"),
        ("r2", 0, 1, "2026-07-15"),
        ("r3", 0, 0, "2026-08-01"),
    ):
        execute(
            conn,
            """
            INSERT INTO runs (run_id, started_at, finished_at, status, mode, n_serp_calls, n_llm_calls)
            VALUES (?, ?, ?, 'ok', 'all', 1, 1)
            """,
            (rid, f"{day}T10:00:00Z", f"{day}T11:00:00Z"),
        )
        execute(
            conn,
            """
            INSERT INTO serp_aio (
              run_id, prompt_id, cluster, snapshot_date, aio_present,
              brand_cited, aio_content_status
            ) VALUES (?, 'drop3', 'backend', ?, 1, ?, 'ok')
            """,
            (rid, day, serp_cited),
        )
        execute(
            conn,
            """
            INSERT INTO llm_responses (
              run_id, prompt_id, cluster, engine, snapshot_date,
              brand_mentioned, brand_cited, mention_signal
            ) VALUES (?, 'drop3', 'backend', 'chatgpt', ?, ?, ?, 'none')
            """,
            (rid, day, llm_vis, llm_vis),
        )

    cands = collect_rule_candidates(conn, run_id="r3", limit=20)
    types = {c["opportunity_type"] for c in cands}
    assert "recuperar_caida" in types
    caida = next(c for c in cands if c["opportunity_type"] == "recuperar_caida")
    assert "sustained" in (caida.get("notes") or "")
    assert float(caida["impact_score"]) < 1.0
