from __future__ import annotations

import logging
from typing import Any

from aeo.competitors import is_denied
from aeo.db import DbConnection, fetch_all
from aeo.dfs_client import (
    BudgetExceededError,
    DataForSEOClient,
    estimate_serp_cost_usd,
)
from aeo.disambiguation import owned_domain, extract_domains_from_sources, normalize_domain
from aeo.serp_aio import build_serp_task, parse_serp_response
from aeo.settings import get_settings, load_denylist
from aeo.sql_dialect import parse_json_field

logger = logging.getLogger(__name__)

MAX_EXTERNAL_KEYWORDS = 3


def estimate_discover_cost(*, include_external: bool, n_keywords: int = MAX_EXTERNAL_KEYWORDS) -> dict[str, Any]:
    n = min(max(n_keywords, 0), MAX_EXTERNAL_KEYWORDS) if include_external else 0
    cost = estimate_serp_cost_usd(n) if n else 0.0
    return {
        "include_external": include_external,
        "n_keywords": n,
        "estimated_cost_usd": round(cost, 4),
        "serp_unit_cost": get_settings().serp_unit_cost,
    }


def check_competitor_discover_budget(n_keywords: int) -> float:
    cost = estimate_serp_cost_usd(n_keywords)
    settings = get_settings()
    if cost > settings.weekly_budget_usd:
        raise BudgetExceededError(
            f"Estimated discover cost ${cost:.2f} exceeds weekly budget ${settings.weekly_budget_usd:.2f}"
        )
    from aeo.db import db_session, monthly_spend_usd

    with db_session() as conn:
        spent = monthly_spend_usd(conn)
    if spent + cost > settings.monthly_budget_usd_effective:
        raise BudgetExceededError(
            f"Competitor discover: estimated ${cost:.2f} plus ${spent:.2f} spent this month "
            f"exceeds monthly budget ${settings.monthly_budget_usd_effective:.2f}"
        )
    return cost


def _accumulate(
    bag: dict[str, dict[str, Any]],
    domain: str,
    *,
    source: str,
    cluster: str | None,
    denylist: set[str],
) -> None:
    d = normalize_domain(domain)
    if not d or d == owned_domain() or is_denied(d, denylist):
        return
    if d not in bag:
        bag[d] = {
            "domain": d,
            "citations": 0,
            "sources": set(),
            "clusters": set(),
        }
    bag[d]["citations"] += 1
    bag[d]["sources"].add(source)
    if cluster:
        bag[d]["clusters"].add(cluster)


