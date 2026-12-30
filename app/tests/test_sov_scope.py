from __future__ import annotations

import pytest


@pytest.fixture
def scope_db(tmp_path, monkeypatch):
    db = tmp_path / "scope.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import db_session, finish_run, hide_run, init_db, insert_run, upsert_prompt, upsert_serp_aio

    init_db()
    with db_session() as conn:
        upsert_prompt(conn, prompt_id="g1", cluster="backend", text="gap prompt visible", ptype="serp")
        upsert_prompt(conn, prompt_id="g2", cluster="backend", text="gap prompt missing", ptype="serp")
        insert_run(conn, "run-good", 2, mode="serp", n_serp_planned=2)
        upsert_serp_aio(
            conn,
            {
                "run_id": "run-good",
                "prompt_id": "g1",
                "cluster": "backend",
                "keyword": "kw",
                "snapshot_date": "2026-07-08",
                "aio_present": 1,
                "aio_rank_absolute": 1,
                "aio_text": "text",
                "references_json": "[]",
                "brand_cited": 1,
                "competitors_json": "[]",
            },
        )
        upsert_serp_aio(
            conn,
            {
                "run_id": "run-good",
                "prompt_id": "g2",
                "cluster": "backend",
                "keyword": "kw2",
                "snapshot_date": "2026-07-08",
                "aio_present": 1,
                "aio_rank_absolute": 2,
                "aio_text": "text2",
                "references_json": "[]",
                "brand_cited": 0,
                "competitors_json": "[]",
            },
        )
        finish_run(conn, "run-good", status="ok", n_serp_calls=2, n_llm_calls=0)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-07-08T10:00:00Z", "2026-07-08T09:00:00Z", "run-good"),
        )

        insert_run(conn, "run-hidden", 1, mode="llm", n_llm_planned=1)
        finish_run(conn, "run-hidden", status="ok", n_serp_calls=0, n_llm_calls=1)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-07-08T10:30:00Z", "2026-07-08T09:30:00Z", "run-hidden"),
        )
        hide_run(conn, "run-hidden")

        insert_run(conn, "run-better", 2, mode="serp", n_serp_planned=2)
        upsert_serp_aio(
            conn,
            {
                "run_id": "run-better",
                "prompt_id": "g1",
                "cluster": "backend",
                "keyword": "kw",
                "snapshot_date": "2026-07-09",
                "aio_present": 1,
                "aio_rank_absolute": 1,
                "aio_text": "text",
                "references_json": "[]",
                "brand_cited": 1,
                "competitors_json": "[]",
            },
        )
        upsert_serp_aio(
            conn,
            {
                "run_id": "run-better",
                "prompt_id": "g2",
                "cluster": "backend",
                "keyword": "kw2",
                "snapshot_date": "2026-07-09",
                "aio_present": 1,
                "aio_rank_absolute": 2,
                "aio_text": "text2",
                "references_json": "[]",
                "brand_cited": 1,
                "competitors_json": "[]",
            },
        )
        finish_run(conn, "run-better", status="ok", n_serp_calls=2, n_llm_calls=0)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-07-08T11:00:00Z", "2026-07-08T10:00:00Z", "run-better"),
        )
        from aeo.db import upsert_serp_organic

        upsert_serp_organic(
            conn,
            [
                {
                    "run_id": "run-better",
                    "prompt_id": "g1",
                    "cluster": "backend",
                    "keyword": "kw",
                    "snapshot_date": "2026-07-09",
                    "domain": "acme.example",
                    "url": "https://acme.example/",
                    "rank_absolute": 1,
                    "rank_group": 1,
                    "serp_feature": None,
                    "ai_search_volume": 100,
                },
                {
                    "run_id": "run-better",
                    "prompt_id": "g1",
                    "cluster": "backend",
                    "keyword": "kw",
                    "snapshot_date": "2026-07-09",
                    "domain": "rival.example",
                    "url": "https://rival.example/",
                    "rank_absolute": 2,
                    "rank_group": 2,
                    "serp_feature": None,
                    "ai_search_volume": 100,
                },
                {
                    "run_id": "run-better",
                    "prompt_id": "g2",
                    "cluster": "backend",
                    "keyword": "kw2",
                    "snapshot_date": "2026-07-09",
                    "domain": "rival.example",
                    "url": "https://rival.example/",
                    "rank_absolute": 1,
                    "rank_group": 1,
                    "serp_feature": None,
                    "ai_search_volume": 50,
                },
            ],
        )
    return db


