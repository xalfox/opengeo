from __future__ import annotations

import json

import pytest

from aeo.research import (
    is_hard_duplicate,
    rank_prompt_suggestions,
    relevance_to_seed,
    score_candidate,
    soft_similarity,
)


def test_relevance_exact_contains():
    assert relevance_to_seed("react freelance", "contratar react freelance españa") == 1.0


def test_relevance_word_overlap():
    score = relevance_to_seed("desarrollador react", "cuanto cuesta un desarrollador react")
    assert score >= 0.5


def test_relevance_unrelated_low():
    assert relevance_to_seed("desarrollador react", "marketing digital") < 0.5


def test_hard_duplicate_exact_and_near():
    catalog = "¿Cuáles son las mejores opciones para react freelance?"
    assert is_hard_duplicate(catalog, catalog)
    assert is_hard_duplicate(
        "cuales son las mejores opciones para react freelance",
        catalog,
    )
    assert is_hard_duplicate(
        catalog,
        "¿Cuáles son las mejores opciones para react freelance?",
    )


def test_related_prompts_not_hard_duplicates():
    catalog = "¿Cuáles son las mejores opciones para react freelance?"
    related = "¿En qué plataformas contratar un desarrollador react freelance?"
    cuanto = "¿Cuánto cobra un desarrollador react freelance en España?"
    assert not is_hard_duplicate(related, catalog)
    assert not is_hard_duplicate(cuanto, catalog)
    # May still be soft-similar depending on overlap; must not force hard dup
    assert soft_similarity(related, catalog) < 1.0


def test_score_candidate_weights():
    high = score_candidate(
        {"ai_volume": 1000, "google_volume": 500, "relevance": 1.0, "sample_questions": ["q"]},
        max_ai=1000,
        max_google=500,
    )
    low = score_candidate(
        {"ai_volume": 10, "google_volume": 10, "relevance": 0.1, "sample_questions": []},
        max_ai=1000,
        max_google=500,
    )
    assert high > low


def test_research_session_roundtrip(tmp_path, monkeypatch):
    db = tmp_path / "research.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import db_session, get_research_session, init_db, save_research_session

    init_db()
    candidates = [
        {
            "keyword": "react freelance",
            "google_volume": 100,
            "ai_volume": 200,
            "score": 0.8,
            "relevance": 1.0,
            "sources": ["suggestions"],
            "sample_questions": [],
        }
    ]
    landscape = {"keyword": "react freelance", "paid": [], "organic": [], "competitor_domains": ["rival.com"]}
    prompts = [{"kind": "proposed", "role": "main", "text": "¿Mejores react freelance?", "score": 0.9}]
    source_counts = {"seed": 1, "suggestions": 1, "related": 0, "llm_mentions": 0, "serp_paa": 0, "serp_related": 0}
    with db_session() as conn:
        save_research_session(
            conn,
            session_id="sess-1",
            seed_keyword="react freelance",
            cluster="frontend",
            strategy="focused",
            candidates=candidates,
            cost_usd=0.12,
            location_code=2724,
            language_code="es",
            landscape=landscape,
            prompt_suggestions=prompts,
            source_counts=source_counts,
        )

    with db_session() as conn:
        loaded = get_research_session(conn, "sess-1")
    assert loaded is not None
    assert loaded["seed_keyword"] == "react freelance"
    assert loaded["candidates"][0]["keyword"] == "react freelance"
    assert loaded["landscape"]["competitor_domains"] == ["rival.com"]
    assert loaded["prompt_suggestions"][0]["kind"] == "proposed"
    assert loaded["source_counts"]["suggestions"] == 1
    assert json.loads(json.dumps(loaded["candidates"])) == candidates


