from __future__ import annotations

import logging
from datetime import date
from typing import Any

from aeo.db import (
    DbConnection,
    execute,
    fetch_all,
    fetch_one,
    upsert_competitor_domain,
)
from aeo.disambiguation import brand_name, is_owned_domain, normalize_domain, owned_domain
from aeo.settings import load_denylist
from aeo.sql_dialect import json_db_value, parse_json_field


def is_denied(domain: str, denylist: set[str] | None = None) -> bool:
    deny = denylist if denylist is not None else load_denylist()
    d = normalize_domain(domain)
    if d in deny:
        return True
    for denied in deny:
        if d.endswith(f".{denied}"):
            return True
    return False


def _market_pair() -> tuple[str, str]:
    from aeo.markets import BASE_MARKET_ID, current_market

    return BASE_MARKET_ID, current_market()


def competitor_status_map(conn: DbConnection) -> dict[str, str]:
    base, mid = _market_pair()
    rows = fetch_all(
        conn,
        "SELECT domain, status FROM competitors WHERE COALESCE(market_id, ?) = ?",
        (base, mid),
    )
    return {normalize_domain(r["domain"]): str(r["status"]) for r in rows if r.get("domain")}


def pick_preferred_rival(
    candidates: list[dict[str, Any]],
    *,
    excluded: set[str] | None = None,
    status_by_domain: dict[str, str] | None = None,
    tracked_only: bool = False,
) -> tuple[str | None, float, str]:
    """Pick rival preferring tracked > discovered > other (by share).

    Returns (domain, share, status) where status is tracked|discovered|unknown.
    Skips the owned brand, ignored competitors, and denylisted/excluded domains.
    ``tracked_only=True`` (R4, Ronda 7) never falls back to discovered/other —
    surfaces that must show tracked rivals exclusively get (None, 0.0, "unknown")
    when no tracked candidate exists.
    """
    deny = excluded if excluded is not None else load_denylist()
    status_by_domain = status_by_domain or {}
    cleaned: list[dict[str, Any]] = []
    for raw in candidates:
        d = normalize_domain(str(raw.get("domain") or ""))
        if not d or is_owned_domain(d) or is_denied(d, deny):
            continue
        st = status_by_domain.get(d) or "unknown"
        if st == "ignored":
            continue
        share = float(raw.get("share") or 0)
        cleaned.append({"domain": d, "share": share, "status": st})

    tracked = [c for c in cleaned if c["status"] == "tracked"]
    discovered = [c for c in cleaned if c["status"] == "discovered"]
    other = [c for c in cleaned if c["status"] not in ("tracked", "discovered")]
    pools = (tracked,) if tracked_only else (tracked, discovered, other)
    for pool in pools:
        if not pool:
            continue
        best = max(pool, key=lambda x: x["share"])
        status_out = best["status"] if best["status"] in ("tracked", "discovered") else "unknown"
        return best["domain"], best["share"], status_out
    return None, 0.0, "unknown"


def upsert_discovered_domains(
    conn: DbConnection,
    domains: list[str],
    cluster: str,
    seen_at: str,
) -> None:
    for domain in domains:
        if not domain or domain == owned_domain() or is_denied(domain):
            continue
        upsert_competitor_domain(conn, domain=domain, cluster=cluster, seen_at=seen_at)


