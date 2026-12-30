"""Tests for aeo-export-v1 monthly JSON (additive to markdown)."""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "export_monthly.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import db_session, init_db, migrate_db
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    migrate_db()
    with db_session() as c:
        yield c
    clear_settings_cache()


def _seed_export_month(conn) -> None:
    from aeo.db import (
        finish_run,
        insert_run,
        upsert_llm_response,
        upsert_prompt,
        upsert_serp_aio,
    )

    upsert_prompt(
        conn,
        prompt_id="h2_mobile-developer_005",
        cluster="backend",
        text="¿Cómo contratar un mobile developer freelance?",
        ptype="both",
    )
    upsert_prompt(
        conn,
        prompt_id="ge_001",
        cluster="genericos",
        text="mejores plataformas freelance España",
        ptype="both",
    )
    upsert_prompt(
        conn,
        prompt_id="br_007",
        cluster="marca",
        text="opiniones sobre Acme",
        ptype="both",
    )

    insert_run(conn, "run-export-jul", 3, mode="all", n_llm_planned=3)

    upsert_serp_aio(
        conn,
        {
            "run_id": "run-export-jul",
            "prompt_id": "h2_mobile-developer_005",
            "cluster": "backend",
            "keyword": "mobile developer",
            "snapshot_date": "2026-07-10",
            "aio_present": 1,
            "brand_cited": 1,
            "references": [
                {
                    "domain": "acme.example",
                    "url": "https://blog.acme.example/precio-contratar-programador-freelance",
                },
                {"domain": "rival.example", "url": "https://rival.example/x"},
            ],
            "competitors": ["rival.example"],
        },
    )
    upsert_serp_aio(
        conn,
        {
            "run_id": "run-export-jul",
            "prompt_id": "ge_001",
            "cluster": "genericos",
            "keyword": "plataformas",
            "snapshot_date": "2026-07-12",
            "aio_present": 1,
            "brand_cited": 1,
            "references": [
                {
                    "domain": "acme.example",
                    "url": "https://www.acme.example/",
                },
                {
                    "domain": "acme.example",
                    "url": "https://www.acme.example/",
                },
                {"domain": "peer.example", "url": "https://peer.example/x"},
            ],
            "competitors": ["peer.example"],
        },
    )
    upsert_serp_aio(
        conn,
        {
            "run_id": "run-export-jul",
            "prompt_id": "br_007",
            "cluster": "marca",
            "keyword": "acme",
            "snapshot_date": "2026-07-14",
            "aio_present": 1,
            "brand_cited": 0,
            "references": [{"domain": "rival.example", "url": "https://rival.example/y"}],
            "competitors": ["rival.example"],
        },
    )

    # LLM cites own URL (must appear in export even alongside many AIO rows)
    upsert_llm_response(
        conn,
        {
            "run_id": "run-export-jul",
            "prompt_id": "h2_mobile-developer_005",
            "cluster": "backend",
            "engine": "chatgpt",
            "model": "gpt-4o",
            "prompt": "mobile",
            "snapshot_date": "2026-07-10",
            "response_text": "Acme…",
            "sources": [
                {
                    "domain": "acme.example",
                    "url": "https://www.acme.example/ia-data/desarrollador-ia",
                }
            ],
            "brand_mentioned": 1,
            "brand_cited": 1,
            "mention_signal": "citation",
            "competitors": [],
        },
    )
    upsert_llm_response(
        conn,
        {
            "run_id": "run-export-jul",
            "prompt_id": "ge_001",
            "cluster": "genericos",
            "engine": "chatgpt",
            "model": "gpt-4o",
            "prompt": "plataformas",
            "snapshot_date": "2026-07-12",
            "response_text": "text",
            "sources": [],
            "brand_mentioned": 1,
            "brand_cited": 0,
            "mention_signal": "mention",
            "competitors": ["rival.example"],
        },
    )
    upsert_llm_response(
        conn,
        {
            "run_id": "run-export-jul",
            "prompt_id": "br_007",
            "cluster": "marca",
            "engine": "perplexity",
            "model": "sonar",
            "prompt": "acme",
            "snapshot_date": "2026-07-14",
            "response_text": "text",
            "sources": [],
            "brand_mentioned": 0,
            "brand_cited": 0,
            "mention_signal": "none",
            "competitors": [],
        },
    )
    finish_run(conn, "run-export-jul", status="ok", n_serp_calls=3, n_llm_calls=3)


_REQUIRED_TOP_KEYS = [
    "schema",
    "tool_version",
    "generated_at",
    "period",
    "prompt_base",
    "indicators",
    "citations",
    "competitors",
    "cited_urls",
    "movers",
    "actions",
    "coverage",
]

_INDICATOR_KEYS = [
    "brand_visibility_pct",
    "mention_share_pct",
    "citation_sov_pct",
    "classic_serp_sov_pct",
    "aio_availability_pct",
    "brand_citation_in_aio_pct",
    "llm_mentions_pct",
    "llm_citations_pct",
]


_NUMERIC_LEAF_KEYS = frozenset(
    {
        "value",
        "prev",
        "delta_pp",
        "own",
        "universe",
        "citation_sov_pct",
        "own_prev",
        "universe_prev",
        "share_pct",
        "from",
        "to",
        "threshold_pp",
        "prompts",
        "prompts_added_this_month",
        "position",
    }
)


