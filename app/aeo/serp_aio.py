from __future__ import annotations

import logging
from datetime import date
from typing import Any

from aeo.disambiguation import classify, extract_domains_from_sources, normalize_domain
from aeo.url_resolve import normalize_citation
from aeo.settings import brand_anchors, cluster_terms, load_prompts_config

logger = logging.getLogger(__name__)

ORGANIC_FEATURE_TYPES = frozenset({"organic", "featured_snippet", "people_also_ask", "ai_overview"})

# AIO present but DataForSEO has not returned body/refs yet — never treat as "not cited".
AIO_STATUS_OK = "ok"
AIO_STATUS_ASYNC_PENDING = "async_pending"
AIO_STATUS_EMPTY = "empty"


def _aio_has_readable_content(item: dict[str, Any], text: str, references: list[dict[str, Any]]) -> bool:
    if (text or "").strip():
        return True
    if references:
        return True
    for sub in item.get("items") or []:
        if not isinstance(sub, dict):
            continue
        if (sub.get("markdown") or sub.get("text") or "").strip():
            return True
        if sub.get("references"):
            return True
    return False


def build_serp_task(prompt: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Build DataForSEO SERP task. Returns (task, geo_applied).

    Spain keeps the YAML locale and geo_applied only when the prompt has a country.
    Another market starts from its own location and language.
    """
    from aeo.cohort import apply_serp_geo
    from aeo.db import db_session
    from aeo.markets import BASE_MARKET_ID, locale_for_prompt

    cfg = load_prompts_config()
    with db_session() as conn:
        locale = locale_for_prompt(conn, prompt, cfg.get("locale") or {})
    task = {
        "keyword": prompt["text"],
        "location_name": locale.get("location_name", "Spain"),
        "language_code": locale.get("language_code", "es"),
        "device": "desktop",
        "os": "windows",
        "depth": 20,
        "load_async_ai_overview": True,
        "tag": f"cluster:{prompt['cluster']}|prompt:{prompt['prompt_id']}",
    }
    geo_applied = apply_serp_geo(task, prompt)
    if str(locale.get("market_id") or BASE_MARKET_ID) != BASE_MARKET_ID and not geo_applied:
        geo_applied = True
    return task, geo_applied


def parse_serp_response(
    api_response: dict[str, Any],
    *,
    run_id: str,
    prompt: dict[str, Any],
    snapshot_date: str | None = None,
    geo_applied: bool = False,
) -> dict[str, Any]:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort, normalize_country

    snapshot = snapshot_date or date.today().isoformat()
    anchors = brand_anchors()
    terms = cluster_terms(prompt["cluster"])
    vol = prompt.get("ai_search_volume")
    cohort = normalize_cohort(prompt.get("cohort") or DEFAULT_COHORT)
    country = normalize_country(prompt.get("country")) if prompt.get("country") else None
    geo_flag = bool(geo_applied)

    aio_present = 0
    aio_rank: int | None = None
    aio_text = ""
    references: list[dict[str, Any]] = []
    aio_content_status = AIO_STATUS_EMPTY
    aio_item: dict[str, Any] | None = None
    organic_rows: list[dict[str, Any]] = []
    seen_organic: set[tuple[str, int | None]] = set()

    for task in api_response.get("tasks") or []:
        for result in task.get("result") or []:
            for item in result.get("items") or []:
                item_type = item.get("type")
                if item_type == "ai_overview":
                    aio_present = 1
                    aio_rank = item.get("rank_absolute")
                    aio_text = item.get("markdown") or item.get("text") or ""
                    references.extend(_extract_references(item))
                    aio_item = item

                # rank_absolute is part of the serp_organic PK (NOT NULL in
                # Postgres); items without it would abort the whole upsert.
                if item_type in ORGANIC_FEATURE_TYPES and item.get("rank_absolute") is not None:
                    for dom in _iter_item_domains(item):
                        key = (dom["domain"], item.get("rank_absolute"))
                        if key in seen_organic:
                            continue
                        seen_organic.add(key)
                        organic_rows.append(
                            {
                                "run_id": run_id,
                                "prompt_id": prompt["prompt_id"],
                                "cluster": prompt["cluster"],
                                "keyword": prompt["text"],
                                "snapshot_date": snapshot,
                                "domain": dom["domain"],
                                "url": dom.get("url"),
                                "rank_absolute": item.get("rank_absolute"),
                                "rank_group": item.get("rank_group"),
                                "serp_feature": item_type,
                                "ai_search_volume": vol,
                                "cohort": cohort,
                                "country": country,
                                "geo_applied": geo_flag,
                            }
                        )

    if aio_present and aio_item is not None:
        async_flag = bool(aio_item.get("asynchronous_ai_overview"))
        has_content = _aio_has_readable_content(aio_item, aio_text, references)
        if async_flag and not has_content:
            # Unknown citation state — must not become presence=0 / -100pp.
            return {
                "run_id": run_id,
                "prompt_id": prompt["prompt_id"],
                "cluster": prompt["cluster"],
                "keyword": prompt["text"],
                "snapshot_date": snapshot,
                "aio_present": aio_present,
                "aio_rank_absolute": aio_rank,
                "aio_text": aio_text,
                "references": [],
                "brand_cited": None,
                "competitors": [],
                "mention_signal": "aio_async_unknown",
                "brand_mentioned": None,
                "aio_content_status": AIO_STATUS_ASYNC_PENDING,
                "organic_rows": organic_rows,
                "cohort": cohort,
                "country": country,
                "geo_applied": geo_flag,
            }
        aio_content_status = AIO_STATUS_OK if has_content else AIO_STATUS_EMPTY

    if aio_present == 0:
        aio_content_status = AIO_STATUS_EMPTY

    mentioned, cited, signal = classify(aio_text, references, terms, anchors)
    competitors = extract_domains_from_sources(references)

    return {
        "run_id": run_id,
        "prompt_id": prompt["prompt_id"],
        "cluster": prompt["cluster"],
        "keyword": prompt["text"],
        "snapshot_date": snapshot,
        "aio_present": aio_present,
        "aio_rank_absolute": aio_rank,
        "aio_text": aio_text,
        "references": references,
        "brand_cited": 1 if cited else 0,
        "competitors": competitors,
        "mention_signal": signal,
        "brand_mentioned": 1 if mentioned else 0,
        "aio_content_status": aio_content_status,
        "organic_rows": organic_rows,
        "cohort": cohort,
        "country": country,
        "geo_applied": geo_flag,
    }


def _iter_item_domains(item: dict[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    item_type = item.get("type")

    if item_type == "organic":
        url = item.get("url") or ""
        domain = normalize_domain(item.get("domain") or url)
        if domain:
            out.append({"domain": domain, "url": url})
        return out

    url = item.get("url") or item.get("link") or ""
    domain = normalize_domain(item.get("domain") or url)
    if domain:
        out.append({"domain": domain, "url": url})

    for sub in item.get("items") or []:
        sub_url = sub.get("url") or sub.get("link") or ""
        sub_domain = normalize_domain(sub.get("domain") or sub_url)
        if sub_domain:
            out.append({"domain": sub_domain, "url": sub_url})

    for ref in item.get("references") or []:
        ref_url = ref.get("url") or ref.get("source") or ""
        ref_domain = normalize_domain(ref.get("domain") or ref_url)
        if ref_domain:
            out.append({"domain": ref_domain, "url": ref_url})

    return out


def _extract_references(item: dict[str, Any]) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    raw_refs = item.get("references") or []
    for ref in raw_refs:
        normalized = _normalize_ref(ref)
        if normalized:
            refs.append(normalized)

    for sub in item.get("items") or []:
        if sub.get("type") == "ai_overview_element":
            for ref in sub.get("references") or []:
                normalized = _normalize_ref(ref)
                if normalized:
                    refs.append(normalized)
    return refs


def _normalize_ref(ref: dict[str, Any]) -> dict[str, Any] | None:
    return normalize_citation(ref, url_keys=("url", "source", "link"))


def parse_serp_landscape(api_response: dict[str, Any], *, keyword: str) -> dict[str, Any]:
    """Extract organic/paid/PAA/related_searches/AIO signals for research preview."""
    paid: list[dict[str, Any]] = []
    organic: list[dict[str, Any]] = []
    paa: list[str] = []
    related_searches: list[str] = []
    aio_present = False
    aio_citations: list[dict[str, Any]] = []
    seen_paid: set[str] = set()
    seen_organic: set[str] = set()

    for task in api_response.get("tasks") or []:
        for result in task.get("result") or []:
            for item in result.get("items") or []:
                item_type = item.get("type")
                if item_type == "paid":
                    domain = normalize_domain(item.get("domain") or item.get("url") or "")
                    title = (item.get("title") or "").strip()
                    desc = (item.get("description") or "").strip()
                    key = domain or title
                    if key and key not in seen_paid:
                        seen_paid.add(key)
                        paid.append(
                            {
                                "domain": domain,
                                "title": title,
                                "description": desc,
                                "url": item.get("url") or "",
                                "rank_absolute": item.get("rank_absolute"),
                            }
                        )
                elif item_type == "organic":
                    domain = normalize_domain(item.get("domain") or item.get("url") or "")
                    if domain and domain not in seen_organic:
                        seen_organic.add(domain)
                        organic.append(
                            {
                                "domain": domain,
                                "title": (item.get("title") or "").strip(),
                                "url": item.get("url") or "",
                                "rank_absolute": item.get("rank_absolute"),
                            }
                        )
                elif item_type == "people_also_ask":
                    for sub in item.get("items") or []:
                        q = (sub.get("title") or sub.get("question") or "").strip()
                        if q and q not in paa:
                            paa.append(q)
                elif item_type == "related_searches":
                    for sub in item.get("items") or []:
                        q = (sub.get("title") or sub.get("query") or "").strip()
                        if q and q not in related_searches:
                            related_searches.append(q)
                elif item_type == "ai_overview":
                    aio_present = True
                    for ref in _extract_references(item):
                        dom = ref.get("domain") or ""
                        if dom and not any(c.get("domain") == dom for c in aio_citations):
                            aio_citations.append(
                                {
                                    "domain": dom,
                                    "url": ref.get("url") or "",
                                    "title": ref.get("title") or "",
                                }
                            )

    competitor_domains: list[str] = []
    seen_comp: set[str] = set()
    for row in paid + organic + aio_citations:
        d = row.get("domain") or ""
        if d and d not in seen_comp:
            seen_comp.add(d)
            competitor_domains.append(d)

    return {
        "keyword": keyword,
        "paid": paid,
        "organic": organic[:20],
        "paa": paa[:15],
        "related_searches": related_searches[:15],
        "aio_present": aio_present,
        "aio_citations": aio_citations[:20],
        "competitor_domains": competitor_domains[:40],
    }


def build_research_serp_task(keyword: str) -> dict[str, Any]:
    """SERP task for research landscape (seed keyword, not a prompt)."""
    cfg = load_prompts_config()
    locale = cfg.get("locale") or {}
    return {
        "keyword": keyword,
        "location_name": locale.get("location_name", "Spain"),
        "language_code": locale.get("language_code", "es"),
        "device": "desktop",
        "os": "windows",
        "depth": 20,
        "load_async_ai_overview": True,
        "tag": f"research:{keyword[:80]}",
    }
