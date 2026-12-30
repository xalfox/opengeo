"""Regresión de la serie canónica (petición 2026-09-30, Bloque 0).

Cubre: dedup por prompt en presencia (B0.1), serie única semanal con refill
mergeado (B0.2/B0.3), monthly fuera de la serie semanal (B0.4) y regla de
estado D2-A (B0.6). La congelación (B0.5) es inherente a las vistas: la serie
de una semana depende solo del run canónico y sus refills, no de reads
posteriores; este test lo verifica re-agregando tras inserts extra.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def cdb(tmp_path, monkeypatch):
    db = tmp_path / "canonical.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import db_session, init_db, insert_run, upsert_llm_response

    init_db()

    def llm(run_id, prompt_id, engine, cited, snapshot, cluster="brand"):
        upsert_llm_response(
            conn,
            {
                "run_id": run_id,
                "prompt_id": prompt_id,
                "cluster": cluster,
                "engine": engine,
                "model": "test-model",
                "prompt": f"p {prompt_id}",
                "snapshot_date": snapshot,
                "response_text": "respuesta",
                "sources": [],
                "brand_mentioned": 1 if cited else 0,
                "brand_cited": 1 if cited else 0,
                "mention_signal": "cited" if cited else "none",
                "competitors": [],
            },
        )

    with db_session() as conn:
        # W36: run canónico + huérfano que duplica TODO (el bug del 3,0)
        # (planned alineado con los datos reales del fixture: 8 llamadas llm)
        insert_run(conn, "2026-W36", 8, mode="all", n_serp_planned=0, n_llm_planned=8)
        insert_run(conn, "llm-manual-20260907-1", 8, mode="llm", n_llm_planned=24)
        for i in range(8):
            llm("2026-W36", f"p{i}", "chatgpt", i % 2 == 0, "2026-09-01")
            llm("llm-manual-20260907-1", f"p{i}", "chatgpt", True, "2026-09-01")

        # W39: canónico cubre p0..p2; refill (source) trae p0 de nuevo + p3 nuevo
        insert_run(conn, "2026-W39", 3, mode="all", n_serp_planned=3, n_llm_planned=9)
        insert_run(
            conn, "all-manual-20260928-1", 1, mode="all", n_llm_planned=3, source_run_id="2026-W39"
        )
        for i in range(3):
            llm("2026-W39", f"q{i}", "gemini", i == 0, "2026-09-21")
        llm("all-manual-20260928-1", "q0", "gemini", False, "2026-09-28")  # el canónico gana
        llm("all-manual-20260928-1", "q3", "gemini", True, "2026-09-28")   # refill añade

        # monthly: no debe existir como semana (W40 fantasma)
        insert_run(conn, "monthly-2026-09", 2, mode="all", n_llm_planned=6)
        llm("monthly-2026-09", "m0", "chatgpt", True, "2026-09-30")
        llm("monthly-2026-09", "m1", "chatgpt", False, "2026-09-30")

        # huérfano sin canónico (pre-W31): SÍ alimenta la serie de su semana
        insert_run(conn, "serp-manual-20260712-1", 1, mode="llm", n_llm_planned=3)
        llm("serp-manual-20260712-1", "old0", "chatgpt", True, "2026-07-12")
        yield conn


def _sov(conn, week, engine, cluster="brand"):
    row = conn.execute(
        "SELECT prompts, prompts_visible, presence_rate FROM sov_weekly "
        "WHERE week = ? AND engine = ? AND cluster = ?",
        (week, engine, cluster),
    ).fetchone()
    return row


def test_b01_presencia_por_prompt_unico(cdb):
    """W36 con run canónico + huérfano duplicado: rate ≤ 1 (antes 3,0)."""
    row = _sov(cdb, "2026-W36", "chatgpt")
    assert row is not None
    prompts, visible, rate = row
    assert prompts == 8
    assert visible <= prompts
    assert rate <= 1.0


def test_b02_b03_refill_mergea_y_no_duplica(cdb):
    """W39: el refill añade prompts nuevos y NO crea serie paralela ni pisa al canónico."""
    row = _sov(cdb, "2026-W39", "gemini")
    assert row is not None
    prompts, visible, _ = row
    assert prompts == 4                      # q0..q2 del canónico + q3 del refill
    # q0: el canónico (cited=1) gana sobre el refill (cited=0)
    # q1: 0 · q2: 0 · q3: 1 (refill) → visible = 2
    assert visible == 2


def test_b04_monthly_fuera_de_la_semana(cdb):
    """monthly-2026-09 (snapshots 30-09) no genera 2026-W40 en la serie semanal."""
    weeks = [r[0] for r in cdb.execute("SELECT DISTINCT week FROM sov_weekly ORDER BY week").fetchall()]
    assert "2026-W40" not in weeks
    assert "2026-W39" in weeks
    months = [r[0] for r in cdb.execute("SELECT DISTINCT month FROM sov_monthly ORDER BY month").fetchall()]
    assert "2026-09" in months


def test_b05_serie_estable_tras_lectura(cdb):
    """Inserts posteriores de otro run no reescriben la semana cerrada."""
    before = _sov(cdb, "2026-W36", "chatgpt")
    from aeo.db import insert_run, upsert_llm_response

    insert_run(cdb, "llm-manual-20261001-1", 1, mode="llm", n_llm_planned=3)
    upsert_llm_response(
        cdb,
        {
            "run_id": "llm-manual-20261001-1",
            "prompt_id": "p0",
            "cluster": "brand",
            "engine": "chatgpt",
            "model": "t",
            "prompt": "x",
            "snapshot_date": "2026-09-01",
            "response_text": "nuevo",
            "sources": [],
            "brand_mentioned": 0,
            "brand_cited": 0,
            "mention_signal": "none",
            "competitors": [],
        },
    )
    after = _sov(cdb, "2026-W36", "chatgpt")
    assert before == after  # el huérfano nuevo no cambia la semana con canónico


def test_orphano_llena_semana_sin_canonico(cdb):
    """Pre-W31: los huérfanos mantienen el histórico (julio)."""
    row = _sov(cdb, "2026-W28", "chatgpt")
    assert row is not None
    assert row[0] == 1 and row[1] == 1


def test_b06_estado_d2a(cdb):
    from aeo.db import finish_run

    # ok se mantiene: 1 error ≤ máx(5, 1%·planned=8→5) y cobertura por
    # resultados 8/8 = 100% ≥95%
    d = dict(n_serp_calls=0, n_llm_calls=8)
    finish_run(cdb, "2026-W36", status="ok", api_error_count=1, **d)
    st = cdb.execute("SELECT status FROM runs WHERE run_id='2026-W36'").fetchone()[0]
    assert st == "ok"
    # baja a partial: cobertura real 3/12 (25%) y 9 huecos > umbral (réplica W39)
    finish_run(cdb, "2026-W39", status="ok", api_error_count=229, n_serp_calls=3, n_llm_calls=9)
    st = cdb.execute("SELECT status FROM runs WHERE run_id='2026-W39'").fetchone()[0]
    assert st == "partial"
    # ok se MANTIENE con cobertura 100% aunque haya 229 eventos de error
    # reintentados con éxito (réplica del monthly-2026-09 real, 537/537):
    # un evento de error no es un hueco (contrato del auto-retry)
    from aeo.db import insert_run as _ir, upsert_llm_response as _ul

    _ir(cdb, "monthly-full", 6, mode="all", n_serp_planned=0, n_llm_planned=6)
    for i, eng in enumerate(["chatgpt", "gemini", "perplexity"] * 2):
        _ul(
            cdb,
            {
                "run_id": "monthly-full",
                "prompt_id": f"mf{i // 3}",
                "cluster": "brand",
                "engine": eng,
                "model": "t",
                "prompt": "x",
                "snapshot_date": "2026-09-30",
                "response_text": "r",
                "sources": [],
                "brand_mentioned": 0,
                "brand_cited": 0,
                "mention_signal": "none",
                "competitors": [],
            },
        )
    finish_run(cdb, "monthly-full", status="ok", api_error_count=229, n_llm_calls=6)
    st = cdb.execute("SELECT status FROM runs WHERE run_id='monthly-full'").fetchone()[0]
    # Persisted run stays ok (retries are not huecos). Monitoring derived is alert.
    assert st == "ok"
    from aeo.canonical import derive_run_status

    derived = derive_run_status(cdb, "monthly-full")
    assert derived["derived"] == "alert"
    assert derived["error_events"] > derived["threshold"]
    assert "umbral" in derived["reason"]
    # aborted se respeta tal cual
    insert = cdb  # alias
    from aeo.db import insert_run as ir

    ir(insert, "run-x", 1, mode="llm", n_llm_planned=1)
    finish_run(insert, "run-x", status="aborted", n_llm_calls=1)
    st = insert.execute("SELECT status FROM runs WHERE run_id='run-x'").fetchone()[0]
    assert st == "aborted"


def test_classify_labels():
    from aeo.canonical import classify

    assert classify("2026-W39") == ("weekly", "2026-W39")
    assert classify("llm-2026-W28") == ("weekly", "2026-W28")
    assert classify("all-manual-20260928-1") == ("orphan", None)  # sin source
    assert classify("monthly-2026-09") == ("monthly", "2026-09")
    assert classify("monthly-2026-08-fallback") == ("monthly", "2026-08")
    assert classify("serp-2026-08-05") == ("orphan", None)
