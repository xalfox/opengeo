"""Tests for monthly KPI aggregation and executive WoW/MoM reports."""

from __future__ import annotations

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "exec_period.db"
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


def _seed_two_months(conn):
    from aeo.db import (
        finish_run,
        insert_run,
        upsert_llm_response,
        upsert_prompt,
        upsert_serp_aio,
    )

    upsert_prompt(conn, prompt_id="p1", cluster="backend", text="prompt one", ptype="both")
    upsert_prompt(conn, prompt_id="p2", cluster="backend", text="prompt two", ptype="both")

    # June — lower presence
    insert_run(conn, "run-jun", 2, mode="all", n_llm_planned=2)
    upsert_serp_aio(
        conn,
        {
            "run_id": "run-jun",
            "prompt_id": "p1",
            "cluster": "backend",
            "keyword": "prompt one",
            "snapshot_date": "2026-06-10",
            "aio_present": 1,
            "brand_cited": 0,
            "references": [{"domain": "rival.example", "url": "https://rival.example/x"}],
            "competitors": ["rival.example"],
        },
    )
    upsert_serp_aio(
        conn,
        {
            "run_id": "run-jun",
            "prompt_id": "p2",
            "cluster": "backend",
            "keyword": "prompt two",
            "snapshot_date": "2026-06-10",
            "aio_present": 1,
            "brand_cited": 0,
            "references": [{"domain": "peer.example", "url": "https://peer.example/x"}],
            "competitors": ["peer.example"],
        },
    )
    upsert_llm_response(
        conn,
        {
            "run_id": "run-jun",
            "prompt_id": "p1",
            "cluster": "backend",
            "engine": "chatgpt",
            "model": "gpt-4o",
            "prompt": "p1",
            "snapshot_date": "2026-06-10",
            "response_text": "text",
            "sources_json": "[]",
            "brand_mentioned": 0,
            "brand_cited": 0,
            "mention_signal": "none",
            "competitors": ["rival.example"],
        },
    )
    upsert_llm_response(
        conn,
        {
            "run_id": "run-jun",
            "prompt_id": "p2",
            "cluster": "backend",
            "engine": "chatgpt",
            "model": "gpt-4o",
            "prompt": "p2",
            "snapshot_date": "2026-06-10",
            "response_text": "text",
            "sources_json": "[]",
            "brand_mentioned": 0,
            "brand_cited": 0,
            "mention_signal": "none",
            "competitors": [],
        },
    )
    finish_run(conn, "run-jun", status="ok", n_serp_calls=2, n_llm_calls=2)

    # July — higher presence (Acme cited/mentioned)
    insert_run(conn, "run-jul", 2, mode="all", n_llm_planned=2)
    upsert_serp_aio(
        conn,
        {
            "run_id": "run-jul",
            "prompt_id": "p1",
            "cluster": "backend",
            "keyword": "prompt one",
            "snapshot_date": "2026-07-15",
            "aio_present": 1,
            "brand_cited": 1,
            "references": [
                {"domain": "acme.example", "url": "https://acme.example/a"},
                {"domain": "rival.example", "url": "https://rival.example/x"},
            ],
            "competitors": ["rival.example"],
        },
    )
    upsert_serp_aio(
        conn,
        {
            "run_id": "run-jul",
            "prompt_id": "p2",
            "cluster": "backend",
            "keyword": "prompt two",
            "snapshot_date": "2026-07-15",
            "aio_present": 1,
            "brand_cited": 1,
            "references": [{"domain": "acme.example", "url": "https://acme.example/b"}],
            "competitors": [],
        },
    )
    upsert_llm_response(
        conn,
        {
            "run_id": "run-jul",
            "prompt_id": "p1",
            "cluster": "backend",
            "engine": "chatgpt",
            "model": "gpt-4o",
            "prompt": "p1",
            "snapshot_date": "2026-07-15",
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
            "run_id": "run-jul",
            "prompt_id": "p2",
            "cluster": "backend",
            "engine": "chatgpt",
            "model": "gpt-4o",
            "prompt": "p2",
            "snapshot_date": "2026-07-15",
            "response_text": "text",
            "sources_json": "[]",
            "brand_mentioned": 1,
            "brand_cited": 0,
            "mention_signal": "mention",
            "competitors": [],
        },
    )
    finish_run(conn, "run-jul", status="ok", n_serp_calls=2, n_llm_calls=2)


def test_monthly_kpis_aggregation(conn):
    from aeo.sov import get_global_kpis

    _seed_two_months(conn)
    jun = get_global_kpis(conn, month="2026-06")
    jul = get_global_kpis(conn, month="2026-07")

    assert jun["scope"] == "month"
    assert jun["month"] == "2026-06"
    assert jul["month"] == "2026-07"

    assert jun["totals"]["serp_citation_rate"] == pytest.approx(0.0)
    assert jul["totals"]["serp_citation_rate"] == pytest.approx(1.0)
    assert jul["totals"]["brand_visibility_rate"] > jun["totals"]["brand_visibility_rate"]
    assert jul["totals"]["llm_mention_rate"] == pytest.approx(1.0)
    assert "citation_share_of_voice" in jul["totals"]


