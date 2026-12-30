"""Tests for live-test AEO diagnosis and recommendations."""

from __future__ import annotations

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "live_recs.db"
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


def _seed_prompt_run(conn, *, prompt_id: str = "live_p1", run_id: str = "live_run_1", cluster: str = "backend"):
    from aeo.db import execute

    execute(
        conn,
        """
        INSERT INTO prompts (prompt_id, text, cluster, status, type, source)
        VALUES (?, ?, ?, 'active', 'both', 'live_test')
        """,
        (prompt_id, "¿Mejores plataformas freelance en España?", cluster),
    )
    execute(
        conn,
        """
        INSERT INTO runs (run_id, status, started_at, finished_at)
        VALUES (?, 'ok', '2026-10-26T10:00:00Z', '2026-10-26T10:01:00Z')
        """,
        (run_id,),
    )


def _insert_serp(
    conn,
    *,
    run_id: str,
    prompt_id: str,
    cluster: str = "backend",
    aio_present: int = 1,
    brand_cited: int = 0,
    refs: list | None = None,
    competitors: list | None = None,
):
    from aeo.db import execute
    from aeo.sql_dialect import json_db_value

    execute(
        conn,
        """
        INSERT INTO serp_aio (
          run_id, prompt_id, cluster, keyword, snapshot_date,
          aio_present, aio_rank_absolute, aio_text, references_json,
          brand_cited, competitors_json
        ) VALUES (?, ?, ?, ?, '2026-10-26', ?, 3, ?, ?, ?, ?)
        """,
        (
            run_id,
            prompt_id,
            cluster,
            "freelance españa",
            aio_present,
            "Respuesta AIO de prueba",
            json_db_value(refs or []),
            brand_cited,
            json_db_value(competitors or []),
        ),
    )


