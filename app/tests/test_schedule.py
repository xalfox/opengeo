"""Tests for scheduled weekly/monthly runs and gap detection."""

from __future__ import annotations

from datetime import date

import pytest

from aeo.schedule import (
    compute_schedule_gaps,
    is_last_day_of_month,
    monthly_fallback_run_id,
    monthly_primary_run_id,
    render_crontab,
    resolve_canonical_monthly_run,
    schedule_period_for,
    schedule_run_id,
    should_run_schedule,
    weekly_run_id_for,
)


def test_weekly_run_id_closed_iso_week():
    # Convention A: Monday cron labels the ISO week that just closed.
    # 2026-08-10 is Monday of ISO W33 → measures closed W32
    assert weekly_run_id_for(date(2026, 8, 10)) == "2026-W32"
    assert schedule_run_id("weekly", on=date(2026, 8, 10)) == "2026-W32"
    # 2026-09-14 is Monday of ISO W38 → measures closed W37
    assert weekly_run_id_for(date(2026, 9, 14)) == "2026-W37"
    assert schedule_run_id("weekly", on=date(2026, 9, 14)) == "2026-W37"
    # Mid-week still resolves to the same closed week as that week's Monday
    assert weekly_run_id_for(date(2026, 9, 16)) == "2026-W37"


def test_monthly_ids_and_fallback_period():
    # Last day of August → primary for 2026-08
    assert schedule_period_for("monthly-primary", date(2026, 8, 31)) == "2026-08"
    assert schedule_run_id("monthly-primary", on=date(2026, 8, 31)) == "monthly-2026-08"
    # Day 1 of September → fallback for August
    assert schedule_period_for("monthly-fallback", date(2026, 9, 1)) == "2026-08"
    assert schedule_run_id("monthly-fallback", on=date(2026, 9, 1)) == "monthly-2026-08-fallback"
    assert monthly_primary_run_id("2026-08") == "monthly-2026-08"
    assert monthly_fallback_run_id("2026-08") == "monthly-2026-08-fallback"


def test_last_day_and_should_run():
    assert is_last_day_of_month(date(2026, 8, 31)) is True
    assert is_last_day_of_month(date(2026, 8, 30)) is False
    assert should_run_schedule("monthly-primary", date(2026, 8, 31)) is True
    assert should_run_schedule("monthly-primary", date(2026, 8, 28)) is False
    assert should_run_schedule("weekly", date(2026, 8, 28)) is True
    assert should_run_schedule("monthly-fallback", date(2026, 9, 1)) is True


def test_render_crontab_contains_schedule_jobs():
    text = render_crontab(
        {
            "run_cron_weekly": "0 6 * * 1",
            "run_cron_monthly_primary": "0 6 28-31 * *",
            "run_cron_monthly_fallback": "0 6 1 * *",
        }
    )
    assert "--schedule weekly" in text
    assert "--schedule monthly-primary" in text
    assert "--schedule monthly-fallback" in text
    assert text.count("python -m aeo.run") == 3
    assert "channel_export" not in text
    assert "gsc_sync" not in text
    assert "projects_pipeline" not in text
    # brand_index is optional and off by default in the public fork
    assert "python -m aeo.brand_citations" not in text


def test_canonical_monthly_prefers_primary(tmp_path, monkeypatch):
    db = tmp_path / "sched.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import db_session, init_db, insert_run, finish_run
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    with db_session() as conn:
        insert_run(conn, "monthly-2026-07", n_prompts=10, mode="all")
        finish_run(
            conn,
            "monthly-2026-07",
            status="ok",
            n_serp_calls=10,
            n_llm_calls=0,
            cost_estimated_usd=1.0,
        )
        insert_run(conn, "monthly-2026-07-fallback", n_prompts=10, mode="all")
        finish_run(
            conn,
            "monthly-2026-07-fallback",
            status="ok",
            n_serp_calls=10,
            n_llm_calls=0,
            cost_estimated_usd=1.0,
        )
        resolved = resolve_canonical_monthly_run(conn, "2026-07")
    assert resolved["role"] == "primary"
    assert resolved["run_id"] == "monthly-2026-07"
    assert resolved["reason"] == "primary_ok"


def test_canonical_monthly_uses_fallback(tmp_path, monkeypatch):
    db = tmp_path / "sched2.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import db_session, init_db, insert_run, finish_run
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    with db_session() as conn:
        insert_run(conn, "monthly-2026-06", n_prompts=10, mode="all")
        finish_run(
            conn,
            "monthly-2026-06",
            status="error",
            n_serp_calls=0,
            n_llm_calls=0,
            cost_estimated_usd=1.0,
            error_summary="boom",
        )
        insert_run(conn, "monthly-2026-06-fallback", n_prompts=10, mode="all")
        finish_run(
            conn,
            "monthly-2026-06-fallback",
            status="partial",
            n_serp_calls=5,
            n_llm_calls=0,
            cost_estimated_usd=1.0,
        )
        resolved = resolve_canonical_monthly_run(conn, "2026-06")
    assert resolved["role"] == "fallback"
    assert resolved["run_id"] == "monthly-2026-06-fallback"


