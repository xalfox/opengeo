"""Snapshot of owned-brand citations in the DataForSEO LLM Mentions index.

This is not the prompt-set citation SoV. A photo of Google AI Overview answers
that cite the owned domain (subdomains included) is taken on the 15th and on
the last day of the month. The 15 November 2026 slot is skipped because the
baseline was captured on 12 November. ChatGPT in this index is United States /
English only, so it is not requested.
"""

from __future__ import annotations

import logging
import math
from datetime import date
from typing import Any

from aeo.db import DbConnection, execute, fetch_all, fetch_one, utc_now
from aeo.disambiguation import owned_domain, normalize_domain
from aeo.domain_roles import ownership_for
from aeo.markets import BASE_MARKET_ID, LOCATION_CODES, current_market, locale_for
from aeo.sql_dialect import is_postgres, month_start_filter

logger = logging.getLogger(__name__)

PLATFORM = "google"
TASK_USD = 0.10
ROW_USD = 0.001
METRICS_USD = 0.101
PAGE_SIZE = 1000
OFFSET_TOKEN_AT = 1_000_000

INDEX_NOTE = (
    "Foto del índice de DataForSEO (Google AI Overview). "
    "No es el Citation SoV de los prompts ni incluye ChatGPT."
)

# Same ISO week as the 12 November 2026 baseline. The cron still fires; it must not pay again.
BASELINE_SKIP = date(2026, 11, 15)


