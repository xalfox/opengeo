"""Unified citation listing, summary KPIs, and CSV export (own + competitor)."""

from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from typing import Any, Literal

from urllib.parse import quote

from aeo.competitors import competitor_status_map
from aeo.db import DbConnection, fetch_all
from aeo.disambiguation import owned_domain, is_owned_domain, normalize_domain
from aeo.sov import (
    _get_global_kpis_for_period,
    _latest_month,
    _latest_week,
    citation_counts_for_period,
    latest_closed_month,
    previous_period,
)
from aeo.sql_dialect import (
    is_postgres,
    json_array_elements,
    json_domain,
    json_title,
    json_url,
    month_expr,
    parse_json_field,
    week_expr,
)

Ownership = Literal["own", "competitor", "earned", "other", "all"]

_CSV_COLUMNS = (
    "url",
    "domain",
    "ownership",
    "source_type",
    "title",
    "engine",
    "cluster",
    "prompt_id",
    "prompt_text",
    "snapshot_date",
    "run_id",
    "competitor_status",
)


def resolve_citations_period(
    conn: DbConnection,
    *,
    grain: str = "week",
    period: str | None = None,
) -> tuple[str, str | None]:
    """Return (grain, resolved_period). Period may be None if no SoV data yet."""
    from aeo.canonical import resolve_display_period

    resolved = resolve_display_period(conn, grain=grain, period=period, prefer_complete=True)
    return str(resolved["grain"]), resolved.get("period")


def _citation_ownership(
    domain: str,
    url: str,
    *,
    competitors: set[str] | None = None,
) -> Ownership:
    from aeo.domain_roles import ownership_for

    role = ownership_for(domain, url)
    if role == "own":
        return "own"
    if role == "earned":
        return "earned"
    if role == "competitor":
        return "competitor"
    host = normalize_domain(domain) or normalize_domain(url)
    rivals = competitors or set()
    if host and (
        host in rivals or any(host == r or host.endswith(f".{r}") for r in rivals)
    ):
        return "competitor"
    return "other"


def _normalize_item_domain(domain: str, url: str, ownership: str) -> str:
    raw = normalize_domain(domain) or normalize_domain(url)
    if ownership == "own":
        if is_owned_domain(raw):
            return raw
        return owned_domain()
    return raw