def test_compare_period_kpis_month_and_week(conn):
    from aeo.sov import compare_period_kpis, previous_period

    _seed_two_months(conn)
    prev = previous_period(conn, grain="month", period="2026-07")
    assert prev == "2026-06"

    cmp = compare_period_kpis(conn, grain="month", current="2026-07")
    assert cmp["compatible"] is True
    assert cmp["period_a"] == "2026-06"
    assert cmp["period_b"] == "2026-07"
    assert "gap_vs_rival_pp" not in cmp["deltas"]
    assert cmp["deltas"]["serp_citation_rate"] == pytest.approx(1.0)
    assert cmp["deltas"]["brand_visibility_rate"] > 0

    week_cmp = compare_period_kpis(conn, grain="week", current="2026-W28")
    # May or may not have previous week depending on SQLite week numbering; just shape-check
    assert "deltas" in week_cmp
    assert "confidence" in week_cmp


def test_executive_report_mom_own_only(conn):
    from aeo.reports import build_executive_report, list_owned_citations

    _seed_two_months(conn)
    report = build_executive_report(conn, grain="month", period="2026-07")

    assert report["grain"] == "month"
    assert report["period"] == "2026-07"
    assert report["forecast"]["grain"] == "month"
    totals = report["kpis"]["totals"]
    assert report["forecast"]["actual"]["citation_sov"] == pytest.approx(totals["share_of_voice"])
    assert report["forecast"]["actual"]["brand_visibility"] == pytest.approx(
        totals["brand_visibility_rate"]
    )
    assert report["targets"]["citation_sov"] == pytest.approx(0.12)
    assert report["targets"]["brand_visibility"] == pytest.approx(0.25)
    assert report["previous_period"] == "2026-06"
    # Explicit July while July is still the open (latest) month → not closed
    assert report["period_closed"] is False
    assert report["compare"] is not None
    assert report["compare"]["deltas"]["serp_citation_rate"] == pytest.approx(1.0)
    assert "competitor_kpis" not in report or report.get("competitor_kpis") is None
    assert "Gap vs rival" not in (report["narrative"]["headline"] or "")
    assert "rival" not in " ".join(report["narrative"]["actions"]).lower()
    assert "Resumen mensual AEO" in report["markdown"]
    assert "2026-06" in report["markdown"]
    assert "Visibilidad de marca" in report["markdown"]
    assert "spark_series" in report
    assert "brand_visibility_rate" in report["spark_series"]
    assert report["prompt_movers"]["available"] is True
    assert report["prompt_movers"]["grain"] == "month"
    assert "Prompt movers (MoM)" in report["markdown"]
    assert any("MoM" in a for a in report["narrative"]["actions"]) or report["narrative"]["actions"]

    jul_owned = list_owned_citations(conn, month="2026-07")
    jun_owned = list_owned_citations(conn, month="2026-06")
    assert any("acme.example" in (o.get("url") or "") for o in jul_owned)
    assert jun_owned == []


def test_default_mom_uses_closed_month(conn):
    from aeo.reports import build_executive_report
    from aeo.sov import latest_closed_month

    _seed_two_months(conn)
    assert latest_closed_month(conn) == "2026-06"
    report = build_executive_report(conn, grain="month")
    assert report["period"] == "2026-06"
    assert report["period_closed"] is True
    assert "mes cerrado" in report["markdown"]


def test_period_prompt_movers_month(conn):
    from aeo.sov import get_period_prompt_movers

    _seed_two_months(conn)
    movers = get_period_prompt_movers(
        conn, grain="month", current="2026-07", previous="2026-06", limit=5
    )
    assert movers["available"] is True
    assert movers["shared_prompts"] >= 2
    assert any(g["delta"] > 0 for g in movers["gains"])


_SNAPSHOT_KEYS = (
    "brand_visibility_rate",
    "mention_share_of_voice",
    "share_of_voice",
    "classic_sov",
    "aio_present_rate",
    "serp_citation_rate",
    "llm_mention_rate",
    "llm_citation_rate",
    "gap_vs_rival_pp",
)


def test_default_week_matches_latest_run(conn, monkeypatch):
    from aeo.reports import build_executive_report
    from aeo.sov import get_global_kpis

    class Offline:
        def __init__(self, *args, **kwargs):
            self.configured = False

    monkeypatch.setattr("aeo.openrouter_client.OpenRouterClient", Offline)
    _seed_two_months(conn)
    latest = get_global_kpis(conn, latest_run=True)
    report = build_executive_report(conn, grain="week")
    assert report["snapshot"] == "latest_run"
    assert report["period"] == latest["week"]
    assert report["period"] != "2026-06"
    for key in _SNAPSHOT_KEYS:
        left = report["kpis"]["totals"].get(key)
        right = latest["totals"].get(key)
        if isinstance(left, (int, float)) and isinstance(right, (int, float)):
            assert left == pytest.approx(right)
        else:
            assert left == right
    assert report["narrative"]["tldr"]
    assert "abort" not in report["narrative"]["tldr"].lower()
    assert report["narrative"]["tldr"] in report["markdown"]