def ensure_brand_citation_tables(conn: DbConnection) -> None:
    if is_postgres():
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS brand_citation_snapshots (
              id BIGSERIAL PRIMARY KEY,
              week TEXT NOT NULL,
              market_id TEXT NOT NULL DEFAULT 'es',
              platform TEXT NOT NULL DEFAULT 'google',
              location_code INTEGER,
              language_code TEXT,
              target_domain TEXT NOT NULL,
              total_mentions INTEGER,
              ai_search_volume INTEGER,
              rows_stored INTEGER NOT NULL DEFAULT 0,
              detail_total INTEGER,
              truncated INTEGER NOT NULL DEFAULT 0,
              cost_usd REAL NOT NULL DEFAULT 0,
              status TEXT NOT NULL,
              error TEXT,
              run_id TEXT,
              captured_at TEXT NOT NULL
            )
            """,
        )
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS brand_citation_events (
              id BIGSERIAL PRIMARY KEY,
              snapshot_id BIGINT NOT NULL,
              question TEXT,
              answer TEXT,
              ai_search_volume INTEGER,
              model_name TEXT,
              language_code TEXT,
              platform TEXT
            )
            """,
        )
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS brand_citation_sources (
              id BIGSERIAL PRIMARY KEY,
              event_id BIGINT NOT NULL,
              snapshot_id BIGINT NOT NULL,
              domain TEXT,
              url TEXT,
              title TEXT,
              snippet TEXT,
              rank INTEGER,
              source_name TEXT,
              is_owned INTEGER NOT NULL DEFAULT 0
            )
            """,
        )
    else:
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS brand_citation_snapshots (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              week TEXT NOT NULL,
              market_id TEXT NOT NULL DEFAULT 'es',
              platform TEXT NOT NULL DEFAULT 'google',
              location_code INTEGER,
              language_code TEXT,
              target_domain TEXT NOT NULL,
              total_mentions INTEGER,
              ai_search_volume INTEGER,
              rows_stored INTEGER NOT NULL DEFAULT 0,
              detail_total INTEGER,
              truncated INTEGER NOT NULL DEFAULT 0,
              cost_usd REAL NOT NULL DEFAULT 0,
              status TEXT NOT NULL,
              error TEXT,
              run_id TEXT,
              captured_at TEXT NOT NULL
            )
            """,
        )
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS brand_citation_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              snapshot_id INTEGER NOT NULL,
              question TEXT,
              answer TEXT,
              ai_search_volume INTEGER,
              model_name TEXT,
              language_code TEXT,
              platform TEXT
            )
            """,
        )
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS brand_citation_sources (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              event_id INTEGER NOT NULL,
              snapshot_id INTEGER NOT NULL,
              domain TEXT,
              url TEXT,
              title TEXT,
              snippet TEXT,
              rank INTEGER,
              source_name TEXT,
              is_owned INTEGER NOT NULL DEFAULT 0
            )
            """,
        )
    execute(
        conn,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_brand_citation_snapshots_key
          ON brand_citation_snapshots(week, market_id, platform, target_domain)
        """,
    )
    execute(
        conn,
        """
        CREATE INDEX IF NOT EXISTS idx_brand_citation_snapshots_market
          ON brand_citation_snapshots(market_id, week)
        """,
    )
    execute(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_brand_citation_events_snapshot ON brand_citation_events(snapshot_id)",
    )
    execute(
        conn,
        """
        CREATE INDEX IF NOT EXISTS idx_brand_citation_sources_domain
          ON brand_citation_sources(snapshot_id, is_owned, domain)
        """,
    )
    execute(
        conn,
        """
        CREATE INDEX IF NOT EXISTS idx_brand_citation_sources_url
          ON brand_citation_sources(snapshot_id, url)
        """,
    )


def estimate_brand_citations_cost_usd(max_rows: int) -> float:
    """Upper bound: one metrics task plus search tasks for up to max_rows."""
    rows = max(0, int(max_rows))
    pages = max(1, math.ceil(rows / PAGE_SIZE)) if rows else 1
    return METRICS_USD + pages * TASK_USD + rows * ROW_USD


def source_is_owned(domain: str, url: str) -> bool:
    """Owned brand host (including subdomains) or an owned profile pattern."""
    return ownership_for(domain or "", url or "") == "own"


def canonical_url(url: str) -> str:
    value = (url or "").strip().split("#", 1)[0]
    if value.endswith("/"):
        value = value[:-1]
    return value.lower()


def es_int(value: int) -> str:
    return f"{int(value):,}".replace(",", ".")


def coverage_text(rows_stored: int, detail_total: int, *, truncated: bool) -> str:
    stored = es_int(rows_stored)
    total = es_int(detail_total)
    if truncated:
        return f"{stored} de {total}, ordenadas por volumen AI"
    return f"{stored} de {total}"


def index_label(market_id: str, market_label: str | None = None) -> str:
    if market_id == BASE_MARKET_ID:
        return "Índice Google AI Overview, España"
    place = market_label or market_id
    return f"Índice Google AI Overview, {place}"


def response_cost(resp: dict[str, Any]) -> float:
    top = float(resp.get("cost") or 0)
    if top:
        return top
    total = 0.0
    for task in resp.get("tasks") or []:
        if isinstance(task, dict):
            total += float(task.get("cost") or 0)
    return total


def first_result(resp: dict[str, Any]) -> dict[str, Any]:
    for task in resp.get("tasks") or []:
        if not isinstance(task, dict):
            continue
        for result in task.get("result") or []:
            if isinstance(result, dict):
                return result
    return {}


def parse_target_metrics(resp: dict[str, Any]) -> dict[str, int]:
    result = first_result(resp)
    metrics = result.get("aggregated_metrics") or {}
    total = metrics.get("total") or {}
    return {
        "total_mentions": int(total.get("mentions") or 0),
        "ai_search_volume": int(total.get("ai_search_volume") or 0),
    }


def parse_mention_item(item: dict[str, Any]) -> dict[str, Any]:
    sources: list[dict[str, Any]] = []
    for src in item.get("sources") or []:
        if not isinstance(src, dict):
            continue
        url = str(src.get("url") or "")
        domain = normalize_domain(str(src.get("domain") or url))
        rank = src.get("rank")
        sources.append(
            {
                "domain": domain,
                "url": url,
                "title": str(src.get("title") or ""),
                "snippet": str(src.get("snippet") or ""),
                "rank": int(rank) if isinstance(rank, int) or (isinstance(rank, str) and rank.isdigit()) else None,
                "source_name": str(src.get("source_name") or ""),
                "is_owned": source_is_owned(domain, url),
            }
        )
    volume = item.get("ai_search_volume")
    return {
        "question": str(item.get("question") or ""),
        "answer": str(item.get("answer") or ""),
        "ai_search_volume": int(volume or 0),
        "model_name": str(item.get("model_name") or ""),
        "language_code": str(item.get("language_code") or ""),
        "platform": str(item.get("platform") or PLATFORM),
        "sources": sources,
    }


def parse_search_page(resp: dict[str, Any]) -> dict[str, Any]:
    result = first_result(resp)
    items = [parse_mention_item(item) for item in (result.get("items") or []) if isinstance(item, dict)]
    total = result.get("total_count")
    return {
        "items": items,
        "total_count": int(total) if total is not None else None,
        "search_after_token": result.get("search_after_token") or None,
    }


def _insert_id(conn: DbConnection, sql: str, params: tuple[Any, ...]) -> int:
    if is_postgres():
        row = fetch_one(conn, sql.rstrip() + " RETURNING id", params)
        if not row or row.get("id") is None:
            raise RuntimeError("insert did not return id")
        return int(row["id"])
    cursor = execute(conn, sql, params)
    return int(cursor.lastrowid)


def _max_rows() -> int:
    from aeo.settings import get_settings

    raw = int(get_settings().brand_citations_max_rows or 0)
    return max(1, raw)


def _locale(conn: DbConnection, market_id: str) -> tuple[int, str]:
    try:
        locale = locale_for(conn, market_id)
    except ValueError:
        locale = {"language_code": "es"}
    language = str(locale.get("language_code") or "es")
    if locale.get("location_code"):
        return int(locale["location_code"]), language
    country = str(locale.get("country_iso") or ("ES" if market_id == BASE_MARKET_ID else "")).upper()
    code = LOCATION_CODES.get(country) or LOCATION_CODES["ES"]
    return int(code), language


def _target_task(location_code: int, language_code: str) -> dict[str, Any]:
    return {
        "platform": PLATFORM,
        "location_code": location_code,
        "language_code": language_code,
        "target": [
            {
                "domain": owned_domain(),
                "search_filter": "include",
                "search_scope": ["sources"],
                "include_subdomains": True,
            }
        ],
    }


def calendar_week_spend_usd(conn: DbConnection, *, today: date | None = None) -> float:
    """Prompt-run ledger plus brand-citation snapshots captured this ISO week."""
    from aeo.db import _ledger_spend_expr
    from aeo.schedule import iso_week_label

    ensure_brand_citation_tables(conn)
    label = iso_week_label(today or date.today())
    row = fetch_one(
        conn,
        f"""
        SELECT COALESCE(SUM({_ledger_spend_expr()}), 0) AS spent
        FROM runs
        WHERE aeo_week(started_at) = ?
          AND status IN ('ok', 'partial', 'running', 'aborted')
        """,
        (label,),
    )
    runs_spent = float((row or {}).get("spent") or 0)
    row = fetch_one(
        conn,
        """
        SELECT COALESCE(SUM(cost_usd), 0) AS spent
        FROM brand_citation_snapshots
        WHERE aeo_week(captured_at) = ?
        """,
        (label,),
    )
    return runs_spent + float((row or {}).get("spent") or 0)


def brand_citation_spend_usd(conn: DbConnection) -> float:
    """Cost of index snapshots captured this calendar month."""
    ensure_brand_citation_tables(conn)
    row = fetch_one(
        conn,
        f"""
        SELECT COALESCE(SUM(cost_usd), 0) AS spent
        FROM brand_citation_snapshots
        WHERE {month_start_filter("captured_at")}
        """,
    )
    return float((row or {}).get("spent") or 0)


def _find_snapshot(
    conn: DbConnection, *, week: str, market_id: str
) -> dict[str, Any] | None:
    return fetch_one(
        conn,
        """
        SELECT * FROM brand_citation_snapshots
        WHERE week = ? AND market_id = ? AND platform = ? AND target_domain = ?
        """,
        (week, market_id, PLATFORM, owned_domain()),
    )


def _delete_snapshot(conn: DbConnection, snapshot_id: int) -> None:
    execute(conn, "DELETE FROM brand_citation_sources WHERE snapshot_id = ?", (snapshot_id,))
    execute(conn, "DELETE FROM brand_citation_events WHERE snapshot_id = ?", (snapshot_id,))
    execute(conn, "DELETE FROM brand_citation_snapshots WHERE id = ?", (snapshot_id,))


def _insert_snapshot(
    conn: DbConnection,
    *,
    week: str,
    market_id: str,
    location_code: int | None,
    language_code: str | None,
    total_mentions: int | None,
    ai_search_volume: int | None,
    rows_stored: int,
    detail_total: int | None,
    truncated: bool,
    cost_usd: float,
    status: str,
    error: str | None,
    run_id: str | None,
) -> int:
    return _insert_id(
        conn,
        """
        INSERT INTO brand_citation_snapshots (
          week, market_id, platform, location_code, language_code, target_domain,
          total_mentions, ai_search_volume, rows_stored, detail_total, truncated,
          cost_usd, status, error, run_id, captured_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            week,
            market_id,
            PLATFORM,
            location_code,
            language_code,
            owned_domain(),
            total_mentions,
            ai_search_volume,
            rows_stored,
            detail_total,
            1 if truncated else 0,
            round(float(cost_usd or 0), 4),
            status,
            error,
            run_id,
            utc_now(),
        ),
    )


