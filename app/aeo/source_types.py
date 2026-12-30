"""Classify cited domains into source types and roll up share."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from aeo.db import DbConnection, fetch_all
from aeo.disambiguation import is_owned_domain, normalize_domain

SOURCE_TYPES = (
    "propio",
    "reddit",
    "youtube",
    "foro_ugc",
    "directorio_review",
    "medio",
    "blog",
    "competidor",
    "otro",
)

_EXACT = {
    "reddit.com": "reddit",
    "youtube.com": "youtube",
    "youtu.be": "youtube",
    "quora.com": "foro_ugc",
    "stackoverflow.com": "foro_ugc",
    "medium.com": "blog",
    "g2.com": "directorio_review",
    "capterra.com": "directorio_review",
    "trustpilot.com": "directorio_review",
    "clutch.co": "directorio_review",
    "elpais.com": "medio",
    "elmundo.es": "medio",
    "expansion.com": "medio",
    "abc.es": "medio",
    "forbes.com": "medio",
}


def classify_source(
    domain: str,
    url: str = "",
    *,
    competitors: set[str] | None = None,
) -> str:
    """A rival is only a domain on the competitor list. YouTube and review hosts are not."""
    host = normalize_domain(domain) or normalize_domain(url)
    if not host:
        return "otro"
    if is_owned_domain(host) or is_owned_domain(url):
        return "propio"
    if host in _EXACT or any(host.endswith(f".{k}") for k in _EXACT):
        for key, label in _EXACT.items():
            if host == key or host.endswith(f".{key}"):
                return label
    path = urlparse(url if "://" in url else f"https://{url}").path.lower()
    if "/blog" in path or host.startswith("blog."):
        return "blog"
    rivals = competitors or set()
    if host in rivals or any(host == rival or host.endswith(f".{rival}") for rival in rivals):
        return "competidor"
    return "otro"


def source_type_summary(
    conn: DbConnection,
    *,
    grain: str = "week",
    period: str | None = None,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Share of citation domains by source type for one week or month.

    Denominator is the canonical citation universe (same as citation_counts_for_period),
    so «propio» matches own/universe SoV.
    """
    from aeo.db import fetch_one
    from aeo.markets import reads_base_cache

    if not reads_base_cache():
        return []

    from aeo.canonical import resolve_display_period
    from aeo.sov import citation_counts_for_period

    cite_view = "competitor_sov_monthly" if grain == "month" else "competitor_sov_weekly"
    period_col = "month" if grain == "month" else "week"
    resolved = resolve_display_period(conn, grain=grain, period=period, prefer_complete=True)
    period = str(resolved.get("period") or "")
    if not period:
        row = fetch_one(conn, f"SELECT MAX({period_col}) AS period FROM {cite_view}")
        period = str((row or {}).get("period") or "")
    if not period:
        return []
    counts = citation_counts_for_period(conn, grain=grain, period=period)
    universe = int(counts.get("universe") or 0)
    rows = fetch_all(
        conn,
        f"""
        SELECT domain, SUM(citations) AS citations
        FROM {cite_view}
        WHERE {period_col} = ?
        GROUP BY domain
        ORDER BY SUM(citations) DESC
        """,
        (period,),
    )
    from aeo.markets import BASE_MARKET_ID, current_market

    rival_rows = fetch_all(
        conn,
        "SELECT domain FROM competitors WHERE COALESCE(market_id, ?) = ?",
        (BASE_MARKET_ID, current_market()),
    )
    rivals = {str(r["domain"]) for r in rival_rows if r.get("domain")}
    totals: dict[str, int] = {name: 0 for name in SOURCE_TYPES}
    for row in rows:
        kind = classify_source(str(row.get("domain") or ""), competitors=rivals)
        totals[kind] = totals.get(kind, 0) + int(row.get("citations") or 0)
    grand = universe if universe > 0 else (sum(totals.values()) or 1)
    ranked = sorted(totals.items(), key=lambda item: -item[1])
    out = [
        {"type": name, "citations": n, "share": round(n / grand, 4), "period": period, "grain": grain}
        for name, n in ranked
        if n
    ]
    return out[: max(1, limit)] if limit else out


def cited_social(
    conn: DbConnection,
    *,
    limit: int = 40,
    grain: str = "week",
    period: str | None = None,
) -> dict[str, Any]:
    """Reddit threads and YouTube videos cited in LLM/SERP citations.

    Parses sources_json / references via list_citations (llm_responses has no
    url/domain/week columns). Filters to reddit + youtube source types.
    """
    from aeo.citations import list_citations

    result = list_citations(
        conn,
        grain=grain,
        period=period,
        ownership="all",
        limit=max(limit * 20, 500),
        offset=0,
        scan_limit=20000,
    )
    items = result.get("items") or []

    reddit: list[dict[str, Any]] = []
    youtube: list[dict[str, Any]] = []
    seen_reddit: set[str] = set()
    seen_youtube: set[str] = set()

    for item in items:
        url = str(item.get("url") or "")
        domain = str(item.get("domain") or "")
        kind = classify_source(domain, url)
        if kind not in ("reddit", "youtube"):
            continue
        row_out = {
            "url": url,
            "domain": domain,
            "prompt_id": item.get("prompt_id"),
            "engine": item.get("engine"),
            "brand_present": item.get("ownership") == "own"
            or is_owned_domain(domain),
        }
        if kind == "reddit" and len(reddit) < limit and url not in seen_reddit:
            reddit.append(row_out)
            seen_reddit.add(url)
        elif kind == "youtube" and len(youtube) < limit and url not in seen_youtube:
            youtube.append(row_out)
            seen_youtube.add(url)
        if len(reddit) >= limit and len(youtube) >= limit:
            break

    return {
        "reddit": reddit,
        "youtube": youtube,
        "grain": result.get("grain") or grain,
        "period": result.get("period") or period,
    }