def scan_internal(
    conn: DbConnection,
    *,
    cluster: str | None = None,
    seed_keyword: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Aggregate cited domains from historical SERP/LLM data."""
    denylist = load_denylist()
    bag: dict[str, dict[str, Any]] = {}
    seed = (seed_keyword or "").strip().lower()

    prompt_ids: set[str] | None = None
    if seed:
        prompt_ids = set()
        for row in fetch_all(
            conn,
            "SELECT prompt_id, text FROM prompts WHERE LOWER(text) LIKE ?",
            (f"%{seed}%",),
        ):
            prompt_ids.add(row["prompt_id"])
        if not prompt_ids:
            return []

    serp_q = "SELECT prompt_id, cluster, competitors_json, references_json FROM serp_aio WHERE 1=1"
    serp_params: list[Any] = []
    if cluster:
        serp_q += " AND cluster = ?"
        serp_params.append(cluster)
    for row in fetch_all(conn, serp_q, tuple(serp_params)):
        if prompt_ids is not None and row["prompt_id"] not in prompt_ids:
            continue
        for domain in _domains_from_json(row.get("competitors_json")):
            _accumulate(bag, domain, source="internal_aio", cluster=row.get("cluster"), denylist=denylist)
        for domain in _domains_from_json(row.get("references_json")):
            _accumulate(bag, domain, source="internal_aio", cluster=row.get("cluster"), denylist=denylist)

    llm_q = "SELECT prompt_id, cluster, competitors_json, sources_json FROM llm_responses WHERE 1=1"
    llm_params: list[Any] = []
    if cluster:
        llm_q += " AND cluster = ?"
        llm_params.append(cluster)
    for row in fetch_all(conn, llm_q, tuple(llm_params)):
        if prompt_ids is not None and row["prompt_id"] not in prompt_ids:
            continue
        for domain in _domains_from_json(row.get("competitors_json")):
            _accumulate(bag, domain, source="internal_llm", cluster=row.get("cluster"), denylist=denylist)
        for domain in _domains_from_json(row.get("sources_json")):
            _accumulate(bag, domain, source="internal_llm", cluster=row.get("cluster"), denylist=denylist)

    return _finalize_bag(bag, limit)


def _domains_from_json(raw: Any) -> list[str]:
    items = parse_json_field(raw)
    if not isinstance(items, list):
        return []
    out: list[str] = []
    for item in items:
        if isinstance(item, str):
            d = normalize_domain(item)
        elif isinstance(item, dict):
            d = normalize_domain(item.get("domain") or item.get("url") or "")
        else:
            continue
        if d:
            out.append(d)
    return out


def _finalize_bag(bag: dict[str, dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    rows = sorted(bag.values(), key=lambda r: (-r["citations"], r["domain"]))
    out: list[dict[str, Any]] = []
    for row in rows[:limit]:
        out.append(
            {
                "domain": row["domain"],
                "citations": row["citations"],
                "sources": sorted(row["sources"]),
                "clusters": sorted(row["clusters"]),
            }
        )
    return out


def _pick_keywords(
    conn: DbConnection,
    *,
    cluster: str | None,
    seed_keyword: str | None,
    n: int = MAX_EXTERNAL_KEYWORDS,
) -> list[dict[str, Any]]:
    """Return up to n prompt-like dicts for SERP sampling."""
    seed = (seed_keyword or "").strip()
    prompts: list[dict[str, Any]] = []

    if seed:
        prompts.append(
            {
                "prompt_id": "discover_seed",
                "cluster": cluster or "unclustered",
                "text": seed,
                "ai_search_volume": None,
            }
        )

    q = """
        SELECT prompt_id, cluster, text, ai_search_volume
        FROM prompts
        WHERE status = 'active'
    """
    params: list[Any] = []
    if cluster:
        q += " AND cluster = ?"
        params.append(cluster)
    q += " ORDER BY COALESCE(ai_search_volume, 0) DESC, prompt_id LIMIT ?"
    params.append(n * 2)

    for row in fetch_all(conn, q, tuple(params)):
        if seed and row["text"].strip().lower() == seed.lower():
            continue
        prompts.append(
            {
                "prompt_id": row["prompt_id"],
                "cluster": row["cluster"] or cluster or "unclustered",
                "text": row["text"],
                "ai_search_volume": row.get("ai_search_volume"),
            }
        )
        if len(prompts) >= n:
            break

    return prompts[:n]


async def scan_external(
    conn: DbConnection,
    *,
    cluster: str | None = None,
    seed_keyword: str | None = None,
    limit: int = 30,
) -> tuple[list[dict[str, Any]], float]:
    """SERP sample via DataForSEO; returns (candidates, cost_usd)."""
    keywords = _pick_keywords(conn, cluster=cluster, seed_keyword=seed_keyword)
    if not keywords:
        return [], 0.0

    check_competitor_discover_budget(len(keywords))
    client = DataForSEOClient()
    denylist = load_denylist()
    bag: dict[str, dict[str, Any]] = {}
    cost_usd = 0.0

    for prompt in keywords:
        task, _geo = build_serp_task(prompt)
        try:
            resp = await client.serp_organic_advanced([task])
            cost_usd += float(resp.get("cost") or 0)
            parsed = parse_serp_response(resp, run_id="discover", prompt=prompt)
            for domain in parsed.get("competitors") or []:
                _accumulate(
                    bag,
                    domain,
                    source="external_aio",
                    cluster=prompt.get("cluster"),
                    denylist=denylist,
                )
            for org in parsed.get("organic_rows") or []:
                _accumulate(
                    bag,
                    org.get("domain") or "",
                    source="external_organic",
                    cluster=prompt.get("cluster"),
                    denylist=denylist,
                )
            # Also pull domains from raw references
            refs = [{"domain": r.get("domain"), "url": r.get("url")} for r in (parsed.get("references") or [])]
            for domain in extract_domains_from_sources(refs):
                _accumulate(
                    bag,
                    domain,
                    source="external_aio",
                    cluster=prompt.get("cluster"),
                    denylist=denylist,
                )
        except Exception as exc:
            logger.warning("External competitor discover failed for %s: %s", prompt.get("text"), exc)

    return _finalize_bag(bag, limit), cost_usd


async def discover_competitors(
    conn: DbConnection,
    *,
    cluster: str | None = None,
    seed_keyword: str | None = None,
    include_external: bool = False,
    limit: int = 30,
) -> dict[str, Any]:
    """Hybrid discover: internal scan + optional external SERP. Preview only (no persist)."""
    if not cluster and not (seed_keyword or "").strip():
        raise ValueError("Provide cluster and/or seed_keyword")

    limit = max(1, min(limit, 100))
    internal = scan_internal(conn, cluster=cluster, seed_keyword=seed_keyword, limit=limit * 2)
    external: list[dict[str, Any]] = []
    cost_usd = 0.0

    if include_external:
        external, cost_usd = await scan_external(
            conn,
            cluster=cluster,
            seed_keyword=seed_keyword,
            limit=limit * 2,
        )

    # Merge by domain, preferring higher citations and unioning sources/clusters
    bag: dict[str, dict[str, Any]] = {}
    for row in internal + external:
        d = row["domain"]
        if d not in bag:
            bag[d] = {
                "domain": d,
                "citations": 0,
                "sources": set(),
                "clusters": set(),
            }
        bag[d]["citations"] += int(row.get("citations") or 0)
        bag[d]["sources"].update(row.get("sources") or [])
        bag[d]["clusters"].update(row.get("clusters") or [])

    candidates = _finalize_bag(bag, limit)
    return {
        "candidates": candidates,
        "cost_usd": round(cost_usd, 4),
        "include_external": include_external,
        "cluster": cluster,
        "seed_keyword": seed_keyword,
    }