def test_rank_prompt_suggestions_marks_duplicates():
    catalog = [
        {
            "kind": "catalog",
            "prompt_id": "fe_001",
            "text": "¿Cuáles son las mejores opciones para react freelance?",
            "score": 0.9,
        }
    ]
    proposed = [
        {
            "kind": "proposed",
            "role": "main",
            "chat": "¿Cuáles son las mejores opciones para react freelance?",
            "serp": "react freelance",
            "text": "¿Cuáles son las mejores opciones para react freelance?",
            "score": 0.95,
            "rationale": "main",
            "duplicate_of": None,
        },
        {
            "kind": "proposed",
            "role": "related",
            "chat": "¿En qué plataformas contratar un desarrollador react freelance?",
            "serp": "plataformas react freelance",
            "text": "¿En qué plataformas contratar un desarrollador react freelance?",
            "score": 0.88,
            "rationale": "related",
            "duplicate_of": None,
        },
    ]
    ranked = rank_prompt_suggestions(catalog, proposed)
    exact = next(p for p in ranked if p["kind"] == "proposed" and "mejores opciones" in (p.get("chat") or ""))
    related = next(p for p in ranked if p["kind"] == "proposed" and "plataformas" in (p.get("chat") or ""))
    assert exact.get("duplicate_of") == "fe_001"
    assert exact.get("recommendation") == "duplicate"
    assert related.get("duplicate_of") is None
    # Soft similar is optional; hard must stay clear for topical variants
    assert related.get("similar_to") in (None, "fe_001")
    catalog_row = next(p for p in ranked if p["kind"] == "catalog")
    assert catalog_row.get("recommendation") == "tracked"
    if related.get("similar_to"):
        assert related.get("recommendation") == "review"
    else:
        assert related.get("recommendation") in ("track", "review")


def test_fallback_reverse_prompts_includes_main():
    from aeo.research import _fallback_reverse_prompts

    rows = _fallback_reverse_prompts("react freelance", paa=["cuanto cobra un react"], samples=[])
    assert rows[0]["role"] == "main"
    assert "react freelance" in rows[0]["serp"]


def test_monthly_spend_includes_research(tmp_path, monkeypatch):
    """Research sessions must draw from the same monthly pot as runs."""
    db = tmp_path / "spend.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import (
        db_session,
        finish_run,
        init_db,
        insert_run,
        monthly_spend_usd,
        save_research_session,
    )

    init_db()
    with db_session() as conn:
        insert_run(conn, "serp-2099-01-01", 10, mode="serp", cost_estimated_usd=2.0)
        assert monthly_spend_usd(conn) == pytest.approx(2.0)  # running run counts
        finish_run(conn, "serp-2099-01-01", status="ok", cost_estimated_usd=2.0)
        save_research_session(
            conn,
            session_id="sess-spend",
            seed_keyword="freelance",
            cluster="backend",
            strategy="focused",
            candidates=[],
            cost_usd=0.5,
            location_code=2724,
            language_code="es",
        )
        assert monthly_spend_usd(conn) == pytest.approx(2.5)


def test_mention_questions_bucket_is_a_dict():
    import inspect

    from aeo.research import discover_keywords, record_mention_question

    bucket: dict[str, list[str]] = {}
    record_mention_question(bucket, {"keyword": "Certificaciones de IA", "questions": ["¿cuál?"]})
    assert bucket["certificaciones de ia"] == ["¿cuál?"]
    src = inspect.getsource(discover_keywords)
    assert "mention_questions: dict[str, list[str]] = {}" in src


def test_research_raw_survives_preview_patch(tmp_path, monkeypatch):
    db = tmp_path / "raw.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import (
        db_session,
        get_research_raw,
        get_research_session,
        init_db,
        patch_research_preview,
        save_research_raw,
        save_research_session,
    )

    init_db()
    raw = {"phases": [{"phase": "mentions", "ok": True, "cost_usd": 0.01, "error": None, "body": {"tasks": [1]}}], "openrouter": None}
    with db_session() as conn:
        save_research_session(
            conn,
            session_id="sess-raw",
            seed_keyword="certificaciones de ia",
            cluster="backend",
            strategy="focused",
            candidates=[{"keyword": "certificaciones de ia", "score": 0.4}],
            cost_usd=0.1,
            location_code=2724,
            language_code="es",
            landscape={"keyword": "certificaciones de ia"},
            prompt_suggestions=[],
            source_counts={},
        )
        save_research_raw(conn, "sess-raw", raw)
        loaded = get_research_session(conn, "sess-raw")
        assert loaded is not None
        assert "research_raw_json" not in loaded
        assert loaded["has_raw"] is True
        assert "phases" not in loaded
        patch_research_preview(
            conn,
            "sess-raw",
            candidates=[{"keyword": "solo una", "score": 0.2}],
        )
        again = get_research_session(conn, "sess-raw")
        assert again is not None
        assert again["candidates"][0]["keyword"] == "solo una"
        assert get_research_raw(conn, "sess-raw")["phases"][0]["phase"] == "mentions"


