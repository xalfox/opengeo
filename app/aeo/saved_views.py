"""Persisted filter views for Prompts / Gaps / Competitors."""

from __future__ import annotations

import json
import secrets
from typing import Any

from aeo.db import DbConnection, execute, fetch_all, fetch_one, utc_now

SCOPES = frozenset({"prompts", "gaps", "competitors"})


def ensure_saved_views_table(conn: DbConnection) -> None:
    from aeo.sql_dialect import is_postgres

    if is_postgres():
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS saved_views (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              scope TEXT NOT NULL,
              filters_json TEXT NOT NULL,
              created_by TEXT,
              created_at TEXT NOT NULL
            )
            """,
        )
        execute(
            conn,
            "CREATE INDEX IF NOT EXISTS idx_saved_views_scope ON saved_views(scope, created_at DESC)",
        )
    else:
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS saved_views (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              scope TEXT NOT NULL,
              filters_json TEXT NOT NULL,
              created_by TEXT,
              created_at TEXT NOT NULL
            )
            """,
        )
        execute(
            conn,
            "CREATE INDEX IF NOT EXISTS idx_saved_views_scope ON saved_views(scope, created_at DESC)",
        )
    from aeo.markets import add_column

    add_column(conn, "saved_views", "market_id", "TEXT NOT NULL DEFAULT 'es'")


def list_saved_views(conn: DbConnection, *, scope: str | None = None) -> list[dict[str, Any]]:
    from aeo.markets import BASE_MARKET_ID, current_market

    ensure_saved_views_table(conn)
    mid = current_market()
    if scope:
        if scope not in SCOPES:
            raise ValueError(f"scope must be one of {sorted(SCOPES)}")
        rows = fetch_all(
            conn,
            """
            SELECT id, name, scope, filters_json, created_by, created_at
            FROM saved_views WHERE scope = ? AND COALESCE(market_id, ?) = ?
            ORDER BY created_at DESC
            """,
            (scope, BASE_MARKET_ID, mid),
        )
    else:
        rows = fetch_all(
            conn,
            """
            SELECT id, name, scope, filters_json, created_by, created_at
            FROM saved_views
            WHERE COALESCE(market_id, ?) = ?
            ORDER BY scope, created_at DESC
            """,
            (BASE_MARKET_ID, mid),
        )
    return [_row(r) for r in rows]


def create_saved_view(
    conn: DbConnection,
    *,
    name: str,
    scope: str,
    filters: dict[str, Any],
    created_by: str | None = None,
) -> dict[str, Any]:
    ensure_saved_views_table(conn)
    name = (name or "").strip()
    if len(name) < 1:
        raise ValueError("name required")
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {sorted(SCOPES)}")
    from aeo.markets import current_market

    view_id = secrets.token_hex(8)
    now = utc_now()
    execute(
        conn,
        """
        INSERT INTO saved_views (id, name, scope, filters_json, created_by, created_at, market_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (view_id, name, scope, json.dumps(filters or {}), created_by or "", now, current_market()),
    )
    row = fetch_one(conn, "SELECT * FROM saved_views WHERE id = ?", (view_id,))
    return _row(row or {})


def delete_saved_view(conn: DbConnection, view_id: str) -> bool:
    ensure_saved_views_table(conn)
    existing = fetch_one(conn, "SELECT id FROM saved_views WHERE id = ?", (view_id,))
    if not existing:
        return False
    execute(conn, "DELETE FROM saved_views WHERE id = ?", (view_id,))
    return True


def _row(row: dict[str, Any]) -> dict[str, Any]:
    filters: Any = {}
    raw = row.get("filters_json")
    if isinstance(raw, dict):
        filters = raw
    elif isinstance(raw, str) and raw:
        try:
            filters = json.loads(raw)
        except json.JSONDecodeError:
            filters = {}
    return {
        "id": row.get("id"),
        "name": row.get("name"),
        "scope": row.get("scope"),
        "filters": filters if isinstance(filters, dict) else {},
        "created_by": row.get("created_by") or "",
        "created_at": row.get("created_at"),
    }
