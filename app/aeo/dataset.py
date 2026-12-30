"""Keep demonstration datasets physically separate from live measurements."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from aeo.settings import get_settings

logger = logging.getLogger(__name__)

DEMO_DB_SUFFIX = "_demo"
DATA_CLASS_LIVE = "live"
DATA_CLASS_DEMO = "demo"


class DatasetIsolationError(RuntimeError):
    """Raised when demo and live measurements would share a store."""


def current_data_class() -> str:
    return DATA_CLASS_DEMO if get_settings().aeo_demo_mode else DATA_CLASS_LIVE


def effective_database_url(url: str | None = None, *, demo: bool | None = None) -> str:
    raw = (url if url is not None else get_settings().database_url) or ""
    use_demo = get_settings().aeo_demo_mode if demo is None else demo
    if not raw or not use_demo:
        return raw
    parts = urlsplit(raw)
    dbname = (parts.path or "/").lstrip("/") or "aeo"
    if not dbname.endswith(DEMO_DB_SUFFIX):
        dbname = f"{dbname}{DEMO_DB_SUFFIX}"
    return urlunsplit((parts.scheme, parts.netloc, f"/{dbname}", parts.query, parts.fragment))


def effective_db_path(path: str | None = None, *, demo: bool | None = None) -> str:
    raw = path if path is not None else get_settings().db_path
    use_demo = get_settings().aeo_demo_mode if demo is None else demo
    if not use_demo:
        return raw
    target = Path(raw)
    if target.stem.endswith(".demo"):
        return str(target)
    return str(target.with_name(f"{target.stem}.demo{target.suffix}"))


def live_database_url() -> str:
    return (get_settings().database_url or "").strip()


def ensure_demo_postgres_database() -> None:
    """Create the isolated demo database when demo mode uses PostgreSQL."""
    settings = get_settings()
    if not settings.aeo_demo_mode or not settings.database_url:
        return
    demo_url = effective_database_url(settings.database_url, demo=True)
    live_url = settings.database_url
    demo_name = (urlsplit(demo_url).path or "/").lstrip("/")
    live_name = (urlsplit(live_url).path or "/").lstrip("/")
    if not demo_name or demo_name == live_name:
        raise DatasetIsolationError("Demo mode requires a distinct PostgreSQL database")

    import psycopg

    with psycopg.connect(live_url, autocommit=True) as conn:
        row = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s",
            (demo_name,),
        ).fetchone()
        if row:
            return
        if not demo_name.replace("_", "").isalnum():
            raise DatasetIsolationError("Demo database name is invalid")
        conn.execute(f'CREATE DATABASE "{demo_name}"')
        logger.info("Created isolated demo database %s", demo_name)


def assert_dataset_isolation(conn: Any) -> None:
    """Refuse to serve mixed live and demo runs from the same store."""
    from aeo.db import _column_names, fetch_one

    cols = _column_names(conn, "runs")
    if "data_class" not in cols:
        return
    live = fetch_one(
        conn,
        "SELECT COUNT(*) AS n FROM runs WHERE COALESCE(data_class, 'live') <> 'demo'",
    )
    demo = fetch_one(
        conn,
        "SELECT COUNT(*) AS n FROM runs WHERE data_class = 'demo'",
    )
    live_n = int((live or {}).get("n") or 0)
    demo_n = int((demo or {}).get("n") or 0)
    if get_settings().aeo_demo_mode and live_n:
        raise DatasetIsolationError(
            "Demo mode refused: this database already contains live measurement runs"
        )
    if not get_settings().aeo_demo_mode and demo_n:
        raise DatasetIsolationError(
            "Live mode refused: this database already contains demonstration runs"
        )
