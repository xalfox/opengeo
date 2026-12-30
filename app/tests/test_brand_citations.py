"""Brand citation index snapshots. No live DataForSEO calls."""

from __future__ import annotations

import asyncio

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "brand.db"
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


def _metrics(mentions: int, volume: int, cost: float = 0.101) -> dict:
    return {
        "cost": cost,
        "tasks": [
            {
                "cost": cost,
                "result": [
                    {
                        "aggregated_metrics": {
                            "total": {"mentions": mentions, "ai_search_volume": volume}
                        },
                        "items": [],
                    }
                ],
            }
        ],
    }


def _page(items: list[dict], total: int, cost: float = 0.11) -> dict:
    return {
        "cost": cost,
        "tasks": [
            {
                "result": [
                    {
                        "total_count": total,
                        "items_count": len(items),
                        "search_after_token": "token",
                        "items": items,
                    }
                ]
            }
        ],
    }


def _item(question: str, answer: str, sources: list[dict], volume: int = 100) -> dict:
    return {
        "platform": "google",
        "model_name": "google_ai_overview",
        "language_code": "es",
        "question": question,
        "answer": answer,
        "ai_search_volume": volume,
        "sources": sources,
    }


class FakeMentions:
    def __init__(self, metrics: dict, pages: list[dict]):
        self.metrics = metrics
        self.pages = pages
        self.metric_calls = 0
        self.search_calls = 0

    async def llm_mentions_target_metrics(self, tasks: list[dict]) -> dict:
        self.metric_calls += 1
        assert tasks[0]["platform"] == "google"
        assert tasks[0]["location_code"] == 2724
        target = tasks[0]["target"][0]
        assert target["domain"] == "acme.example"
        assert target["search_scope"] == ["sources"]
        assert target["include_subdomains"] is True
        return self.metrics

    async def llm_mentions_search_mentions(self, tasks: list[dict]) -> dict:
        self.search_calls += 1
        assert tasks[0]["order_by"] == ["ai_search_volume,desc"]
        page = self.pages[self.search_calls - 1]
        return page


def _sources() -> list[dict]:
    return [
        {
            "domain": "blog.acme.example",
            "url": "https://blog.acme.example/guia",
            "title": "Guía",
            "snippet": "Cómo contratar",
            "rank": 1,
            "source_name": "Acme",
        },
        {
            "domain": "www.linkedin.com",
            "url": "https://www.linkedin.com/company/acme",
            "title": "Acme",
            "snippet": "Empresa",
            "rank": 4,
            "source_name": "LinkedIn",
        },
        {
            "domain": "www.youtube.com",
            "url": "https://www.youtube.com/watch?v=abc",
            "title": "Video",
            "snippet": "Otro",
            "rank": 2,
            "source_name": "YouTube",
        },
        {
            "domain": "rival.example",
            "url": "https://rival.example/x",
            "title": "Rival",
            "snippet": "Rival",
            "rank": 3,
            "source_name": "Rival",
        },
    ]


@pytest.fixture
def owned_linkedin(monkeypatch):
    """The public fork seeds no owned profiles; declare the brand's LinkedIn page."""
    from aeo import domain_roles

    monkeypatch.setattr(domain_roles, "_cache", [("linkedin.com/company/acme", "owned")])


def test_parse_metrics_and_owned_flags(owned_linkedin):
    from aeo.brand_citations import coverage_text, parse_mention_item, parse_target_metrics

    parsed = parse_target_metrics(_metrics(228, 53760))
    assert parsed == {"total_mentions": 228, "ai_search_volume": 53760}
    item = parse_mention_item(_item("pregunta", "respuesta larga", _sources(), 80))
    owned = {src["domain"]: src["is_owned"] for src in item["sources"]}
    assert owned["blog.acme.example"] is True
    assert owned["linkedin.com"] is True
    assert owned["youtube.com"] is False
    assert owned["rival.example"] is False
    assert item["answer"] == "respuesta larga"
    assert coverage_text(1000, 4200, truncated=True) == "1.000 de 4.200, ordenadas por volumen AI"
    assert coverage_text(12, 12, truncated=False) == "12 de 12"


