"""Week label parity: run_id == aggregation week (convention A)."""

from __future__ import annotations

from datetime import date

import pytest


@pytest.fixture()
def week_db(tmp_path, monkeypatch):
    db_path = tmp_path / "week_labels.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import db_session, init_db, migrate_db
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    migrate_db()
    with db_session() as conn:
        yield conn
    clear_settings_cache()


def test_iso_week_helpers_and_closed_convention():
    from aeo.schedule import (
        closed_iso_week_label,
        iso_week_label,
        monday_of_iso_week,
        week_label_from_run_id,
        weekly_run_id_for,
    )

    assert iso_week_label(date(2026, 9, 14)) == "2026-W38"
    assert closed_iso_week_label(date(2026, 9, 14)) == "2026-W37"
    assert weekly_run_id_for(date(2026, 9, 14)) == "2026-W37"
    assert monday_of_iso_week("2026-W37") == date(2026, 9, 7)
    # Year boundary: 2026-01-05 is Monday of ISO W02 → closed W01
    assert weekly_run_id_for(date(2026, 1, 5)) == "2026-W01"
    assert week_label_from_run_id("2026-W37") == "2026-W37"
    assert week_label_from_run_id("llm-2026-W37") == "2026-W37"
    assert week_label_from_run_id("2026-W37-smoke") == "2026-W37"
    assert week_label_from_run_id("serp-2026-09-14") is None
    assert week_label_from_run_id("all-manual-x") is None


def test_aeo_week_sql_matches_python_iso(week_db):
    from aeo.db import fetch_one
    from aeo.schedule import iso_week_label

    dates = [
        "2026-09-07",
        "2026-09-14",
        "2026-01-01",
        "2025-12-29",
        "2026-08-10",
    ]
    for raw in dates:
        row = fetch_one(week_db, "SELECT aeo_week(?) AS week", (raw,))
        assert row is not None
        assert row["week"] == iso_week_label(date.fromisoformat(raw)), raw


def test_resolve_snapshot_date_uses_measured_week_monday(week_db):
    from aeo.db import insert_run, resolve_snapshot_date

    insert_run(week_db, "2026-W37", 1, mode="all")
    # started_at is "today" of insert — must still snap to Monday of W37
    assert resolve_snapshot_date(week_db, "2026-W37") == "2026-09-07"
    assert resolve_snapshot_date(week_db, "llm-2026-W37") == "2026-09-07"


def test_run_id_and_kpi_week_aligned(week_db):
    from aeo.db import (
        finish_run,
        insert_run,
        resolve_snapshot_date,
        upsert_llm_response,
        upsert_prompt,
        upsert_serp_aio,
    )
    from aeo.schedule import weekly_run_id_for
    from aeo.sov import get_global_kpis, previous_period

    monday_exec = date(2026, 9, 14)
    run_id = weekly_run_id_for(monday_exec)
    assert run_id == "2026-W37"
    snapshot = resolve_snapshot_date(week_db, run_id)
    assert snapshot == "2026-09-07"

    upsert_prompt(week_db, prompt_id="p1", cluster="backend", text="t", ptype="both")
    insert_run(week_db, run_id, 1, mode="all", n_serp_planned=1, n_llm_planned=1)
    upsert_serp_aio(
        week_db,
        {
            "run_id": run_id,
            "prompt_id": "p1",
            "cluster": "backend",
            "keyword": "t",
            "snapshot_date": snapshot,
            "aio_present": 1,
            "brand_cited": 1,
            "references": [{"domain": "acme.example", "url": "https://acme.example/x"}],
            "competitors": [],
        },
    )
    upsert_llm_response(
        week_db,
        {
            "run_id": run_id,
            "prompt_id": "p1",
            "cluster": "backend",
            "engine": "chatgpt",
            "model": "gpt-4o",
            "prompt": "t",
            "snapshot_date": snapshot,
            "response_text": "acme",
            "sources_json": '[{"domain":"acme.example"}]',
            "brand_mentioned": 1,
            "brand_cited": 1,
            "mention_signal": "brand",
        },
    )
    finish_run(week_db, run_id, status="ok", n_serp_calls=1, n_llm_calls=1)

    by_run = get_global_kpis(week_db, run_id=run_id)
    assert by_run["week"] == run_id

    by_week = get_global_kpis(week_db, week=run_id, latest_run=False)
    assert by_week["week"] == run_id
    assert int((by_week.get("totals") or {}).get("serp_prompts") or 0) == 1


def test_wow_previous_week_neighbor(week_db):
    from aeo.db import finish_run, insert_run, upsert_prompt, upsert_serp_aio
    from aeo.sov import previous_period

    upsert_prompt(week_db, prompt_id="p1", cluster="backend", text="t", ptype="serp")
    for run_id, snap in (("2026-W36", "2026-08-31"), ("2026-W37", "2026-09-07")):
        insert_run(week_db, run_id, 1, mode="serp", n_serp_planned=1)
        upsert_serp_aio(
            week_db,
            {
                "run_id": run_id,
                "prompt_id": "p1",
                "cluster": "backend",
                "keyword": "t",
                "snapshot_date": snap,
                "aio_present": 1,
                "brand_cited": 1,
                "references": [{"domain": "acme.example", "url": "https://acme.example/x"}],
                "competitors": [],
            },
        )
        finish_run(week_db, run_id, status="ok", n_serp_calls=1)

    assert previous_period(week_db, grain="week", period="2026-W37") == "2026-W36"


def test_week_label_audit_detects_misaligned_snapshot(week_db):
    from aeo.db import finish_run, insert_run, upsert_prompt, upsert_serp_aio
    from aeo.week_label_audit import audit_weekly_runs, migration_proposal

    upsert_prompt(week_db, prompt_id="p1", cluster="backend", text="t", ptype="serp")
    insert_run(week_db, "2026-W37", 1, mode="serp", n_serp_planned=1)
    # Simulate legacy bug: snapshot on execution Monday (ISO W38) instead of measured week Monday
    week_db.execute(
        "UPDATE runs SET started_at = ? WHERE run_id = ?",
        ("2026-09-14T06:00:00+00:00", "2026-W37"),
    )
    upsert_serp_aio(
        week_db,
        {
            "run_id": "2026-W37",
            "prompt_id": "p1",
            "cluster": "backend",
            "keyword": "t",
            "snapshot_date": "2026-09-14",
            "aio_present": 1,
            "brand_cited": 1,
            "references": [],
            "competitors": [],
        },
    )
    finish_run(week_db, "2026-W37", status="ok", n_serp_calls=1)

    rows = audit_weekly_runs(week_db)
    match = next(r for r in rows if r["run_id"] == "2026-W37")
    assert match["week_corregida"] == "2026-W37"
    assert match["week_actual"] == "2026-W38"
    assert match["needs_snapshot_backfill"] is True
    assert match["run_id_action"] == "keep"
    assert match["proposed_snapshot_date"] == "2026-09-07"
    proposal = migration_proposal(rows)
    assert proposal["backfill_count"] >= 1
