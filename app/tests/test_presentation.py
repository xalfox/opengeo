"""Fase 2 (Bloque 1): capa de presentación — puntos 1-8 del plan 30-sep.

Verifica: Wilson/n+lo+hi (punto 3), brand separado y denominador por motor
(1+2), MMA4 (4), salud/comparabilidad (5), dirección (6), operativa con URL
candidata (7) y buckets de prefijo (8). Todo contra las VISTAS canónicas.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def pdb(tmp_path, monkeypatch):
    db = tmp_path / "presentation.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import (
        db_session,
        finish_run,
        init_db,
        insert_run,
        upsert_llm_response,
        upsert_serp_aio,
        upsert_serp_organic,
    )

    init_db()

    def llm(run_id, prompt_id, cluster, engine, cited, snapshot):
        upsert_llm_response(
            conn,
            {
                "run_id": run_id,
                "prompt_id": prompt_id,
                "cluster": cluster,
                "engine": engine,
                "model": "t",
                "prompt": f"p {prompt_id}",
                "snapshot_date": snapshot,
                "response_text": "r",
                "sources": [],
                "brand_mentioned": 1 if cited else 0,
                "brand_cited": 1 if cited else 0,
                "mention_signal": "cited" if cited else "none",
                "competitors": [],
            },
        )

    def serp(run_id, prompt_id, cluster, cited, snapshot):
        upsert_serp_aio(
            conn,
            {
                "run_id": run_id,
                "prompt_id": prompt_id,
                "cluster": cluster,
                "keyword": f"kw {prompt_id}",
                "snapshot_date": snapshot,
                "aio_present": 1,
                "brand_cited": 1 if cited else 0,
            },
        )

    with db_session() as conn:
        # dos semanas canónicas completas (coverage 1.0 → comparables)
        insert_run(conn, "2026-W38", 4, mode="all", n_serp_planned=4, n_llm_planned=2)
        insert_run(conn, "2026-W39", 4, mode="all", n_serp_planned=4, n_llm_planned=4)

        # W39 (2026-09-21): brand 2/2 · no-marca h2_c 0 + br_d 1 (AIO)
        serp("2026-W39", "h2_a", "brand", 1, "2026-09-21")
        serp("2026-W39", "h2_b", "brand", 1, "2026-09-21")
        serp("2026-W39", "h2_c", "ai-roles", 0, "2026-09-21")
        serp("2026-W39", "br_d", "ai-roles", 1, "2026-09-21")
        llm("2026-W39", "h2_c", "ai-roles", "chatgpt", 1, "2026-09-21")
        llm("2026-W39", "h2_c", "ai-roles", "gemini", 0, "2026-09-21")
        llm("2026-W39", "br_d", "ai-roles", "chatgpt", 1, "2026-09-21")
        llm("2026-W39", "br_d", "ai-roles", "gemini", 1, "2026-09-21")

        # W38 (2026-09-14): no-marca AIO 1/2 · chatgpt 1/2
        serp("2026-W38", "h2_a", "brand", 1, "2026-09-14")
        serp("2026-W38", "h2_b", "brand", 1, "2026-09-14")
        serp("2026-W38", "h2_c", "ai-roles", 1, "2026-09-14")
        serp("2026-W38", "br_d", "ai-roles", 0, "2026-09-14")
        llm("2026-W38", "h2_c", "ai-roles", "chatgpt", 0, "2026-09-14")
        llm("2026-W38", "br_d", "ai-roles", "chatgpt", 1, "2026-09-14")

        # URL propia citable en la especialidad ai-roles (para gaps)
        upsert_serp_organic(
            conn,
            [
                {
                    "run_id": "2026-W39",
                    "prompt_id": "h2_c",
                    "cluster": "ai-roles",
                    "keyword": "kw h2_c",
                    "snapshot_date": "2026-09-21",
                    "domain": "acme.example",
                    "url": "https://acme.example/talento-ia",
                    "rank_absolute": 3,
                    "serp_feature": "organic",
                }
            ],
        )
        conn.execute(
            """
            INSERT INTO opportunities (
              opportunity_id, prompt_id, cluster, engine, rival_domain,
              cited_url, impact_score, status
            ) VALUES ('op1', 'h2_c', 'ai-roles', 'google_aio', 'rival.com',
                      'https://rival.com/guide', 0.8, 'open')
            """
        )
        # Closed weekly roots so series gate (R7) includes these weeks.
        finish_run(conn, "2026-W38", status="ok")
        finish_run(conn, "2026-W39", status="ok")
        yield conn


# ------------------------------------------------------------ math pura (3)

def test_wilson_math():
    from aeo.presentation import wilson_ci

    lo, hi = wilson_ci(8, 8)
    assert lo == pytest.approx(0.6756, abs=1e-3)
    assert hi == 1.0
    lo, hi = wilson_ci(0, 8)
    assert lo == 0.0
    assert hi == pytest.approx(0.3245, abs=1e-3)
    assert wilson_ci(0, 0) == (None, None)


def test_rate_block_contract():
    from aeo.presentation import rate_block

    b = rate_block(8, 8)
    assert b == {
        "n": 8, "k": 8, "p": 1.0, "lo": pytest.approx(0.6756, abs=1e-3),
        "hi": 1.0, "low_sample": True,
    }
    assert rate_block(1, 50)["low_sample"] is False
    empty = rate_block(0, 0)
    assert empty["p"] is None and empty["low_sample"] is True


def test_mma4():
    from aeo.presentation import mma4

    # Σ/Σ con denominadores, NO media de rates: 1/2 y 0/6 → Σ 1/8 = 0.125
    # (la media de rates daría 0.25; era el bug alineado con el mart !120)
    pts = [
        {"week": "2026-W36", "k": 1, "n": 2},
        {"week": "2026-W37", "k": 0, "n": 6},
    ]
    assert mma4(pts) == [0.5, 0.125]
    # ventana de 4 semanas de CALENDARIO: diff de índices ISO ≤ 3 cuenta,
    # aunque haya huecos de por medio; diff=4 queda fuera
    hueco = [
        {"week": "2026-W36", "k": 9, "n": 10},
        {"week": "2026-W39", "k": 1, "n": 10},
    ]
    assert mma4(hueco) == [0.9, 0.5]  # W36→W39 diff=3: dentro
    lejos = [
        {"week": "2026-W36", "k": 9, "n": 10},
        {"week": "2026-W40", "k": 1, "n": 10},
    ]
    assert mma4(lejos) == [0.9, 0.1]  # diff=4: W36 fuera de la ventana de W40
    # ventana sin denominador → None (SAFE_DIVIDE); valor desde la 1ª semana
    assert mma4([{"week": "2026-W39", "k": 0, "n": 0}]) == [None]
    # caso mart: W28+W29+W31+W32 → la ventana de W32 excluye W28 (diff=4)
    mart = [
        {"week": "2026-W28", "k": 23, "n": 134},
        {"week": "2026-W29", "k": 43, "n": 196},
        {"week": "2026-W31", "k": 66, "n": 487},
        {"week": "2026-W32", "k": 61, "n": 498},
    ]
    assert mma4(mart)[-1] == round(170 / 1181, 4)  # 0.1439 → 14,39%


# ------------------------------------------- overview: 1+2+3+5 (+8 prefijo)

def test_overview_brand_separado_y_denominadores(pdb):
    from aeo.presentation import get_overview

    out = get_overview(pdb, week="2026-W39")
    engines = {e["engine"]: e for e in out["engines"]}
    # punto 2: cada motor con SU denominador, sin agregado combinado
    assert set(engines) == {"google_aio", "chatgpt", "gemini"}
    aio = engines["google_aio"]
    # punto 1: brand aparte, no mezclado en el KPI general
    assert aio["non_brand"] == {"n": 2, "k": 1, "p": 0.5, "lo": aio["non_brand"]["lo"],
                                "hi": aio["non_brand"]["hi"], "low_sample": True}
    assert aio["brand"]["p"] == 1.0 and aio["brand"]["n"] == 2
    assert engines["chatgpt"]["non_brand"]["p"] == 1.0
    assert engines["gemini"]["non_brand"]["p"] == 0.5
    # punto 3: todo porcentaje EXISTENTE con n y Wilson; n=0 → p None (gris)
    for e in out["engines"]:
        for slot in ("non_brand", "brand"):
            b = e[slot]
            if b["n"] > 0:
                assert b["lo"] is not None and b["hi"] is not None
            else:
                assert b["p"] is None and b["low_sample"] is True
    # punto 5: semanas completas y comparables → delta visible
    assert out["health"]["comparable_to_previous"] is True
    assert out["health"]["deltas_hidden"] is False
    assert engines["chatgpt"]["delta_pp"] == 50.0
    assert engines["google_aio"]["delta_pp"] == 0.0
    from aeo.sov import get_global_kpis

    kpis = get_global_kpis(pdb, week="2026-W39")
    assert out["gap_vs_rival_pp"] == kpis["totals"]["gap_vs_rival_pp"]
    assert "cuota" in out["gap_definition"].lower()


def test_overview_prefix_filter(pdb):
    from aeo.presentation import get_overview

    out = get_overview(pdb, week="2026-W39", prefix="br")
    engines = {e["engine"]: e for e in out["engines"]}
    assert engines["google_aio"]["non_brand"] == {"n": 1, "k": 1, "p": 1.0,
                                                  "lo": engines["google_aio"]["non_brand"]["lo"],
                                                  "hi": engines["google_aio"]["non_brand"]["hi"],
                                                  "low_sample": True}
    # con prefijo br no hay brand (h2_a/h2_b son h2)
    assert engines["google_aio"]["brand"]["n"] == 0


def test_overview_deltas_hidden_sin_previa(pdb):
    from aeo.presentation import get_overview

    out = get_overview(pdb, week="2026-W38")  # semana más antigua: sin previa
    assert out["health"]["comparable_to_previous"] is False
    assert out["health"]["deltas_hidden"] is True
    assert all(e["delta_pp"] is None for e in out["engines"])


# ------------------------------------------------------- serie MMA4 (4)

def test_series_points_and_mma(pdb):
    from aeo.presentation import get_series

    out = get_series(pdb, engine="google_aio")
    pts = out["engines"][0]["points"]
    assert [p["week"] for p in pts] == ["2026-W38", "2026-W39"]
    assert pts[0]["p"] == 0.5 and pts[1]["p"] == 0.5
    # MMA4 Σ/Σ desde la 1ª semana (ventana parcial; alineada con el mart)
    assert [p["mma4"] for p in pts] == [0.5, 0.5]
    brand_out = get_series(pdb, engine="google_aio", brand=True)
    assert brand_out["engines"][0]["points"][-1]["p"] == 1.0


# ------------------------------------------------------- dirección (6)

def test_direction_structure(pdb):
    from aeo.presentation import get_direction

    out = get_direction(pdb, week="2026-W39")
    engines = {e["engine"]: e for e in out["engines"]}
    assert engines["google_aio"]["presence"]["p"] == 0.5
    assert engines["google_aio"]["trend_4w_pp"] == 0.0
    # sin datos de citas de rivales en el fixture → rival None (degrada limpio)
    assert engines["google_aio"]["rival"] is None
    assert out["health"]["week"] == "2026-W39"


# ------------------------------------------------------ operativa (7)

def test_operational_heatmap_and_gaps(pdb):
    from aeo.presentation import get_operational

    out = get_operational(pdb, week="2026-W39")
    cells = {(c["cluster"], c["engine"]): c for c in out["heatmap"]}
    # sin brand en el heatmap
    assert all(c["cluster"] != "brand" for c in out["heatmap"])
    assert cells[("ai-roles", "google_aio")]["p"] == 0.5
    assert cells[("ai-roles", "chatgpt")]["p"] == 1.0
    assert len(out["gaps"]) == 1
    gap = out["gaps"][0]
    assert gap["opportunity_id"] == "op1"
    assert gap["rival_domain"] == "rival.com"
    # URL propia candidata: la más reciente de acmeworks en esa especialidad
    assert gap["candidate_own_url"] == "https://acme.example/talento-ia"