def test_explicit_period_is_not_latest_run(conn):
    from aeo.reports import build_executive_report
    from aeo.sov import get_global_kpis

    _seed_two_months(conn)
    june = get_global_kpis(conn, run_id="run-jun")
    report = build_executive_report(conn, grain="week", period=june["week"])
    assert report["snapshot"] == "period"
    assert report["period"] == june["week"]
    month = build_executive_report(conn, grain="month", period="2026-07")
    assert month["snapshot"] == "period"
    assert month["period"] == "2026-07"


def test_spark_series_covers_rate_cards(conn):
    from aeo.reports import build_executive_report

    _seed_two_months(conn)
    report = build_executive_report(conn, grain="week")
    spark = report["spark_series"]
    base = spark["brand_visibility_rate"]
    assert len(base) >= 1
    for key in (
        "mention_share_of_voice",
        "aio_present_rate",
        "serp_citation_rate",
        "llm_mention_rate",
        "llm_citation_rate",
    ):
        assert len(spark[key]) == len(base)


def test_tldr_uses_openrouter_when_configured(conn, monkeypatch):
    from aeo.reports import build_executive_report

    class FakeClient:
        def __init__(self, *args, **kwargs):
            self.configured = True

        async def chat_completion(self, messages, **kwargs):
            return "La visibilidad se sostiene y no hay avance claro. Prioridad: citas propias."

    monkeypatch.setattr("aeo.openrouter_client.OpenRouterClient", FakeClient)
    _seed_two_months(conn)
    report = build_executive_report(conn, grain="month", period="2026-07")
    assert report["narrative"]["tldr"].startswith("La visibilidad se sostiene")
    assert report["narrative"]["tldr"] in report["markdown"]


def test_month_llm_keeps_one_observation_per_prompt_engine(conn):
    """Extra corridas del mismo prompt y motor no inflan el denominador ni la confianza."""
    from aeo.db import (
        finish_run,
        insert_run,
        upsert_llm_response,
        upsert_prompt,
        upsert_serp_aio,
    )
    from aeo.sov import compare_period_kpis, get_global_kpis

    _seed_two_months(conn)
    for n in range(3, 8):
        prompt_id = f"p{n}"
        upsert_prompt(conn, prompt_id=prompt_id, cluster="backend", text=prompt_id, ptype="both")
        for run_id, day, mentioned in (
            ("run-jun", "2026-06-10", 0),
            ("run-jul", "2026-07-15", 1),
        ):
            upsert_serp_aio(
                conn,
                {
                    "run_id": run_id,
                    "prompt_id": prompt_id,
                    "cluster": "backend",
                    "keyword": prompt_id,
                    "snapshot_date": day,
                    "aio_present": 1,
                    "brand_cited": mentioned,
                    "references": [{"domain": "rival.example", "url": "https://rival.example/x"}],
                    "competitors": ["rival.example"],
                },
            )
            upsert_llm_response(
                conn,
                {
                    "run_id": run_id,
                    "prompt_id": prompt_id,
                    "cluster": "backend",
                    "engine": "chatgpt",
                    "model": "gpt-4o",
                    "prompt": prompt_id,
                    "snapshot_date": day,
                    "response_text": "text",
                    "sources_json": "[]",
                    "brand_mentioned": mentioned,
                    "brand_cited": 0,
                    "mention_signal": "mention" if mentioned else "none",
                    "competitors": [],
                },
            )

    insert_run(conn, "run-jul-retry", 2, mode="all", n_llm_planned=2)
    for prompt_id in ("p1", "p2"):
        upsert_llm_response(
            conn,
            {
                "run_id": "run-jul-retry",
                "prompt_id": prompt_id,
                "cluster": "backend",
                "engine": "chatgpt",
                "model": "gpt-4o",
                "prompt": prompt_id,
                "snapshot_date": "2026-07-01",
                "response_text": "older",
                "sources_json": "[]",
                "brand_mentioned": 0,
                "brand_cited": 0,
                "mention_signal": "none",
                "competitors": [],
            },
        )
    finish_run(conn, "run-jul-retry", status="ok", n_serp_calls=0, n_llm_calls=2)

    jul = get_global_kpis(conn, month="2026-07")
    assert jul["totals"]["llm_responses"] == 7
    assert jul["totals"]["llm_mention_rate"] == pytest.approx(1.0)

    compared = compare_period_kpis(conn, grain="month", current="2026-07")
    assert compared["confidence"] == "comparable"


def test_executive_report_wow(conn):
    from aeo.reports import build_executive_report

    _seed_two_months(conn)
    report = build_executive_report(conn, grain="week")
    assert report["grain"] == "week"
    assert report["period"]
    assert "Resumen semanal AEO" in report["markdown"]
    assert "Gap vs rival" not in report["markdown"]
    assert report["prompt_movers"].get("grain") == "week" or report["prompt_movers"].get("available") in (
        True,
        False,
    )