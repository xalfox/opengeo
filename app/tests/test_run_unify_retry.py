from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from aeo.settings import clear_settings_cache


def _init(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "unify.db"))
    clear_settings_cache()
    from aeo.db import init_db

    init_db()


def test_resolve_root_run_id_walks_chain(tmp_path, monkeypatch):
    _init(tmp_path, monkeypatch)
    from aeo.db import db_session, insert_run, resolve_root_run_id, finish_run

    with db_session() as conn:
        insert_run(conn, "serp-root", 10, mode="serp", planned_prompt_ids=["a", "b"])
        finish_run(conn, "serp-root", status="partial", n_serp_calls=1)
        insert_run(
            conn,
            "child-1",
            5,
            mode="serp",
            planned_prompt_ids=["b"],
            source_run_id="serp-root",
        )
        finish_run(conn, "child-1", status="partial", n_serp_calls=0)
        insert_run(
            conn,
            "child-2",
            2,
            mode="serp",
            planned_prompt_ids=["b"],
            source_run_id="child-1",
        )
        assert resolve_root_run_id(conn, "child-2") == "serp-root"
        assert resolve_root_run_id(conn, "child-1") == "serp-root"
        assert resolve_root_run_id(conn, "serp-root") == "serp-root"


def test_resolve_snapshot_date_from_started_at(tmp_path, monkeypatch):
    _init(tmp_path, monkeypatch)
    from aeo.db import db_session, insert_run, resolve_snapshot_date, _execute

    with db_session() as conn:
        insert_run(conn, "serp-2026-08-05", 3, mode="serp")
        _execute(
            conn,
            "UPDATE runs SET started_at = ? WHERE run_id = ?",
            ("2026-08-05T06:00:16+00:00", "serp-2026-08-05"),
        )
        assert resolve_snapshot_date(conn, "serp-2026-08-05") == "2026-08-05"


def test_latest_run_id_excludes_retry_children(tmp_path, monkeypatch):
    _init(tmp_path, monkeypatch)
    from aeo.db import db_session, insert_run, finish_run
    from aeo.sov import _latest_run_id

    with db_session() as conn:
        insert_run(conn, "serp-daily", 10, mode="serp", n_serp_planned=10)
        finish_run(conn, "serp-daily", status="partial", n_serp_calls=8)
        insert_run(
            conn,
            "serp-retry-child",
            2,
            mode="serp",
            n_serp_planned=2,
            source_run_id="serp-daily",
        )
        finish_run(conn, "serp-retry-child", status="ok", n_serp_calls=2)
        assert _latest_run_id(conn, allow_partial=True, serp=True) == "serp-daily"
        assert _latest_run_id(conn, allow_partial=False, serp=True) is None


@pytest.mark.asyncio
async def test_pipeline_retry_ingests_into_root(tmp_path, monkeypatch):
    _init(tmp_path, monkeypatch)
    monkeypatch.setenv("RUN_AUTO_RETRY_MAX", "0")
    monkeypatch.setenv("SERP_METHOD", "live")
    clear_settings_cache()

    from aeo.db import (
        count_serp_rows_for_run,
        db_session,
        finish_run,
        get_run,
        init_db,
        insert_run,
        upsert_prompt,
        upsert_serp_aio,
    )
    from aeo.run import run_pipeline
    from aeo.sov import get_run_coverage

    init_db()
    with db_session() as conn:
        upsert_prompt(conn, prompt_id="p1", cluster="backend", text="query one", ptype="serp")
        upsert_prompt(conn, prompt_id="p2", cluster="backend", text="query two", ptype="serp")
        insert_run(
            conn,
            "serp-root",
            2,
            mode="serp",
            n_serp_planned=2,
            planned_prompt_ids=["p1", "p2"],
            scope="all",
        )
        upsert_serp_aio(
            conn,
            {
                "run_id": "serp-root",
                "prompt_id": "p1",
                "cluster": "backend",
                "keyword": "query one",
                "snapshot_date": "2026-08-05",
                "aio_present": 0,
                "aio_rank_absolute": None,
                "aio_text": "",
                "references_json": [],
                "brand_cited": 0,
                "competitors_json": [],
            },
        )
        finish_run(conn, "serp-root", status="partial", n_serp_calls=1)

    live_resp = {
        "status_code": 20000,
        "tasks": [
            {
                "status_code": 20000,
                "result_count": 1,
                "result": [
                    {
                        "keyword": "query two",
                        "items": [
                            {
                                "type": "organic",
                                "rank_absolute": 1,
                                "domain": "example.com",
                                "url": "https://example.com/",
                            }
                        ],
                    }
                ],
            }
        ],
    }

    with patch("aeo.run.DataForSEOClient") as Client:
        client = Client.return_value
        client.ping = AsyncMock(return_value={})
        client.get_balance_usd = AsyncMock(return_value=100.0)
        client.serp_organic_advanced = AsyncMock(return_value=live_resp)

        child_id = await run_pipeline(
            mode="serp",
            force=True,
            prompt_ids=["p2"],
            manual=True,
            source_run_id="serp-root",
            skip_budget=True,
        )

    with db_session() as conn:
        assert count_serp_rows_for_run(conn, "serp-root") == 2
        assert count_serp_rows_for_run(conn, child_id) == 0
        cov = get_run_coverage(conn, "serp-root")
        assert cov["missing_count"] == 0
        root = get_run(conn, "serp-root")
        assert root["status"] == "ok"
        child = get_run(conn, child_id)
        assert child["source_run_id"] == "serp-root"
        assert child["status"] == "ok"


