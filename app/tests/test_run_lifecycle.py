from __future__ import annotations

import pytest

from aeo.db import (
    db_session,
    finish_run,
    get_run,
    insert_run,
    is_run_cancel_requested,
    release_all_running_runs,
    release_stale_running_runs,
    request_run_cancel,
    touch_run_heartbeat,
)
from aeo.settings import clear_settings_cache


@pytest.fixture()
def run_db(tmp_path, monkeypatch):
    db_path = tmp_path / "lifecycle.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_settings_cache()
    from aeo.db import init_db, migrate_db

    init_db()
    migrate_db()
    yield
    clear_settings_cache()


def test_release_all_running_marks_aborted(run_db):
    with db_session() as conn:
        insert_run(conn, "orphan-1", 10, mode="serp", n_serp_planned=10)
        insert_run(conn, "orphan-2", 5, mode="llm", n_llm_planned=5)
        released = release_all_running_runs(conn)
        assert set(released) == {"orphan-1", "orphan-2"}
        for rid in released:
            row = get_run(conn, rid)
            assert row["status"] == "aborted"
            assert row["finished_at"]
            assert "startup" in (row.get("error_summary") or "")


def test_request_cancel_cooperative_flag(run_db):
    with db_session() as conn:
        insert_run(conn, "live-1", 3, mode="serp", n_serp_planned=3)
        assert request_run_cancel(conn, "live-1") is True
        assert is_run_cancel_requested(conn, "live-1") is True
        finish_run(conn, "live-1", status="aborted", n_serp_calls=1, error_summary="done")
        row = get_run(conn, "live-1")
        assert row["status"] == "aborted"
        assert row.get("cancel_requested_at") is None
        assert request_run_cancel(conn, "live-1") is False


def test_release_all_leaves_finished_untouched(run_db):
    with db_session() as conn:
        insert_run(conn, "done-1", 1, mode="serp", n_serp_planned=1)
        finish_run(conn, "done-1", status="ok", n_serp_calls=1)
        insert_run(conn, "run-alive", 1, mode="serp", n_serp_planned=1)
        released = release_all_running_runs(conn)
        assert released == ["run-alive"]
        assert get_run(conn, "done-1")["status"] == "ok"


@pytest.mark.asyncio
async def test_abort_orphan_force_finishes(run_db):
    from aeo.run_controller import abort_run

    with db_session() as conn:
        insert_run(conn, "ghost", 4, mode="serp", n_serp_planned=4)
        conn.execute("UPDATE runs SET n_serp_calls = 2 WHERE run_id = 'ghost'")

    result = await abort_run("ghost")
    assert result["action"] == "force_finished"
    with db_session() as conn:
        row = get_run(conn, "ghost")
        assert row["status"] == "aborted"
        assert int(row["n_serp_calls"]) == 2


@pytest.mark.asyncio
async def test_serp_poll_invokes_heartbeat(monkeypatch):
    from unittest.mock import AsyncMock, patch

    from aeo.dfs_client import DataForSEOClient, TASK_CREATED, TASK_OK

    monkeypatch.setenv("SERP_POLL_INTERVAL_S", "0")
    monkeypatch.setenv("SERP_POLL_MAX_ATTEMPTS", "12")
    clear_settings_cache()

    client = DataForSEOClient()
    pending = {"status_code": 40602, "status_message": "Task In Queue.", "result_count": 0}
    ready = {
        "status_code": TASK_OK,
        "result_count": 1,
        "id": "task-hb",
        "result": [{"keyword": "x"}],
    }
    gets = 0
    heartbeats = {"n": 0}

    async def fake_request(method: str, path: str, payload=None):
        nonlocal gets
        if method == "POST":
            return {
                "status_code": TASK_OK,
                "tasks": [{"id": "task-hb", "status_code": TASK_CREATED}],
            }
        gets += 1
        if gets < 11:
            return {"status_code": TASK_OK, "tasks": [{**pending, "id": "task-hb"}]}
        return {"status_code": TASK_OK, "tasks": [ready]}

    def on_hb():
        heartbeats["n"] += 1

    with patch.object(client, "_request", side_effect=fake_request):
        with patch("aeo.dfs_client.asyncio.sleep", new_callable=AsyncMock):
            await client._serp_standard([{"keyword": "test"}], on_heartbeat=on_hb)

    assert heartbeats["n"] >= 1
    clear_settings_cache()
