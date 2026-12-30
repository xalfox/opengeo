"""Trazas de runs: URL redactada, D2-A del relleno, listado ligero y coste histórico."""

from __future__ import annotations

from datetime import datetime, timezone

from aeo.db import (
    db_session,
    finish_run,
    get_run,
    init_db,
    insert_run,
    list_run_events,
    list_runs,
    monthly_spend_usd,
    redact_db_target,
    repair_inflated_run_costs,
    upsert_serp_aio,
)
from aeo.settings import clear_settings_cache


def _db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "trace.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_settings_cache()
    init_db()


def test_redact_db_target_hides_password():
    raw = "postgresql://aeo:s3cret@postgres:5432/aeo"
    safe = redact_db_target(raw)
    assert "s3cret" not in safe
    assert "postgres" in safe
    assert "/aeo" in safe
    assert redact_db_target("/tmp/aeo.db") == "/tmp/aeo.db"


def test_child_refill_with_errors_stays_ok(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    with db_session() as conn:
        insert_run(
            conn,
            "2026-W41",
            1,
            mode="serp",
            n_serp_planned=1,
            planned_prompt_ids=["ai_rev_x"],
        )
        upsert_serp_aio(
            conn,
            {
                "run_id": "2026-W41",
                "prompt_id": "ai_rev_x",
                "cluster": "backend",
                "keyword": "q",
                "snapshot_date": "2026-10-05",
                "aio_present": 1,
                "brand_cited": 0,
            },
        )
        finish_run(conn, "2026-W41", status="ok", n_serp_calls=1, api_error_count=0)
        insert_run(
            conn,
            "fill-1",
            1,
            mode="serp",
            n_serp_planned=1,
            planned_prompt_ids=["ai_rev_x"],
            source_run_id="2026-W41",
        )
        finish_run(
            conn,
            "fill-1",
            status="ok",
            n_serp_calls=1,
            api_error_count=3,
            error_summary="retried",
        )
        child = get_run(conn, "fill-1")
        assert child["status"] == "ok"
        assert "2026-W41" in (child.get("status_reason") or "")
        events = list_run_events(conn, "fill-1")
        assert any(e["event"] == "run_finished" and e["detail"]["status"] == "ok" for e in events)


def test_list_runs_omits_planned_ids(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    with db_session() as conn:
        insert_run(
            conn,
            "2026-W40",
            2,
            mode="all",
            n_serp_planned=2,
            planned_prompt_ids=["a", "b"],
        )
        finish_run(conn, "2026-W40", status="ok", n_serp_calls=2)
        rows = list_runs(conn, limit=10)
        assert rows
        assert "planned_prompt_ids" not in rows[0]
        detail = get_run(conn, "2026-W40")
        assert detail is not None
        assert "planned_prompt_ids" in detail


def test_repair_inflated_july_cost_and_skip_children(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    # monthly_spend_usd is "this month": anchor the fixture runs to the current month.
    month_start = datetime.now(timezone.utc).strftime("%Y-%m-01")
    with db_session() as conn:
        insert_run(conn, "july-serp", 360, mode="serp", n_serp_planned=360, cost_estimated_usd=0.43)
        conn.execute(
            """
            UPDATE runs
            SET started_at = ?, n_serp_calls = 360, n_llm_calls = 0,
                status = 'ok', cost_actual_usd = 340
            WHERE run_id = ?
            """,
            ("2026-07-15T06:00:00+00:00", "july-serp"),
        )
        insert_run(
            conn,
            "oct-week",
            381,
            mode="all",
            n_serp_planned=381,
            n_llm_planned=156,
            cost_estimated_usd=4.61,
        )
        conn.execute(
            "UPDATE runs SET started_at = ?, n_serp_calls = 381, n_llm_calls = 156, status = 'ok' WHERE run_id = ?",
            (f"{month_start}T06:00:00+00:00", "oct-week"),
        )
        insert_run(
            conn,
            "fill-oct",
            1,
            mode="serp",
            n_serp_planned=1,
            cost_estimated_usd=4.61,
            source_run_id="oct-week",
        )
        conn.execute(
            "UPDATE runs SET started_at = ?, status = 'ok', n_serp_calls = 1, cost_actual_usd = 0.02 WHERE run_id = ?",
            (f"{month_start}T11:12:00+00:00", "fill-oct"),
        )
        result = repair_inflated_run_costs(conn)
        assert result["updated"] == 1
        july = get_run(conn, "july-serp")
        assert july["cost_actual_usd_original"] == 340
        assert july["cost_actual_usd"] is None
        assert abs(float(july["cost_estimated_usd"]) - 0.43) < 0.001
        october = get_run(conn, "oct-week")
        assert october["cost_estimated_usd"] == 4.61
        assert october["cost_actual_usd"] is None
        again = repair_inflated_run_costs(conn)
        assert again["updated"] == 0
        # Child estimate is not added again; its actual 0.02 is. July is another month.
        spent = monthly_spend_usd(conn)
        assert abs(spent - (4.61 + 0.02)) < 0.001
