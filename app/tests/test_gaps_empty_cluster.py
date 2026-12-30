"""Regression: prompts con cluster vacío no deben romper el enriquecimiento.

2026-09-28: el run 2026-W39 incluyó el primer prompt con cluster='' (default
del schema). cited_domains_cte omite los placeholders de cluster falsy pero
_enrich_gap_rows pasaba una tupla hand-rolled -> psycopg "6 placeholders but
8 parameters" -> 500 en /api/today, /api/gaps y /api/kpis/what-changed.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def gaps_db(tmp_path, monkeypatch):
    db = tmp_path / "gaps_empty_cluster.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    from aeo.db import (
        db_session,
        finish_run,
        init_db,
        insert_run,
        upsert_prompt,
        upsert_serp_aio,
    )

    init_db()
    with db_session() as conn:
        upsert_prompt(conn, prompt_id="g1", cluster="backend", text="assigned", ptype="serp")
        upsert_prompt(conn, prompt_id="u1", cluster="", text="unassigned", ptype="serp")
        insert_run(conn, "run-x", 2, mode="serp", n_serp_planned=2)
        for pid, cluster in (("g1", "backend"), ("u1", "")):
            upsert_serp_aio(
                conn,
                {
                    "run_id": "run-x",
                    "prompt_id": pid,
                    "cluster": cluster,
                    "keyword": f"kw-{pid}",
                    "snapshot_date": "2026-09-28",
                    "aio_present": 1,
                    "aio_rank_absolute": 1,
                    "aio_text": "text",
                    "references_json": "[]",
                    "brand_cited": 0,
                    "competitors_json": "[]",
                },
            )
        finish_run(conn, "run-x", status="ok", n_serp_calls=2, n_llm_calls=0)
        conn.execute(
            "UPDATE runs SET finished_at = ?, started_at = ? WHERE run_id = ?",
            ("2026-09-28T10:00:00Z", "2026-09-28T09:00:00Z", "run-x"),
        )
        yield conn
    clear_settings_cache()


def test_cte_params_stay_aligned_with_placeholders():
    """La query exacta de _enrich_gap_rows: placeholders == len(params), con y sin cluster."""
    from aeo import sql_dialect as sd

    tail = """,
    counts AS (
      SELECT domain, COUNT(*) AS citations
      FROM normalized
      WHERE domain != ?
      GROUP BY domain
    )
    SELECT domain,
           CAST(citations AS REAL) / SUM(citations) OVER () AS share
    FROM counts
    ORDER BY citations DESC
    LIMIT ?
    """
    for cluster in ("backend", ""):
        kwargs = dict(
            run_id="run-x",
            cluster=cluster,
            serp_only_engine="chatgpt",
            engine="chatgpt",
        )
        query = sd.cited_domains_cte(**kwargs) + tail
        params = (*sd.cited_domains_params(**kwargs), "acme.example", 40)
        sql = sd.adapt_sql(query)
        placeholders = sql.count("%s") if sd.is_postgres() else sql.count("?")
        assert placeholders == len(params), (
            f"mismatch placeholders/params para cluster={cluster!r}: "
            f"{placeholders} vs {len(params)}"
        )


def test_get_gaps_ignores_empty_cluster_prompts(gaps_db):
    from aeo.sov import get_gaps

    rows = get_gaps(gaps_db, threshold=0.9, run_id="run-x")
    clusters = {r.get("cluster") for r in rows}
    assert "" not in clusters
    assert "backend" in clusters