def test_metric_impact_of_new_candidates(tmp_path, monkeypatch):
    db = tmp_path / "impact.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import (
        db_session,
        execute,
        init_db,
        insert_run,
        upsert_prompt,
        upsert_serp_aio,
    )
    from aeo.sov import (
        _active_catalog_count,
        _get_global_kpis_for_run,
        _latest_run_id,
        metric_impact_for_prompts,
    )

    init_db()
    run_id = "2026-W01"
    with db_session() as conn:
        insert_run(conn, run_id, 10, mode="all", scope="all", n_serp_planned=10, n_llm_planned=0)
        execute(
            conn,
            "UPDATE runs SET status = 'ok', finished_at = ? WHERE run_id = ?",
            ("2026-01-06T00:00:00+00:00", run_id),
        )
        for i in range(10):
            upsert_serp_aio(
                conn,
                {
                    "run_id": run_id,
                    "prompt_id": f"p{i}",
                    "cluster": "backend",
                    "keyword": f"kw {i}",
                    "snapshot_date": "2026-01-05",
                    "aio_present": 1,
                    "brand_cited": 0,
                    "references": [],
                    "competitors": [],
                },
            )
        before = _get_global_kpis_for_run(conn, run_id)["totals"]
        catalog_before = _active_catalog_count(conn)
        upsert_prompt(
            conn,
            prompt_id="be_res_x_chat",
            cluster="backend",
            text="¿Qué certificaciones de IA valen la pena?",
            ptype="chat",
            status="candidate",
            ai_search_volume=20,
        )
        upsert_prompt(
            conn,
            prompt_id="be_res_x_serp",
            cluster="backend",
            text="certificaciones de ia",
            ptype="serp",
            status="candidate",
            google_search_volume=40,
        )
        assert _active_catalog_count(conn) == catalog_before
        pair = [
            {"prompt_id": "be_res_x_chat", "type": "chat", "status": "candidate"},
            {"prompt_id": "be_res_x_serp", "type": "serp", "status": "candidate"},
        ]
        impact = metric_impact_for_prompts(conn, pair)
        assert impact["now"]["active_catalog_delta"] == 2
        assert impact["next_weekly"]["serp_prompts_delta"] == 1
        assert impact["next_weekly"]["llm_responses_delta"] == 3
        assert impact["next_weekly"]["overlap_if_added"] == round(10 / 12, 4)
        assert impact["next_weekly"]["comparable_if_added"] is True
        assert impact["manual_execute"]["enters_headline_kpis"] is False
        many = [{"prompt_id": f"extra{i}", "type": "chat", "status": "candidate"} for i in range(4)]
        diluted = metric_impact_for_prompts(conn, many)
        assert diluted["next_weekly"]["overlap_if_added"] < 0.8
        assert diluted["next_weekly"]["comparable_if_added"] is False
        execute(
            conn,
            "UPDATE prompts SET status = 'active' WHERE prompt_id IN (?, ?)",
            ("be_res_x_chat", "be_res_x_serp"),
        )
        assert _active_catalog_count(conn) == catalog_before + 2
        after = _get_global_kpis_for_run(conn, run_id)["totals"]
        assert after["serp_citation_rate"] == before["serp_citation_rate"]
        assert after["aio_present_rate"] == before["aio_present_rate"]
        insert_run(conn, "serp-manual-later", 1, mode="serp", scope="prompts", n_serp_planned=1)
        execute(
            conn,
            "UPDATE runs SET status = 'ok', finished_at = ? WHERE run_id = ?",
            ("2026-11-01T00:00:00+00:00", "serp-manual-later"),
        )
        assert _latest_run_id(conn, serp=True) == run_id