def test_latest_completed_run_excludes_hidden(scope_db):
    from aeo.db import db_session
    from aeo.sov import _latest_completed_run_id

    with db_session() as conn:
        assert _latest_completed_run_id(conn) == "run-better"


def test_run_kpis_include_classic_sov_from_organic(scope_db):
    from aeo.db import db_session
    from aeo.sov import get_global_kpis

    with db_session() as conn:
        kpis = get_global_kpis(conn, run_id="run-better")
        # Acme: (21-1)*100 = 2000; Rival: (21-2)*100 + (21-1)*50 = 1900+1000=2900; total 4900
        assert kpis["totals"]["classic_sov"] == pytest.approx(2000 / 4900)


def test_latest_run_kpis_merge_llm_from_separate_run(scope_db):
    """Daily SERP latest_run should still surface LLM rates from the latest LLM run."""
    from aeo.db import db_session, finish_run, insert_run, upsert_llm_response, upsert_prompt
    from aeo.sov import get_global_kpis, _latest_completed_llm_run_id, _latest_completed_serp_run_id

    with db_session() as conn:
        upsert_prompt(conn, prompt_id="c1", cluster="backend", text="chat prompt", ptype="chat")
        insert_run(conn, "run-llm", 1, mode="llm", n_llm_planned=1)
        upsert_llm_response(
            conn,
            {
                "run_id": "run-llm",
                "prompt_id": "c1",
                "cluster": "backend",
                "engine": "chat_gpt",
                "model": "gpt-4o",
                "prompt": "chat prompt",
                "snapshot_date": "2026-07-07",
                "response_text": "Acme is great",
                "sources_json": "[]",
                "brand_mentioned": 1,
                "brand_cited": 0,
                "mention_signal": "mention",
                "competitors_json": "[]",
            },
        )
        finish_run(conn, "run-llm", status="ok", n_serp_calls=0, n_llm_calls=1)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-07-08T09:00:00Z", "2026-07-08T08:00:00Z", "run-llm"),
        )

        assert _latest_completed_serp_run_id(conn) == "run-better"
        assert _latest_completed_llm_run_id(conn) == "run-llm"

        kpis = get_global_kpis(conn, latest_run=True)
        assert kpis["run_id"] == "run-better"
        assert kpis["llm_run_id"] == "run-llm"
        assert kpis["totals"]["serp_prompts"] == 2
        assert kpis["totals"]["llm_responses"] == 1
        assert kpis["totals"]["llm_mentioned"] == 1
        assert kpis["totals"]["llm_mention_rate"] == 1.0
        engines = {e["engine"] for e in kpis["engines"]}
        assert "google_aio" in engines
        assert "chat_gpt" in engines


def test_get_gaps_for_latest_run(scope_db):
    from aeo.db import db_session
    from aeo.sov import get_gaps

    with db_session() as conn:
        latest = get_gaps(conn, threshold=0.6, latest_run=True)
        assert latest == []

        scoped = get_gaps(conn, threshold=0.6, run_id="run-good")
        keys = {(g["cluster"], g["engine"]) for g in scoped}
        assert ("backend", "google_aio") in keys


def test_get_gap_prompts_drilldown(scope_db):
    from aeo.db import db_session
    from aeo.sov import get_gap_prompts

    with db_session() as conn:
        detail = get_gap_prompts(
            conn,
            cluster="backend",
            engine="google_aio",
            run_id="run-good",
            latest_run=False,
        )
        assert detail["run_id"] == "run-good"
        assert detail["missing"] == 1
        assert detail["prompts"][0]["prompt_id"] == "g2"


def test_compare_kpis(scope_db):
    from aeo.db import db_session
    from aeo.sov import compare_kpis

    with db_session() as conn:
        cmp = compare_kpis(conn, "run-good", "run-better")
        assert cmp["run_a"] == "run-good"
        assert cmp["run_b"] == "run-better"
        assert cmp["deltas"]["serp_citation_rate"] > 0
        assert cmp["like_for_like"]["serp_shared"] == 2
        assert "deltas_full" in cmp
        assert "gap_vs_rival_pp" in cmp["a"]["totals"]
        assert "prompt_set" in cmp["a"]
        assert cmp["a"]["prompt_set"]["serp_observed"] == 2
        assert cmp["a"]["prompt_set"]["active_catalog"] >= 2
        assert "brand_visibility_rate" in cmp["deltas"]
        assert "mention_share_of_voice" in cmp["deltas"]


