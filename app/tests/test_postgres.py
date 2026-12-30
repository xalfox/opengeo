from __future__ import annotations

import os

import pytest

from aeo.db import db_session, fetch_one, init_db
from aeo.settings import get_settings
from aeo.sov import get_global_kpis


@pytest.fixture(scope="module")
def postgres_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url or not url.startswith("postgresql"):
        pytest.skip("TEST_DATABASE_URL not set")
    return url


@pytest.fixture
def pg_db(postgres_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", postgres_url)
    monkeypatch.delenv("DB_PATH", raising=False)
    get_settings.cache_clear()
    init_db()
    yield postgres_url
    get_settings.cache_clear()


def test_postgres_health(pg_db):
    with db_session() as conn:
        row = fetch_one(conn, "SELECT 1 AS ok")
    assert row and row["ok"] == 1


def test_postgres_kpis_empty(pg_db):
    with db_session() as conn:
        kpis = get_global_kpis(conn)
    assert kpis["scope"] == "week"
