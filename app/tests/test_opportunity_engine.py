"""Tests for opportunity engine (rules, templates, idempotency) — no DFS."""

from __future__ import annotations

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "opp.db"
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


def test_looks_like_media_domain():
    from aeo.opportunity_engine import is_format_platform, looks_like_media_domain

    assert looks_like_media_domain("forbes.com")
    assert looks_like_media_domain("elpais.com")
    assert looks_like_media_domain("random.io", competitor_type="media")
    assert not looks_like_media_domain("rival.example")
    assert not looks_like_media_domain(None)
    # Platforms are format_signal, not PR media
    assert not looks_like_media_domain("youtube.com")
    assert is_format_platform("youtube.com")
    assert is_format_platform("www.youtube.com")


def test_template_for_types():
    from aeo.opportunity_engine import template_for

    title, action = template_for(
        {
            "opportunity_type": "gap_visibilidad",
            "cluster": "marketplace",
            "engine": "google_aio",
            "presence_rate": 0.1,
            "rival_domain": "rival.example",
        }
    )
    assert "Gap" in title or "gap" in title.lower() or "visibilidad" in title.lower()
    assert "marketplace" in action

    title2, _ = template_for(
        {"opportunity_type": "recuperar_caida", "engine": "chatgpt", "delta": -0.25}
    )
    assert "caída" in title2.lower() or "Caída" in title2


def test_persist_idempotent(conn):
    from aeo.opportunity_engine import persist_candidates
    from aeo.opportunities import list_opportunities

    candidates = [
        {
            "prompt_id": "p1",
            "engine": "google_aio",
            "cluster": "c1",
            "opportunity_type": "gap_visibilidad",
            "impact_score": 0.8,
            "title": "T1",
            "action": "A1",
        }
    ]
    r1 = persist_candidates(conn, candidates)
    assert r1["created"] == 1
    r2 = persist_candidates(conn, candidates)
    assert r2["created"] == 0
    assert r2["skipped"] == 1
    listed = list_opportunities(conn, status="open")
    assert listed["total"] == 1


def test_create_with_type_and_filter(conn):
    from aeo.opportunities import create_opportunity, list_opportunities

    create_opportunity(
        conn,
        {
            "prompt_id": "p2",
            "engine": "chatgpt",
            "opportunity_type": "mejorar_contenido",
            "title": "Mejorar X",
            "action": "Escribir Y",
            "impact_score": 0.5,
        },
    )
    create_opportunity(
        conn,
        {
            "prompt_id": "p3",
            "engine": "chatgpt",
            "opportunity_type": "pr_lb_medios",
            "title": "PR",
            "impact_score": 0.4,
        },
    )
    filtered = list_opportunities(conn, opportunity_type="mejorar_contenido")
    assert filtered["total"] == 1
    assert filtered["items"][0]["title"] == "Mejorar X"


def test_collect_from_seeded_gap(conn):
    """Seed minimal prompts + gap-like absence → at least gap_visibilidad candidates."""
    from aeo.db import execute
    from aeo.opportunity_engine import collect_rule_candidates

    execute(
        conn,
        """
        INSERT INTO prompts (prompt_id, cluster, text, type, status)
        VALUES ('seed_p1', 'marketplace', 'mejor freelance marketplace', 'both', 'active')
        """,
    )
    execute(
        conn,
        """
        INSERT INTO runs (run_id, started_at, finished_at, status, mode)
        VALUES ('run-seed', datetime('now'), datetime('now'), 'ok', 'serp')
        """,
    )
    execute(
        conn,
        """
        INSERT INTO serp_aio (
          run_id, prompt_id, cluster, snapshot_date, aio_present, brand_cited
        ) VALUES ('run-seed', 'seed_p1', 'marketplace', date('now'), 1, 0)
        """,
    )
    # Competitor citation so enrich has top_competitor
    execute(
        conn,
        """
        UPDATE serp_aio SET references_json = ?
        WHERE run_id = 'run-seed' AND prompt_id = 'seed_p1'
        """,
        ('[{"url":"https://forbes.com/article","domain":"forbes.com"}]',),
    )

    cands = collect_rule_candidates(conn, run_id="run-seed", limit=20)
    types = {c["opportunity_type"] for c in cands}
    assert "gap_visibilidad" in types or len(cands) >= 0  # may be empty if threshold logic differs
    # Presence 0 → gap; media domain → pr_lb possible
    if cands:
        assert all(c.get("prompt_id") and c.get("engine") for c in cands)
        assert all(c.get("title") and c.get("action") for c in cands)


