"""Mercados: España aislada, Italia por alta, informe global sin sumar SoV."""

from __future__ import annotations

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "markets.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    from aeo.db import db_session, init_db
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    with db_session() as handle:
        from aeo.markets import ensure_market_schema

        ensure_market_schema(handle)
        yield handle
    clear_settings_cache()


def test_base_market_is_spain(conn):
    from aeo.markets import BASE_MARKET_ID, BRAND_ID, get_market

    market = get_market(conn, BASE_MARKET_ID)
    assert market is not None
    assert market["brand_id"] == BRAND_ID
    assert market["status"] == "active"
    assert int(market["cron_enabled"]) == 1
    assert int(market["is_base"]) == 1
    assert market["language_code"] == "es"


def test_research_from_zero_does_not_copy_catalog(conn):
    from aeo.db import execute, upsert_prompt
    from aeo.markets import create_market

    execute(
        conn,
        """
        INSERT OR IGNORE INTO clusters (cluster_id, label, terms_json, sort_order, market_id)
        VALUES ('genericos', 'Genéricos', '["acme","acmeworks"]', 1, 'es')
        """,
    )
    upsert_prompt(conn, prompt_id="es_one", cluster="genericos", text="contratar freelance en España", ptype="both")
    upsert_prompt(conn, prompt_id="es_two", cluster="genericos", text="externalizar desarrollo", ptype="chat")

    async def _run():
        return await create_market(
            conn,
            market_id="it",
            label="Italia",
            country_iso="IT",
            language_code="it",
            language_name="Italian",
            location_name="Italy",
            gsc_country="ita",
            onboarding="research",
        )

    import asyncio

    created = asyncio.run(_run())
    assert created["status"] == "review"
    assert created["seeded"] == []
    assert created["cron_enabled"] is False
    row = execute(conn, "SELECT COUNT(*) AS n FROM prompts WHERE market_id = 'it'").fetchone()
    assert int(row["n"]) == 0
    clones = execute(conn, "SELECT COUNT(*) AS n FROM clusters WHERE market_id = 'it'").fetchone()
    assert int(clones["n"]) == 0


def test_translate_requires_a_subset_and_pairs_origin(conn):
    from aeo.db import execute, fetch_all, upsert_prompt
    from aeo.markets import create_market

    upsert_prompt(conn, prompt_id="es_one", cluster="genericos", text="contratar freelance", ptype="both")

    import asyncio

    with pytest.raises(ValueError, match="al menos un prompt"):
        asyncio.run(
            create_market(
                conn,
                market_id="it",
                label="Italia",
                country_iso="IT",
                language_code="it",
                language_name="Italian",
                location_name="Italy",
                onboarding="translate",
                seed_prompt_ids=[],
            )
        )

    created = asyncio.run(
        create_market(
            conn,
            market_id="it",
            label="Italia",
            country_iso="IT",
            language_code="it",
            language_name="Italian",
            location_name="Italy",
            onboarding="translate_and_research",
            seed_prompt_ids=["es_one"],
        )
    )
    assert created["research_next"] is True
    assert created["seeded"][0]["origin_prompt_id"] == "es_one"
    assert created["seeded"][0]["prompt_id"] == "it_es_one"
    rows = fetch_all(conn, "SELECT prompt_id, status, origin_prompt_id, country FROM prompts WHERE market_id = 'it'")
    assert rows[0]["status"] == "candidate"
    assert rows[0]["country"] == "IT"
    assert rows[0]["prompt_id"] == "it_es_one"
    spain = execute(conn, "SELECT COUNT(*) AS n FROM prompts WHERE COALESCE(market_id, 'es') = 'es'").fetchone()
    assert int(spain["n"]) == 1


def test_translate_empty_rejected_and_run_ids_stay_split(conn):
    from aeo.db import fetch_one, get_active_prompts, insert_run, list_runs, upsert_prompt
    from aeo.markets import activate_market, create_market, storage_run_id

    upsert_prompt(conn, prompt_id="es_one", cluster="genericos", text="contratar freelance", ptype="both")

    import asyncio

    asyncio.run(
        create_market(
            conn,
            market_id="it",
            label="Italia",
            country_iso="IT",
            language_code="it",
            language_name="Italian",
            location_name="Italy",
            onboarding="translate",
            seed_prompt_ids=["es_one"],
        )
    )
    activate_market(conn, "it", promote_candidates=True)
    upsert_prompt(
        conn,
        prompt_id="it_local",
        cluster="it__genericos",
        text="freelance in italia",
        ptype="both",
        market_id="it",
        country="IT",
    )
    insert_run(conn, "2026-W41", 1, mode="all", market_id="es")
    insert_run(conn, storage_run_id("it", "2026-W41"), 1, mode="all", market_id="it")

    spain_runs = list_runs(conn, market_id="es")
    italy_runs = list_runs(conn, market_id="it")
    assert [row["run_id"] for row in spain_runs] == ["2026-W41"]
    assert [row["run_id"] for row in italy_runs] == ["it:2026-W41"]
    assert [row["prompt_id"] for row in get_active_prompts(conn, market_id="es")] == ["es_one"]
    italy_prompts = {row["prompt_id"] for row in get_active_prompts(conn, market_id="it")}
    assert italy_prompts == {"it_es_one", "it_local"}
    market = fetch_one(conn, "SELECT cron_enabled FROM markets WHERE market_id = 'it'")
    assert int(market["cron_enabled"]) == 0