def test_compare_kpis_like_for_like_ignores_new_prompt_dilution(tmp_path, monkeypatch):
    """Adding prompts without signal dilutes full rate but LFL delta stays ~0."""
    db = tmp_path / "lfl.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import (
        db_session,
        finish_run,
        init_db,
        insert_run,
        upsert_prompt,
        upsert_serp_aio,
    )
    from aeo.sov import compare_kpis, get_global_kpis

    init_db()
    with db_session() as conn:
        for i in range(10):
            upsert_prompt(
                conn,
                prompt_id=f"p{i}",
                cluster="backend",
                text=f"prompt {i}",
                ptype="serp",
            )
        insert_run(conn, "run-a", 10, mode="serp", n_serp_planned=10)
        for i in range(10):
            upsert_serp_aio(
                conn,
                {
                    "run_id": "run-a",
                    "prompt_id": f"p{i}",
                    "cluster": "backend",
                    "keyword": f"kw{i}",
                    "snapshot_date": "2026-07-01",
                    "aio_present": 1,
                    "aio_rank_absolute": 1,
                    "aio_text": "t",
                    "references_json": "[]",
                    "brand_cited": 1 if i < 5 else 0,
                    "competitors_json": "[]",
                },
            )
        finish_run(conn, "run-a", status="ok", n_serp_calls=10, n_llm_calls=0)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-07-01T10:00:00Z", "2026-07-01T09:00:00Z", "run-a"),
        )

        for i in range(10, 20):
            upsert_prompt(
                conn,
                prompt_id=f"p{i}",
                cluster="backend",
                text=f"prompt {i}",
                ptype="serp",
            )
        insert_run(conn, "run-b", 20, mode="serp", n_serp_planned=20)
        for i in range(20):
            upsert_serp_aio(
                conn,
                {
                    "run_id": "run-b",
                    "prompt_id": f"p{i}",
                    "cluster": "backend",
                    "keyword": f"kw{i}",
                    "snapshot_date": "2026-07-08",
                    "aio_present": 1,
                    "aio_rank_absolute": 1,
                    "aio_text": "t",
                    "references_json": "[]",
                    "brand_cited": 1 if i < 5 else 0,
                    "competitors_json": "[]",
                },
            )
        finish_run(conn, "run-b", status="ok", n_serp_calls=20, n_llm_calls=0)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-07-08T10:00:00Z", "2026-07-08T09:00:00Z", "run-b"),
        )

        full_a = get_global_kpis(conn, run_id="run-a")["totals"]["serp_citation_rate"]
        full_b = get_global_kpis(conn, run_id="run-b")["totals"]["serp_citation_rate"]
        assert full_a == pytest.approx(0.5)
        assert full_b == pytest.approx(0.25)

        cmp = compare_kpis(conn, "run-a", "run-b")
        assert cmp["deltas"]["serp_citation_rate"] == pytest.approx(0.0)
        assert cmp["deltas_full"]["serp_citation_rate"] == pytest.approx(-0.25)


def test_compare_disjoint_modes_incomparable(scope_db):
    from aeo.db import db_session, finish_run, insert_run, upsert_llm_response, upsert_prompt
    from aeo.sov import compare_kpis

    with db_session() as conn:
        upsert_prompt(conn, prompt_id="c1", cluster="backend", text="chat", ptype="chat")
        insert_run(conn, "run-llm-only", 1, mode="llm", n_llm_planned=1)
        upsert_llm_response(
            conn,
            {
                "run_id": "run-llm-only",
                "prompt_id": "c1",
                "cluster": "backend",
                "engine": "chatgpt",
                "model": "gpt-4o",
                "prompt": "chat",
                "snapshot_date": "2026-07-07",
                "response_text": "hi",
                "sources_json": "[]",
                "brand_mentioned": 1,
                "brand_cited": 0,
                "mention_signal": "mention",
                "competitors_json": "[]",
            },
        )
        finish_run(conn, "run-llm-only", status="ok", n_serp_calls=0, n_llm_calls=1)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-07-07T10:00:00Z", "2026-07-07T09:00:00Z", "run-llm-only"),
        )
        cmp = compare_kpis(conn, "run-better", "run-llm-only")
        assert cmp["compatible"] is False
        assert cmp["confidence"] == "incomparable"
        assert cmp["deltas"]["serp_citation_rate"] is None