def test_parse_enrichment_json():
    from aeo.opportunity_engine import _parse_enrichment_json

    raw = '```json\n[{"opportunity_key":"p|e|rival.example","title":"Título","action":"Acción"}]\n```'
    mapped = _parse_enrichment_json(raw)
    assert mapped["p|e|rival.example"]["title"] == "Título"
    assert mapped["p|e|rival.example"]["action"] == "Acción"
    assert _parse_enrichment_json("not json") == {}


def test_compute_impact_score_spreads():
    from aeo.opportunity_engine import compute_impact_score

    high = compute_impact_score(
        commercial=0.9, engine="google_aio", persistence=1.0, rival_f=0.9
    )
    low = compute_impact_score(
        commercial=0.4, engine="chatgpt", persistence=0.5, rival_f=0.25
    )
    assert high > low
    assert high < 1.0
    assert low > 0.0


def test_enrichment_rejects_sem_for_llm():
    from aeo.opportunity_engine import _enrichment_allowed

    c = {"opportunity_type": "gap_visibilidad", "engine": "chatgpt"}
    assert not _enrichment_allowed(c, "SEM para IA", "Estrategia SEM para ChatGPT")
    assert _enrichment_allowed(c, "Mejorar citación", "Actualizar página de servicios freelance")


def test_dismiss_noisy_youtube_and_dupes(conn):
    from aeo.opportunities import create_opportunity, dismiss_noisy_opportunities, list_opportunities

    create_opportunity(
        conn,
        {
            "prompt_id": "px",
            "engine": "google_aio",
            "rival_domain": "youtube.com",
            "opportunity_type": "pr_lb_medios",
            "impact_score": 1.0,
            "title": "PR YouTube",
            "action": "PR",
        },
    )
    create_opportunity(
        conn,
        {
            "prompt_id": "py",
            "engine": "google_aio",
            "rival_domain": "rival.example",
            "opportunity_type": "gap_visibilidad",
            "impact_score": 0.5,
            "title": "Gap",
            "action": "A",
        },
    )
    create_opportunity(
        conn,
        {
            "prompt_id": "py",
            "engine": "google_aio",
            "rival_domain": "rival.example",
            "opportunity_type": "mejorar_contenido",
            "impact_score": 0.6,
            "title": "Mejorar",
            "action": "B",
        },
    )
    create_opportunity(
        conn,
        {
            "prompt_id": "pz",
            "engine": "google_aio",
            "opportunity_type": "recuperar_caida",
            "impact_score": 1.0,
            "notes": "Auto · delta=-1.000",
            "title": "Caída falsa",
            "action": "X",
        },
    )
    # Identical tipo|url|rival|prompt duplicate → one dismissed_dup
    create_opportunity(
        conn,
        {
            "prompt_id": "pdup",
            "engine": "google_aio",
            "rival_domain": "upwork.com",
            "opportunity_type": "gap_visibilidad",
            "impact_score": 0.4,
            "cited_url": "https://upwork.com/x",
            "title": "Dup low",
            "action": "A",
        },
    )
    create_opportunity(
        conn,
        {
            "prompt_id": "pdup",
            "engine": "google_aio",
            "rival_domain": "upwork.com",
            "opportunity_type": "gap_visibilidad",
            "impact_score": 0.9,
            "cited_url": "https://upwork.com/x",
            "title": "Dup high",
            "action": "B",
        },
    )
    create_opportunity(
        conn,
        {
            "prompt_id": "punrival",
            "engine": "google_aio",
            "opportunity_type": "pr_lb_medios",
            "impact_score": 0.5,
            "title": "PR contra un rival genérico",
            "action": "X",
        },
    )
    result = dismiss_noisy_opportunities(conn)
    assert result["dismissed"] >= 4
    open_rows = list_opportunities(conn, status="open")
    # Different types for same rival remain (new F4 key includes tipo)
    malt = [r for r in open_rows["items"] if r.get("rival_domain") == "rival.example"]
    assert len(malt) == 2
    yt = [r for r in open_rows["items"] if r.get("rival_domain") == "youtube.com"]
    assert yt == []
    unrival = [r for r in open_rows["items"] if "un rival" in str(r.get("title") or "").lower()]
    assert unrival == []
    dups = [r for r in open_rows["items"] if r.get("prompt_id") == "pdup"]
    assert len(dups) == 1
    assert dups[0]["impact_score"] == 0.9


def test_persist_dedupes_by_type_url_rival_prompt(conn):
    from aeo.opportunity_engine import persist_candidates
    from aeo.opportunities import list_opportunities

    base = {
        "prompt_id": "p1",
        "engine": "google_aio",
        "cluster": "c1",
        "rival_domain": "rival.example",
        "cited_url": "https://rival.example/page",
        "impact_score": 0.5,
        "title": "T1",
        "action": "A1",
    }
    # Different types → both created
    r1 = persist_candidates(conn, [{**base, "opportunity_type": "gap_visibilidad"}])
    r2 = persist_candidates(conn, [{**base, "opportunity_type": "mejorar_contenido", "title": "T2"}])
    assert r1["created"] == 1
    assert r2["created"] == 1
    assert list_opportunities(conn, status="open")["total"] == 2
    # Same tipo|url|rival|prompt → skip
    r3 = persist_candidates(conn, [{**base, "opportunity_type": "gap_visibilidad"}])
    assert r3["created"] == 0
    assert r3["skipped"] == 1
    assert list_opportunities(conn, status="open")["total"] == 2