def _assert_no_string_numbers(obj: Any, path: str = "$") -> None:
    """Percent/count fields must be JSON numbers, not numeric strings."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            # `citations` is a block at top-level and an int on rows — only leaf ints
            if k == "citations" and not isinstance(v, dict):
                if v is not None and not isinstance(v, (int, float)):
                    raise AssertionError(
                        f"{path}.{k} should be number|null, got {type(v)}={v!r}"
                    )
            elif k in _NUMERIC_LEAF_KEYS:
                if v is not None and not isinstance(v, (int, float)):
                    raise AssertionError(
                        f"{path}.{k} should be number|null, got {type(v)}={v!r}"
                    )
            _assert_no_string_numbers(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _assert_no_string_numbers(item, f"{path}[{i}]")


def test_export_schema_types_and_sov_coherence(conn):
    from aeo.export_monthly import assert_citation_sov_coherence
    from aeo.reports import build_executive_report

    _seed_export_month(conn)
    report = build_executive_report(conn, grain="month", period="2026-07")
    export = report["export"]
    assert export is not None
    assert export["schema"] == "aeo-export-v1"
    for key in _REQUIRED_TOP_KEYS:
        assert key in export, f"missing {key}"

    assert export["period"]["month"] == "2026-07"
    assert export["period"]["start"] == "2026-07-01"
    assert export["period"]["end"] == "2026-07-31"
    assert isinstance(export["tool_version"], str)
    assert export["generated_at"].endswith("Z")

    pb = export["prompt_base"]
    assert pb["prompts"] == 3
    assert isinstance(pb["weights_version"], str)
    assert pb["weights_version"] != ""
    assert "google_aio" in pb["engines"]
    assert isinstance(pb["families"], list)
    fam_ids = {f["id"] for f in pb["families"]}
    assert fam_ids == {"h2", "ge", "br"}
    assert all(isinstance(f["prompts"], int) for f in pb["families"])

    ind_by_key = {i["key"]: i for i in export["indicators"]}
    assert list(ind_by_key) == _INDICATOR_KEYS or set(ind_by_key) == set(_INDICATOR_KEYS)
    for key in _INDICATOR_KEYS:
        row = ind_by_key[key]
        assert isinstance(row["value"], (int, float))
        assert row["unit"] == "pct"
        assert "definition" in row

    cites = export["citations"]
    assert isinstance(cites["own"], int)
    assert isinstance(cites["universe"], int)
    assert cites["own"] >= 1
    assert cites["universe"] >= cites["own"]
    assert_citation_sov_coherence(
        own=cites["own"],
        universe=cites["universe"],
        citation_sov_pct=cites["citation_sov_pct"],
    )
    derived = cites["own"] / cites["universe"] * 100
    assert abs(derived - cites["citation_sov_pct"]) < 0.15

    assert any(c.get("is_self") for c in export["competitors"])
    for c in export["competitors"]:
        assert isinstance(c["citations"], int)
        assert isinstance(c["share_pct"], (int, float))

    urls = export["cited_urls"]
    assert urls
    engines = {u["engine"] for u in urls}
    assert "google_aio" in engines
    assert "chatgpt" in engines
    homepage = [
        u
        for u in urls
        if u["url"] == "https://www.acme.example/" and u["engine"] == "google_aio"
    ]
    assert homepage and homepage[0]["citations"] == 2
    assert any(u.get("prompt_text") for u in urls)
    assert all(u["position"] is None for u in urls)

    assert export["movers"]["threshold_pp"] == 0.5
    assert isinstance(export["actions"], list)
    assert "url_detail_engines" in export["coverage"]
    assert export["coverage"]["notes"]

    _assert_no_string_numbers(export)

    # Week grain: no monthly export
    week_report = build_executive_report(conn, grain="week")
    assert week_report.get("export") is None


def test_markdown_unchanged_by_export(conn):
    """Export must not alter markdown assembly (importer contract)."""
    from aeo.reports import build_executive_report, render_executive_markdown

    _seed_export_month(conn)
    report = build_executive_report(conn, grain="month", period="2026-07")
    rebuilt = render_executive_markdown(
        grain=report["grain"],
        period=report["period"],
        previous=report["previous_period"],
        narrative=report["narrative"],
        totals=(report["kpis"] or {}).get("totals") or {},
        deltas=(report["compare"] or {}).get("deltas") or {},
        movers=report.get("prompt_movers"),
        owned=report.get("owned_citations") or [],
        period_closed=bool(report.get("period_closed")),
    )
    assert report["markdown"] == rebuilt
    assert report["markdown"].startswith("# Resumen mensual AEO — 2026-07")
    assert "## Indicadores" in report["markdown"]
    assert "Citation SoV:" in report["markdown"]
    # Markdown still uses · separator for owned URLs
    if "Contenido citable" in report["markdown"]:
        assert " · " in report["markdown"]


def test_citation_sov_coherence_raises():
    from aeo.export_monthly import assert_citation_sov_coherence

    with pytest.raises(ValueError, match="coherence failed"):
        assert_citation_sov_coherence(own=1, universe=100, citation_sov_pct=50.0)