@pytest.mark.asyncio
async def test_auto_retry_completes_missing(tmp_path, monkeypatch):
    _init(tmp_path, monkeypatch)
    monkeypatch.setenv("RUN_AUTO_RETRY_MAX", "2")
    monkeypatch.setenv("RUN_AUTO_RETRY_PAUSE_S", "0")
    monkeypatch.setenv("SERP_METHOD", "live")
    clear_settings_cache()

    from aeo.db import count_serp_rows_for_run, db_session, get_run, upsert_prompt
    from aeo.dfs_client import DataForSEOApiError
    from aeo.run import run_pipeline

    with db_session() as conn:
        upsert_prompt(conn, prompt_id="ok1", cluster="backend", text="ok query", ptype="serp")
        upsert_prompt(conn, prompt_id="flaky", cluster="backend", text="flaky query", ptype="serp")

    ok_resp = {
        "status_code": 20000,
        "tasks": [
            {
                "status_code": 20000,
                "result_count": 1,
                "result": [
                    {
                        "keyword": "x",
                        "items": [
                            {
                                "type": "organic",
                                "rank_absolute": 1,
                                "domain": "example.com",
                                "url": "https://example.com/",
                            }
                        ],
                    }
                ],
            }
        ],
    }
    flaky_fails = {"n": 0}

    async def fake_serp(tasks, on_heartbeat=None):
        kw = (tasks[0] or {}).get("keyword")
        if kw == "flaky query" and flaky_fails["n"] < 1:
            flaky_fails["n"] += 1
            raise DataForSEOApiError(40101, "Internal SE Server Error.")
        return ok_resp

    with patch("aeo.run.DataForSEOClient") as Client:
        client = Client.return_value
        client.ping = AsyncMock(return_value={})
        client.get_balance_usd = AsyncMock(return_value=100.0)
        client.serp_organic_advanced = AsyncMock(side_effect=fake_serp)

        run_id = await run_pipeline(
            mode="serp",
            force=True,
            prompt_ids=["ok1", "flaky"],
            manual=True,
            skip_budget=True,
        )

    with db_session() as conn:
        assert count_serp_rows_for_run(conn, run_id) == 2
        row = get_run(conn, run_id)
        assert row["status"] == "ok"
        assert flaky_fails["n"] == 1
        assert client.serp_organic_advanced.await_count >= 3  # ok1 + fail flaky + retry flaky


def test_latest_run_id_uses_cadence_and_scope_fields(tmp_path, monkeypatch):
    """latest_run por campo: cadence<>'monthly' y scope='all' (no NOT LIKE)."""
    _init(tmp_path, monkeypatch)
    from aeo.db import _execute, db_session, finish_run, insert_run
    from aeo.sov import _latest_run_id

    with db_session() as conn:
        insert_run(conn, "2026-W39", 10, mode="all", n_serp_planned=10, n_llm_planned=0)
        finish_run(conn, "2026-W39", status="ok", n_serp_calls=10, n_llm_calls=0)
        insert_run(conn, "monthly-2026-09", 10, mode="all", n_serp_planned=10, n_llm_planned=0)
        finish_run(conn, "monthly-2026-09", status="ok", n_serp_calls=10, n_llm_calls=0)
        # Manual PARCIAL (scope=prompts) más reciente que todos: jamás "la última"
        insert_run(
            conn, "all-manual-20261001-090000-abc123", 3, mode="all", scope="prompts"
        )
        finish_run(conn, "all-manual-20261001-090000-abc123", status="ok", n_serp_calls=3)
        for rid, ts in (
            ("2026-W39", "2026-09-28T07:00:00+00:00"),
            ("monthly-2026-09", "2026-10-01T08:00:00+00:00"),
            ("all-manual-20261001-090000-abc123", "2026-10-01T09:00:00+00:00"),
        ):
            _execute(
                conn,
                "UPDATE runs SET finished_at = ? WHERE run_id = ?",
                (ts, rid),
            )
        # El mensual (por cadence) y el manual parcial (por scope) quedan fuera
        assert _latest_run_id(conn, allow_partial=True) == "2026-W39"
