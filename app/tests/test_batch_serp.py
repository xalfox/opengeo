from __future__ import annotations

from datetime import date

import pytest

from aeo.batch_serp import plan_batches
from aeo.clusters import upsert_cluster
from aeo.db import (
    db_session,
    init_db,
    insert_run,
    insert_run_prompt_error,
    list_run_prompt_errors,
    migrate_db,
    release_stale_running_runs,
    touch_run_heartbeat,
    update_run_progress,
    upsert_prompt,
)
from aeo.sov import get_run_coverage


@pytest.fixture
def batch_db(tmp_path, monkeypatch):
    db = tmp_path / "batch.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.setattr("aeo.batch_serp.date", type("D", (), {"today": staticmethod(lambda: date(2026, 7, 10))}))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    init_db()
    migrate_db()
    with db_session() as conn:
        upsert_cluster(conn, cluster_id="backend", label="Backend")
        upsert_cluster(conn, cluster_id="frontend", label="Frontend")
        upsert_prompt(conn, prompt_id="s1", cluster="backend", text="serp one", ptype="serp")
        upsert_prompt(conn, prompt_id="s2", cluster="backend", text="serp two", ptype="both")
        upsert_prompt(conn, prompt_id="c1", cluster="frontend", text="chat only", ptype="chat")
        conn.execute(
            """
            INSERT INTO serp_aio (
              run_id, prompt_id, cluster, keyword, snapshot_date,
              aio_present, brand_cited, references_json, competitors_json
            ) VALUES ('r1', 's1', 'backend', 'kw', '2026-07-10', 1, 0, '[]', '[]')
            """
        )
    return db


def test_plan_batches_skips_today(batch_db):
    batches = plan_batches(skip_today=True)
    backend = next(b for b in batches if b["cluster"] == "backend")
    assert backend["prompt_ids"] == ["s2"]
    assert all(b["cluster"] != "frontend" for b in batches)  # no serp prompts


def test_release_stale_running_runs_uses_heartbeat(batch_db):
    with db_session() as conn:
        insert_run(conn, "stale-run", 1, mode="serp", n_serp_planned=3)
        # Old start, but also old heartbeat → release
        conn.execute(
            """
            UPDATE runs SET
              started_at = '2020-01-01T00:00:00+00:00',
              last_progress_at = '2020-01-01T00:00:00+00:00',
              n_serp_calls = 2
            WHERE run_id = 'stale-run'
            """
        )
        released = release_stale_running_runs(conn, max_age_minutes=15)
        row = conn.execute(
            "SELECT status, n_serp_calls, error_summary FROM runs WHERE run_id='stale-run'"
        ).fetchone()
    assert released == ["stale-run"]
    assert row[0] == "partial"
    assert row[1] == 2
    assert row[2] and "heartbeat" in row[2]


def test_release_stale_skips_fresh_heartbeat(batch_db):
    with db_session() as conn:
        insert_run(conn, "alive-run", 1, mode="serp", n_serp_planned=100)
        # started long ago, but heartbeat is fresh
        conn.execute(
            "UPDATE runs SET started_at = '2020-01-01T00:00:00+00:00' WHERE run_id = 'alive-run'"
        )
        touch_run_heartbeat(conn, "alive-run")
        released = release_stale_running_runs(conn, max_age_minutes=15)
        row = conn.execute("SELECT status FROM runs WHERE run_id='alive-run'").fetchone()
    assert released == []
    assert row[0] == "running"


def test_update_progress_refreshes_heartbeat(batch_db):
    with db_session() as conn:
        insert_run(conn, "prog-run", 1, mode="serp", n_serp_planned=10)
        conn.execute(
            """
            UPDATE runs SET
              started_at = '2020-01-01T00:00:00+00:00',
              last_progress_at = '2020-01-01T00:00:00+00:00'
            WHERE run_id = 'prog-run'
            """
        )
        update_run_progress(conn, "prog-run", n_serp_calls=1, n_llm_calls=0)
        released = release_stale_running_runs(conn, max_age_minutes=15)
        assert released == []


def test_run_prompt_errors_persisted(batch_db):
    with db_session() as conn:
        insert_run(
            conn,
            "err-run",
            2,
            mode="serp",
            n_serp_planned=2,
            planned_prompt_ids=["s1", "s2"],
        )
        insert_run_prompt_error(
            conn,
            run_id="err-run",
            prompt_id="s2",
            phase="serp",
            error_type="TimeoutError",
            message="timed out",
        )
        errs = list_run_prompt_errors(conn, "err-run")
        row = conn.execute(
            "SELECT api_error_count FROM runs WHERE run_id='err-run'"
        ).fetchone()
    assert len(errs) == 1
    assert errs[0]["prompt_id"] == "s2"
    assert row[0] == 1


def test_coverage_uses_planned_snapshot_not_full_catalog(batch_db):
    with db_session() as conn:
        insert_run(
            conn,
            "snap-run",
            1,
            mode="serp",
            scope="prompts",
            n_serp_planned=1,
            planned_prompt_ids=["s2"],
            source_run_id="parent-run",
        )
        conn.execute(
            """
            INSERT INTO serp_aio (
              run_id, prompt_id, cluster, keyword, snapshot_date,
              aio_present, brand_cited, references_json, competitors_json
            ) VALUES ('snap-run', 's2', 'backend', 'kw', '2026-07-10', 1, 0, '[]', '[]')
            """
        )
        cov = get_run_coverage(conn, "snap-run")
    assert cov["plan_source"] == "snapshot"
    assert cov["missing_count"] == 0
    assert cov["planned_prompt_ids"] == ["s2"]
    assert cov["source_run_id"] == "parent-run"


def test_coverage_snapshot_reports_missing(batch_db):
    with db_session() as conn:
        insert_run(
            conn,
            "miss-run",
            2,
            mode="serp",
            scope="prompts",
            n_serp_planned=2,
            planned_prompt_ids=["s1", "s2"],
        )
        conn.execute(
            """
            INSERT INTO serp_aio (
              run_id, prompt_id, cluster, keyword, snapshot_date,
              aio_present, brand_cited, references_json, competitors_json
            ) VALUES ('miss-run', 's1', 'backend', 'kw', '2026-07-10', 1, 0, '[]', '[]')
            """
        )
        cov = get_run_coverage(conn, "miss-run")
    assert cov["missing_count"] == 1
    assert cov["missing_prompt_ids"] == ["s2"]
    assert cov["missing_serp_prompt_ids"] == ["s2"]
