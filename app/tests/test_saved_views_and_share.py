"""Saved views + share links + week_share cache."""

from __future__ import annotations

import time

import pytest
from fastapi import HTTPException


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "views.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import db_session, init_db, migrate_db
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    migrate_db()
    with db_session() as c:
        yield c
    clear_settings_cache()


@pytest.fixture()
def share_db(tmp_path, monkeypatch):
    """Isolated sqlite DB for share/API handler tests (no TestClient/MCP lifespan)."""
    db = tmp_path / "share_api.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-share")
    from aeo.db import init_db, migrate_db
    from aeo.settings import clear_settings_cache, get_settings

    clear_settings_cache()
    get_settings.cache_clear()
    init_db()
    migrate_db()
    yield
    clear_settings_cache()
    get_settings.cache_clear()


def test_saved_views_crud(conn):
    from aeo.saved_views import create_saved_view, delete_saved_view, list_saved_views

    created = create_saved_view(
        conn,
        name="Activos SERP",
        scope="prompts",
        filters={"type": "serp", "cluster": ""},
        created_by="test@local",
    )
    assert created["id"]
    items = list_saved_views(conn, scope="prompts")
    assert any(i["id"] == created["id"] for i in items)
    assert delete_saved_view(conn, created["id"]) is True
    assert delete_saved_view(conn, created["id"]) is False


def test_share_link_weekly_meta_only(conn):
    """resolve_share_link validates the token; it does not build the report."""
    from aeo.share_links import create_share_link, resolve_share_link

    link = create_share_link(
        conn,
        kind="weekly_report",
        params={"week": "2026-W41", "cohort": "d2_base"},
        created_by="test",
    )
    resolved = resolve_share_link(conn, link["token"])
    assert resolved["read_only"] is True
    assert resolved["kind"] == "weekly_report"
    assert resolved["params"]["week"] == "2026-W41"
    assert "report" not in resolved


def test_share_invalid_token_404(share_db):
    from aeo.api import api_resolve_share

    with pytest.raises(HTTPException) as exc:
        api_resolve_share("not-a-real-token")
    assert exc.value.status_code == 404


def test_share_expired_4xx(share_db):
    from aeo.api import api_resolve_share
    from aeo.db import db_session, execute
    from aeo.share_links import create_share_link, ensure_share_links_table

    with db_session() as conn:
        ensure_share_links_table(conn)
        link = create_share_link(
            conn,
            kind="weekly_report",
            params={"week": "2026-W41", "cohort": "d2_base"},
            created_by="test",
        )
        execute(
            conn,
            "UPDATE share_links SET expires_at = ? WHERE token = ?",
            ("2020-01-01T00:00:00+00:00", link["token"]),
        )
        token = link["token"]

    with pytest.raises(HTTPException) as exc:
        api_resolve_share(token)
    assert 400 <= exc.value.status_code < 500


def test_share_cache_hit_under_one_second(share_db):
    from aeo.api import api_resolve_share
    from aeo.db import db_session
    from aeo.report_cache import cache_key, store_cached_report
    from aeo.share_links import create_share_link

    fake = {
        "period": "2026-W41",
        "cohort": "d2_base",
        "markdown": "# cached",
        "what_changed": {"available": True, "period": "2026-W41"},
        "gaps": [{"prompt_id": "p1"}],
        "competitor_kpis": {"week": "2026-W41", "brand_share": 0.1},
        "kpis": {"totals": {"share_of_voice": 0.12}},
        "llm_denominator": {"measured": 1, "eligible": 2, "catalog": 3},
    }
    with db_session() as conn:
        store_cached_report(
            conn,
            cache_key(
                grain="week_share",
                period="2026-W41",
                cohort="d2_base",
                composition="lfl",
            ),
            fake,
        )
        link = create_share_link(
            conn,
            kind="weekly_report",
            params={"week": "2026-W41", "cohort": "d2_base"},
            created_by="test",
        )
        token = link["token"]

    t0 = time.perf_counter()
    body = api_resolve_share(token)
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.0
    assert body["report"]["markdown"] == "# cached"
    assert body["report"]["gaps"] == [{"prompt_id": "p1"}]
    assert body["report"]["competitor_kpis"]["brand_share"] == 0.1
    assert body["report"]["kpis"]["totals"]["share_of_voice"] == 0.12