def _store_items(conn: DbConnection, snapshot_id: int, items: list[dict[str, Any]]) -> None:
    for item in items:
        event_id = _insert_id(
            conn,
            """
            INSERT INTO brand_citation_events (
              snapshot_id, question, answer, ai_search_volume, model_name, language_code, platform
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot_id,
                item.get("question") or "",
                item.get("answer") or "",
                int(item.get("ai_search_volume") or 0),
                item.get("model_name") or "",
                item.get("language_code") or "",
                item.get("platform") or PLATFORM,
            ),
        )
        for src in item.get("sources") or []:
            execute(
                conn,
                """
                INSERT INTO brand_citation_sources (
                  event_id, snapshot_id, domain, url, title, snippet, rank, source_name, is_owned
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    snapshot_id,
                    src.get("domain") or "",
                    src.get("url") or "",
                    src.get("title") or "",
                    src.get("snippet") or "",
                    src.get("rank"),
                    src.get("source_name") or "",
                    1 if src.get("is_owned") else 0,
                ),
            )


def _replace_or_keep(
    conn: DbConnection,
    *,
    week: str,
    market_id: str,
    status: str,
    error: str | None,
    location_code: int | None = None,
    language_code: str | None = None,
    total_mentions: int | None = None,
    ai_search_volume: int | None = None,
    rows_stored: int = 0,
    detail_total: int | None = None,
    truncated: bool = False,
    cost_usd: float = 0,
    run_id: str | None = None,
    items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    existing = _find_snapshot(conn, week=week, market_id=market_id)
    if existing and str(existing.get("status")) == "ok" and status != "ok":
        logger.warning(
            "Brand citation snapshot %s/%s kept previous ok row (%s)",
            market_id,
            week,
            status,
        )
        return {
            "status": status,
            "kept_previous": True,
            "snapshot_id": int(existing["id"]),
            "error": error,
        }
    if existing:
        _delete_snapshot(conn, int(existing["id"]))
    snapshot_id = _insert_snapshot(
        conn,
        week=week,
        market_id=market_id,
        location_code=location_code,
        language_code=language_code,
        total_mentions=total_mentions,
        ai_search_volume=ai_search_volume,
        rows_stored=rows_stored,
        detail_total=detail_total,
        truncated=truncated,
        cost_usd=cost_usd,
        status=status,
        error=error,
        run_id=run_id,
    )
    if items:
        _store_items(conn, snapshot_id, items)
    return {"status": status, "kept_previous": False, "snapshot_id": snapshot_id, "error": error}


async def collect_brand_citations(
    *,
    client: Any,
    week: str,
    market_id: str,
    run_id: str | None = None,
    conn: DbConnection | None = None,
    ignore_budget: bool = False,
) -> dict[str, Any]:
    """Fetch and store one index snapshot. Never raises."""
    if conn is not None:
        return await _collect(
            conn,
            client=client,
            week=week,
            market_id=market_id,
            run_id=run_id,
            ignore_budget=ignore_budget,
        )
    from aeo.db import db_session

    with db_session() as owned:
        return await _collect(
            owned,
            client=client,
            week=week,
            market_id=market_id,
            run_id=run_id,
            ignore_budget=ignore_budget,
        )


async def guarded_collect_brand_citations(**kwargs: Any) -> dict[str, Any]:
    """Run hook: a failure here must not change the prompt-run status."""
    try:
        return await collect_brand_citations(**kwargs)
    except Exception:
        logger.exception("Brand citation snapshot failed for %s", kwargs.get("run_id"))
        return {"status": "error", "available": False}


def brand_citation_due(on: date | None = None) -> bool:
    """True on the 15th and the last day of the month, except 15 Nov 2026."""
    from aeo.schedule import is_last_day_of_month

    on = on or date.today()
    if on == BASELINE_SKIP:
        return False
    return on.day == 15 or is_last_day_of_month(on)


def _scheduled_markets(conn: DbConnection) -> list[str]:
    from aeo.markets import list_markets

    ids = [
        str(row["market_id"])
        for row in list_markets(conn)
        if str(row.get("status") or "") == "active" and int(row.get("cron_enabled") or 0)
    ]
    return ids or [BASE_MARKET_ID]


async def run_scheduled_brand_citations(
    *,
    force: bool = False,
    ignore_budget: bool = False,
    on: date | None = None,
) -> list[dict[str, Any]]:
    """Collect one photo per active market. No-ops unless today is a due day."""
    from aeo.db import db_session
    from aeo.dfs_client import DataForSEOClient
    from aeo.schedule import iso_week_label

    on = on or date.today()
    if not force and not brand_citation_due(on):
        logger.info("Brand citation snapshot not due on %s", on.isoformat())
        return []
    week = iso_week_label(on)
    client = DataForSEOClient()
    results: list[dict[str, Any]] = []
    try:
        with db_session() as conn:
            markets = _scheduled_markets(conn)
        for market_id in markets:
            with db_session() as conn:
                existing = _find_snapshot(conn, week=week, market_id=market_id)
            if existing and str(existing.get("status")) == "ok" and not force:
                logger.info("Brand citation snapshot %s/%s already stored", market_id, week)
                results.append(
                    {
                        "status": "ok",
                        "skipped": "already_captured",
                        "market_id": market_id,
                        "week": week,
                        "snapshot_id": int(existing["id"]),
                    }
                )
                continue
            saved = await collect_brand_citations(
                client=client,
                week=week,
                market_id=market_id,
                run_id=f"brand-{week}",
                ignore_budget=ignore_budget,
            )
            saved["market_id"] = market_id
            saved["week"] = week
            results.append(saved)
    finally:
        await client.aclose()
    return results


async def _collect(
    conn: DbConnection,
    *,
    client: Any,
    week: str,
    market_id: str,
    run_id: str | None,
    ignore_budget: bool = False,
) -> dict[str, Any]:
    from aeo.settings import get_settings

    ensure_brand_citation_tables(conn)
    location_code, language_code = _locale(conn, market_id)
    max_rows = _max_rows()
    estimate = estimate_brand_citations_cost_usd(max_rows)
    spent = calendar_week_spend_usd(conn)
    budget = get_settings().weekly_budget_usd
    if not ignore_budget and spent + estimate > budget:
        message = (
            f"Estimated ${estimate:.2f} plus ${spent:.2f} already spent this week "
            f"exceeds weekly budget ${budget:.2f}"
        )
        logger.info("Skipping brand citation snapshot for %s: %s", week, message)
        saved = _replace_or_keep(
            conn,
            week=week,
            market_id=market_id,
            status="skipped_budget",
            error=message,
            location_code=location_code,
            language_code=language_code,
            run_id=run_id,
        )
        saved["available"] = False
        return saved

    cost = 0.0
    try:
        metrics_resp = await client.llm_mentions_target_metrics(
            [_target_task(location_code, language_code)]
        )
        cost += response_cost(metrics_resp)
        metrics = parse_target_metrics(metrics_resp)
        items: list[dict[str, Any]] = []
        detail_total: int | None = None
        offset = 0
        token: str | None = None
        while len(items) < max_rows:
            limit = min(PAGE_SIZE, max_rows - len(items))
            task = _target_task(location_code, language_code)
            task["order_by"] = ["ai_search_volume,desc"]
            task["limit"] = limit
            if token and offset >= OFFSET_TOKEN_AT:
                task["search_after_token"] = token
            else:
                task["offset"] = offset
            page_resp = await client.llm_mentions_search_mentions([task])
            cost += response_cost(page_resp)
            page = parse_search_page(page_resp)
            if detail_total is None and page.get("total_count") is not None:
                detail_total = int(page["total_count"])
            batch = page["items"]
            if not batch:
                break
            items.extend(batch)
            offset += len(batch)
            token = page.get("search_after_token") or token
            if detail_total is not None and offset >= detail_total:
                break
            if len(batch) < limit:
                break
        if detail_total is None:
            detail_total = len(items)
        truncated = len(items) < int(detail_total)
        saved = _replace_or_keep(
            conn,
            week=week,
            market_id=market_id,
            status="ok",
            error=None,
            location_code=location_code,
            language_code=language_code,
            total_mentions=metrics["total_mentions"],
            ai_search_volume=metrics["ai_search_volume"],
            rows_stored=len(items),
            detail_total=int(detail_total),
            truncated=truncated,
            cost_usd=cost,
            run_id=run_id,
            items=items,
        )
        saved["available"] = True
        saved["rows_stored"] = len(items)
        saved["truncated"] = truncated
        saved["total_mentions"] = metrics["total_mentions"]
        saved["cost_usd"] = round(cost, 4)
        return saved
    except Exception as exc:
        logger.exception("Brand citation snapshot failed for %s/%s", market_id, week)
        saved = _replace_or_keep(
            conn,
            week=week,
            market_id=market_id,
            status="error",
            error=str(exc),
            location_code=location_code,
            language_code=language_code,
            cost_usd=cost,
            run_id=run_id,
        )
        saved["available"] = False
        return saved


def _ok_snapshots(conn: DbConnection, market_id: str) -> list[dict[str, Any]]:
    ensure_brand_citation_tables(conn)
    return fetch_all(
        conn,
        """
        SELECT * FROM brand_citation_snapshots
        WHERE market_id = ? AND platform = ? AND target_domain = ? AND status = 'ok'
        ORDER BY week DESC
        """,
        (market_id, PLATFORM, owned_domain()),
    )


def _monday_month(week: str) -> str | None:
    from aeo.schedule import monday_of_iso_week

    try:
        monday = monday_of_iso_week(week)
    except (ValueError, IndexError):
        return None
    return f"{monday.year:04d}-{monday.month:02d}"


def _previous_month(period: str) -> str | None:
    try:
        year_s, month_s = period.split("-", 1)
        year, month = int(year_s), int(month_s)
    except ValueError:
        return None
    if month == 1:
        return f"{year - 1}-12"
    if month < 1 or month > 12:
        return None
    return f"{year}-{month - 1:02d}"


def _choose_snapshot(
    rows: list[dict[str, Any]], *, grain: str, period: str | None
) -> dict[str, Any] | None:
    if not rows:
        return None
    if not period:
        return rows[0]
    if grain == "month":
        matched = [row for row in rows if _monday_month(str(row.get("week") or "")) == period]
        if not matched:
            return None
        return max(matched, key=lambda row: str(row.get("week") or ""))
    for row in rows:
        if str(row.get("week") or "") == period:
            return row
    return None


def _previous_snapshot(
    rows: list[dict[str, Any]], current: dict[str, Any], *, grain: str, period: str | None
) -> dict[str, Any] | None:
    current_week = str(current.get("week") or "")
    if grain == "month" and period:
        prev_period = _previous_month(period)
        if not prev_period:
            return None
        return _choose_snapshot(rows, grain="month", period=prev_period)
    earlier = [row for row in rows if str(row.get("week") or "") < current_week]
    if not earlier:
        return None
    return max(earlier, key=lambda row: str(row.get("week") or ""))


def owned_url_set(conn: DbConnection, snapshot_id: int) -> set[str]:
    rows = fetch_all(
        conn,
        """
        SELECT url FROM brand_citation_sources
        WHERE snapshot_id = ? AND is_owned = 1
        """,
        (snapshot_id,),
    )
    return {url for url in (canonical_url(str(row.get("url") or "")) for row in rows) if url}


def _market_place(conn: DbConnection, market_id: str) -> str | None:
    if market_id == BASE_MARKET_ID:
        return "España"
    row = fetch_one(conn, "SELECT label FROM markets WHERE market_id = ?", (market_id,))
    if not row:
        return None
    return str(row.get("label") or "") or None


def brand_citation_report(
    conn: DbConnection,
    *,
    grain: str = "week",
    period: str | None = None,
    market_id: str | None = None,
) -> dict[str, Any]:
    mid = (market_id or current_market() or BASE_MARKET_ID).strip().lower()
    label = index_label(mid, _market_place(conn, mid))
    rows = _ok_snapshots(conn, mid)
    weeks = [str(row["week"]) for row in rows if row.get("week")]
    current = _choose_snapshot(rows, grain=grain, period=period)
    base = {
        "available": False,
        "status": "missing",
        "grain": grain,
        "period": period,
        "week": None,
        "market_id": mid,
        "platform": PLATFORM,
        "label": label,
        "note": INDEX_NOTE,
        "weeks": weeks,
        "target_domain": owned_domain(),
    }
    if current is None:
        return base
    previous = _previous_snapshot(rows, current, grain=grain, period=period)
    urls = owned_url_set(conn, int(current["id"]))
    prev_urls: set[str] = set()
    if previous:
        prev_urls = owned_url_set(conn, int(previous["id"]))
    truncated = bool(int(current.get("truncated") or 0))
    rows_stored = int(current.get("rows_stored") or 0)
    detail_total = int(current.get("detail_total") or 0)
    delta = None
    if previous and previous.get("total_mentions") is not None and current.get("total_mentions") is not None:
        delta = int(current["total_mentions"]) - int(previous["total_mentions"])
    return {
        **base,
        "available": True,
        "status": "ok",
        "week": current.get("week"),
        "location_code": current.get("location_code"),
        "language_code": current.get("language_code"),
        "total_mentions": current.get("total_mentions"),
        "ai_search_volume": current.get("ai_search_volume"),
        "unique_owned_urls": len(urls),
        "rows_stored": rows_stored,
        "detail_total": detail_total,
        "truncated": truncated,
        "coverage_text": coverage_text(rows_stored, detail_total, truncated=truncated),
        "delta_mentions": delta,
        "new_urls": len(urls - prev_urls) if previous else None,
        "lost_urls": len(prev_urls - urls) if previous else None,
        "previous_week": previous.get("week") if previous else None,
        "cost_usd": current.get("cost_usd"),
        "captured_at": current.get("captured_at"),
        "run_id": current.get("run_id"),
    }


def _require_ok_snapshot(
    conn: DbConnection, *, week: str | None, market_id: str
) -> dict[str, Any] | None:
    rows = _ok_snapshots(conn, market_id)
    if week:
        return _choose_snapshot(rows, grain="week", period=week)
    return rows[0] if rows else None


def list_brand_domains(
    conn: DbConnection, *, week: str | None = None, market_id: str | None = None
) -> dict[str, Any]:
    mid = (market_id or current_market() or BASE_MARKET_ID).strip().lower()
    snapshot = _require_ok_snapshot(conn, week=week, market_id=mid)
    if not snapshot:
        return {"week": week, "market_id": mid, "items": []}
    rows = fetch_all(
        conn,
        """
        SELECT s.domain, s.url, s.rank, s.event_id, e.ai_search_volume
        FROM brand_citation_sources s
        JOIN brand_citation_events e ON e.id = s.event_id
        WHERE s.snapshot_id = ? AND s.is_owned = 1
        """,
        (int(snapshot["id"]),),
    )
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        domain = normalize_domain(str(row.get("domain") or row.get("url") or "")) or "(sin dominio)"
        bucket = grouped.setdefault(
            domain,
            {
                "domain": domain,
                "citations": 0,
                "urls": set(),
                "best_rank": None,
                "ai_search_volume": 0,
                "_events": set(),
            },
        )
        bucket["citations"] += 1
        url = str(row.get("url") or "")
        if url:
            bucket["urls"].add(url)
        rank = row.get("rank")
        if rank is not None and (bucket["best_rank"] is None or int(rank) < bucket["best_rank"]):
            bucket["best_rank"] = int(rank)
        event_id = row.get("event_id")
        if event_id not in bucket["_events"]:
            bucket["_events"].add(event_id)
            bucket["ai_search_volume"] += int(row.get("ai_search_volume") or 0)
    items = []
    for bucket in grouped.values():
        items.append(
            {
                "domain": bucket["domain"],
                "citations": bucket["citations"],
                "urls": len(bucket["urls"]),
                "best_rank": bucket["best_rank"],
                "ai_search_volume": bucket["ai_search_volume"],
            }
        )
    items.sort(key=lambda item: (-int(item["citations"]), str(item["domain"])))
    return {"week": snapshot.get("week"), "market_id": mid, "items": items}


def list_brand_pages(
    conn: DbConnection,
    *,
    domain: str,
    week: str | None = None,
    market_id: str | None = None,
) -> dict[str, Any]:
    mid = (market_id or current_market() or BASE_MARKET_ID).strip().lower()
    host = normalize_domain(domain)
    snapshot = _require_ok_snapshot(conn, week=week, market_id=mid)
    if not snapshot or not host:
        return {"week": week, "market_id": mid, "domain": host, "items": []}
    rows = fetch_all(
        conn,
        """
        SELECT s.url, s.title, s.rank, s.event_id, e.ai_search_volume
        FROM brand_citation_sources s
        JOIN brand_citation_events e ON e.id = s.event_id
        WHERE s.snapshot_id = ? AND s.is_owned = 1 AND s.domain = ?
        """,
        (int(snapshot["id"]), host),
    )
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        url = str(row.get("url") or "")
        if not url:
            continue
        bucket = grouped.setdefault(
            url,
            {
                "url": url,
                "title": str(row.get("title") or ""),
                "citations": 0,
                "best_rank": None,
                "ai_search_volume": 0,
                "_events": set(),
            },
        )
        if not bucket["title"] and row.get("title"):
            bucket["title"] = str(row.get("title") or "")
        bucket["citations"] += 1
        rank = row.get("rank")
        if rank is not None and (bucket["best_rank"] is None or int(rank) < bucket["best_rank"]):
            bucket["best_rank"] = int(rank)
        event_id = row.get("event_id")
        if event_id not in bucket["_events"]:
            bucket["_events"].add(event_id)
            bucket["ai_search_volume"] += int(row.get("ai_search_volume") or 0)
    items = [
        {
            "url": bucket["url"],
            "title": bucket["title"],
            "citations": bucket["citations"],
            "best_rank": bucket["best_rank"],
            "ai_search_volume": bucket["ai_search_volume"],
        }
        for bucket in grouped.values()
    ]
    items.sort(key=lambda item: (-int(item["citations"]), str(item["url"])))
    return {"week": snapshot.get("week"), "market_id": mid, "domain": host, "items": items}


def list_brand_page_events(
    conn: DbConnection,
    *,
    url: str,
    week: str | None = None,
    market_id: str | None = None,
) -> dict[str, Any]:
    mid = (market_id or current_market() or BASE_MARKET_ID).strip().lower()
    snapshot = _require_ok_snapshot(conn, week=week, market_id=mid)
    if not snapshot or not url:
        return {"week": week, "market_id": mid, "url": url, "items": []}
    rows = fetch_all(
        conn,
        """
        SELECT e.id, e.question, e.answer, e.ai_search_volume, e.model_name,
               e.language_code, e.platform, s.rank, s.snippet, s.title, s.url, s.domain
        FROM brand_citation_sources s
        JOIN brand_citation_events e ON e.id = s.event_id
        WHERE s.snapshot_id = ? AND s.is_owned = 1 AND s.url = ?
        ORDER BY s.rank ASC, e.ai_search_volume DESC
        """,
        (int(snapshot["id"]), url),
    )
    return {"week": snapshot.get("week"), "market_id": mid, "url": url, "items": rows}


def main() -> None:
    import argparse
    import asyncio

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="aeo.brand_citations")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Collect even if today is not the 15th or the last day of the month",
    )
    parser.add_argument(
        "--ignore-budget",
        action="store_true",
        help="Collect even when this ISO week's spend already exceeds the weekly budget",
    )
    args = parser.parse_args()
    results = asyncio.run(
        run_scheduled_brand_citations(force=args.force, ignore_budget=args.ignore_budget)
    )
    if not results:
        print("not_due")
        return
    for row in results:
        print(
            "market={market} week={week} status={status} mentions={mentions} "
            "rows={rows} cost_usd={cost} skipped={skipped}".format(
                market=row.get("market_id") or "",
                week=row.get("week") or "",
                status=row.get("status") or "",
                mentions=row.get("total_mentions"),
                rows=row.get("rows_stored"),
                cost=row.get("cost_usd"),
                skipped=row.get("skipped") or "",
            )
        )


if __name__ == "__main__":
    main()
