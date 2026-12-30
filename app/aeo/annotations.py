"""Chart annotations: manual notes and automatic events on ISO weeks."""

from __future__ import annotations

from typing import Any

from aeo.db import DbConnection, execute, fetch_all, utc_now

ANNOTATION_TYPES = frozenset(
    {"manual", "promotion", "catalog", "deploy", "publication", "aborted"}
)


def ensure_annotations(conn: DbConnection) -> None:
    from aeo.sql_dialect import is_postgres

    if is_postgres():
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS chart_annotations (
              id BIGSERIAL PRIMARY KEY,
              week TEXT,
              note TEXT NOT NULL,
              kind TEXT NOT NULL,
              actor TEXT,
              created_at TEXT NOT NULL
            )
            """,
        )
    else:
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS chart_annotations (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              week TEXT,
              note TEXT NOT NULL,
              kind TEXT NOT NULL,
              actor TEXT,
              created_at TEXT NOT NULL
            )
            """,
        )
    from aeo.markets import add_column

    add_column(conn, "chart_annotations", "market_id", "TEXT NOT NULL DEFAULT 'es'")
    execute(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_chart_annotations_week ON chart_annotations(week, created_at)",
    )


def add_annotation(
    conn: DbConnection,
    *,
    week: str | None,
    note: str,
    kind: str = "manual",
    actor: str | None = None,
) -> dict[str, Any]:
    ensure_annotations(conn)
    if kind not in ANNOTATION_TYPES:
        raise ValueError(f"kind must be one of {sorted(ANNOTATION_TYPES)}")
    text = (note or "").strip()
    if not text:
        raise ValueError("note is required")
    from aeo.markets import current_market

    market_id = current_market()
    execute(
        conn,
        """
        INSERT INTO chart_annotations (week, note, kind, actor, created_at, market_id)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (week, text[:500], kind, actor, utc_now(), market_id),
    )
    return {"week": week, "note": text[:500], "kind": kind, "actor": actor, "market_id": market_id}


def note_auto(
    conn: DbConnection,
    *,
    kind: str,
    note: str,
    actor: str | None = None,
    week: str | None = None,
) -> dict[str, Any] | None:
    """Record an automatic annotation once per week, kind and note."""
    from datetime import date

    from aeo.db import fetch_one
    from aeo.schedule import iso_week_label

    label = week or iso_week_label(date.today())
    ensure_annotations(conn)
    from aeo.markets import BASE_MARKET_ID, current_market

    market_id = current_market()
    existing = fetch_one(
        conn,
        """
        SELECT id FROM chart_annotations
        WHERE week = ? AND kind = ? AND note = ?
          AND COALESCE(market_id, ?) = ?
        LIMIT 1
        """,
        (label, kind, note[:500], BASE_MARKET_ID, market_id),
    )
    if existing:
        return None
    return add_annotation(conn, week=label, note=note, kind=kind, actor=actor)


def list_annotations(conn: DbConnection, *, limit: int = 50) -> list[dict[str, Any]]:
    from aeo.markets import BASE_MARKET_ID, current_market

    ensure_annotations(conn)
    return fetch_all(
        conn,
        """
        SELECT id, week, note, kind, actor, created_at
        FROM chart_annotations
        WHERE COALESCE(market_id, ?) = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (BASE_MARKET_ID, current_market(), max(1, min(limit, 200))),
    )