def test_snapshot_keeps_owned_detail_and_weekly_delta(conn, owned_linkedin):
    from aeo.brand_citations import (
        brand_citation_report,
        collect_brand_citations,
        list_brand_domains,
        list_brand_page_events,
        list_brand_pages,
    )
    from aeo.db import fetch_all

    first = FakeMentions(
        _metrics(10, 1000),
        [
            _page(
                [_item("q1", "respuesta uno", _sources(), 80)],
                total=1,
            )
        ],
    )
    saved = asyncio.run(
        collect_brand_citations(
            client=first,
            week="2026-W36",
            market_id="es",
            run_id="2026-W36",
            conn=conn,
        )
    )
    assert saved["status"] == "ok"
    flags = {
        (row["domain"], row["url"]): row["is_owned"]
        for row in fetch_all(conn, "SELECT domain, url, is_owned FROM brand_citation_sources")
    }
    assert flags[("blog.acme.example", "https://blog.acme.example/guia")] == 1
    assert flags[("linkedin.com", "https://www.linkedin.com/company/acme")] == 1
    assert flags[("youtube.com", "https://www.youtube.com/watch?v=abc")] == 0
    assert flags[("rival.example", "https://rival.example/x")] == 0

    second_sources = [
        {
            "domain": "acme.example",
            "url": "https://acme.example/nueva",
            "title": "Nueva",
            "snippet": "Pieza nueva",
            "rank": 2,
            "source_name": "Acme",
        }
    ]
    second = FakeMentions(
        _metrics(14, 1400),
        [_page([_item("q2", "respuesta dos", second_sources, 90)], total=1)],
    )
    asyncio.run(
        collect_brand_citations(
            client=second,
            week="2026-W37",
            market_id="es",
            run_id="2026-W37",
            conn=conn,
        )
    )
    report = brand_citation_report(conn, grain="week", period="2026-W37", market_id="es")
    assert report["available"] is True
    assert report["total_mentions"] == 14
    assert report["ai_search_volume"] == 1400
    assert report["delta_mentions"] == 4
    assert report["previous_week"] == "2026-W36"
    assert report["new_urls"] == 1
    assert report["lost_urls"] == 2
    assert report["label"] == "Índice Google AI Overview, España"
    from aeo.schedule import monday_of_iso_week

    monday = monday_of_iso_week("2026-W37")
    month = f"{monday.year:04d}-{monday.month:02d}"
    month_report = brand_citation_report(conn, grain="month", period=month, market_id="es")
    assert month_report["available"] is True
    assert month_report["week"] == "2026-W37"

    domains = list_brand_domains(conn, week="2026-W36", market_id="es")["items"]
    names = {row["domain"] for row in domains}
    assert names == {"blog.acme.example", "linkedin.com"}
    blog = next(row for row in domains if row["domain"] == "blog.acme.example")
    assert blog["citations"] == 1
    assert blog["best_rank"] == 1

    pages = list_brand_pages(conn, domain="blog.acme.example", week="2026-W36", market_id="es")
    assert pages["items"][0]["url"] == "https://blog.acme.example/guia"
    events = list_brand_page_events(
        conn, url="https://blog.acme.example/guia", week="2026-W36", market_id="es"
    )
    assert events["items"][0]["question"] == "q1"
    assert events["items"][0]["answer"] == "respuesta uno"
    assert "youtube.com" not in names
    assert "rival.example" not in names


def test_detail_stops_at_row_cap(conn, monkeypatch):
    from aeo.brand_citations import brand_citation_report, collect_brand_citations
    from aeo.settings import clear_settings_cache

    monkeypatch.setenv("BRAND_CITATIONS_MAX_ROWS", "1")
    clear_settings_cache()
    client = FakeMentions(
        _metrics(5, 500),
        [
            _page([_item("solo", "una", _sources()[:1], 10)], total=5),
            _page([_item("no", "debe pedirse", _sources()[:1], 1)], total=5),
        ],
    )
    saved = asyncio.run(
        collect_brand_citations(
            client=client, week="2026-W37", market_id="es", run_id="2026-W37", conn=conn
        )
    )
    assert client.search_calls == 1
    assert saved["truncated"] is True
    assert saved["rows_stored"] == 1
    report = brand_citation_report(conn, grain="week", period="2026-W37", market_id="es")
    assert report["coverage_text"] == "1 de 5, ordenadas por volumen AI"
    assert report["truncated"] is True


def test_brand_citation_due_skips_this_november_15():
    from datetime import date

    from aeo.brand_citations import brand_citation_due

    assert brand_citation_due(date(2026, 11, 12)) is False
    assert brand_citation_due(date(2026, 11, 15)) is False
    assert brand_citation_due(date(2026, 11, 28)) is False
    assert brand_citation_due(date(2026, 11, 30)) is True
    assert brand_citation_due(date(2026, 12, 15)) is True
    assert brand_citation_due(date(2026, 12, 31)) is True


def test_ignore_budget_still_collects(conn, monkeypatch):
    from aeo.brand_citations import collect_brand_citations
    from aeo.settings import clear_settings_cache

    monkeypatch.setenv("WEEKLY_BUDGET_EUR", "0.01")
    clear_settings_cache()
    client = FakeMentions(_metrics(3, 30), [_page([_item("q", "a", _sources()[:1], 4)], total=1)])
    saved = asyncio.run(
        collect_brand_citations(
            client=client,
            week="2026-W46",
            market_id="es",
            run_id="brand-2026-W46",
            conn=conn,
            ignore_budget=True,
        )
    )
    assert client.metric_calls == 1
    assert saved["status"] == "ok"
    assert saved["total_mentions"] == 3


