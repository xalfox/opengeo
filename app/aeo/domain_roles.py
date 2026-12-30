"""Editable owned / earned / competitor URL patterns.

Owned profiles (LinkedIn, X, YouTube, Crunchbase, …) count as the brand in
citations and in citation SoV. Earned stays a third class and is not the brand.
"""

from __future__ import annotations

from typing import Any

from aeo.db import DbConnection, execute, fetch_all, utc_now
from aeo.disambiguation import is_owned_domain, normalize_domain, owned_domain

# Public fork ships no seeded owned profiles. Add them via the domain_roles API/UI.
SEED_ROLES: tuple[tuple[str, str, str], ...] = ()

ROLES = frozenset({"owned", "earned", "competitor"})

_cache: list[tuple[str, str]] | None = None


def ensure_domain_roles(conn: DbConnection) -> None:
    from aeo.sql_dialect import is_postgres

    if is_postgres():
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS domain_roles (
              pattern TEXT PRIMARY KEY,
              role TEXT NOT NULL,
              note TEXT,
              updated_at TEXT
            )
            """,
        )
    else:
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS domain_roles (
              pattern TEXT PRIMARY KEY,
              role TEXT NOT NULL,
              note TEXT,
              updated_at TEXT
            )
            """,
        )
    for pattern, role, note in SEED_ROLES:
        execute(
            conn,
            """
            INSERT INTO domain_roles (pattern, role, note, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(pattern) DO NOTHING
            """,
            (pattern, role, note, utc_now()),
        )
    refresh_role_cache(conn)


def ensure_prompt_events(conn: DbConnection) -> None:
    from aeo.sql_dialect import is_postgres

    if is_postgres():
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS prompt_events (
              id BIGSERIAL PRIMARY KEY,
              prompt_id TEXT NOT NULL,
              event TEXT NOT NULL,
              actor TEXT,
              batch_id TEXT,
              created_at TEXT NOT NULL
            )
            """,
        )
    else:
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS prompt_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              prompt_id TEXT NOT NULL,
              event TEXT NOT NULL,
              actor TEXT,
              batch_id TEXT,
              created_at TEXT NOT NULL
            )
            """,
        )
    execute(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_prompt_events_batch ON prompt_events(batch_id, created_at)",
    )


def refresh_role_cache(conn: DbConnection | None = None) -> list[tuple[str, str]]:
    global _cache
    rows: list[dict[str, Any]] = []
    if conn is not None:
        try:
            rows = fetch_all(conn, "SELECT pattern, role FROM domain_roles")
        except Exception:
            rows = []
    if rows:
        _cache = [(str(r["pattern"]), str(r["role"])) for r in rows if r.get("pattern")]
    elif _cache is None:
        _cache = [(p, role) for p, role, _note in SEED_ROLES]
    return list(_cache or [])


def _patterns() -> list[tuple[str, str]]:
    if _cache is None:
        return [(p, role) for p, role, _note in SEED_ROLES]
    return _cache


def pattern_matches(pattern: str, domain: str, url: str) -> bool:
    needle = (pattern or "").strip().lower()
    if not needle:
        return False
    host = (domain or "").lower()
    blob = (url or "").lower()
    if "/" in needle:
        return needle in blob
    return host == needle or host.endswith("." + needle)


def map_citation_domain(raw_domain: Any, raw_url: Any) -> str | None:
    """Map a citation to the SoV domain. Owned profiles collapse to the owned domain."""
    domain = normalize_domain(str(raw_domain or ""))
    url = str(raw_url or "")
    if not domain and not url:
        return None
    if is_owned_domain(domain) or is_owned_domain(url):
        return owned_domain()
    for pattern, role in _patterns():
        if role == "owned" and pattern_matches(pattern, domain, url):
            return owned_domain()
    return domain or None


