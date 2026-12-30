"""Cohort d2_base / q4_geo: schema, geo flags, KPI default identity."""
from __future__ import annotations

import pytest

from aeo.cohort import (
    COHORT_D2_BASE,
    COHORT_Q4_GEO,
    apply_llm_geo,
    apply_serp_geo,
    estimate_q4_run_cost_usd,
    normalize_cohort,
)
from aeo.cohort_import import import_q4_geo_csv
from aeo.db import db_session, get_active_prompts
from aeo.llm_responses import build_llm_task
from aeo.sov import get_global_kpis


@pytest.fixture()
def cohort_db(tmp_path, monkeypatch):
    db_path = tmp_path / "cohort.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import (
        db_session,
        ensure_cohort_schema_and_remediate,
        init_db,
        upsert_prompt,
    )

    init_db()
    with db_session() as conn:
        ensure_cohort_schema_and_remediate(conn)
        for i, text in enumerate(["prompt a", "prompt b"], start=1):
            upsert_prompt(
                conn,
                prompt_id=f"d2_{i:03d}",
                cluster="backend",
                text=text,
                ptype="both",
                status="active",
                source="test",
                cohort=COHORT_D2_BASE,
            )
        upsert_prompt(
            conn,
            prompt_id="q4_mx_001",
            cluster="backend",
            text="freelance mexico",
            ptype="both",
            status="active",
            source="q4_geo_csv",
            cohort=COHORT_Q4_GEO,
            country="MX",
        )
    yield db_path
    get_settings.cache_clear()


def test_normalize_cohort_rejects_unknown():
    with pytest.raises(ValueError):
        normalize_cohort("other")


def test_active_prompts_default_excludes_q4(cohort_db):
    with db_session() as conn:
        d2 = get_active_prompts(conn)
        q4 = get_active_prompts(conn, cohort=COHORT_Q4_GEO)
    assert {p["prompt_id"] for p in d2} == {"d2_001", "d2_002"}
    assert {p["prompt_id"] for p in q4} == {"q4_mx_001"}


def test_serp_geo_applied_for_mapped_country():
    task = {"location_name": "Spain", "language_code": "es"}
    assert apply_serp_geo(task, {"country": "MX"}) is True
    assert task["location_name"] == "Mexico"
    assert apply_serp_geo({"location_name": "Spain"}, {"country": None}) is False


def test_llm_geo_chatgpt_and_perplexity_not_gemini():
    task, geo = build_llm_task(
        {"prompt_id": "x", "cluster": "c", "text": "hola", "country": "FR"},
        "chat_gpt",
    )
    assert geo is True
    assert task["web_search_country_iso_code"] == "FR"
    assert task["web_search"] is True

    task2, geo2 = build_llm_task(
        {"prompt_id": "x", "cluster": "c", "text": "hola", "country": "FR"},
        "perplexity",
    )
    assert geo2 is True
    assert task2["web_search_country_iso_code"] == "FR"

    task3, geo3 = build_llm_task(
        {"prompt_id": "x", "cluster": "c", "text": "hola", "country": "FR"},
        "gemini",
    )
    assert geo3 is False
    assert "web_search_country_iso_code" not in task3


def test_get_kpis_default_cohort_field(cohort_db):
    with db_session() as conn:
        payload = get_global_kpis(conn, latest_run=False)
    assert payload.get("cohort") == COHORT_D2_BASE


def test_import_q4_csv_dry_run(cohort_db):
    csv_text = "prompt,family,cluster,language,country\nmejor freelance,marca,backend,es,MX\n"
    with db_session() as conn:
        out = import_q4_geo_csv(conn, csv_text, dry_run=True)
    assert out["created"] == 1
    assert out["cost_estimate"]["n_serp"] == 1
    assert out["prompts"][0]["cohort"] == COHORT_Q4_GEO


def test_estimate_q4_cost():
    est = estimate_q4_run_cost_usd(
        n_serp=10, n_llm_prompts=5, serp_unit=0.004, llm_unit=0.035
    )
    assert est["n_llm_calls"] == 15
    assert est["cost_estimated_usd"] == round(10 * 0.004 + 15 * 0.035, 4)


def test_kpis_never_sum_cohorts(cohort_db):
    """Regression: default d2_base KPIs ignore q4_geo result rows (W37–W39 identity)."""
    from aeo.db import finish_run, insert_run, upsert_serp_aio

    with db_session() as conn:
        for run_id in ("2026-W37", "2026-W38", "2026-W39"):
            insert_run(conn, run_id, n_prompts=2, mode="serp")
            for i in (1, 2):
                upsert_serp_aio(
                    conn,
                    {
                        "run_id": run_id,
                        "prompt_id": f"d2_{i:03d}",
                        "cluster": "backend",
                        "keyword": f"kw{i}",
                        "snapshot_date": "2026-09-07",
                        "aio_present": 1,
                        "brand_cited": 1,
                        "cohort": COHORT_D2_BASE,
                        "geo_applied": False,
                    },
                )
            upsert_serp_aio(
                conn,
                {
                    "run_id": run_id,
                    "prompt_id": "q4_mx_001",
                    "cluster": "backend",
                    "keyword": "kwq4",
                    "snapshot_date": "2026-09-07",
                    "aio_present": 1,
                    "brand_cited": 1,
                    "cohort": COHORT_Q4_GEO,
                    "country": "MX",
                    "geo_applied": True,
                },
            )
            finish_run(conn, run_id, status="ok", n_serp_calls=3)

        for week in ("2026-W37", "2026-W38", "2026-W39"):
            d2 = get_global_kpis(conn, run_id=week, cohort=COHORT_D2_BASE)
            q4 = get_global_kpis(conn, run_id=week, cohort=COHORT_Q4_GEO)
            assert d2["totals"]["serp_prompts"] == 2
            assert q4["totals"]["serp_prompts"] == 1
            assert d2["cohort"] == COHORT_D2_BASE
            assert q4["cohort"] == COHORT_Q4_GEO
            # Default arg must match explicit d2_base
            default = get_global_kpis(conn, run_id=week)
            assert default["totals"]["serp_prompts"] == 2
            assert default["cohort"] == COHORT_D2_BASE