def _period_clause(
    *,
    week: str | None = None,
    month: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    if month:
        return f" AND {month_expr('snapshot_date')} = ?", (month,)
    if week:
        return f" AND {week_expr('snapshot_date')} = ?", (week,)
    return "", ()


def _normalize_search_text(value: str) -> str:
    """Loose form for URL/domain search: strip scheme, www, trailing slash."""
    text = (value or "").strip().lower()
    if not text:
        return ""
    for prefix in ("https://", "http://"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
            break
    if text.startswith("www."):
        text = text[4:]
    return text.rstrip("/")


def _matches_q(item: dict[str, Any], q: str) -> bool:
    needle_raw = q.strip().lower()
    if not needle_raw:
        return True
    fields = ("url", "domain", "title", "prompt_text", "prompt_id", "engine", "cluster")
    hay_raw = " ".join(str(item.get(k) or "") for k in fields).lower()
    if needle_raw in hay_raw:
        return True
    needle = _normalize_search_text(needle_raw)
    if not needle or needle == needle_raw:
        return False
    hay_norm = " ".join(_normalize_search_text(str(item.get(k) or "")) for k in fields)
    return needle in hay_norm


def _nonempty_json_clause(column: str) -> str:
    """Filter rows that have a non-empty JSON array of citations.

    Postgres stores JSONB; SQLite stores TEXT. Avoid comparing JSONB to ''.
    """
    if is_postgres():
        return (
            f"{column} IS NOT NULL "
            f"AND jsonb_typeof({column}) = 'array' "
            f"AND jsonb_array_length({column}) > 0"
        )
    return (
        f"{column} IS NOT NULL "
        f"AND {column} != '' "
        f"AND {column} != '[]'"
    )


def _append_ref_items(
    out: list[dict[str, Any]],
    *,
    row: dict[str, Any],
    refs: list[Any],
    engine: str,
    competitors: set[str] | None = None,
) -> None:
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        domain_raw = str(ref.get("domain") or "")
        url = str(ref.get("url") or "")
        if not domain_raw and not url:
            continue
        ownership = _citation_ownership(domain_raw, url, competitors=competitors)
        domain = _normalize_item_domain(domain_raw, url, ownership)
        if not domain:
            continue
        out.append(
            {
                "engine": engine,
                "prompt_id": row["prompt_id"],
                "cluster": row.get("cluster"),
                "domain": domain,
                "url": url,
                "title": ref.get("title"),
                "snapshot_date": row.get("snapshot_date"),
                "run_id": row.get("run_id"),
                "ownership": ownership,
            }
        )


def _json_search_sql(column: str) -> str:
    if is_postgres():
        return f"LOWER({column}::text) LIKE ?"
    return f"LOWER(COALESCE({column}, '')) LIKE ?"


def _market_prompt_sql() -> tuple[str, tuple[Any, ...]]:
    from aeo.markets import BASE_MARKET_ID, current_market

    return (
        "prompt_id IN (SELECT prompt_id FROM prompts WHERE COALESCE(market_id, ?) = ?)",
        (BASE_MARKET_ID, current_market()),
    )


def _citation_group_rows(
    conn: DbConnection,
    *,
    week: str | None = None,
    month: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
) -> list[dict[str, Any]]:
    """Count citations in SQL. Callers receive grouped rows, not JSON blobs."""
    from aeo.llm_responses import normalize_llm_engine
    from aeo.sql_dialect import json_array_elements, json_domain, json_title, json_url

    period_filter, period_param = _period_clause(week=week, month=month)
    market_sql, market_params = _market_prompt_sql()
    serp_only = {"google_aio"}
    norm_engine = normalize_llm_engine(engine) if engine else ""
    engine_aliases = {engine, norm_engine} if engine else set()
    if "chatgpt" in engine_aliases or "chat_gpt" in engine_aliases:
        engine_aliases.update({"chatgpt", "chat_gpt"})
    want_serp = engine in (None, "", "all") or norm_engine in serp_only or engine in serp_only
    want_llm = engine in (None, "", "all") or norm_engine not in serp_only
    parts: list[str] = []
    params: list[Any] = []

    def _branch(table: str, column: str, alias: str, engine_sql: str, extra_sql: str, extra_params: list[Any]) -> None:
        parts.append(
            f"""
            SELECT {json_domain(alias)} AS raw_domain,
                   {json_url(alias)} AS url,
                   {engine_sql} AS engine,
                   {json_title(alias)} AS title,
                   {table}.snapshot_date AS snapshot_date
            FROM {table}, {json_array_elements(f"{table}.{column}", alias)}
            WHERE {_nonempty_json_clause(f"{table}.{column}")}
              {period_filter}
              AND {market_sql}
              {extra_sql}
            """
        )
        params.extend(period_param)
        params.extend(market_params)
        params.extend(extra_params)

    cluster_sql = ""
    cluster_params: list[Any] = []
    if cluster:
        cluster_sql = " AND cluster = ?"
        cluster_params = [cluster]
    if want_serp:
        _branch(
            "serp_aio",
            "references_json",
            "ref",
            "'google_aio'",
            cluster_sql,
            cluster_params,
        )
    if want_llm:
        llm_extra = cluster_sql
        llm_params = list(cluster_params)
        if engine and engine not in ("all", ""):
            aliases = sorted(a for a in engine_aliases if a)
            marks = ", ".join("?" for _ in aliases)
            llm_extra += f" AND engine IN ({marks})"
            llm_params.extend(aliases)
        _branch(
            "llm_responses",
            "sources_json",
            "src",
            "COALESCE(NULLIF(LOWER(TRIM(llm_responses.engine)), ''), 'unknown')",
            llm_extra,
            llm_params,
        )
    if not parts:
        return []
    return fetch_all(
        conn,
        f"""
        SELECT raw_domain, url, engine,
               MAX(title) AS title,
               MAX(snapshot_date) AS last_date,
               COUNT(*) AS citations
        FROM ({" UNION ALL ".join(parts)}) facts
        GROUP BY raw_domain, url, engine
        """,
        tuple(params),
    )


def _items_from_groups(
    rows: list[dict[str, Any]],
    rivals: set[str],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for row in rows:
        domain_raw = str(row.get("raw_domain") or "")
        url = str(row.get("url") or "")
        if not domain_raw and not url:
            continue
        ownership = _citation_ownership(domain_raw, url, competitors=rivals)
        domain = _normalize_item_domain(domain_raw, url, ownership)
        if not domain:
            continue
        items.append(
            {
                "engine": str(row.get("engine") or ""),
                "domain": domain,
                "url": url,
                "title": row.get("title"),
                "snapshot_date": row.get("last_date"),
                "ownership": ownership,
                "citations": int(row.get("citations") or 0),
            }
        )
    return items


def _citation_weight(item: dict[str, Any]) -> int:
    weight = item.get("citations")
    if isinstance(weight, int) and weight > 0:
        return weight
    return 1


def _collect_raw_citations(
    conn: DbConnection,
    *,
    week: str | None = None,
    month: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
    q: str | None = None,
    scan_limit: int = 5000,
) -> list[dict[str, Any]]:
    """Explode SERP references + LLM sources into citation rows (pre-filter ownership/q).

    Counts every appearance (no URL dedupe), matching citation SoV. Rival ownership
    only when the domain is on the competitors list.
    """
    period_filter, period_param = _period_clause(week=week, month=month)
    out: list[dict[str, Any]] = []
    from aeo.llm_responses import normalize_llm_engine

    rivals = set(competitor_status_map(conn))
    serp_only = {"google_aio"}
    norm_engine = normalize_llm_engine(engine) if engine else ""
    engine_aliases = {engine, norm_engine} if engine else set()
    if "chatgpt" in engine_aliases or "chat_gpt" in engine_aliases:
        engine_aliases.update({"chatgpt", "chat_gpt"})
    want_serp = engine in (None, "", "all") or norm_engine in serp_only or engine in serp_only
    want_llm = engine in (None, "", "all") or norm_engine not in serp_only
    needles: list[str] = []
    if q and q.strip():
        raw_q = q.strip().lower()
        normalized_q = _normalize_search_text(raw_q)
        for value in {raw_q, normalized_q}:
            if value:
                needles.append(f"%{value}%")

    if want_serp:
        serp_params: list[Any] = list(period_param)
        market_sql, market_params = _market_prompt_sql()
        serp_extra = f" AND {market_sql}"
        serp_params.extend(market_params)
        if cluster:
            serp_extra += " AND cluster = ?"
            serp_params.append(cluster)
        if needles:
            parts = " OR ".join(_json_search_sql("references_json") for _ in needles)
            prompt_parts = " OR ".join("LOWER(text) LIKE ?" for _ in needles)
            serp_extra += f" AND (({parts}) OR prompt_id IN (SELECT prompt_id FROM prompts WHERE {prompt_parts}))"
            serp_params.extend([*needles, *needles])
        serp_rows = fetch_all(
            conn,
            f"""
            SELECT run_id, prompt_id, cluster, snapshot_date, references_json
            FROM serp_aio
            WHERE {_nonempty_json_clause("references_json")}
              {period_filter}
              {serp_extra}
            ORDER BY snapshot_date DESC
            LIMIT ?
            """,
            (*serp_params, scan_limit),
        )
        for row in serp_rows:
            refs = parse_json_field(row.get("references_json")) or []
            _append_ref_items(
                out, row=row, refs=refs, engine="google_aio", competitors=rivals
            )

    if want_llm:
        llm_params: list[Any] = list(period_param)
        market_sql, market_params = _market_prompt_sql()
        llm_extra = f" AND {market_sql}"
        llm_params.extend(market_params)
        if cluster:
            llm_extra += " AND cluster = ?"
            llm_params.append(cluster)
        if engine and engine not in ("all", ""):
            aliases = sorted(a for a in engine_aliases if a)
            marks = ", ".join("?" for _ in aliases)
            llm_extra += f" AND engine IN ({marks})"
            llm_params.extend(aliases)
        if needles:
            parts = " OR ".join(_json_search_sql("sources_json") for _ in needles)
            prompt_parts = " OR ".join("LOWER(text) LIKE ?" for _ in needles)
            llm_extra += f" AND (({parts}) OR prompt_id IN (SELECT prompt_id FROM prompts WHERE {prompt_parts}))"
            llm_params.extend([*needles, *needles])
        llm_rows = fetch_all(
            conn,
            f"""
            SELECT run_id, prompt_id, cluster, engine, snapshot_date, sources_json
            FROM llm_responses
            WHERE {_nonempty_json_clause("sources_json")}
              {period_filter}
              {llm_extra}
            ORDER BY snapshot_date DESC
            LIMIT ?
            """,
            (*llm_params, scan_limit),
        )
        for row in llm_rows:
            refs = parse_json_field(row.get("sources_json")) or []
            _append_ref_items(
                out,
                row=row,
                refs=refs,
                engine=str(row.get("engine") or ""),
                competitors=rivals,
            )

    return out


def _dedupe_citations(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for item in items:
        key = f"{item.get('url')}|{item.get('prompt_id')}|{item.get('engine')}|{item.get('snapshot_date')}"
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _enrich_citations(conn: DbConnection, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach prompt text, competitor status and source_type (mutates items)."""
    from aeo.source_types import classify_source

    if not items:
        return items
    status_map = competitor_status_map(conn)
    competitors = set(status_map)
    pids = [str(u["prompt_id"]) for u in items if u.get("prompt_id")]
    texts: dict[str, str] = {}
    if pids:
        for i in range(0, len(pids), 400):
            chunk = pids[i : i + 400]
            placeholders = ", ".join("?" for _ in chunk)
            for row in fetch_all(
                conn,
                f"SELECT prompt_id, text FROM prompts WHERE prompt_id IN ({placeholders})",
                tuple(chunk),
            ):
                texts[str(row["prompt_id"])] = str(row.get("text") or "")

    for u in items:
        pid = str(u.get("prompt_id") or "")
        u["prompt_text"] = texts.get(pid, "")
        u["text"] = u["prompt_text"]
        own = u.get("ownership") == "own"
        if own:
            u["competitor_status"] = None
        else:
            u["competitor_status"] = status_map.get(normalize_domain(str(u.get("domain") or "")))
        u["source_type"] = classify_source(
            str(u.get("domain") or ""),
            str(u.get("url") or ""),
            competitors=competitors,
        )
    return items


def _dedupe_and_enrich(
    conn: DbConnection,
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return _enrich_citations(conn, _dedupe_citations(items))


def list_citations(
    conn: DbConnection,
    *,
    grain: str = "week",
    period: str | None = None,
    week: str | None = None,
    month: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
    ownership: Ownership = "all",
    q: str | None = None,
    domain: str | None = None,
    limit: int = 100,
    offset: int = 0,
    scan_limit: int = 5000,
    allow_unscoped: bool = False,
) -> dict[str, Any]:
    """Paginated citation rows (URL × prompt × engine × date)."""
    if ownership not in ("own", "competitor", "earned", "other", "all"):
        raise ValueError("ownership must be own|competitor|earned|other|all")

    filtered, meta = _filter_citations_rows(
        conn,
        grain=grain,
        period=period,
        week=week,
        month=month,
        engine=engine,
        cluster=cluster,
        ownership=ownership,
        q=q,
        domain=domain,
        scan_limit=scan_limit,
        allow_unscoped=allow_unscoped,
    )
    total = len(filtered)
    page = filtered[max(0, offset) : max(0, offset) + max(1, limit)]
    _enrich_citations(conn, page)

    return {
        "grain": meta["grain"],
        "period": meta["period"],
        "items": page,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def prepare_citations_rows(
    conn: DbConnection,
    *,
    grain: str = "week",
    period: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
    ownership: Ownership = "all",
    q: str | None = None,
    domain: str | None = None,
    scan_limit: int = 5000,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Filtered citation rows (no enrichment) for the requested scope.

    Used by the API layer to cache the full filtered list once and slice +
    enrich per page (R2, Ronda 7)."""
    return _filter_citations_rows(
        conn,
        grain=grain,
        period=period,
        week=None,
        month=None,
        engine=engine,
        cluster=cluster,
        ownership=ownership,
        q=q,
        domain=domain,
        scan_limit=scan_limit,
        allow_unscoped=False,
    )


def _filter_citations_rows(
    conn: DbConnection,
    *,
    grain: str,
    period: str | None,
    week: str | None,
    month: str | None,
    engine: str | None,
    cluster: str | None,
    ownership: Ownership,
    q: str | None,
    domain: str | None,
    scan_limit: int,
    allow_unscoped: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Resolve scope, collect raw citations, filter + sort (no enrichment)."""
    if week and not month and not period:
        resolved_grain, resolved_period = "week", week
    elif month and not week and not period:
        resolved_grain, resolved_period = "month", month
    elif allow_unscoped and not period and not week and not month:
        resolved_grain, resolved_period = grain, None
    else:
        resolved_grain, resolved_period = resolve_citations_period(
            conn, grain=grain, period=period
        )

    week_f = resolved_period if resolved_grain == "week" else None
    month_f = resolved_period if resolved_grain == "month" else None

    raw = _collect_raw_citations(
        conn,
        week=week_f,
        month=month_f,
        engine=engine or None,
        cluster=cluster or None,
        q=q,
        scan_limit=max(scan_limit, 20000) if q else scan_limit,
    )
    # Canonical: every appearance counts (no URL dedupe). Filter before enrich.
    domain_f = normalize_domain(domain) if domain else ""
    filtered: list[dict[str, Any]] = []
    for item in raw:
        if ownership != "all" and item.get("ownership") != ownership:
            continue
        if domain_f:
            d = normalize_domain(str(item.get("domain") or ""))
            if d != domain_f and not d.endswith(f".{domain_f}"):
                continue
        if q and not _matches_q(item, q):
            continue
        filtered.append(item)

    filtered.sort(key=lambda x: str(x.get("snapshot_date") or ""), reverse=True)
    return filtered, {"grain": resolved_grain, "period": resolved_period}


def enrich_citations_page(conn: DbConnection, rows: list[dict[str, Any]]) -> None:
    """Enrich an already-filtered citation page in place (public wrapper)."""
    _enrich_citations(conn, rows)


def _owned_citation_rows(
    conn: DbConnection,
    *,
    grain: str,
    period: str,
    limit: int,
) -> list[dict[str, Any]]:
    """Own citations for a period, exploded in SQL and limited there.

    The previous path selected up to 5k full references_json/sources_json blobs
    and filtered ownership in Python. Postgres returns only the own rows.
    """
    from aeo.markets import BASE_MARKET_ID, current_market

    if grain == "week":
        serp_expr = week_expr("serp_aio.snapshot_date")
        llm_expr = week_expr("llm_responses.snapshot_date")
    else:
        serp_expr = month_expr("serp_aio.snapshot_date")
        llm_expr = month_expr("llm_responses.snapshot_date")
    serp_domain = json_domain("ref")
    serp_url = json_url("ref")
    llm_domain = json_domain("src")
    llm_url = json_url("src")
    rows = fetch_all(
        conn,
        f"""
        SELECT engine, prompt_id, cluster, domain, url, title, snapshot_date, run_id
        FROM (
          SELECT 'google_aio' AS engine,
                 serp_aio.prompt_id AS prompt_id,
                 serp_aio.cluster AS cluster,
                 aeo_map_citation_domain({serp_domain}, {serp_url}) AS domain,
                 {serp_url} AS url,
                 {json_title("ref")} AS title,
                 serp_aio.snapshot_date AS snapshot_date,
                 serp_aio.run_id AS run_id
          FROM serp_aio, {json_array_elements("serp_aio.references_json", "ref")}
          WHERE {serp_expr} = ?
            AND serp_aio.prompt_id IN (
              SELECT prompt_id FROM prompts WHERE COALESCE(market_id, ?) = ?
            )
          UNION ALL
          SELECT COALESCE(NULLIF(LOWER(TRIM(llm_responses.engine)), ''), 'unknown') AS engine,
                 llm_responses.prompt_id AS prompt_id,
                 llm_responses.cluster AS cluster,
                 aeo_map_citation_domain({llm_domain}, {llm_url}) AS domain,
                 {llm_url} AS url,
                 {json_title("src")} AS title,
                 llm_responses.snapshot_date AS snapshot_date,
                 llm_responses.run_id AS run_id
          FROM llm_responses, {json_array_elements("llm_responses.sources_json", "src")}
          WHERE {llm_expr} = ?
            AND llm_responses.prompt_id IN (
              SELECT prompt_id FROM prompts WHERE COALESCE(market_id, ?) = ?
            )
        ) owned
        WHERE domain = ?
        ORDER BY snapshot_date DESC
        LIMIT ?
        """,
        (
            period,
            BASE_MARKET_ID,
            current_market(),
            period,
            BASE_MARKET_ID,
            current_market(),
            owned_domain(),
            max(1, limit),
        ),
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        out.append(
            {
                "engine": row.get("engine"),
                "prompt_id": row.get("prompt_id"),
                "cluster": row.get("cluster"),
                "domain": owned_domain(),
                "url": row.get("url") or "",
                "title": row.get("title"),
                "snapshot_date": row.get("snapshot_date"),
                "run_id": row.get("run_id"),
                "ownership": "own",
            }
        )
    return out


def list_owned_citations(
    conn: DbConnection,
    *,
    limit: int = 50,
    week: str | None = None,
    month: str | None = None,
) -> list[dict[str, Any]]:
    """Back-compat wrapper: la marca URLs only (executive / attribution)."""
    period = month or week
    if not period:
        result = list_citations(
            conn,
            grain="month" if month else "week",
            ownership="own",
            limit=limit,
            offset=0,
            allow_unscoped=True,
        )
        return list(result.get("items") or [])
    rows = _owned_citation_rows(
        conn,
        grain="month" if month else "week",
        period=period,
        limit=limit,
    )
    return _enrich_citations(conn, rows)


def _normalize_citation_url(url: str, domain: str = "") -> str:
    """Stable URL key for distinct owned-URL counts (strip tracking/scheme noise)."""
    from aeo.url_resolve import canonical_page

    raw = (url or "").strip()
    if raw:
        return canonical_page(raw)
    host = normalize_domain(domain)
    return host or ""


def _count_owned_unique_urls(
    conn: DbConnection,
    *,
    grain: str,
    period: str,
    engine: str | None = None,
    cluster: str | None = None,
    raw: list[dict[str, Any]] | None = None,
) -> int:
    """COUNT(DISTINCT normalized url) for own citations in the period universe."""
    if raw is None:
        week_f = period if grain == "week" else None
        month_f = period if grain == "month" else None
        raw = _collect_raw_citations(
            conn,
            week=week_f,
            month=month_f,
            engine=engine,
            cluster=cluster,
            scan_limit=50000,
        )
    seen: set[str] = set()
    for item in raw:
        if item.get("ownership") != "own":
            continue
        key = _normalize_citation_url(
            str(item.get("url") or ""), str(item.get("domain") or "")
        )
        if key:
            seen.add(key)
    return len(seen)


def citations_summary(
    conn: DbConnection,
    *,
    grain: str = "week",
    period: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
    ownership: Ownership = "all",
) -> dict[str, Any]:
    """KPIs + top domains for the citations report (canonical SoV, no full scan)."""
    from aeo.canonical import resolve_display_period

    if ownership not in ("own", "competitor", "earned", "other", "all"):
        raise ValueError("ownership must be own|competitor|earned|other|all")

    resolved_grain, resolved_period = resolve_citations_period(
        conn, grain=grain, period=period
    )
    empty = {
        "grain": resolved_grain,
        "period": None,
        "previous_period": None,
        "ownership": ownership,
        "owned_citation_count": 0,
        "competitor_citation_count": 0,
        "total_citation_count": 0,
        "owned_citation_share": 0.0,
        "owned_unique_urls": 0,
        "citation_share_of_voice": 0.0,
        "serp_citation_rate": 0.0,
        "llm_citation_rate": 0.0,
        "owned_delta": None,
        "top_owned_urls": [],
        "top_competitor_domains": [],
        "insights": [],
    }
    if not resolved_period:
        return empty

    from aeo.markets import reads_base_cache

    if not reads_base_cache():
        empty["period"] = resolved_period
        return empty

    cite_counts = citation_counts_for_period(
        conn,
        grain=resolved_grain,
        period=resolved_period,
        engine=engine,
        cluster=cluster,
    )
    owned_count = int(cite_counts.get("own") or 0)
    universe = int(cite_counts.get("universe") or 0)
    owned_share = (owned_count / universe) if universe else 0.0
    competitor_count = max(universe - owned_count, 0)

    serp_counts = citation_counts_for_period(
        conn,
        grain=resolved_grain,
        period=resolved_period,
        engine="google_aio",
        cluster=cluster,
    )
    llm_counts = {
        "own": max(owned_count - int(serp_counts.get("own") or 0), 0),
        "universe": max(universe - int(serp_counts.get("universe") or 0), 0),
    }
    if engine and engine not in ("", "all"):
        if engine in ("google_aio",):
            llm_counts = {"own": 0, "universe": 0}
        else:
            serp_counts = {"own": 0, "universe": 0}
            llm_counts = {"own": owned_count, "universe": universe}

    period_meta = resolve_display_period(
        conn, grain=resolved_grain, period=resolved_period, prefer_complete=True
    )
    # Top lists: owned = real URLs; competitors = domains (Ronda 5 R8).
    # One SQL grouping feeds both aggregates. Do not pull references_json blobs
    # into Python: a month of those blobs blocks the only API process.
    agg_ownership: Ownership = ownership if ownership in ("own", "competitor") else "all"
    raw_citations = _items_from_groups(
        _citation_group_rows(
            conn,
            week=resolved_period if resolved_grain == "week" else None,
            month=resolved_period if resolved_grain == "month" else None,
            engine=engine,
            cluster=cluster,
        ),
        set(competitor_status_map(conn)),
    )
    url_own_agg = aggregate_citations(
        conn,
        group="url",
        grain=resolved_grain,
        period=resolved_period,
        engine=engine,
        cluster=cluster,
        ownership="own",
        limit=10,
        offset=0,
        raw=raw_citations,
    )
    domain_agg = aggregate_citations(
        conn,
        group="domain",
        grain=resolved_grain,
        period=resolved_period,
        engine=engine,
        cluster=cluster,
        ownership=agg_ownership,
        limit=20,
        offset=0,
        raw=raw_citations,
    )
    top_owned_urls: list[dict[str, Any]] = []
    for row in url_own_agg.get("items") or []:
        url = str(row.get("url") or "")
        if not url or url == "(sin URL)":
            continue
        top_owned_urls.append(
            {
                "domain": row.get("domain"),
                "citations": int(row.get("citations") or 0),
                "share": float(row.get("share") or 0.0),
                "competitor_status": row.get("competitor_status"),
                "source_type": row.get("source_type"),
                "url": url,
                "title": row.get("title"),
                "engines": list(row.get("engines") or []),
                "clusters": list(row.get("clusters") or []),
            }
        )
        if len(top_owned_urls) >= 10:
            break
    top_competitor_domains: list[dict[str, Any]] = []
    for row in domain_agg.get("items") or []:
        if row.get("ownership") == "own":
            continue
        top_competitor_domains.append(
            {
                "domain": row.get("domain"),
                "citations": int(row.get("citations") or 0),
                "share": float(row.get("share") or 0.0),
                "competitor_status": row.get("competitor_status"),
                "source_type": row.get("source_type"),
                "url": row.get("domain"),
                "title": None,
                "engines": [],
                "clusters": [],
            }
        )
    top_competitor_domains = top_competitor_domains[:10]

    # Distinct normalized owned URLs — independent of display top list / domain agg.
    owned_unique_urls = _count_owned_unique_urls(
        conn,
        grain=resolved_grain,
        period=resolved_period,
        engine=engine,
        cluster=cluster,
        raw=raw_citations,
    )

    prev = previous_period(conn, grain=resolved_grain, period=resolved_period)
    owned_delta: float | None = None
    if prev:
        prev_counts = citation_counts_for_period(
            conn,
            grain=resolved_grain,
            period=prev,
            engine=engine,
            cluster=cluster,
        )
        prev_universe = int(prev_counts.get("universe") or 0)
        prev_own = int(prev_counts.get("own") or 0)
        if prev_universe or universe:
            prev_share = (prev_own / prev_universe) if prev_universe else 0.0
            owned_delta = owned_share - prev_share

    insights = _build_insights(
        conn,
        own_items=[],
        comp_items=[],
        top_owned_urls=top_owned_urls,
        top_competitor_domains=top_competitor_domains,
        grain=resolved_grain,
        period=resolved_period,
    )

    # KPI cards follow Solo propias / Solo competidor filters.
    if ownership == "own":
        total_citation_count = owned_count
        competitor_citation_count = 0
        display_owned_share = 1.0 if owned_count else 0.0
        top_competitor_domains = []
    elif ownership == "competitor":
        total_citation_count = competitor_count
        competitor_citation_count = competitor_count
        display_owned_share = 0.0
        top_owned_urls = []
        owned_delta = None
    else:
        total_citation_count = universe
        competitor_citation_count = competitor_count
        display_owned_share = owned_share

    return {
        "grain": resolved_grain,
        "period": resolved_period,
        "previous_period": prev,
        "partial": bool(period_meta.get("partial")),
        "period_closed": bool(period_meta.get("period_closed")),
        "ownership": ownership,
        "owned_citation_count": owned_count if ownership != "competitor" else 0,
        "competitor_citation_count": competitor_citation_count,
        "total_citation_count": total_citation_count,
        "owned_citation_share": display_owned_share,
        "owned_unique_urls": owned_unique_urls if ownership != "competitor" else 0,
        # True universe SoV kept for context even under ownership filters.
        "citation_share_of_voice": owned_share,
        "serp_own": int(serp_counts.get("own") or 0) if ownership != "competitor" else 0,
        "serp_universe": int(serp_counts.get("universe") or 0),
        "llm_own": int(llm_counts.get("own") or 0) if ownership != "competitor" else 0,
        "llm_universe": int(llm_counts.get("universe") or 0),
        "serp_citation_rate": 0.0,
        "llm_citation_rate": 0.0,
        "mention_share_of_voice": 0.0,
        "owned_delta": owned_delta if ownership != "competitor" else None,
        "top_owned_urls": top_owned_urls,
        "top_competitor_domains": top_competitor_domains,
        "insights": insights,
    }



def _build_insights(
    conn: DbConnection,
    *,
    own_items: list[dict[str, Any]],
    comp_items: list[dict[str, Any]],
    top_owned_urls: list[dict[str, Any]],
    top_competitor_domains: list[dict[str, Any]],
    grain: str,
    period: str,
) -> list[dict[str, Any]]:
    insights: list[dict[str, Any]] = []

    if top_owned_urls:
        top = top_owned_urls[0]
        insights.append(
            {
                "type": "winning_piece",
                "title": "Pieza propia más citada",
                "detail": f"{top.get('url')} · {top.get('citations')} citas",
                "metric": top.get("citations"),
                "href": f"/citations?ownership=own&q={quote(str(top.get('url') or ''), safe='')}",
            }
        )

    # Gaps: prompts with tracked rival citation and no own citation
    own_prompts = {str(i.get("prompt_id")) for i in own_items if i.get("prompt_id")}
    rival_by_prompt: dict[str, list[str]] = defaultdict(list)
    for i in comp_items:
        if i.get("competitor_status") != "tracked":
            continue
        pid = str(i.get("prompt_id") or "")
        if not pid or pid in own_prompts:
            continue
        d = str(i.get("domain") or "")
        if d and d not in rival_by_prompt[pid]:
            rival_by_prompt[pid].append(d)

    if rival_by_prompt:
        sample_pid = next(iter(rival_by_prompt))
        rivals = rival_by_prompt[sample_pid]
        insights.append(
            {
                "type": "rival_gap",
                "title": "Sin cita propia; rival presente",
                "detail": (
                    f"{len(rival_by_prompt)} prompts con rival trackeado citado "
                    f"y sin URL de la marca (ej. {sample_pid} → {', '.join(rivals[:2])})"
                ),
                "metric": len(rival_by_prompt),
                "href": f"/detail?prompt_id={sample_pid}",
                "prompt_id": sample_pid,
            }
        )

    for row in top_competitor_domains[:3]:
        if row.get("competitor_status") == "discovered" and int(row.get("citations") or 0) >= 2:
            insights.append(
                {
                    "type": "emerging_domain",
                    "title": "Dominio emergente a valorar",
                    "detail": (
                        f"{row.get('domain')} · {row.get('citations')} citas · status discovered"
                    ),
                    "metric": row.get("citations"),
                    "href": "/competitors",
                    "domain": row.get("domain"),
                }
            )
            break

    # Engine concentration for own citations
    if own_items:
        eng_counts = Counter(str(i.get("engine") or "") for i in own_items)
        top_eng, top_n = eng_counts.most_common(1)[0]
        if top_n / len(own_items) >= 0.7 and len(eng_counts) >= 1:
            insights.append(
                {
                    "type": "engine_skew",
                    "title": "Citas propias concentradas en un motor",
                    "detail": (
                        f"{top_eng}: {top_n}/{len(own_items)} "
                        f"({100 * top_n / len(own_items):.0f}%)"
                    ),
                    "metric": top_n / len(own_items),
                    "href": f"/citations?ownership=own&engine={top_eng}&grain={grain}&period={period}",
                }
            )

    return insights[:6]


def citations_csv(
    conn: DbConnection,
    *,
    grain: str = "week",
    period: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
    ownership: Ownership = "all",
    q: str | None = None,
    domain: str | None = None,
    limit: int = 5000,
) -> str:
    """Return CSV text for the filtered citation set."""
    result = list_citations(
        conn,
        grain=grain,
        period=period,
        engine=engine,
        cluster=cluster,
        ownership=ownership,
        q=q,
        domain=domain,
        limit=max(1, min(limit, 10000)),
        offset=0,
        scan_limit=8000,
    )
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=_CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for item in result.get("items") or []:
        writer.writerow({col: item.get(col) if item.get(col) is not None else "" for col in _CSV_COLUMNS})
    return buf.getvalue()


def aggregate_citations(
    conn: DbConnection,
    *,
    group: str,
    grain: str = "week",
    period: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
    ownership: Ownership = "all",
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
    raw: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Group citations. Domain totals use competitor_sov (same as citation SoV).

    ``raw`` lets callers reuse a single raw-citation scan across several
    aggregations (summary builds 3 aggregates from one scan)."""
    if group not in ("url", "domain"):
        raise ValueError("group must be url or domain")
    if ownership not in ("own", "competitor", "earned", "other", "all"):
        raise ValueError("ownership must be own|competitor|earned|other|all")
    resolved_grain, resolved_period = resolve_citations_period(
        conn, grain=grain, period=period
    )
    from aeo.canonical import resolve_display_period
    from aeo.source_types import classify_source

    period_meta = resolve_display_period(
        conn, grain=resolved_grain, period=resolved_period, prefer_complete=True
    )
    from aeo.markets import reads_base_cache

    cite_counts = (
        citation_counts_for_period(
            conn,
            grain=resolved_grain,
            period=resolved_period,
            engine=engine,
            cluster=cluster,
        )
        if resolved_period and reads_base_cache()
        else {"own": 0, "universe": 0}
    )
    universe = int(cite_counts.get("universe") or 0)
    status_map = competitor_status_map(conn)
    rivals = set(status_map)

    if group == "domain" and resolved_period and not q and reads_base_cache():
        cite_view = (
            "competitor_sov_weekly" if resolved_grain == "week" else "competitor_sov_monthly"
        )
        period_col = "week" if resolved_grain == "week" else "month"
        filters = [f"{period_col} = ?"]
        params: list[Any] = [resolved_period]
        if engine and engine not in ("", "all"):
            from aeo.llm_responses import normalize_llm_engine

            aliases = {engine, normalize_llm_engine(engine)}
            if "chatgpt" in aliases or "chat_gpt" in aliases:
                aliases.update({"chatgpt", "chat_gpt"})
            marks = ", ".join("?" for _ in aliases)
            filters.append(f"engine IN ({marks})")
            params.extend(sorted(aliases))
        if cluster:
            filters.append("cluster = ?")
            params.append(cluster)
        rows = fetch_all(
            conn,
            f"""
            SELECT domain, SUM(citations) AS citations
            FROM {cite_view}
            WHERE {" AND ".join(filters)}
            GROUP BY domain
            ORDER BY SUM(citations) DESC
            """,
            tuple(params),
        )
        # Distinct URLs per domain. Grouped in SQL so the client never
        # downloads the references_json / sources_json blobs.
        week_f = resolved_period if resolved_grain == "week" else None
        month_f = resolved_period if resolved_grain == "month" else None
        if raw is None:
            raw = _items_from_groups(
                _citation_group_rows(
                    conn,
                    week=week_f,
                    month=month_f,
                    engine=engine,
                    cluster=cluster,
                ),
                rivals,
            )
        url_sets: dict[str, set[str]] = {}
        no_url_by_domain: dict[str, int] = {}
        for item in raw:
            dom = str(item.get("domain") or "").strip()
            if not dom:
                continue
            url_key = _normalize_citation_url(
                str(item.get("url") or ""), dom
            )
            if url_key and "://" in url_key:
                url_sets.setdefault(dom, set()).add(url_key)
            elif not str(item.get("url") or "").strip():
                no_url_by_domain[dom] = no_url_by_domain.get(dom, 0) + _citation_weight(item)

        grouped: list[dict[str, Any]] = []
        for row in rows:
            domain = str(row.get("domain") or "")
            if not domain:
                continue
            own = _citation_ownership(domain, "", competitors=rivals)
            if ownership != "all" and own != ownership:
                continue
            citations = int(row.get("citations") or 0)
            source_type = classify_source(domain, competitors=rivals)
            grouped.append(
                {
                    "key": f"{own}|{domain}",
                    "domain": domain,
                    "ownership": own,
                    "source_type": source_type,
                    "citations": citations,
                    "urls": len(url_sets.get(domain) or ()),
                    "share": (citations / universe) if universe else 0.0,
                    "competitor_status": status_map.get(domain),
                }
            )
        # Synthetic row for owned citations without a usable URL (domain-only).
        owned_no_url = sum(
            n
            for d, n in no_url_by_domain.items()
            if _citation_ownership(d, "", competitors=rivals) == "own"
        )
        if owned_no_url and ownership in ("all", "own"):
            grouped.append(
                {
                    "key": "own|sin-url",
                    "domain": "(sin URL)",
                    "ownership": "own",
                    "source_type": "propio",
                    "citations": owned_no_url,
                    "urls": 0,
                    "share": (owned_no_url / universe) if universe else 0.0,
                    "competitor_status": None,
                    "note": "Citas propias mapeadas por dominio sin URL utilizable",
                }
            )
        grouped.sort(
            key=lambda item: (
                -int(item.get("citations") or 0),
                str(item.get("domain") or ""),
            )
        )
        total_citations = (
            universe
            if ownership == "all"
            else sum(int(g["citations"]) for g in grouped)
        )
        if ownership != "all":
            for g in grouped:
                g["share"] = (
                    (int(g["citations"]) / total_citations) if total_citations else 0.0
                )
        if ownership == "all":
            total_urls = sum(len(s) for s in url_sets.values())
        else:
            total_urls = sum(
                int(g.get("urls") or 0)
                for g in grouped
                if g.get("domain") != "(sin URL)"
            )
        page = grouped[max(0, offset) : max(0, offset) + max(1, limit)]
        return {
            "group": group,
            "grain": resolved_grain,
            "period": resolved_period,
            "partial": bool(period_meta.get("partial")),
            "engine": engine,
            "items": page,
            "total_groups": len(grouped),
            "total_citations": total_citations,
            "total_urls": total_urls,
            "owned_citation_count": int(cite_counts.get("own") or 0),
            "owned_without_url": owned_no_url,
            "universe": universe,
            "limit": limit,
            "offset": offset,
            "scope": "serp+llm",
        }

    week_f = resolved_period if resolved_grain == "week" else None
    month_f = resolved_period if resolved_grain == "month" else None
    if raw is None and not q:
        raw = _items_from_groups(
            _citation_group_rows(
                conn,
                week=week_f,
                month=month_f,
                engine=engine,
                cluster=cluster,
            ),
            rivals,
        )
    elif raw is None:
        raw = _collect_raw_citations(
            conn,
            week=week_f,
            month=month_f,
            engine=engine,
            cluster=cluster,
            q=q,
            scan_limit=50000,
        )
    rows = raw
    if ownership != "all":
        rows = [r for r in rows if r.get("ownership") == ownership]
    if q:
        rows = [r for r in rows if _matches_q(r, q)]
    total_citations = sum(_citation_weight(row) for row in rows)
    by_url: dict[str, dict[str, Any]] = {}
    by_domain: dict[str, dict[str, Any]] = {}
    url_sets: dict[str, set[str]] = {}
    for row in rows:
        url = str(row.get("url") or row.get("domain") or "").strip()
        domain = str(row.get("domain") or "").strip()
        own = str(row.get("ownership") or "other")
        source_type = classify_source(domain, url, competitors=rivals)
        url_key = f"{own}|{url}"
        dom_key = f"{own}|{domain}"
        bucket = by_url.get(url_key)
        if bucket is None:
            bucket = {
                "key": url_key,
                "url": url,
                "domain": domain,
                "ownership": own,
                "source_type": source_type,
                "citations": 0,
                "engines": [],
                "last_date": "",
            }
            by_url[url_key] = bucket
        weight = _citation_weight(row)
        bucket["citations"] += weight
        if row.get("title") and not bucket.get("title"):
            bucket["title"] = row.get("title")
        eng = str(row.get("engine") or "")
        if eng and eng not in bucket["engines"]:
            bucket["engines"].append(eng)
        stamp = str(row.get("snapshot_date") or "")
        if stamp > bucket["last_date"]:
            bucket["last_date"] = stamp
        dom = by_domain.get(dom_key)
        if dom is None:
            dom = {
                "key": dom_key,
                "domain": domain,
                "ownership": own,
                "source_type": source_type,
                "citations": 0,
                "urls": 0,
                "competitor_status": status_map.get(normalize_domain(domain) or domain),
            }
            by_domain[dom_key] = dom
            url_sets[dom_key] = set()
        dom["citations"] += weight
        if url:
            url_sets[dom_key].add(url)
    share_denom = (
        universe if (not q and ownership == "all" and universe) else total_citations
    )
    for key, dom in by_domain.items():
        dom["urls"] = len(url_sets.get(key) or ())
        dom["share"] = (dom["citations"] / share_denom) if share_denom else 0.0
    grouped = list(by_url.values()) if group == "url" else list(by_domain.values())

    # Align URL-path own totals with canonical SoV (domain path = 262 on W41).
    # Raw scan can miss domain-only appearances → synthetic "(sin URL)" fills the gap.
    owned_canonical = int(cite_counts.get("own") or 0)
    owned_without_url = 0
    if group == "url" and ownership == "own" and not q and owned_canonical:
        url_sum = sum(int(g.get("citations") or 0) for g in grouped)
        gap = owned_canonical - url_sum
        if gap > 0:
            owned_without_url = gap
            grouped.append(
                {
                    "key": "own|sin-url",
                    "url": "(sin URL)",
                    "domain": owned_domain(),
                    "ownership": "own",
                    "source_type": "propio",
                    "citations": gap,
                    "engines": [],
                    "last_date": "",
                    "note": "Citas propias en SoV sin URL utilizable en el detalle",
                }
            )
            total_citations = owned_canonical

    grouped.sort(
        key=lambda item: (
            -int(item.get("citations") or 0),
            str(item.get("url") or item.get("domain") or ""),
        )
    )
    page = grouped[max(0, offset) : max(0, offset) + max(1, limit)]
    if not q and ownership == "all":
        out_total_citations = universe
    elif group == "url" and ownership == "own" and not q and owned_canonical:
        out_total_citations = owned_canonical
    else:
        out_total_citations = total_citations

    total_groups = len(grouped)
    return {
        "group": group,
        "grain": resolved_grain,
        "period": resolved_period,
        "partial": bool(period_meta.get("partial")),
        "engine": engine,
        "items": page,
        "total_groups": total_groups,
        "total": total_groups,  # paginator alias (Ronda 5 R8)
        "total_citations": out_total_citations,
        "total_urls": len(by_url),
        "owned_citation_count": owned_canonical,
        "owned_without_url": owned_without_url,
        "universe": universe,
        "limit": limit,
        "offset": offset,
        "scope": "serp+llm",
    }