def ownership_for(domain: str, url: str) -> str:
    """own | earned | competitor | other.

    Platforms (YouTube, Reddit, Trustpilot, …) are not competitors unless the
    pattern is explicitly stored as role=competitor in domain_roles.
    """
    if is_owned_domain(domain) or is_owned_domain(url):
        return "own"
    host = normalize_domain(domain) or normalize_domain(url)
    earned = False
    for pattern, role in _patterns():
        if not pattern_matches(pattern, host, url):
            continue
        if role == "owned":
            return "own"
        if role == "earned":
            earned = True
        elif role == "competitor":
            return "competitor"
    if earned:
        return "earned"
    return "other"


def list_domain_roles(conn: DbConnection) -> list[dict[str, Any]]:
    ensure_domain_roles(conn)
    return fetch_all(
        conn,
        "SELECT pattern, role, note, updated_at FROM domain_roles ORDER BY role, pattern",
    )


def upsert_domain_role(
    conn: DbConnection, *, pattern: str, role: str, note: str | None = None
) -> dict[str, Any]:
    ensure_domain_roles(conn)
    cleaned = pattern.strip().lower()
    if not cleaned or len(cleaned) < 3:
        raise ValueError("pattern is too short")
    if role not in ROLES:
        raise ValueError("role must be owned, earned or competitor")
    now = utc_now()
    execute(
        conn,
        """
        INSERT INTO domain_roles (pattern, role, note, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(pattern) DO UPDATE SET
          role = excluded.role,
          note = excluded.note,
          updated_at = excluded.updated_at
        """,
        (cleaned, role, note, now),
    )
    refresh_role_cache(conn)
    return {"pattern": cleaned, "role": role, "note": note, "updated_at": now}


def delete_domain_role(conn: DbConnection, pattern: str) -> None:
    ensure_domain_roles(conn)
    execute(conn, "DELETE FROM domain_roles WHERE pattern = ?", (pattern.strip().lower(),))
    refresh_role_cache(conn)


def record_prompt_event(
    conn: DbConnection,
    *,
    prompt_id: str,
    event: str,
    actor: str | None = None,
    batch_window_minutes: int = 15,
) -> str:
    """Group promotions by the same actor inside a short window into one batch."""
    import uuid

    ensure_prompt_events(conn)
    now = utc_now()
    existing = fetch_all(
        conn,
        """
        SELECT batch_id, created_at FROM prompt_events
        WHERE event = ? AND COALESCE(actor, '') = ?
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (event, actor or ""),
    )
    batch_id = str(uuid.uuid4())
    if existing:
        stamp = str(existing[0].get("created_at") or "")
        # Lexicographic ISO timestamps: keep the batch when the previous event
        # is within the window. Compare on the minute prefix to stay dialect-free.
        if _within_minutes(stamp, now, batch_window_minutes) and existing[0].get("batch_id"):
            batch_id = str(existing[0]["batch_id"])
    execute(
        conn,
        """
        INSERT INTO prompt_events (prompt_id, event, actor, batch_id, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (prompt_id, event, actor, batch_id, now),
    )
    return batch_id


def _within_minutes(earlier: str, later: str, minutes: int) -> bool:
    from datetime import datetime

    def _parse(value: str) -> datetime | None:
        text = (value or "").replace("Z", "")
        if len(text) < 19:
            return None
        try:
            return datetime.fromisoformat(text[:19])
        except ValueError:
            return None

    a = _parse(earlier)
    b = _parse(later)
    if not a or not b:
        return False
    return abs((b - a).total_seconds()) <= minutes * 60


def promotion_timeline(conn: DbConnection, *, limit: int = 12) -> list[dict[str, Any]]:
    ensure_prompt_events(conn)
    rows = fetch_all(
        conn,
        """
        SELECT batch_id,
               MIN(created_at) AS at,
               MAX(actor) AS actor,
               COUNT(*) AS n
        FROM prompt_events
        WHERE event = 'promoted'
        GROUP BY batch_id
        ORDER BY MIN(created_at) DESC
        LIMIT ?
        """,
        (limit,),
    )
    return [
        {
            "batch_id": r.get("batch_id"),
            "at": r.get("at"),
            "actor": r.get("actor"),
            "n": int(r.get("n") or 0),
            "label": f"{int(r.get('n') or 0)} prompts promocionados",
        }
        for r in rows
    ]