def test_share_miss_504_then_hit(share_db, monkeypatch):
    import threading

    from aeo.api import api_resolve_share
    from aeo.db import db_session
    from aeo.report_cache import cache_key, load_cached_report
    from aeo.share_links import create_share_link

    built = {
        "period": "2026-W40",
        "cohort": "d2_base",
        "markdown": "# built",
        "what_changed": {"available": True},
        "gaps": [],
        "competitor_kpis": {"week": "2026-W40"},
        "kpis": {"totals": {"share_of_voice": 0.05}},
        "llm_denominator": {"measured": 1, "eligible": 2, "catalog": 3},
    }
    release = threading.Event()

    def slow_build(_conn, week=None, cohort="d2_base"):
        release.wait(timeout=30)
        return {**built, "period": week or built["period"], "cohort": cohort}

    monkeypatch.setattr("aeo.reports.build_weekly_report", slow_build)
    real_join = threading.Thread.join

    def short_join(self, timeout=None):
        return real_join(self, 0.05 if timeout is not None else timeout)

    monkeypatch.setattr(threading.Thread, "join", short_join)

    with db_session() as conn:
        link = create_share_link(
            conn,
            kind="weekly_report",
            params={"week": "2026-W40", "cohort": "d2_base"},
            created_by="test",
        )
        token = link["token"]

    with pytest.raises(HTTPException) as first:
        api_resolve_share(token)
    assert first.value.status_code == 504

    release.set()
    deadline = time.time() + 5
    key = cache_key(
        grain="week_share", period="2026-W40", cohort="d2_base", composition="lfl"
    )
    while time.time() < deadline:
        with db_session() as conn:
            if load_cached_report(conn, key) is not None:
                break
        time.sleep(0.05)
    else:
        pytest.fail("background build did not populate week_share cache")

    t0 = time.perf_counter()
    second = api_resolve_share(token)
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.0
    assert second["report"]["markdown"] == "# built"


