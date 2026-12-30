"""Technical GEO audit of owned URLs: AI bots, llms.txt, schema, no-JS, speed."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

import httpx

from aeo.db import DbConnection, execute, fetch_all, fetch_one, utc_now

AI_BOTS = ("GPTBot", "OAI-SearchBot", "PerplexityBot", "Google-Extended", "ClaudeBot")

# One HTTP request per URL. Unit cost stays 0 until a paid provider is added.
GEO_BATCH_SIZE = 1
GEO_UNIT_COST_USD = 0.0


def collect_geo_audit_urls(conn: DbConnection, *, limit: int = 200) -> list[str]:
    """Owned citations, capped. Shared by estimate and the run."""
    from aeo.citations import list_owned_citations

    cap = max(1, min(int(limit), 200))
    owned = list_owned_citations(conn, limit=cap)
    urls = [str(item.get("url")) for item in owned if item.get("url")]
    return urls[:cap]


def estimate_geo_audit(conn: DbConnection, *, limit: int = 200) -> dict[str, Any]:
    """Batches × unit cost, shown before any audit run. Paid stays false at $0.

    The live URL list is the same historical scan the run uses (minutes). The
    confirm step must stay instant, so the count is the last stored audit when
    we have one, otherwise the request cap. Each URL is one HTTP fetch.
    """
    cap = max(1, min(int(limit), 200))
    known = int(geo_audit_summary(conn).get("urls") or 0)
    # Upper bound of this launch. Counting the live URL list scans citation
    # history for minutes; the price does not depend on that scan.
    n = cap
    batches = (n + GEO_BATCH_SIZE - 1) // GEO_BATCH_SIZE if n else 0
    cost = round(batches * GEO_UNIT_COST_USD, 4)
    return {
        "urls": n,
        "batch_size": GEO_BATCH_SIZE,
        "batches": batches,
        "unit_cost_usd": GEO_UNIT_COST_USD,
        "estimated_cost_usd": cost,
        "paid": cost > 0,
        "cap": cap,
        "last_audit_urls": known,
    }


def ensure_geo_audits(conn: DbConnection) -> None:
    from aeo.sql_dialect import is_postgres

    if is_postgres():
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS geo_audits (
              url TEXT PRIMARY KEY,
              priority TEXT,
              robots_status TEXT,
              blocked_bots TEXT,
              llms_txt TEXT,
              has_schema SMALLINT,
              no_js_bytes INTEGER,
              ttfb_ms INTEGER,
              summary TEXT,
              audited_at TEXT
            )
            """,
        )
    else:
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS geo_audits (
              url TEXT PRIMARY KEY,
              priority TEXT,
              robots_status TEXT,
              blocked_bots TEXT,
              llms_txt TEXT,
              has_schema INTEGER,
              no_js_bytes INTEGER,
              ttfb_ms INTEGER,
              summary TEXT,
              audited_at TEXT
            )
            """,
        )


def geo_audit_summary(conn: DbConnection) -> dict[str, Any]:
    """Last audit timestamp and URL counts. Read-only; the audit itself is HTTP."""
    ensure_geo_audits(conn)
    row = fetch_one(
        conn,
        """
        SELECT COUNT(*) AS n,
               MAX(audited_at) AS latest,
               SUM(CASE WHEN priority = 'high' THEN 1 ELSE 0 END) AS high,
               SUM(CASE WHEN priority = 'medium' THEN 1 ELSE 0 END) AS medium,
               SUM(CASE WHEN priority = 'low' THEN 1 ELSE 0 END) AS low
        FROM geo_audits
        """,
    ) or {}
    return {
        "urls": int(row.get("n") or 0),
        "audited_at": row.get("latest"),
        "high": int(row.get("high") or 0),
        "medium": int(row.get("medium") or 0),
        "low": int(row.get("low") or 0),
    }


def list_geo_audits(
    conn: DbConnection,
    *,
    limit: int = 200,
    priority: str | None = None,
) -> list[dict[str, Any]]:
    ensure_geo_audits(conn)
    where = ""
    params: list[Any] = []
    if priority in ("high", "medium", "low"):
        where = "WHERE priority = ?"
        params.append(priority)
    lim = max(1, min(int(limit), 500))
    params.append(lim)
    return fetch_all(
        conn,
        f"""
        SELECT url, priority, robots_status, blocked_bots, llms_txt, has_schema,
               no_js_bytes, ttfb_ms, summary, audited_at
        FROM geo_audits
        {where}
        ORDER BY CASE priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
                 audited_at DESC
        LIMIT ?
        """,
        tuple(params),
    )


async def audit_owned_urls(
    conn: DbConnection, urls: list[str], *, limit: int = 200
) -> list[dict[str, Any]]:
    ensure_geo_audits(conn)
    unique: list[str] = []
    seen: set[str] = set()
    for url in urls:
        cleaned = (url or "").strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        unique.append(cleaned)
    cap = max(1, min(int(limit), 200))
    reports: list[dict[str, Any]] = []
    for url in unique[:cap]:
        report = await _audit_one(url)
        reports.append(report)
        execute(
            conn,
            """
            INSERT INTO geo_audits (
              url, priority, robots_status, blocked_bots, llms_txt, has_schema,
              no_js_bytes, ttfb_ms, summary, audited_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
              priority = excluded.priority,
              robots_status = excluded.robots_status,
              blocked_bots = excluded.blocked_bots,
              llms_txt = excluded.llms_txt,
              has_schema = excluded.has_schema,
              no_js_bytes = excluded.no_js_bytes,
              ttfb_ms = excluded.ttfb_ms,
              summary = excluded.summary,
              audited_at = excluded.audited_at
            """,
            (
                report["url"],
                report["priority"],
                report["robots_status"],
                ",".join(report["blocked_bots"]),
                report["llms_txt"],
                1 if report["has_schema"] else 0,
                report["no_js_bytes"],
                report["ttfb_ms"],
                report["summary"],
                utc_now(),
            ),
        )
    return reports


async def _audit_one(url: str) -> dict[str, Any]:
    from aeo.ssrf import UnsafeUrlError, assert_public_http_url, fetch_public_url_async

    try:
        safe_url = assert_public_http_url(url if "://" in url else f"https://{url}")
    except UnsafeUrlError:
        return {
            "url": url,
            "priority": "high",
            "robots_status": "blocked",
            "blocked_bots": [],
            "llms_txt": "blocked",
            "has_schema": False,
            "no_js_bytes": 0,
            "ttfb_ms": 0,
            "summary": "URL blocked by SSRF policy",
        }
    parsed = urlparse(safe_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    blocked: list[str] = []
    robots_status = "missing"
    try:
        robots = await fetch_public_url_async(f"{origin}/robots.txt")
        if robots.status_code == 200:
            robots_status = "ok"
            blocked = _blocked_bots(robots.text)
        else:
            robots_status = f"http_{robots.status_code}"
    except (httpx.HTTPError, UnsafeUrlError):
        robots_status = "error"

    llms_status = "missing"
    try:
        llms = await fetch_public_url_async(f"{origin}/llms.txt")
        llms_status = "ok" if llms.status_code == 200 and llms.text.strip() else f"http_{llms.status_code}"
    except (httpx.HTTPError, UnsafeUrlError):
        llms_status = "error"

    has_schema = False
    schema_types: list[str] = []
    canonical = "missing"
    no_js_bytes = 0
    ttfb_ms = 0
    try:
        started = time.perf_counter()
        page = await fetch_public_url_async(safe_url, headers={"User-Agent": "OpenGEO-GEO/1.0"})
        ttfb_ms = int((time.perf_counter() - started) * 1000)
        body = page.text or ""
        no_js_bytes = len(body.encode("utf-8", errors="ignore"))
        lowered = body.lower()
        has_schema = "application/ld+json" in lowered or "itemscope" in lowered
        schema_types = [
            name
            for name in ("Organization", "FAQPage", "Article", "Product")
            if name.lower() in lowered
        ]
        canonical = "ok" if 'rel="canonical"' in lowered or "rel='canonical'" in lowered else "missing"
    except (httpx.HTTPError, UnsafeUrlError):
        ttfb_ms = 0

    priority = "low"
    if blocked:
        priority = "high"
    elif llms_status != "ok" or not has_schema or ttfb_ms > 1500:
        priority = "medium"
    summary_bits = []
    if blocked:
        summary_bits.append("bots bloqueados: " + ", ".join(blocked))
    if llms_status != "ok":
        summary_bits.append("sin llms.txt")
    if not has_schema:
        summary_bits.append("sin schema")
    elif schema_types:
        summary_bits.append("schema " + ", ".join(schema_types))
    summary_bits.append(f"canonical {canonical}")
    if ttfb_ms > 1500:
        summary_bits.append(f"lento ({ttfb_ms} ms)")
    return {
        "url": url,
        "priority": priority,
        "robots_status": robots_status,
        "blocked_bots": blocked,
        "llms_txt": llms_status,
        "has_schema": has_schema,
        "no_js_bytes": no_js_bytes,
        "ttfb_ms": ttfb_ms,
        "summary": "; ".join(summary_bits) or "sin hallazgos críticos",
    }


def _blocked_bots(robots: str) -> list[str]:
    """A bot is blocked when a group that names it contains Disallow: /."""
    blocked: list[str] = []
    current: list[str] = []
    disallows: list[str] = []

    def _flush() -> None:
        if any(rule.strip() == "/" for rule in disallows):
            for bot in AI_BOTS:
                if any(bot.lower() in agent.lower() for agent in current):
                    blocked.append(bot)

    for raw in robots.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "user-agent":
            if current and disallows:
                _flush()
                disallows = []
                current = []
            current.append(value)
        elif key == "disallow":
            disallows.append(value)
    if current and disallows:
        _flush()
    return blocked


def main(argv: list[str] | None = None) -> int:
    """CLI: python -m aeo.geo_audit --limit 200"""
    import argparse
    import asyncio

    from aeo.db import db_session

    parser = argparse.ArgumentParser(description="Weekly GEO audit of owned URLs")
    parser.add_argument("--limit", type=int, default=200)
    args = parser.parse_args(argv)
    cap = max(1, min(args.limit, 200))

    async def _run() -> int:
        with db_session() as conn:
            urls = collect_geo_audit_urls(conn, limit=cap)
            items = await audit_owned_urls(conn, urls, limit=cap)
            print(f"geo_audit: audited {len(items)} urls (cap={cap})")
            return 0

    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