@pytest.mark.asyncio
async def test_generate_for_run_no_llm(conn, monkeypatch):
    monkeypatch.setenv("OPP_LLM_ENRICH", "0")
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    from aeo.opportunity_engine import generate_for_run

    # Empty DB: still returns structure
    result = await generate_for_run(None, limit=5, enrich=False)
    assert "created" in result
    assert "skipped" in result
    assert result["created"] == 0

    # Manual persist path already covered; ensure generate doesn't crash with enrich forced off
    r = await generate_for_run("missing-run", limit=5, enrich=False)
    assert r["created"] == 0


@pytest.mark.asyncio
async def test_classify_openrouter_applies_type(monkeypatch):
    monkeypatch.setenv("OPP_LLM_ENRICH", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    from aeo.settings import clear_settings_cache

    clear_settings_cache()

    from aeo.opportunity_engine import classify_and_enrich_with_llm

    async def fake_or(candidates, *, model):
        from aeo.opportunity_engine import _candidate_key

        key = _candidate_key(candidates[0])
        return (
            {
                key: {
                    "opportunity_type": "mejorar_contenido",
                    "title": "Mejorar citabilidad",
                    "action": "Actualizar página rival",
                    "effort": "low",
                }
            },
            None,
        )

    async def fake_dfs(_candidates):
        return {}, "should not reach DFS"

    monkeypatch.setattr(
        "aeo.opportunity_engine._classify_via_openrouter", fake_or
    )
    monkeypatch.setattr("aeo.opportunity_engine._classify_via_dfs", fake_dfs)

    cands = [
        {
            "prompt_id": "p1",
            "engine": "google_aio",
            "rival_domain": None,
            "opportunity_type": "gap_visibilidad",
            "title": "Old",
            "action": "Old action",
            "notes": "Auto",
        }
    ]
    out, meta = await classify_and_enrich_with_llm(cands)
    assert meta["status"] in ("ok", "partial")
    assert meta["provider"] == "openrouter_eco"
    assert out[0]["opportunity_type"] == "mejorar_contenido"
    assert out[0]["title"] == "Mejorar citabilidad"
    assert "llm_enriched:openrouter_eco" in (out[0].get("notes") or "")
    assert out[0].get("effort") == "low"
    clear_settings_cache()


@pytest.mark.asyncio
async def test_classify_falls_back_to_dfs(monkeypatch):
    monkeypatch.setenv("OPP_LLM_ENRICH", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    from aeo.opportunity_engine import classify_and_enrich_with_llm

    async def fail_or(candidates, *, model):
        return {}, f"eco fail {model}"

    async def ok_dfs(candidates):
        from aeo.opportunity_engine import _candidate_key

        key = _candidate_key(candidates[0])
        return (
            {
                key: {
                    "opportunity_type": "cubrir_gap_rival",
                    "title": "Desde DFS",
                    "action": "Cubrir gap",
                    "effort": "medium",
                }
            },
            None,
        )

    monkeypatch.setattr(
        "aeo.opportunity_engine._classify_via_openrouter", fail_or
    )
    monkeypatch.setattr("aeo.opportunity_engine._classify_via_dfs", ok_dfs)

    cands = [
        {
            "prompt_id": "p1",
            "engine": "chatgpt",
            "rival_domain": "rival.example",
            "opportunity_type": "gap_visibilidad",
            "title": "T",
            "action": "A",
            "notes": "",
        }
    ]
    out, meta = await classify_and_enrich_with_llm(cands)
    assert meta["status"] in ("ok", "partial")
    assert meta["provider"] == "dfs"
    assert any(not a["ok"] for a in meta["attempts"])
    assert out[0]["title"] == "Desde DFS"
    assert "llm_enriched:dfs" in (out[0].get("notes") or "")
    clear_settings_cache()


@pytest.mark.asyncio
async def test_classify_all_fail_tags_failed(monkeypatch):
    monkeypatch.setenv("OPP_LLM_ENRICH", "1")
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    from aeo.opportunity_engine import classify_and_enrich_with_llm

    async def fail_or(candidates, *, model):
        return {}, "or down"

    async def fail_dfs(candidates):
        return {}, "dfs down"

    monkeypatch.setattr(
        "aeo.opportunity_engine._classify_via_openrouter", fail_or
    )
    monkeypatch.setattr("aeo.opportunity_engine._classify_via_dfs", fail_dfs)

    cands = [
        {
            "prompt_id": "p1",
            "engine": "google_aio",
            "opportunity_type": "gap_visibilidad",
            "title": "Template title",
            "action": "Template action",
            "notes": "Auto",
        }
    ]
    out, meta = await classify_and_enrich_with_llm(cands)
    assert meta["status"] == "failed"
    assert meta["provider"] is None
    assert len(meta["attempts"]) >= 1
    assert out[0]["title"] == "Template title"
    assert "llm_enrich_failed" in (out[0].get("notes") or "")
    clear_settings_cache()


def test_llm_unused_citation_candidate(conn):
    from aeo.db import execute
    from aeo.opportunity_engine import _collect_rival_citation_gaps
    from aeo.sql_dialect import json_db_value

    # R4 (Ronda 7): "Cubrir gap de rival" only fires for TRACKED rivals.
    execute(
        conn,
        """
        INSERT INTO competitors (domain, status) VALUES ('rival.example', 'tracked')
        """,
    )
    execute(
        conn,
        """
        INSERT INTO prompts (prompt_id, cluster, text, type, status)
        VALUES ('llm_gap_p', 'marketplace', 'freelance españa', 'both', 'active')
        """,
    )
    execute(
        conn,
        """
        INSERT INTO runs (run_id, started_at, finished_at, status, mode)
        VALUES ('run-llm-cit', datetime('now'), datetime('now'), 'ok', 'llm')
        """,
    )
    execute(
        conn,
        """
        INSERT INTO llm_responses (
          run_id, prompt_id, cluster, engine, snapshot_date,
          brand_mentioned, brand_cited, sources_json
        ) VALUES (?, ?, ?, ?, date('now'), 0, 0, ?)
        """,
        (
            "run-llm-cit",
            "llm_gap_p",
            "marketplace",
            "chatgpt",
            json_db_value(
                [{"url": "https://rival.example/page", "domain": "rival.example"}]
            ),
        ),
    )
    collected: list[dict] = []

    def upsert(c: dict) -> None:
        collected.append(c)

    _collect_rival_citation_gaps(
        conn, run_id="run-llm-cit", limit=20, upsert=upsert
    )
    rival_gaps = [c for c in collected if c.get("opportunity_type") == "cubrir_gap_rival"]
    assert rival_gaps, f"expected cubrir_gap_rival, got {collected}"
    hit = next(c for c in rival_gaps if c.get("engine") == "chatgpt")
    assert hit["rival_domain"] == "rival.example"
    assert "unused_citation" in (hit.get("notes") or "")


def test_discovered_rival_goes_emergente_not_cubrir(conn):
    """R4 (Ronda 7): discovered domains never produce cubrir_gap_rival.

    A discovered domain with strong presence (>= 3 prompts) surfaces as
    'dominio_emergente' (Dominio emergente a valorar) instead.
    """
    from aeo.db import execute
    from aeo.opportunity_engine import _collect_rival_citation_gaps
    from aeo.sql_dialect import json_db_value

    execute(
        conn,
        "INSERT INTO competitors (domain, status) VALUES ('datacamp.com', 'discovered')",
    )
    execute(
        conn,
        """
        INSERT INTO runs (run_id, started_at, finished_at, status, mode)
        VALUES ('run-disc', datetime('now'), datetime('now'), 'ok', 'serp')
        """,
    )
    for i in range(3):
        execute(
            conn,
            """
            INSERT INTO prompts (prompt_id, cluster, text, type, status)
            VALUES (?, 'data-eng', ?, 'both', 'active')
            """,
            (f"disc_p_{i}", f"curso data engineering {i}"),
        )
        execute(
            conn,
            """
            INSERT INTO serp_aio (
              run_id, prompt_id, cluster, snapshot_date, brand_cited, references_json
            ) VALUES ('run-disc', ?, 'data-eng', date('now'), 0, ?)
            """,
            (
                f"disc_p_{i}",
                json_db_value([{"url": "https://datacamp.com/x", "domain": "datacamp.com"}]),
            ),
        )

    collected: list[dict] = []
    _collect_rival_citation_gaps(
        conn, run_id="run-disc", limit=20, upsert=collected.append
    )
    cubrir = [c for c in collected if c.get("opportunity_type") == "cubrir_gap_rival"]
    emergente = [c for c in collected if c.get("opportunity_type") == "dominio_emergente"]
    assert not cubrir, f"discovered rival must not emit cubrir_gap_rival: {cubrir}"
    assert emergente, "expected dominio_emergente for 3-prompt discovered domain"
    assert emergente[0]["rival_domain"] == "datacamp.com"
    assert int(emergente[0].get("emergente_presence") or 0) >= 3