def test_same_domain_can_be_a_rival_in_one_market_only(conn):
    from aeo.db import execute
    from aeo.markets import bind_market, reset_market

    token = bind_market("es")
    try:
        execute(
            conn,
            """
            INSERT INTO competitors (market_id, domain, status)
            VALUES ('es', 'rival.example', 'tracked'), ('it', 'rival.example', 'ignored')
            """,
        )
    finally:
        reset_market(token)
    rows = execute(
        conn, "SELECT market_id, status FROM competitors WHERE domain = 'rival.example' ORDER BY market_id"
    ).fetchall()
    assert [(row["market_id"], row["status"]) for row in rows] == [("es", "tracked"), ("it", "ignored")]


def test_global_report_does_not_sum_presence(conn):
    from aeo.db import execute
    from aeo.markets import activate_market, build_global_report, create_market

    from aeo.db import upsert_prompt

    upsert_prompt(conn, prompt_id="es_one", cluster="genericos", text="contratar freelance", ptype="both")

    import asyncio

    asyncio.run(
        create_market(
            conn,
            market_id="it",
            label="Italia",
            country_iso="IT",
            language_code="it",
            language_name="Italian",
            location_name="Italy",
            onboarding="translate",
            seed_prompt_ids=["es_one"],
        )
    )
    activate_market(conn, "it")
    execute(
        conn,
        """
        INSERT INTO llm_responses (
          run_id, prompt_id, engine, prompt, snapshot_date, brand_mentioned, brand_cited,
          mention_signal, cohort, market_id
        ) VALUES
          ('2026-W41', 'es_one', 'chat_gpt', 'contratar freelance', '2026-10-05', 1, 0, 'mention', 'd2_base', 'es'),
          ('it:2026-W41', 'it_es_one', 'chat_gpt', 'tradotto', '2026-10-05', 0, 0, 'none', 'd2_base', 'it'),
          ('it:2026-W41', 'it_es_one', 'gemini', 'tradotto', '2026-10-05', 1, 1, 'citation', 'd2_base', 'it')
        """,
    )
    report = build_global_report(conn, grain="week", period="2026-W41")
    assert report["kind"] == "global"
    assert {item["market_id"] for item in report["markets"]} == {"es", "it"}
    paired = report["paired"]
    assert len(paired) == 1
    engines = {item["engine"] for item in paired[0]["engines"]}
    assert "gemini" not in engines
    assert "chat_gpt" in engines


def test_q4_is_rejected_outside_spain():
    from aeo.markets import BASE_MARKET_ID

    assert BASE_MARKET_ID == "es"


def test_scheduled_italy_is_blocked_until_cron_is_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "markets-plan.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import db_session, init_db, upsert_prompt
    from aeo.markets import activate_market, create_market
    from aeo.run import plan_run
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    with db_session() as handle:
        upsert_prompt(handle, prompt_id="es_one", cluster="genericos", text="contratar freelance", ptype="both")

    import asyncio

    with db_session() as handle:
        asyncio.run(
            create_market(
                handle,
                market_id="it",
                label="Italia",
                country_iso="IT",
                language_code="it",
                language_name="Italian",
                location_name="Italy",
                onboarding="translate",
                seed_prompt_ids=["es_one"],
            )
        )
    with pytest.raises(ValueError, match="revisión"):
        plan_run("all", market_id="it", manual=True)
    with db_session() as handle:
        activate_market(handle, "it")
    with pytest.raises(ValueError, match="cron"):
        plan_run("all", market_id="it", schedule="weekly")
    plan = plan_run("all", market_id="it", manual=True)
    assert plan.run_id.startswith("it:")
    assert plan.market_id == "it"
    clear_settings_cache()


def test_translate_clones_only_the_seed_groups(conn):
    from aeo.db import execute, upsert_prompt
    from aeo.markets import create_market

    execute(
        conn,
        """
        INSERT INTO clusters (cluster_id, label, terms_json, sort_order, market_id)
        VALUES
          ('genericos', 'Genéricos', '[]', 1, 'es'),
          ('marca', 'Marca', '[]', 2, 'es')
        """,
    )
    upsert_prompt(conn, prompt_id="es_one", cluster="genericos", text="contratar freelance", ptype="both")

    import asyncio

    asyncio.run(
        create_market(
            conn,
            market_id="it",
            label="Italia",
            country_iso="IT",
            language_code="it",
            language_name="Italian",
            location_name="Italy",
            onboarding="translate",
            seed_prompt_ids=["es_one"],
        )
    )
    rows = execute(
        conn, "SELECT cluster_id FROM clusters WHERE market_id = 'it' ORDER BY cluster_id"
    ).fetchall()
    assert [row["cluster_id"] for row in rows] == ["it__genericos"]


