"""Shareable read-only links (weekly report) without exposing API keys."""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from aeo.db import DbConnection, execute, fetch_one, utc_now

KINDS = frozenset({"weekly_report"})


def ensure_share_links_table(conn: DbConnection) -> None:
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS share_links (
          token TEXT PRIMARY KEY,
          kind TEXT NOT NULL,
          params_json TEXT NOT NULL,
          created_by TEXT,
          created_at TEXT NOT NULL,
          expires_at TEXT
        )
        """,
    )


def create_share_link(
    conn: DbConnection,
    *,
    kind: str,
    params: dict[str, Any],
    created_by: str | None = None,
    ttl_days: int = 30,
) -> dict[str, Any]:
    ensure_share_links_table(conn)
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS)}")
    token = secrets.token_urlsafe(24)
    now = utc_now()
    expires = (
        datetime.now(timezone.utc) + timedelta(days=max(1, min(ttl_days, 365)))
    ).replace(microsecond=0).isoformat()
    execute(
        conn,
        """
        INSERT INTO share_links (token, kind, params_json, created_by, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (token, kind, json.dumps(params or {}), created_by or "", now, expires),
    )
    return {
        "token": token,
        "kind": kind,
        "params": params or {},
        "created_at": now,
        "expires_at": expires,
        "path": f"/share/{token}",
        "api_path": f"/api/share/{token}",
    }


def resolve_share_link(conn: DbConnection, token: str) -> dict[str, Any]:
    """Validate token and return the share envelope (no report build).

    Report payloads for weekly_report are attached by the API from
    executive_report_cache (grain=week_share); see api_resolve_share.
    """
    ensure_share_links_table(conn)
    row = fetch_one(conn, "SELECT * FROM share_links WHERE token = ?", (token,))
    if not row:
        raise ValueError("Enlace no encontrado")
    expires = str(row.get("expires_at") or "")
    if expires and expires < utc_now():
        raise ValueError("Enlace caducado")
    params: Any = {}
    raw = row.get("params_json")
    if isinstance(raw, dict):
        params = raw
    elif isinstance(raw, str) and raw:
        try:
            params = json.loads(raw)
        except json.JSONDecodeError:
            params = {}
    kind = str(row.get("kind") or "")
    return {
        "token": token,
        "kind": kind,
        "params": params if isinstance(params, dict) else {},
        "read_only": True,
        "expires_at": row.get("expires_at"),
    }
