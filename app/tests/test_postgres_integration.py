"""PostgreSQL integration checks. Skipped unless DATABASE_URL is set."""

from __future__ import annotations

import os

import pytest

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not os.environ.get("DATABASE_URL"),
        reason="DATABASE_URL is required for PostgreSQL integration tests",
    ),
]


def test_postgres_migrate_and_health(monkeypatch):
    from aeo.db import init_db, migrate_db
    from aeo.settings import clear_settings_cache, get_settings

    monkeypatch.delenv("DB_PATH", raising=False)
    clear_settings_cache()
    get_settings.cache_clear()
    init_db()
    migrate_db()
    from aeo.db import db_session, fetch_one

    with db_session() as conn:
        row = fetch_one(conn, "SELECT 1 AS ok")
    assert row and int(row["ok"]) == 1


def test_postgres_setup_lock_and_demo_tables(monkeypatch):
    from aeo.auth_users import count_users, ensure_auth_tables, setup_first_admin
    from aeo.db import db_session, migrate_db
    from aeo.install_token import issue_install_token_if_needed
    from aeo.settings import clear_settings_cache

    monkeypatch.setenv("AEO_INSTALL_TOKEN", "pg-install-token-value")
    monkeypatch.delenv("DB_PATH", raising=False)
    clear_settings_cache()
    migrate_db()
    issue_install_token_if_needed()
    with db_session() as conn:
        ensure_auth_tables(conn)
        if count_users(conn) == 0:
            created = setup_first_admin(
                conn,
                email="pg@example.com",
                password="PostgresPass1",
                install_token="pg-install-token-value",
            )
            assert created["email"] == "pg@example.com"
        assert count_users(conn) >= 1