def test_schedule_gaps_missing(tmp_path, monkeypatch):
    db = tmp_path / "gaps.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import db_session, init_db
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    today = date(2026, 8, 10)  # Monday week 32
    with db_session() as conn:
        gaps = compute_schedule_gaps(conn, weeks=2, months=1, today=today)
    statuses = {g["run_id"]: g["status"] for g in gaps}
    assert statuses.get("2026-W32") == "missing"
    assert statuses.get("2026-W31") == "missing"
    assert any(g["kind"] == "monthly-primary" for g in gaps)
    assert all(g["suggested_action"] == "start" for g in gaps if g["status"] == "missing")


def test_run_id_for_mode_schedule():
    from aeo.run import run_id_for_mode

    assert run_id_for_mode("all", schedule="weekly", target_period="2026-W32") == "2026-W32"
    assert (
        run_id_for_mode("all", schedule="monthly-primary", target_period="2026-08")
        == "monthly-2026-08"
    )


@pytest.mark.asyncio
async def test_pipeline_skips_monthly_primary_mid_month(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "noop.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import init_db
    from aeo.run import run_pipeline
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()

    class FixedDate(date):
        @classmethod
        def today(cls):
            return date(2026, 8, 15)

    monkeypatch.setattr("aeo.schedule.date", FixedDate)
    # should_run_schedule uses date.today from schedule module
    rid = await run_pipeline(mode="all", schedule="monthly-primary", force=True)
    assert rid == ""


def test_monthly_fallback_guard_runs_when_primary_not_ok(tmp_path, monkeypatch):
    """El fallback es la red de seguridad: corre si no hay primario utilizable."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "guard-partial.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import db_session, finish_run, init_db, insert_run
    from aeo.schedule import monthly_fallback_skip_reason
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    with db_session() as conn:
        # Sin primario → el fallback debe correr
        assert monthly_fallback_skip_reason(conn, "2026-05") is None
        # Primario partial → el fallback debe correr
        insert_run(
            conn, "monthly-2026-06", n_prompts=10, mode="all",
            n_serp_planned=10, n_llm_planned=0,
        )
        finish_run(
            conn, "monthly-2026-06", status="partial",
            n_serp_calls=4, n_llm_calls=0, cost_estimated_usd=1.0,
        )
        assert monthly_fallback_skip_reason(conn, "2026-06") is None
        # Primario error → el fallback debe correr
        insert_run(
            conn, "monthly-2026-07", n_prompts=10, mode="all",
            n_serp_planned=10, n_llm_planned=0,
        )
        finish_run(
            conn, "monthly-2026-07", status="error",
            n_serp_calls=0, n_llm_calls=0, cost_estimated_usd=1.0,
            error_summary="boom",
        )
        assert monthly_fallback_skip_reason(conn, "2026-07") is None


@pytest.mark.asyncio
async def test_pipeline_skips_monthly_fallback_when_primary_ok(monkeypatch, tmp_path):
    """Incidente 01-oct-2026: el scheduler no debe duplicar un mes ya completo."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "guard-fallback.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import db_session, finish_run, get_run, init_db, insert_run
    from aeo.run import run_pipeline
    from aeo.schedule import monthly_fallback_skip_reason
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()

    class FixedDate(date):
        @classmethod
        def today(cls):
            return date(2026, 10, 1)

    monkeypatch.setattr("aeo.schedule.date", FixedDate)

    with db_session() as conn:
        insert_run(
            conn, "monthly-2026-09", n_prompts=10, mode="all",
            n_serp_planned=10, n_llm_planned=0,
        )
        finish_run(
            conn, "monthly-2026-09", status="ok",
            n_serp_calls=10, n_llm_calls=0, cost_estimated_usd=1.0,
        )
        # Día 1 también mira la semana ancla. Septiembre ya la tiene, así el
        # test sigue aislando el guard del fallback y no lanza un semanal.
        insert_run(conn, "2026-W40", n_prompts=1, mode="all")
        finish_run(
            conn, "2026-W40", status="ok",
            n_serp_calls=1, n_llm_calls=0, cost_estimated_usd=0.0,
        )
        reason = monthly_fallback_skip_reason(conn, "2026-09")

    assert reason is not None and "monthly-2026-09" in reason
    rid = await run_pipeline(mode="all", schedule="monthly-fallback")
    assert rid == "monthly-2026-09-fallback"
    with db_session() as conn:
        # El guard devuelve el run_id pero NO crea la fila ni gasta presupuesto
        assert get_run(conn, "monthly-2026-09-fallback") is None


def _init_schedule_db(monkeypatch, tmp_path, name: str):
    monkeypatch.setenv("DB_PATH", str(tmp_path / name))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import init_db
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()


def _finish_ok(conn, run_id: str) -> None:
    from aeo.db import finish_run, insert_run

    insert_run(conn, run_id, n_prompts=1, mode="all")
    finish_run(conn, run_id, status="ok", n_serp_calls=1, n_llm_calls=0, cost_estimated_usd=0.0)


class _FixedToday(date):
    _day = date(2026, 11, 3)

    @classmethod
    def today(cls):
        return cls._day


def test_anchor_week_is_last_monday_of_month():
    from aeo.schedule import anchor_week_for_month

    assert anchor_week_for_month("2026-10") == "2026-W44"
    assert anchor_week_for_month("2026-11") == "2026-W49"
    assert anchor_week_for_month("2026-09") == "2026-W40"


def test_october_closes_on_nov_3_with_w44_and_not_before(monkeypatch, tmp_path):
    _init_schedule_db(monkeypatch, tmp_path, "close-oct.db")
    from aeo.canonical import resolve_display_period
    from aeo.db import db_session
    from aeo.schedule import closed_month_as_of, month_anchor_closed
    from aeo.sov import _latest_month, latest_closed_month

    with db_session() as conn:
        _finish_ok(conn, "2026-W44")
        assert _latest_month(conn) is None
        assert month_anchor_closed(conn, "2026-10", today=date(2026, 10, 31)) is False
        assert latest_closed_month(conn, today=date(2026, 10, 31)) != "2026-10"
        assert closed_month_as_of(conn, today=date(2026, 11, 3)) == "2026-10"
        assert latest_closed_month(conn, today=date(2026, 11, 3)) == "2026-10"

    monkeypatch.setattr("aeo.schedule.date", type("D", (_FixedToday,), {"_day": date(2026, 11, 3)}))
    with db_session() as conn:
        display = resolve_display_period(conn, grain="month")
    assert display["period"] == "2026-10"
    assert display["period_closed"] is True

    monkeypatch.setattr("aeo.schedule.date", type("D", (_FixedToday,), {"_day": date(2026, 10, 31)}))
    with db_session() as conn:
        early = resolve_display_period(conn, grain="month", period="2026-10")
    assert early["period_closed"] is False


def test_day1_forces_missing_anchor_week(monkeypatch, tmp_path):
    _init_schedule_db(monkeypatch, tmp_path, "force-week.db")
    from aeo.db import db_session
    from aeo.schedule import anchor_week_to_force
    from aeo.sov import latest_closed_month

    with db_session() as conn:
        assert latest_closed_month(conn, today=date(2026, 11, 1)) != "2026-10"
        assert anchor_week_to_force(conn, "2026-10", today=date(2026, 11, 1)) == "2026-W44"
        assert anchor_week_to_force(conn, "2026-11", today=date(2026, 12, 1)) == "2026-W49"
        assert anchor_week_to_force(conn, "2026-10", today=date(2026, 10, 31)) is None
        _finish_ok(conn, "2026-W44")
        assert anchor_week_to_force(conn, "2026-10", today=date(2026, 11, 1)) is None


@pytest.mark.asyncio
async def test_launch_anchor_week_runs_weekly(monkeypatch, tmp_path):
    _init_schedule_db(monkeypatch, tmp_path, "launch-anchor.db")
    from aeo.run import launch_anchor_week

    calls: list[dict] = []

    async def fake_pipeline(**kwargs):
        calls.append(kwargs)
        from aeo.db import db_session

        with db_session() as conn:
            _finish_ok(conn, "2026-W44")
        return kwargs.get("target_period")

    monkeypatch.setattr("aeo.run.run_pipeline", fake_pipeline)
    monkeypatch.setattr(
        "aeo.schedule.date",
        type("D", (_FixedToday,), {"_day": date(2026, 11, 1)}),
    )

    launched = await launch_anchor_week("2026-10", actor="cron", origin="cron")
    assert launched == "2026-W44"
    assert calls[0]["schedule"] == "weekly"
    assert calls[0]["target_period"] == "2026-W44"
    assert calls[0]["force"] is False


@pytest.mark.asyncio
async def test_monthly_fallback_launches_anchor_before_skip(monkeypatch, tmp_path):
    _init_schedule_db(monkeypatch, tmp_path, "fallback-anchor.db")
    from aeo.db import db_session, finish_run, get_run, insert_run
    from aeo.run import run_pipeline

    monkeypatch.setattr(
        "aeo.schedule.date",
        type("D", (_FixedToday,), {"_day": date(2026, 11, 1)}),
    )
    launched: list[str] = []

    async def fake_launch(period, *, actor, origin):
        launched.append(period)
        return None

    monkeypatch.setattr("aeo.run.launch_anchor_week", fake_launch)
    with db_session() as conn:
        insert_run(
            conn, "monthly-2026-10", n_prompts=10, mode="all",
            n_serp_planned=10, n_llm_planned=0,
        )
        finish_run(
            conn, "monthly-2026-10", status="ok",
            n_serp_calls=10, n_llm_calls=0, cost_estimated_usd=1.0,
        )

    rid = await run_pipeline(mode="all", schedule="monthly-fallback")
    assert launched == ["2026-10"]
    assert rid == "monthly-2026-10-fallback"
    with db_session() as conn:
        assert get_run(conn, "monthly-2026-10-fallback") is None