def _insert_llm(
    conn,
    *,
    run_id: str,
    prompt_id: str,
    engine: str = "chatgpt",
    cluster: str = "backend",
    mentioned: int = 0,
    cited: int = 0,
    signal: str = "none",
    sources: list | None = None,
    competitors: list | None = None,
    text: str = "Respuesta LLM",
):
    from aeo.db import execute
    from aeo.sql_dialect import json_db_value

    execute(
        conn,
        """
        INSERT INTO llm_responses (
          run_id, prompt_id, cluster, engine, model, snapshot_date,
          response_text, sources_json, brand_mentioned, brand_cited,
          mention_signal, competitors_json
        ) VALUES (?, ?, ?, ?, 'gpt-test', '2026-10-26', ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            prompt_id,
            cluster,
            engine,
            text,
            json_db_value(sources or []),
            mentioned,
            cited,
            signal,
            json_db_value(competitors or []),
        ),
    )


def test_diagnosis_absent_rival_gap(conn):
    from aeo.competitors import create_competitor
    from aeo.live_recommendations import build_live_diagnosis, collect_live_candidates, presence_verdict
    from aeo.sov import get_prompt_detail

    create_competitor(conn, "rival.example", status="tracked")
    _seed_prompt_run(conn)
    _insert_serp(
        conn,
        run_id="live_run_1",
        prompt_id="live_p1",
        brand_cited=0,
        refs=[{"domain": "rival.example", "url": "https://rival.example/es", "title": "Rival"}],
        competitors=["rival.example"],
    )
    _insert_llm(
        conn,
        run_id="live_run_1",
        prompt_id="live_p1",
        mentioned=0,
        cited=0,
        sources=[{"domain": "rival.example", "url": "https://rival.example/x"}],
        competitors=["rival.example"],
    )

    detail = get_prompt_detail(conn, "live_p1", run_id="live_run_1")
    assert presence_verdict(detail) == "absent"
    diagnosis = build_live_diagnosis(detail)
    assert diagnosis
    assert any("no aparece" in b.lower() for b in diagnosis)

    cands = collect_live_candidates(conn, run_id="live_run_1", prompt_id="live_p1", detail=detail)
    types = {c["opportunity_type"] for c in cands}
    assert "cubrir_gap_rival" in types
    assert any(c.get("rival_domain") == "rival.example" for c in cands)


def test_diagnosis_present_mejorar(conn):
    from aeo.competitors import create_competitor
    from aeo.live_recommendations import collect_live_candidates, presence_verdict
    from aeo.sov import get_prompt_detail

    create_competitor(conn, "rival.example", status="tracked")
    _seed_prompt_run(conn, run_id="live_run_2")
    _insert_serp(
        conn,
        run_id="live_run_2",
        prompt_id="live_p1",
        brand_cited=1,
        refs=[
            {"domain": "acme.example", "url": "https://www.acme.example/", "title": "Acme"},
            {"domain": "rival.example", "url": "https://rival.example/es", "title": "Rival"},
        ],
    )
    _insert_llm(
        conn,
        run_id="live_run_2",
        prompt_id="live_p1",
        mentioned=1,
        cited=1,
        signal="citation",
        sources=[
            {"domain": "acme.example", "url": "https://www.acme.example/blog"},
            {"domain": "rival.example", "url": "https://rival.example/y"},
        ],
        text="Acme es una buena opción junto a Rival.",
    )

    detail = get_prompt_detail(conn, "live_p1", run_id="live_run_2")
    assert presence_verdict(detail) == "present"
    cands = collect_live_candidates(conn, run_id="live_run_2", prompt_id="live_p1", detail=detail)
    types = {c["opportunity_type"] for c in cands}
    assert "mejorar_contenido" in types


def test_format_signal_candidate(conn):
    from aeo.live_recommendations import collect_live_candidates, presence_verdict
    from aeo.sov import get_prompt_detail

    _seed_prompt_run(conn, run_id="live_run_3")
    _insert_serp(
        conn,
        run_id="live_run_3",
        prompt_id="live_p1",
        brand_cited=0,
        refs=[
            {"domain": "youtube.com", "url": "https://youtube.com/watch?v=1"},
            {"domain": "youtube.com", "url": "https://youtube.com/watch?v=2"},
            {"domain": "tiktok.com", "url": "https://tiktok.com/@x"},
            {"domain": "example.com", "url": "https://example.com/a"},
        ],
    )

    detail = get_prompt_detail(conn, "live_p1", run_id="live_run_3")
    assert presence_verdict(detail) == "absent"
    cands = collect_live_candidates(conn, run_id="live_run_3", prompt_id="live_p1", detail=detail)
    types = {c["opportunity_type"] for c in cands}
    assert "format_signal" in types


@pytest.mark.asyncio
async def test_generate_idempotent(conn):
    from aeo.competitors import create_competitor
    from aeo.live_recommendations import generate_live_recommendations

    create_competitor(conn, "rival.example", status="tracked")
    _seed_prompt_run(conn, run_id="live_run_4")
    _insert_serp(
        conn,
        run_id="live_run_4",
        prompt_id="live_p1",
        brand_cited=0,
        refs=[{"domain": "rival.example", "url": "https://rival.example/z", "title": "Rival"}],
    )
    _insert_llm(
        conn,
        run_id="live_run_4",
        prompt_id="live_p1",
        mentioned=0,
        cited=0,
        sources=[{"domain": "rival.example", "url": "https://rival.example/z"}],
        competitors=["rival.example"],
    )

    first = await generate_live_recommendations(
        conn, run_id="live_run_4", prompt_id="live_p1", enrich=False
    )
    assert first["presence"] == "absent"
    assert first["diagnosis"]
    assert first["created"] is True
    assert first["cached"] is False
    assert len(first["opportunities"]) >= 1
    n1 = len(first["opportunities"])

    second = await generate_live_recommendations(
        conn, run_id="live_run_4", prompt_id="live_p1", enrich=False
    )
    assert second["cached"] is True
    assert second["created"] is False
    assert len(second["opportunities"]) == n1
    assert second["opportunities"][0]["opportunity_id"] == first["opportunities"][0]["opportunity_id"]