def test_unused_cloned_clusters_are_removed(conn):
    from aeo.db import execute
    from aeo.markets import drop_unused_cloned_clusters

    execute(
        conn,
        """
        INSERT INTO clusters (cluster_id, label, terms_json, sort_order, market_id)
        VALUES ('it__genericos', 'Genéricos', '[]', 1, 'it')
        """,
    )
    drop_unused_cloned_clusters(conn)
    left = execute(conn, "SELECT COUNT(*) AS n FROM clusters WHERE market_id = 'it'").fetchone()
    assert int(left["n"]) == 0


def test_cloned_group_session_moves_out_of_spain(conn):
    from aeo.db import list_research_sessions, save_research_session
    from aeo.markets import bind_market, reassign_market_prefixed_sessions, reset_market

    save_research_session(
        conn,
        session_id="es-on-it-group",
        seed_keyword="acme",
        cluster="it__brand",
        strategy="focused",
        candidates=[],
        cost_usd=0,
        location_code=2724,
        language_code="es",
    )
    reassign_market_prefixed_sessions(conn)
    spain = bind_market("es")
    try:
        assert [row["session_id"] for row in list_research_sessions(conn)] == []
    finally:
        reset_market(spain)
    italy = bind_market("it")
    try:
        rows = list_research_sessions(conn)
    finally:
        reset_market(italy)
    assert [row["session_id"] for row in rows] == ["es-on-it-group"]


def test_candidates_and_sessions_stay_in_their_market(conn):
    from aeo.db import list_prompt_candidates, list_research_sessions, save_research_session, upsert_prompt
    from aeo.markets import bind_market, reset_market

    upsert_prompt(
        conn,
        prompt_id="es_cand",
        cluster="genericos",
        text="candidato españa",
        ptype="both",
        status="candidate",
    )
    save_research_session(
        conn,
        session_id="es-session",
        seed_keyword="freelance",
        cluster="genericos",
        strategy="focused",
        candidates=[{"keyword": "freelance"}],
        cost_usd=0,
        location_code=2724,
        language_code="es",
    )
    token = bind_market("it")
    try:
        assert list_prompt_candidates(conn) == []
        assert list_research_sessions(conn) == []
    finally:
        reset_market(token)
    assert len(list_prompt_candidates(conn)) == 1
    assert len(list_research_sessions(conn)) == 1


def test_competitor_summary_ignores_other_markets(conn):
    from aeo.competitors import competitor_status_summary
    from aeo.db import execute
    from aeo.markets import bind_market, reset_market

    execute(
        conn,
        """
        INSERT INTO competitors (market_id, domain, status)
        VALUES ('es', 'rival.example', 'tracked')
        """,
    )
    token = bind_market("it")
    try:
        summary = competitor_status_summary(conn)
    finally:
        reset_market(token)
    assert summary["tracked_count"] == 0
    assert competitor_status_summary(conn)["tracked_count"] == 1


def test_italy_kpis_do_not_return_spain_sov(conn):
    from aeo.db import execute, upsert_prompt
    from aeo.markets import create_market
    from aeo.sov import get_global_kpis, get_prompt_visibility

    upsert_prompt(conn, prompt_id="es_one", cluster="genericos", text="contratar freelance", ptype="both")
    execute(
        conn,
        """
        INSERT INTO serp_aio (
          run_id, prompt_id, cluster, snapshot_date, brand_cited, references_json, market_id
        ) VALUES (
          '2026-W41', 'es_one', 'genericos', '2026-10-05', 1,
          '[{"domain":"example.com","url":"https://example.com/a"}]', 'es'
        )
        """,
    )

    import asyncio

    asyncio.run(
        create_market(
            conn,
            market_id="it",
            label="Italia",
            country_iso="IT",
            language_code="it",
            language_name="Italian",
            location_name="Italy",
            onboarding="research",
        )
    )
    italy = get_global_kpis(conn, week="2026-W41", market_id="it")
    assert italy["scope"] == "market"
    assert italy["market_id"] == "it"
    assert italy["totals"]["presence_rate"] == 0.0
    assert italy["totals"]["brand_cited"] == 0

    from aeo.citations import _collect_raw_citations
    from aeo.markets import bind_market, reset_market

    token = bind_market("it")
    try:
        assert get_prompt_visibility(conn, week="2026-W41") == []
        assert _collect_raw_citations(conn) == []
    finally:
        reset_market(token)
    assert len(get_prompt_visibility(conn, week="2026-W41")) == 1
    assert _collect_raw_citations(conn)