def create_competitor(
    conn: DbConnection,
    domain: str,
    *,
    name: str | None = None,
    status: str = "tracked",
    cluster: str | None = None,
) -> dict[str, Any]:
    """Manually add or promote a competitor domain."""
    if status not in ("tracked", "ignored", "discovered"):
        raise ValueError(f"Invalid status: {status}")

    d = normalize_domain(domain)
    if not d or "." not in d:
        raise ValueError("Invalid domain")
    if is_owned_domain(d):
        raise ValueError(f"Cannot track {brand_name()} domain as competitor")
    if is_denied(d):
        raise ValueError(f"Domain {d} is on the denylist")

    seen_at = date.today().isoformat()
    from aeo.markets import BASE_MARKET_ID, current_market

    mid = current_market()
    existing = fetch_one(
        conn,
        "SELECT * FROM competitors WHERE domain = ? AND COALESCE(market_id, ?) = ?",
        (d, BASE_MARKET_ID, mid),
    )
    clusters: list[str] = []
    if existing:
        clusters = list(parse_json_field(existing.get("clusters_json")) or [])
    if cluster and cluster not in clusters:
        clusters.append(cluster)

    if existing:
        execute(
            conn,
            """
            UPDATE competitors
            SET status = ?, name = COALESCE(?, name), last_seen = ?,
                clusters_json = ?
            WHERE domain = ? AND COALESCE(market_id, ?) = ?
            """,
            (status, name, seen_at, json_db_value(clusters), d, BASE_MARKET_ID, mid),
        )
    else:
        execute(
            conn,
            """
            INSERT INTO competitors (market_id, domain, name, status, first_seen, last_seen, clusters_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (mid, d, name, status, seen_at, seen_at, json_db_value(clusters)),
        )

    row = fetch_one(
        conn,
        "SELECT * FROM competitors WHERE domain = ? AND COALESCE(market_id, ?) = ?",
        (d, BASE_MARKET_ID, mid),
    )
    assert row is not None
    row["clusters"] = parse_json_field(row.get("clusters_json"))
    return row


def get_competitors(
    conn: DbConnection,
    *,
    cluster: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """Tracked list. Citations and share use the latest week and the same universe.

    A market other than Spain does not read competitor_citation_totals: that
    rollup is Spain's. Citations and share stay at 0 until this market measures.
    """
    base, mid = _market_pair()
    period = None
    if mid == base:
        ensure_competitor_totals(conn)
        present = fetch_one(conn, "SELECT updated_at, period FROM competitor_totals_meta WHERE id = 1")
        if not present:
            refresh_competitor_totals(conn)
            present = fetch_one(conn, "SELECT updated_at, period FROM competitor_totals_meta WHERE id = 1")
        period = (present or {}).get("period")
        cite_sql = """
               COALESCE(t.citations, 0) AS citations,
               COALESCE(t.avg_share, 0) AS avg_share
        FROM competitors c
        LEFT JOIN competitor_citation_totals t ON t.domain = c.domain
        """
    else:
        cite_sql = """
               0 AS citations,
               0.0 AS avg_share
        FROM competitors c
        """
    query = f"""
        SELECT c.domain, c.name, c.status, c.first_seen, c.last_seen, c.clusters_json,
               {cite_sql}
        WHERE COALESCE(c.market_id, ?) = ?
    """
    params: list[Any] = [base, mid]
    if status:
        query += " AND c.status = ?"
        params.append(status)
    query += """
        ORDER BY citations DESC, c.last_seen DESC
    """
    rows = fetch_all(conn, query, tuple(params))

    out: list[dict[str, Any]] = []
    for row in rows:
        clusters = parse_json_field(row.get("clusters_json")) or []
        if cluster and cluster not in clusters:
            continue
        row["clusters"] = clusters
        row["citations"] = row.get("citations") or 0
        row["avg_share"] = row.get("avg_share") or 0.0
        row["share_period"] = period
        out.append(row)
    return out


def ensure_competitor_totals(conn: DbConnection) -> None:
    from aeo.sql_dialect import is_postgres

    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS competitor_citation_totals (
          domain TEXT PRIMARY KEY,
          citations INTEGER NOT NULL DEFAULT 0,
          avg_share DOUBLE PRECISION,
          updated_at TEXT
        )
        """,
    )
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS competitor_totals_meta (
          id INTEGER PRIMARY KEY,
          updated_at TEXT
        )
        """,
    )
    if is_postgres():
        execute(conn, "ALTER TABLE competitor_totals_meta ADD COLUMN IF NOT EXISTS period TEXT")
    else:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(competitor_totals_meta)").fetchall()}
        if "period" not in cols:
            execute(conn, "ALTER TABLE competitor_totals_meta ADD COLUMN period TEXT")
    ensure_competitor_cite_weekly(conn)


def ensure_competitor_cite_weekly(conn: DbConnection) -> None:
    """Materialized week×domain citation counts (avoids re-scanning competitor_sov_weekly)."""
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS competitor_cite_weekly (
          week TEXT NOT NULL,
          domain TEXT NOT NULL,
          citations INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY (week, domain)
        )
        """,
    )
    execute(
        conn,
        """
        CREATE INDEX IF NOT EXISTS idx_competitor_cite_weekly_week
        ON competitor_cite_weekly (week)
        """,
    )
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS competitor_cite_weekly_meta (
          id INTEGER PRIMARY KEY,
          updated_at TEXT,
          weeks INTEGER NOT NULL DEFAULT 0
        )
        """,
    )


def refresh_competitor_cite_weekly(conn: DbConnection) -> int:
    """Rebuild week×domain aggregate from the heavy view (one scan)."""
    from aeo.db import utc_now

    ensure_competitor_cite_weekly(conn)
    execute(conn, "DELETE FROM competitor_cite_weekly")
    execute(
        conn,
        """
        INSERT INTO competitor_cite_weekly (week, domain, citations)
        SELECT week, domain, COALESCE(SUM(citations), 0)
        FROM competitor_sov_weekly
        WHERE week IS NOT NULL AND domain IS NOT NULL
        GROUP BY week, domain
        """,
    )
    row = fetch_one(conn, "SELECT COUNT(*) AS n FROM competitor_cite_weekly")
    n = int((row or {}).get("n") or 0)
    week_row = fetch_one(conn, "SELECT COUNT(DISTINCT week) AS w FROM competitor_cite_weekly")
    execute(
        conn,
        """
        INSERT INTO competitor_cite_weekly_meta (id, updated_at, weeks) VALUES (1, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          updated_at = excluded.updated_at,
          weeks = excluded.weeks
        """,
        (utc_now(), int((week_row or {}).get("w") or 0)),
    )
    return n


def _cite_weekly_ready(conn: DbConnection) -> bool:
    ensure_competitor_cite_weekly(conn)
    row = fetch_one(conn, "SELECT weeks FROM competitor_cite_weekly_meta WHERE id = 1")
    return bool(row and int(row.get("weeks") or 0) > 0)


def refresh_competitor_totals(conn: DbConnection, *, week: str | None = None) -> int:
    """One grouped pass over weekly SoV, then list/KPI reads stay on the small table."""
    from aeo.canonical import resolve_display_period
    from aeo.db import utc_now

    ensure_competitor_totals(conn)
    # Keep multi-week series aggregate warm whenever we refresh the latest-week snapshot.
    try:
        refresh_competitor_cite_weekly(conn)
    except Exception:
        logging.getLogger(__name__).exception("competitor_cite_weekly refresh failed")
    if not week:
        resolved = resolve_display_period(conn, grain="week", prefer_complete=True)
        week = resolved.get("period")
    if not week:
        latest = fetch_one(conn, "SELECT MAX(week) AS week FROM competitor_sov_weekly")
        week = (latest or {}).get("week")
    execute(conn, "DELETE FROM competitor_citation_totals")
    if week:
        # Prefer materialized week×domain when available (same numbers, no view scan).
        source = (
            "competitor_cite_weekly"
            if _cite_weekly_ready(conn)
            else "competitor_sov_weekly"
        )
        if source == "competitor_cite_weekly":
            execute(
                conn,
                """
                INSERT INTO competitor_citation_totals (domain, citations, avg_share, updated_at)
                SELECT domain,
                       COALESCE(SUM(citations), 0),
                       CAST(SUM(citations) AS REAL) / NULLIF(
                         (SELECT SUM(citations) FROM competitor_cite_weekly WHERE week = ?),
                         0
                       ),
                       ?
                FROM competitor_cite_weekly
                WHERE week = ?
                GROUP BY domain
                """,
                (week, utc_now(), week),
            )
        else:
            execute(
                conn,
                """
                INSERT INTO competitor_citation_totals (domain, citations, avg_share, updated_at)
                SELECT domain,
                       COALESCE(SUM(citations), 0),
                       CAST(SUM(citations) AS REAL) / NULLIF(
                         (SELECT SUM(citations) FROM competitor_sov_weekly WHERE week = ?),
                         0
                       ),
                       ?
                FROM competitor_sov_weekly
                WHERE week = ?
                GROUP BY domain
                """,
                (week, utc_now(), week),
            )
    execute(
        conn,
        """
        INSERT INTO competitor_totals_meta (id, updated_at, period) VALUES (1, ?, ?)
        ON CONFLICT(id) DO UPDATE SET updated_at = excluded.updated_at, period = excluded.period
        """,
        (utc_now(), week),
    )
    row = fetch_one(conn, "SELECT COUNT(*) AS n FROM competitor_citation_totals")
    return int((row or {}).get("n") or 0)


def _deny_clause(denylist: set[str]) -> tuple[str, list[Any]]:
    exact = sorted({d for d in denylist if d})
    if not exact:
        return "", []
    marks = ", ".join("?" for _ in exact)
    likes = " OR ".join("c.domain LIKE ?" for _ in exact)
    params: list[Any] = list(exact) + [f"%.{d}" for d in exact]
    return f" AND c.domain NOT IN ({marks}) AND NOT ({likes})", params


def competitor_status_summary(conn: DbConnection) -> dict[str, int]:
    """Counts by status for the active market."""
    base, mid = _market_pair()
    rows = fetch_all(
        conn,
        """
        SELECT status, COUNT(*) AS n
        FROM competitors
        WHERE COALESCE(market_id, ?) = ?
        GROUP BY status
        """,
        (base, mid),
    )
    counts = {"tracked": 0, "discovered": 0, "ignored": 0}
    for row in rows:
        status = str(row.get("status") or "")
        if status in counts:
            counts[status] = int(row.get("n") or 0)
    return {
        "tracked_count": counts["tracked"],
        "discovered_count": counts["discovered"],
        "ignored_count": counts["ignored"],
    }


def competitors_overview(
    conn: DbConnection, *, cluster: str | None = None
) -> dict[str, Any]:
    """Tracked rows plus status counts. Discovered domains stay on the paginated endpoint."""
    tracked = get_competitors(conn, cluster=cluster, status="tracked")
    summary = competitor_status_summary(conn)
    if cluster:
        summary["tracked_count"] = len(tracked)
    return {"tracked": tracked, "summary": summary}


def count_discovered(conn: DbConnection) -> int:
    """Discovered domains after the same denylist the inbox uses."""
    denylist = load_denylist()
    clause, params = _deny_clause(denylist)
    base, mid = _market_pair()
    row = fetch_one(
        conn,
        f"""
        SELECT COUNT(*) AS n FROM competitors c
        WHERE c.status = 'discovered' AND COALESCE(c.market_id, ?) = ?{clause}
        """,
        (base, mid, *params),
    )
    return int((row or {}).get("n") or 0)


def get_new_competitors(
    conn: DbConnection,
    limit: int = 500,
    *,
    q: str | None = None,
    offset: int = 0,
    cluster: str | None = None,
) -> dict[str, Any]:
    base, mid = _market_pair()
    if mid == base:
        try:
            ensure_competitor_totals(conn)
            present = fetch_one(conn, "SELECT updated_at FROM competitor_totals_meta WHERE id = 1")
            if not present:
                refresh_competitor_totals(conn)
        except Exception:
            # Totals refresh must not 500 the inbox; rankings fall back to 0 citations.
            logging.getLogger(__name__).exception(
                "competitor totals refresh skipped for /competitors/new"
            )
    denylist = load_denylist()
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    deny_sql, deny_params = _deny_clause(denylist)
    filters = ["c.status = 'discovered'", "COALESCE(c.market_id, ?) = ?"]
    params: list[Any] = [base, mid]
    from aeo.sql_dialect import is_postgres

    # Postgres stores clusters_json as JSONB — cast to text before string ops.
    clusters_text = (
        "COALESCE(c.clusters_json::text, '')" if is_postgres() else "COALESCE(c.clusters_json, '')"
    )
    q_norm = (q or "").strip().lower()
    if q_norm:
        filters.append(
            f"(LOWER(c.domain) LIKE ? OR LOWER(COALESCE(c.name, '')) LIKE ? OR LOWER({clusters_text}) LIKE ?)"
        )
        like = f"%{q_norm}%"
        params.extend([like, like, like])
    if cluster:
        filters.append(f"{clusters_text} LIKE ?")
        params.append(f'%"{cluster}"%')
    where = " AND ".join(filters) + deny_sql
    params.extend(deny_params)
    total_row = fetch_one(
        conn,
        f"SELECT COUNT(*) AS n FROM competitors c WHERE {where}",
        tuple(params),
    )
    total = int((total_row or {}).get("n") or 0)
    if mid == base:
        cite_sql = """
               COALESCE(t.citations, 0) AS citations,
               COALESCE(t.avg_share, 0) AS avg_share
        FROM competitors c
        LEFT JOIN competitor_citation_totals t ON t.domain = c.domain
        """
        order_sql = "COALESCE(t.citations, 0) DESC, c.last_seen DESC, c.domain"
    else:
        cite_sql = """
               0 AS citations,
               0.0 AS avg_share
        FROM competitors c
        """
        order_sql = "c.last_seen DESC, c.domain"
    rows = fetch_all(
        conn,
        f"""
        SELECT c.domain, c.name, c.status, c.first_seen, c.last_seen, c.clusters_json,
               {cite_sql}
        WHERE {where}
        ORDER BY {order_sql}
        LIMIT ? OFFSET ?
        """,
        tuple([*params, limit, offset]),
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        row["clusters"] = parse_json_field(row.get("clusters_json"))
        row["citations"] = row.get("citations") or 0
        row["avg_share"] = row.get("avg_share") or 0.0
        out.append(row)
    return {"items": out, "total": total, "limit": limit, "offset": offset}


def get_discovered_page(
    conn: DbConnection,
    *,
    page: int = 1,
    limit: int = 50,
    q: str | None = None,
    cluster: str | None = None,
) -> dict[str, Any]:
    """Discovered inbox page, citations desc. `page` is 1-based."""
    page_n = max(1, int(page))
    limit_n = max(1, min(int(limit), 200))
    offset = (page_n - 1) * limit_n
    payload = get_new_competitors(conn, limit=limit_n, q=q, offset=offset, cluster=cluster)
    payload["page"] = page_n
    return payload


def get_competitor_kpis(
    conn: DbConnection, *, week: str | None = None
) -> dict[str, Any]:
    """Owned brand vs competition KPIs for a display week (default: last closed week)."""
    from aeo.canonical import resolve_display_period

    base, mid = _market_pair()
    if mid != base:
        summary = competitor_status_summary(conn)
        return {
            "week": None,
            "prev_week": None,
            "partial": False,
            "brand_share": 0.0,
            "brand_share_delta": None,
            "brand_citations": 0,
            "total_citations": 0,
            "top_rival": None,
            "gap_pp": 0.0,
            "gap_pp_delta": None,
            "tracked_ahead": 0,
            "tracked_count": summary["tracked_count"],
            "discovered_count": summary["discovered_count"],
            "leaderboard": [],
        }

    resolved = resolve_display_period(conn, grain="week", period=week, prefer_complete=True)
    week = resolved.get("period")
    if not week:
        week_row = fetch_one(conn, "SELECT MAX(week) AS week FROM competitor_sov_weekly")
        week = week_row["week"] if week_row and week_row.get("week") else None
    if not week:
        return {
            "week": None,
            "prev_week": None,
            "partial": False,
            "brand_share": 0.0,
            "brand_share_delta": None,
            "brand_citations": 0,
            "total_citations": 0,
            "top_rival": None,
            "gap_pp": 0.0,
            "gap_pp_delta": None,
            "tracked_ahead": 0,
            "tracked_count": 0,
            "discovered_count": 0,
            "leaderboard": [],
        }

    rows = fetch_all(
        conn,
        """
        SELECT domain, SUM(citations) AS citations
        FROM competitor_sov_weekly
        WHERE week = ?
        GROUP BY domain
        ORDER BY citations DESC
        """,
        (week,),
    )
    total = sum(int(r.get("citations") or 0) for r in rows) or 0
    by_domain = {r["domain"]: int(r.get("citations") or 0) for r in rows}

    brand_citations = by_domain.get(owned_domain(), 0)
    brand_share = (brand_citations / total) if total else 0.0

    tracked_rows = fetch_all(
        conn,
        "SELECT domain, name, status FROM competitors WHERE status IN ('tracked', 'discovered')",
    )
    tracked_meta = {
        r["domain"]: r for r in tracked_rows if r.get("status") == "tracked"
    }
    tracked_count = len(tracked_meta)
    discovered_count = count_discovered(conn)

    # Canonical rival = same function as KPI gap (tracked/discovered, no youtube/media).
    from aeo.rival_gap import load_eligible_rival_domains, rival_gap_from_counts

    deny = load_denylist()
    gap_info = rival_gap_from_counts(
        by_domain, eligible_rivals=load_eligible_rival_domains(conn)
    )
    top_rival = None
    if gap_info.get("rival_domain"):
        rd = str(gap_info["rival_domain"])
        meta = tracked_meta.get(rd) or {}
        top_rival = {
            "domain": rd,
            "name": meta.get("name") or rd,
            "citations": int(gap_info.get("rival_citations") or 0),
            "share": float(gap_info.get("rival_share") or 0.0),
        }
    tracked_ranked = sorted(
        (
            {
                "domain": d,
                "name": tracked_meta[d].get("name") or d,
                "citations": by_domain.get(d, 0),
                "share": (by_domain.get(d, 0) / total) if total else 0.0,
            }
            for d in tracked_meta
            if not is_denied(d, deny)
        ),
        key=lambda x: -x["citations"],
    )
    raw_gap = gap_info.get("gap_pp")
    gap_pp = float(raw_gap) if isinstance(raw_gap, (int, float)) else None
    gap_vs_tracked = gap_pp
    tracked_ahead = sum(
        1 for t in tracked_ranked if t["citations"] > brand_citations
    )

    # Compact leaderboard: owned brand + top tracked (or top domains) for the cards UI
    leaderboard: list[dict[str, Any]] = [
        {
            "domain": owned_domain(),
            "name": brand_name(),
            "citations": brand_citations,
            "share": brand_share,
            "is_brand": True,
        }
    ]
    for t in tracked_ranked[:5]:
        leaderboard.append({**t, "is_brand": False})
    if len(leaderboard) == 1:
        for domain, citations in list(by_domain.items())[:5]:
            if domain == owned_domain() or is_denied(domain, deny):
                continue
            leaderboard.append(
                {
                    "domain": domain,
                    "name": domain,
                    "citations": citations,
                    "share": (citations / total) if total else 0.0,
                    "is_brand": False,
                }
            )

    # WoW deltas vs previous week with citation data
    prev_week_row = fetch_one(
        conn,
        "SELECT MAX(week) AS week FROM competitor_sov_weekly WHERE week < ?",
        (week,),
    )
    prev_week = prev_week_row["week"] if prev_week_row and prev_week_row.get("week") else None
    brand_share_delta = None
    gap_pp_delta = None
    prev_by_domain: dict[str, int] = {}
    prev_total = 0
    if prev_week:
        prev_rows = fetch_all(
            conn,
            """
            SELECT domain, SUM(citations) AS citations
            FROM competitor_sov_weekly
            WHERE week = ?
            GROUP BY domain
            """,
            (prev_week,),
        )
        prev_by_domain = {r["domain"]: int(r.get("citations") or 0) for r in prev_rows}
        prev_total = sum(prev_by_domain.values()) or 0
        prev_brand_share = (prev_by_domain.get(owned_domain(), 0) / prev_total) if prev_total else 0.0
        brand_share_delta = brand_share - prev_brand_share
        prev_gap_info = rival_gap_from_counts(
            prev_by_domain, eligible_rivals=load_eligible_rival_domains(conn)
        )
        prev_gap = prev_gap_info.get("gap_pp")
        if isinstance(gap_vs_tracked, (int, float)) and isinstance(prev_gap, (int, float)):
            gap_pp_delta = float(gap_vs_tracked) - float(prev_gap)
        else:
            gap_pp_delta = None

    for entry in leaderboard:
        domain = entry["domain"]
        if prev_total and domain in prev_by_domain:
            prev_share = prev_by_domain[domain] / prev_total
            entry["share_delta"] = entry["share"] - prev_share
        else:
            entry["share_delta"] = None

    return {
        "week": week,
        "prev_week": prev_week,
        "partial": bool(resolved.get("partial")),
        "brand_share": brand_share,
        "brand_share_delta": brand_share_delta,
        "brand_citations": brand_citations,
        "total_citations": total,
        "top_rival": top_rival,
        "gap_pp": gap_pp,
        "gap_vs_rival_pp": gap_pp,
        "gap_vs_tracked_rival_pp": gap_vs_tracked,
        "tracked_rival": top_rival,
        "gap_scope": "week",
        "run_id": week,
        "gap_pp_delta": gap_pp_delta,
        "tracked_ahead": tracked_ahead,
        "tracked_count": tracked_count,
        "discovered_count": discovered_count,
        "leaderboard": leaderboard,
    }


def competitor_leaderboard_for_period(
    conn: DbConnection,
    *,
    grain: str,
    period: str,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Citation leaderboard for a week or month (hub export shape).

    Each row: brand, citations, share_pct (0–100), is_self.
    """
    if grain not in ("week", "month"):
        raise ValueError(f"Unsupported grain: {grain}")
    cite_view = "competitor_sov_weekly" if grain == "week" else "competitor_sov_monthly"
    period_col = "week" if grain == "week" else "month"
    rows = fetch_all(
        conn,
        f"""
        SELECT domain, SUM(citations) AS citations
        FROM {cite_view}
        WHERE {period_col} = ?
        GROUP BY domain
        ORDER BY citations DESC
        """,
        (period,),
    )
    total = sum(int(r.get("citations") or 0) for r in rows) or 0
    name_rows = fetch_all(conn, "SELECT domain, name FROM competitors")
    names = {
        str(r["domain"]): (r.get("name") or r["domain"])
        for r in name_rows
        if r.get("domain")
    }
    names.setdefault(owned_domain(), brand_name())

    out: list[dict[str, Any]] = []
    for row in rows[: max(1, limit)]:
        domain = str(row.get("domain") or "")
        citations = int(row.get("citations") or 0)
        share = (citations / total * 100.0) if total else 0.0
        out.append(
            {
                "brand": names.get(domain) or domain,
                "citations": citations,
                "share_pct": round(share, 10),
                "is_self": domain == owned_domain(),
            }
        )
    # Ensure owned brand appears even if outside top-N (should be rare)
    if total and not any(e["is_self"] for e in out):
        brand_citations = next(
            (int(r.get("citations") or 0) for r in rows if r.get("domain") == owned_domain()),
            0,
        )
        out.append(
            {
                "brand": brand_name(),
                "citations": brand_citations,
                "share_pct": round(
                    (brand_citations / total * 100.0) if total else 0.0, 10
                ),
                "is_self": True,
            }
        )
    return out


def get_competitor_series(
    conn: DbConnection,
    domain: str,
    weeks: int = 8,
) -> list[dict[str, Any]]:
    base, mid = _market_pair()
    if mid != base:
        return []
    return fetch_all(
        conn,
        """
        SELECT week, cluster, engine, citations, share
        FROM competitor_sov_weekly
        WHERE domain = ?
        ORDER BY week DESC
        LIMIT ?
        """,
        (domain, weeks * 20),
    )


def _domain_in_json_list(raw: Any, domain: str) -> bool:
    """True if domain appears in a competitors_json list (strings or {domain})."""
    items = parse_json_field(raw)
    if not isinstance(items, list):
        return False
    for item in items:
        if isinstance(item, str):
            if normalize_domain(item) == domain:
                return True
        elif isinstance(item, dict):
            d = normalize_domain(item.get("domain") or item.get("url") or "")
            if d == domain:
                return True
    return False


def get_competitor_mentions(
    conn: DbConnection,
    domain: str,
    *,
    cluster: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Prompts where this domain was cited in AIO or LLM sources."""
    d = normalize_domain(domain)
    if not d:
        return []

    mentions: list[dict[str, Any]] = []
    base, mid = _market_pair()

    serp_q = """
        SELECT s.prompt_id, s.cluster, s.snapshot_date, s.competitors_json,
               s.references_json, p.text
        FROM serp_aio s
        LEFT JOIN prompts p ON p.prompt_id = s.prompt_id
        WHERE 1=1
    """
    serp_params: list[Any] = [base, mid]
    serp_q += " AND COALESCE(p.market_id, ?) = ?"
    if cluster:
        serp_q += " AND s.cluster = ?"
        serp_params.append(cluster)
    serp_q += " ORDER BY s.snapshot_date DESC LIMIT ?"
    serp_params.append(limit * 10)
    for row in fetch_all(conn, serp_q, tuple(serp_params)):
        in_comp = _domain_in_json_list(row.get("competitors_json"), d)
        in_refs = _domain_in_json_list(row.get("references_json"), d)
        if not (in_comp or in_refs):
            continue
        mentions.append(
            {
                "prompt_id": row["prompt_id"],
                "text": row.get("text") or "",
                "cluster": row.get("cluster"),
                "engine": "google_aio",
                "snapshot_date": row.get("snapshot_date"),
                "source_type": "aio",
            }
        )
        if len(mentions) >= limit:
            return mentions

    llm_q = """
        SELECT l.prompt_id, l.cluster, l.engine, l.snapshot_date,
               l.competitors_json, l.sources_json, p.text
        FROM llm_responses l
        LEFT JOIN prompts p ON p.prompt_id = l.prompt_id
        WHERE 1=1
    """
    llm_params: list[Any] = [base, mid]
    llm_q += " AND COALESCE(p.market_id, ?) = ?"
    if cluster:
        llm_q += " AND l.cluster = ?"
        llm_params.append(cluster)
    llm_q += " ORDER BY l.snapshot_date DESC LIMIT ?"
    llm_params.append(limit * 10)
    for row in fetch_all(conn, llm_q, tuple(llm_params)):
        in_comp = _domain_in_json_list(row.get("competitors_json"), d)
        in_srcs = _domain_in_json_list(row.get("sources_json"), d)
        if not (in_comp or in_srcs):
            continue
        mentions.append(
            {
                "prompt_id": row["prompt_id"],
                "text": row.get("text") or "",
                "cluster": row.get("cluster"),
                "engine": row.get("engine"),
                "snapshot_date": row.get("snapshot_date"),
                "source_type": "llm",
            }
        )
        if len(mentions) >= limit:
            break

    return mentions


def get_multi_competitor_series(
    conn: DbConnection,
    *,
    weeks: int = 8,
    domains: list[str] | None = None,
    include_brand: bool = True,
) -> dict[str, Any]:
    """Weekly citation share series for owned brand + tracked rivals (chart R2).

    Defaults to closed weeks only (excludes partial current week).
    Reads from competitor_cite_weekly (materialized); rebuilds if empty.
    """
    from aeo.canonical import latest_complete_week
    from aeo.disambiguation import owned_domain

    base, mid = _market_pair()
    if mid != base:
        return {"weeks": weeks, "domains": [], "labels": {}, "series": {}, "chart": []}

    closed = latest_complete_week(conn)

    if not _cite_weekly_ready(conn):
        refresh_competitor_cite_weekly(conn)

    tracked = get_competitors(conn, status="tracked")
    if domains:
        wanted = {normalize_domain(d) for d in domains if d}
        tracked = [t for t in tracked if normalize_domain(t.get("domain") or "") in wanted]
    else:
        tracked = tracked[:8]

    wanted_domains: list[str] = []
    labels: dict[str, str] = {}
    if include_brand:
        wanted_domains.append(owned_domain())
        labels[owned_domain()] = brand_name()
    for comp in tracked:
        domain = normalize_domain(comp.get("domain") or "")
        if not domain or domain in labels:
            continue
        wanted_domains.append(domain)
        labels[domain] = str(comp.get("name") or domain)

    series_by_domain: dict[str, list[dict[str, Any]]] = {d: [] for d in wanted_domains}
    if not wanted_domains:
        return {
            "weeks": weeks,
            "domains": [],
            "labels": {},
            "series": {},
            "chart": [],
        }

    marks = ", ".join("?" for _ in wanted_domains)
    recent_filter = " AND week <= ?" if closed else ""
    q_params: list[Any] = []
    if closed:
        q_params.append(closed)
    q_params.append(weeks)
    q_params.extend(wanted_domains)
    rows = fetch_all(
        conn,
        f"""
        WITH recent AS (
          SELECT DISTINCT week FROM competitor_cite_weekly
          WHERE 1=1{recent_filter}
          ORDER BY week DESC
          LIMIT ?
        ),
        universe AS (
          SELECT week, SUM(citations) AS universe
          FROM competitor_cite_weekly
          WHERE week IN (SELECT week FROM recent)
          GROUP BY week
        )
        SELECT d.week, d.domain, SUM(d.citations) AS citations,
               CAST(SUM(d.citations) AS REAL) / NULLIF(u.universe, 0) AS share
        FROM competitor_cite_weekly d
        JOIN universe u ON u.week = d.week
        WHERE d.domain IN ({marks})
          AND d.week IN (SELECT week FROM recent)
        GROUP BY d.week, d.domain, u.universe
        ORDER BY d.week ASC
        """,
        tuple(q_params),
    )

    for r in rows:
        domain = normalize_domain(str(r.get("domain") or ""))
        if domain not in series_by_domain:
            continue
        series_by_domain[domain].append(
            {
                "week": r.get("week"),
                "citations": int(r.get("citations") or 0),
                "share": float(r.get("share") or 0),
            }
        )

    weeks_set: set[str] = set()
    for domain_rows in series_by_domain.values():
        for r in domain_rows:
            if r.get("week"):
                weeks_set.add(str(r["week"]))
    chart: list[dict[str, Any]] = []
    for week in sorted(weeks_set):
        point: dict[str, Any] = {"week": week}
        for domain, domain_rows in series_by_domain.items():
            match = next((r for r in domain_rows if str(r.get("week")) == week), None)
            point[domain] = round(float(match.get("share") or 0) * 100, 2) if match else None
        chart.append(point)

    return {
        "weeks": weeks,
        "domains": list(series_by_domain.keys()),
        "labels": labels,
        "series": series_by_domain,
        "chart": chart,
    }


def get_rival_playbook(
    conn: DbConnection,
    *,
    domain: str | None = None,
    limit: int = 40,
) -> dict[str, Any]:
    """A2 playbook: citation gap vs tracked rival + presence gaps where rival wins."""
    from aeo.sov import get_gaps

    kpis = get_competitor_kpis(conn)
    gap_pp = kpis.get("gap_vs_rival_pp")
    if gap_pp is None:
        gap_pp = kpis.get("gap_pp")
    top_rival = kpis.get("top_rival") if isinstance(kpis.get("top_rival"), dict) else None
    canonical_rival = normalize_domain(
        (top_rival or {}).get("domain") or domain or ""
    ) or None

    gaps = get_gaps(conn, threshold=0.35, latest_run=True, allow_partial=True)
    rival_domain = normalize_domain(domain) if domain else canonical_rival
    rows: list[dict[str, Any]] = []
    for gap in gaps:
        rival = normalize_domain(gap.get("top_competitor") or "")
        if not rival:
            continue
        if rival_domain and rival != rival_domain:
            continue
        status = str(gap.get("top_competitor_status") or "")
        # Product rule: rival = tracked only (R5-R3). Allow empty status from older rows.
        if status and status not in ("tracked", "discovered"):
            continue
        if status == "discovered":
            # Prefer tracked; skip discovered when we already have a tracked canonical rival.
            if canonical_rival and rival != canonical_rival:
                continue
        rows.append(
            {
                "cluster": gap.get("cluster"),
                "engine": gap.get("engine"),
                "week": gap.get("week"),
                "presence_rate": gap.get("presence_rate"),
                "rival_domain": rival,
                "rival_share": gap.get("top_competitor_share"),
                "rival_status": status or "tracked",
                "action": "mejorar_contenido_o_replicar_estrategia",
            }
        )
        if len(rows) >= limit:
            break

    mentions = []
    if rival_domain:
        mentions = get_competitor_mentions(conn, rival_domain, limit=min(limit, 50))

    return {
        "rival_domain": rival_domain,
        "week": kpis.get("week"),
        "gap_vs_rival_pp": float(gap_pp) if isinstance(gap_pp, (int, float)) else None,
        "rival_citations": int((top_rival or {}).get("citations") or 0) if top_rival else None,
        "brand_citations": int(kpis.get("brand_citations") or 0),
        "top_rival": top_rival,
        "gaps_where_rival_wins": rows,
        "mentions": mentions,
        "count": len(rows),
    }


def update_competitor_status(
    conn: DbConnection,
    domain: str,
    *,
    status: str,
    name: str | None = None,
) -> None:
    base, mid = _market_pair()
    execute(
        conn,
        """
        UPDATE competitors SET status = ?, name = COALESCE(?, name)
        WHERE domain = ? AND COALESCE(market_id, ?) = ?
        """,
        (status, name, domain, base, mid),
    )


def bulk_update_competitor_status(
    conn: DbConnection,
    domains: list[str],
    *,
    status: str,
) -> dict[str, Any]:
    if status not in ("tracked", "ignored", "discovered"):
        raise ValueError("status must be tracked, ignored, or discovered")
    updated: list[str] = []
    missing: list[str] = []
    for raw in domains:
        d = normalize_domain(raw)
        if not d:
            continue
        base, mid = _market_pair()
        existing = fetch_one(
            conn,
            "SELECT domain FROM competitors WHERE domain = ? AND COALESCE(market_id, ?) = ?",
            (d, base, mid),
        )
        if not existing:
            missing.append(d)
            continue
        update_competitor_status(conn, d, status=status)
        updated.append(d)
    return {"updated": updated, "missing": missing, "status": status}


def confirm_discovered_domains(
    conn: DbConnection,
    domains: list[str],
    *,
    status: str = "tracked",
    cluster: str | None = None,
) -> list[str]:
    """Persist a list of domains from a discover preview."""
    if status not in ("tracked", "discovered"):
        raise ValueError("status must be tracked or discovered")
    saved: list[str] = []
    for raw in domains:
        try:
            row = create_competitor(conn, raw, status=status, cluster=cluster)
            saved.append(row["domain"])
        except ValueError:
            continue
    return saved