def test_budget_skip_does_not_call_the_api(conn, monkeypatch):
    from aeo.brand_citations import collect_brand_citations
    from aeo.db import fetch_one
    from aeo.settings import clear_settings_cache

    monkeypatch.setenv("WEEKLY_BUDGET_EUR", "0.01")
    clear_settings_cache()
    client = FakeMentions(_metrics(1, 1), [_page([], total=0)])
    saved = asyncio.run(
        collect_brand_citations(
            client=client, week="2026-W37", market_id="es", run_id="2026-W37", conn=conn
        )
    )
    assert client.metric_calls == 0
    assert client.search_calls == 0
    assert saved["status"] == "skipped_budget"
    row = fetch_one(
        conn,
        "SELECT status FROM brand_citation_snapshots WHERE week = ?",
        ("2026-W37",),
    )
    assert row["status"] == "skipped_budget"


def test_mentions_error_keeps_prompt_run_and_previous_snapshot(conn, monkeypatch):
    from aeo.brand_citations import collect_brand_citations, guarded_collect_brand_citations
    from aeo.db import execute, fetch_one, insert_run

    insert_run(conn, "2026-W37", 1, mode="all", cadence="weekly")
    execute(conn, "UPDATE runs SET status = 'ok' WHERE run_id = ?", ("2026-W37",))

    class Boom:
        async def llm_mentions_target_metrics(self, tasks: list[dict]) -> dict:
            raise RuntimeError("dfs down")

        async def llm_mentions_search_mentions(self, tasks: list[dict]) -> dict:
            raise RuntimeError("dfs down")

    failed = asyncio.run(
        collect_brand_citations(
            client=Boom(), week="2026-W37", market_id="es", run_id="2026-W37", conn=conn
        )
    )
    assert failed["status"] == "error"
    assert fetch_one(conn, "SELECT status FROM runs WHERE run_id = ?", ("2026-W37",))["status"] == "ok"
    assert (
        fetch_one(
            conn,
            "SELECT status FROM brand_citation_snapshots WHERE week = ?",
            ("2026-W37",),
        )["status"]
        == "error"
    )

    ok = FakeMentions(_metrics(3, 30), [_page([_item("q", "a", _sources()[:1])], total=1)])
    asyncio.run(
        collect_brand_citations(
            client=ok, week="2026-W37", market_id="es", run_id="2026-W37", conn=conn
        )
    )
    again = asyncio.run(
        collect_brand_citations(
            client=Boom(), week="2026-W37", market_id="es", run_id="2026-W37", conn=conn
        )
    )
    assert again["status"] == "error"
    assert again["kept_previous"] is True
    kept = fetch_one(
        conn,
        "SELECT status, total_mentions FROM brand_citation_snapshots WHERE week = ?",
        ("2026-W37",),
    )
    assert kept["status"] == "ok"
    assert kept["total_mentions"] == 3
    assert fetch_one(conn, "SELECT status FROM runs WHERE run_id = ?", ("2026-W37",))["status"] == "ok"

    async def _raise(**kwargs):
        raise RuntimeError("unguarded")

    monkeypatch.setattr("aeo.brand_citations.collect_brand_citations", _raise)
    guarded = asyncio.run(
        guarded_collect_brand_citations(
            client=Boom(), week="2026-W37", market_id="es", run_id="2026-W37", conn=conn
        )
    )
    assert guarded["status"] == "error"
    assert fetch_one(conn, "SELECT status FROM runs WHERE run_id = ?", ("2026-W37",))["status"] == "ok"


def test_executive_markdown_lists_index_kpis(conn):
    from aeo.brand_citations import collect_brand_citations
    from aeo.reports import build_executive_report, render_executive_markdown

    client = FakeMentions(
        _metrics(8, 800),
        [_page([_item("q", "respuesta", _sources()[:1])], total=1)],
    )
    asyncio.run(
        collect_brand_citations(
            client=client, week="2026-W37", market_id="es", run_id="2026-W37", conn=conn
        )
    )
    report = build_executive_report(conn, grain="week", period="2026-W37")
    assert report["brand_citations"]["total_mentions"] == 8
    assert "Citation SoV" in report["markdown"]
    assert "## Índice Google AI Overview, España" in report["markdown"]
    assert "Citas en el índice: 8" in report["markdown"]
    assert "Foto del índice de DataForSEO" in report["markdown"]

    plain = render_executive_markdown(
        grain="week",
        period="2026-W37",
        previous=None,
        narrative={"headline": "x", "wins": [], "losses": [], "actions": []},
        totals={"share_of_voice": 0.2},
        deltas={},
        movers=None,
        owned=[],
    )
    assert "Índice Google AI Overview" not in plain
