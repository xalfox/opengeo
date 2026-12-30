"""CSV exporters for prompts, gaps, and competitors."""

from __future__ import annotations

import csv
import io
from typing import Any

from aeo.competitors import get_competitors
from aeo.db import DbConnection, fetch_all
from aeo.sov import get_gaps


def prompts_csv(
    conn: DbConnection,
    *,
    cluster: str | None = None,
    status: str | None = "active",
    ptype: str | None = None,
    icp: str | None = None,
    q: str | None = None,
    limit: int = 5000,
) -> str:
    clauses = ["1=1"]
    params: list[Any] = []
    if cluster:
        clauses.append("cluster = ?")
        params.append(cluster)
    if status:
        clauses.append("status = ?")
        params.append(status)
    if ptype:
        clauses.append("type = ?")
        params.append(ptype)
    if icp:
        clauses.append("icp = ?")
        params.append(icp)
    if q:
        clauses.append("(prompt_id LIKE ? OR text LIKE ?)")
        like = f"%{q}%"
        params.extend([like, like])
    params.append(max(1, min(limit, 10000)))
    rows = fetch_all(
        conn,
        f"""
        SELECT prompt_id, cluster, text, type, status, icp, business_weight, source, updated_at
        FROM prompts
        WHERE {' AND '.join(clauses)}
        ORDER BY cluster, prompt_id
        LIMIT ?
        """,
        tuple(params),
    )
    buf = io.StringIO()
    cols = (
        "prompt_id",
        "cluster",
        "text",
        "type",
        "status",
        "icp",
        "business_weight",
        "source",
        "updated_at",
    )
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c) for c in cols})
    return buf.getvalue()


def gaps_csv(
    conn: DbConnection,
    *,
    threshold: float = 0.3,
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
) -> str:
    rows = get_gaps(
        conn,
        threshold=threshold,
        week=week,
        run_id=run_id,
        latest_run=latest_run,
        allow_partial=allow_partial,
    )
    buf = io.StringIO()
    cols = (
        "week",
        "cluster",
        "engine",
        "presence_rate",
        "prompts",
        "top_competitor",
        "top_competitor_share",
        "top_competitor_status",
    )
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c) for c in cols})
    return buf.getvalue()


def competitors_csv(
    conn: DbConnection,
    *,
    status: str | None = None,
) -> str:
    rows = get_competitors(conn, status=status)
    buf = io.StringIO()
    cols = (
        "domain",
        "name",
        "status",
        "first_seen",
        "last_seen",
        "citations",
        "avg_share",
    )
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c) for c in cols})
    return buf.getvalue()