def test_warm_default_reports_writes_week_share(tmp_path, monkeypatch):
    from aeo.db import db_session, init_db, migrate_db
    from aeo.report_cache import cache_key, load_cached_report, warm_default_reports
    from aeo.settings import clear_settings_cache

    monkeypatch.setenv("DB_PATH", str(tmp_path / "warm.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_settings_cache()
    init_db()
    migrate_db()

    def fake_exec(_conn, *, grain="week", period=None, cohort=None, composition="lfl"):
        p = period or ("2026-W42" if grain == "week" else "2026-10")
        return {"grain": grain, "period": p, "cohort": cohort or "d2_base", "kpis": {}}

    def fake_weekly(_conn, week=None, cohort="d2_base"):
        return {
            "period": week or "2026-W42",
            "cohort": cohort,
            "what_changed": {"available": True, "period": "2026-W42"},
            "gaps": [],
            "competitor_kpis": {"week": "2026-W42"},
            "kpis": {"totals": {"share_of_voice": 0.2}},
        }

    monkeypatch.setattr("aeo.reports.build_executive_report", fake_exec)
    monkeypatch.setattr("aeo.reports.build_weekly_report", fake_weekly)
    monkeypatch.setattr("aeo.report_cache.store_kpi_period_facts", lambda *_a, **_k: None)

    result = warm_default_reports()
    assert any(x.startswith("week_share:") for x in result["warmed"])

    with db_session() as conn:
        empty = load_cached_report(
            conn,
            cache_key(
                grain="week_share", period=None, cohort="d2_base", composition="lfl"
            ),
        )
        resolved = load_cached_report(
            conn,
            cache_key(
                grain="week_share",
                period="2026-W42",
                cohort="d2_base",
                composition="lfl",
            ),
        )
    assert empty is not None
    assert resolved is not None
    assert empty["what_changed"]["period"] == "2026-W42"
    assert resolved["kpis"]["totals"]["share_of_voice"] == 0.2
    clear_settings_cache()


def test_refresh_derived_reports_overwrites_week_share(tmp_path, monkeypatch):
    from aeo.db import db_session, init_db, migrate_db
    from aeo.report_cache import (
        cache_key,
        load_cached_report,
        refresh_derived_reports,
        store_cached_report,
    )
    from aeo.settings import clear_settings_cache

    monkeypatch.setenv("DB_PATH", str(tmp_path / "refresh.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_settings_cache()
    init_db()
    migrate_db()

    old = {
        "period": "2026-W41",
        "cohort": "d2_base",
        "generation": "old",
        "what_changed": {"available": True},
        "gaps": [],
        "competitor_kpis": {},
        "kpis": {"totals": {"share_of_voice": 0.01}},
    }
    with db_session() as conn:
        store_cached_report(
            conn,
            cache_key(
                grain="week_share", period=None, cohort="d2_base", composition="lfl"
            ),
            old,
        )

    def fake_exec(_conn, *, grain="week", period=None, cohort=None, composition="lfl"):
        p = period or ("2026-W42" if grain == "week" else "2026-10")
        return {"grain": grain, "period": p, "cohort": cohort or "d2_base", "kpis": {}}

    def fake_weekly(_conn, week=None, cohort="d2_base"):
        return {
            "period": week or "2026-W42",
            "cohort": cohort,
            "generation": "new",
            "what_changed": {"available": True, "period": "2026-W42"},
            "gaps": [{"prompt_id": "fresh"}],
            "competitor_kpis": {"week": "2026-W42"},
            "kpis": {"totals": {"share_of_voice": 0.99}},
        }

    monkeypatch.setattr("aeo.reports.build_executive_report", fake_exec)
    monkeypatch.setattr("aeo.reports.build_weekly_report", fake_weekly)
    monkeypatch.setattr("aeo.report_cache.store_kpi_period_facts", lambda *_a, **_k: None)
    monkeypatch.setattr(
        "aeo.report_cache.refresh_today_digest", lambda: {"status": "ok"}
    )
    monkeypatch.setattr(
        "aeo.competitors.refresh_competitor_totals", lambda _conn: 0
    )

    refresh_derived_reports()
    with db_session() as conn:
        cached = load_cached_report(
            conn,
            cache_key(
                grain="week_share", period=None, cohort="d2_base", composition="lfl"
            ),
        )
    assert cached is not None
    assert cached["generation"] == "new"
    assert cached["gaps"] == [{"prompt_id": "fresh"}]
    assert cached["kpis"]["totals"]["share_of_voice"] == 0.99
    clear_settings_cache()


def test_what_changed_serves_from_week_share_cache(share_db):
    from aeo.api import api_kpis_what_changed
    from aeo.db import db_session
    from aeo.report_cache import cache_key, store_cached_report

    what = {
        "available": True,
        "grain": "week",
        "current_run_id": "2026-W42",
        "previous_run_id": "2026-W41",
        "compare": {"deltas": {"share_of_voice": 0.01}},
        "insights": [],
    }
    with db_session() as conn:
        store_cached_report(
            conn,
            cache_key(
                grain="week_share", period=None, cohort="d2_base", composition="lfl"
            ),
            {
                "period": "2026-W42",
                "what_changed": what,
                "gaps": [],
                "competitor_kpis": {},
            },
        )

    body = api_kpis_what_changed()
    assert body["current_run_id"] == "2026-W42"
    assert body["compare"]["deltas"]["share_of_voice"] == 0.01
