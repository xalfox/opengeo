"""One-time install token that gates first-admin creation."""

from __future__ import annotations

import logging
import secrets
from typing import Any

from aeo.db import DbConnection, db_session, execute, fetch_one, utc_now
from aeo.settings import get_settings

logger = logging.getLogger(__name__)

INSTALL_TOKEN_HASH_KEY = "install_token_hash"
INSTALL_LOCK_ID = 1


def ensure_install_tables(conn: DbConnection) -> None:
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS install_lock (
          id INTEGER PRIMARY KEY,
          touched_at TEXT
        )
        """,
    )
    execute(
        conn,
        "INSERT INTO install_lock (id, touched_at) VALUES (?, ?) ON CONFLICT(id) DO NOTHING",
        (INSTALL_LOCK_ID, utc_now()),
    )


def lock_install(conn: DbConnection) -> None:
    """Serialize first-admin creation across concurrent requests."""
    ensure_install_tables(conn)
    from aeo.sql_dialect import is_postgres

    if is_postgres():
        execute(conn, "SELECT id FROM install_lock WHERE id = ? FOR UPDATE", (INSTALL_LOCK_ID,))
    else:
        execute(
            conn,
            "UPDATE install_lock SET touched_at = ? WHERE id = ?",
            (utc_now(), INSTALL_LOCK_ID),
        )


def _hash_token(token: str) -> str:
    from aeo.auth_users import hash_password

    return hash_password(token)


def _verify_token(token: str, stored: str) -> bool:
    from aeo.auth_users import verify_password

    return verify_password(token, stored)


def _raw_get(conn: DbConnection, key: str) -> str | None:
    from aeo.auth_users import _raw_config_get

    return _raw_config_get(conn, key)


def _raw_set(conn: DbConnection, key: str, value: str) -> None:
    from aeo.auth_users import _raw_config_set

    _raw_config_set(conn, key, value)


def _raw_delete(conn: DbConnection, key: str) -> None:
    from aeo.auth_users import _raw_config_delete

    _raw_config_delete(conn, key)


def issue_install_token_if_needed() -> str | None:
    """Create a token when the install has no users. Returns plaintext only once."""
    from aeo.auth_users import count_users, ensure_auth_tables

    settings = get_settings()
    with db_session() as conn:
        ensure_auth_tables(conn)
        ensure_install_tables(conn)
        if count_users(conn) > 0:
            _raw_delete(conn, INSTALL_TOKEN_HASH_KEY)
            return None
        existing = _raw_get(conn, INSTALL_TOKEN_HASH_KEY)
        env_token = (settings.aeo_install_token or "").strip()
        if env_token:
            if not existing or not _verify_token(env_token, existing):
                _raw_set(conn, INSTALL_TOKEN_HASH_KEY, _hash_token(env_token))
            return None
        if existing:
            return None
        token = secrets.token_urlsafe(32)
        _raw_set(conn, INSTALL_TOKEN_HASH_KEY, _hash_token(token))
        return token


def announce_install_token(token: str) -> None:
    # Printed once to container stdout so the operator can copy it.
    # The value is not written to application logs.
    print(f"OpenGEO install token (shown once): {token}", flush=True)


def verify_install_token(conn: DbConnection, token: str) -> bool:
    provided = (token or "").strip()
    if not provided:
        return False
    stored = _raw_get(conn, INSTALL_TOKEN_HASH_KEY)
    if not stored:
        return False
    return _verify_token(provided, stored)


def consume_install_token(conn: DbConnection) -> None:
    _raw_delete(conn, INSTALL_TOKEN_HASH_KEY)


def setup_requires_token(conn: DbConnection | None = None) -> bool:
    from aeo.auth_users import count_users, ensure_auth_tables

    def _check(session: DbConnection) -> bool:
        ensure_auth_tables(session)
        return count_users(session) == 0

    if conn is not None:
        return _check(conn)
    with db_session() as session:
        return _check(session)