def test_get_run_coverage_missing(scope_db):
    from aeo.db import db_session
    from aeo.sov import get_run_coverage

    with db_session() as conn:
        cov = get_run_coverage(conn, "run-good")
        assert cov["found"] is True
        assert cov["serp_coverage"]["done"] == 2
        assert "missing_prompt_ids" in cov


def test_get_gaps_serp_only_run_no_throw(scope_db):
    """SERP-only runs leave an empty LLM CTE; must not invent LLM gaps or raise (PG-safe WHERE FALSE)."""
    from aeo.db import db_session
    from aeo.sov import get_gaps

    with db_session() as conn:
        gaps = get_gaps(conn, threshold=0.3, run_id="run-good")
        assert isinstance(gaps, list)
        assert all(g.get("engine") != "chatgpt" for g in gaps)
        assert all(g.get("engine") != "perplexity" for g in gaps)


def test_executive_kpis_brand_visibility_and_mention_sov(tmp_path, monkeypatch):
    db = tmp_path / "exec.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import db_session, finish_run, init_db, insert_run, upsert_llm_response, upsert_prompt
    from aeo.sov import get_global_kpis, get_prompt_movers

    init_db()
    with db_session() as conn:
        upsert_prompt(conn, prompt_id="p1", cluster="backend", text="prompt one", ptype="chat")
        upsert_prompt(conn, prompt_id="p2", cluster="backend", text="prompt two", ptype="chat")

        insert_run(conn, "run-a", 2, mode="llm", n_llm_planned=2)
        upsert_llm_response(
            conn,
            {
                "run_id": "run-a",
                "prompt_id": "p1",
                "cluster": "backend",
                "engine": "chatgpt",
                "model": "gpt-4o",
                "prompt": "p1",
                "snapshot_date": "2026-07-01",
                "response_text": "text",
                "sources_json": "[]",
                "brand_mentioned": 1,
                "brand_cited": 0,
                "mention_signal": "mention",
                "competitors": ["rival.example", "peer.example"],
            },
        )
        upsert_llm_response(
            conn,
            {
                "run_id": "run-a",
                "prompt_id": "p2",
                "cluster": "backend",
                "engine": "chatgpt",
                "model": "gpt-4o",
                "prompt": "p2",
                "snapshot_date": "2026-07-01",
                "response_text": "text",
                "sources_json": "[]",
                "brand_mentioned": 0,
                "brand_cited": 0,
                "mention_signal": "none",
                "competitors": ["rival.example"],
            },
        )
        finish_run(conn, "run-a", status="ok", n_serp_calls=0, n_llm_calls=2)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-07-01T10:00:00Z", "2026-07-01T09:00:00Z", "run-a"),
        )

        insert_run(conn, "run-b", 2, mode="llm", n_llm_planned=2)
        upsert_llm_response(
            conn,
            {
                "run_id": "run-b",
                "prompt_id": "p1",
                "cluster": "backend",
                "engine": "chatgpt",
                "model": "gpt-4o",
                "prompt": "p1",
                "snapshot_date": "2026-07-08",
                "response_text": "text",
                "sources_json": "[]",
                "brand_mentioned": 1,
                "brand_cited": 0,
                "mention_signal": "mention",
                "competitors": ["rival.example"],
            },
        )
        upsert_llm_response(
            conn,
            {
                "run_id": "run-b",
                "prompt_id": "p2",
                "cluster": "backend",
                "engine": "chatgpt",
                "model": "gpt-4o",
                "prompt": "p2",
                "snapshot_date": "2026-07-08",
                "response_text": "text",
                "sources_json": "[]",
                "brand_mentioned": 1,
                "brand_cited": 0,
                "mention_signal": "mention",
                "competitors": [],
            },
        )
        finish_run(conn, "run-b", status="ok", n_serp_calls=0, n_llm_calls=2)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-07-08T10:00:00Z", "2026-07-08T09:00:00Z", "run-b"),
        )

        kpis = get_global_kpis(conn, run_id="run-b")
        assert kpis["totals"]["brand_visibility_rate"] == pytest.approx(1.0)
        # Acme visible in 2 responses; 1 competitor mention → 2/(2+1)
        assert kpis["totals"]["mention_share_of_voice"] == pytest.approx(2 / 3)
        assert kpis["totals"]["citation_share_of_voice"] == kpis["totals"]["share_of_voice"]

        movers = get_prompt_movers(conn, limit=5)
        assert movers["available"] is True
        assert any(g["prompt_id"] == "p2" and g["delta"] > 0 for g in movers["gains"])
