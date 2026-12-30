"""R2: CACHE_VERSION prefixes keys and purges on mismatch."""

from aeo.db import db_session, execute, fetch_all, init_db, migrate_db
from aeo.report_cache import (
    CACHE_VERSION,
    cache_key,
    ensure_cache_version,
    ensure_report_cache,
    store_cached_report,
)
from aeo.settings import clear_settings_cache


def test_cache_key_includes_version():
    key = cache_key(grain="kpis", period="2026-W41", cohort="d2_base", composition="lfl")
    assert key.startswith(f"{CACHE_VERSION}|")
    assert key == f"{CACHE_VERSION}|kpis|2026-W41|d2_base|lfl"


def test_ensure_cache_version_purges_unversioned_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "cache_ver.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_settings_cache()
    init_db()
    migrate_db()

    with db_session() as conn:
        ensure_report_cache(conn)
        # Simulate pre-R2 row (no version prefix).
        execute(
            conn,
            """
            INSERT INTO executive_report_cache (cache_key, payload, built_at)
            VALUES (?, ?, ?)
            """,
            ("week||d2_base|lfl", '{"stale": true}', "2026-01-01T00:00:00Z"),
        )
        store_cached_report(
            conn,
            cache_key(grain="kpis", period=None, cohort="d2_base", composition="lfl"),
            {"ok": True},
        )
        purged = ensure_cache_version(conn)
        assert purged is True
        rows = fetch_all(conn, "SELECT cache_key FROM executive_report_cache")
        keys = [r["cache_key"] for r in rows]
        assert keys == []
        # Second call is a no-op.
        assert ensure_cache_version(conn) is False
        # New writes keep the version prefix.
        store_cached_report(
            conn,
            cache_key(grain="kpis", period=None, cohort="d2_base", composition="lfl"),
            {"ok": True},
        )
        rows = fetch_all(conn, "SELECT cache_key FROM executive_report_cache")
        assert all(str(r["cache_key"]).startswith(f"{CACHE_VERSION}|") for r in rows)
        assert all(not str(r["cache_key"]).startswith("week|") for r in rows)

    clear_settings_cache()
