"""Rewrite stored citation domains that are Gemini/Google redirectors to final publishers.

Usage:
  python -m aeo.repair_citation_domains --dry-run
  python -m aeo.repair_citation_domains --apply
"""

from __future__ import annotations

import argparse
import json
import logging
from typing import Any

import httpx

from aeo.competitors import update_competitor_status, upsert_discovered_domains
from aeo.db import db_session, execute, fetch_all, init_db, utc_now
from aeo.disambiguation import extract_domains_from_sources, normalize_domain
from aeo.sql_dialect import json_db_value, parse_json_field
from aeo.url_resolve import (
    DEFAULT_HEADERS,
    clear_resolve_cache,
    is_redirector_host,
    needs_redirect_resolution,
    normalize_citation,
)

logger = logging.getLogger(__name__)


def _citation_needs_repair(item: Any) -> bool:
    if isinstance(item, str):
        return needs_redirect_resolution(item, item) or is_redirector_host(item)
    if not isinstance(item, dict):
        return False
    url = str(item.get("url") or item.get("source") or item.get("link") or "")
    domain = str(item.get("domain") or "")
    return needs_redirect_resolution(url, domain) or is_redirector_host(domain)


def _repair_citation_list(
    items: list[Any],
    *,
    client: httpx.Client | None = None,
) -> tuple[list[dict[str, Any]], int, int, list[str]]:
    """Return (repaired_items, resolved_count, dropped_count, final_domains_seen)."""
    repaired: list[dict[str, Any]] = []
    resolved = 0
    dropped = 0
    finals: list[str] = []
    for item in items:
        if isinstance(item, str):
            raw = {"url": item, "domain": normalize_domain(item)}
        elif isinstance(item, dict):
            raw = item
        else:
            continue
        if not _citation_needs_repair(raw):
            domain = normalize_domain(str(raw.get("domain") or raw.get("url") or ""))
            if not domain or is_redirector_host(domain):
                dropped += 1
                continue
            out = {
                "domain": domain,
                "url": str(raw.get("url") or raw.get("source") or raw.get("link") or ""),
                "title": raw.get("title") or "",
            }
            if "position" in raw:
                out["position"] = raw.get("position")
            repaired.append(out)
            finals.append(domain)
            continue

        before_domain = normalize_domain(str(raw.get("domain") or raw.get("url") or ""))
        out = normalize_citation(raw, client=client)
        if out is None:
            dropped += 1
            continue
        after_domain = normalize_domain(out.get("domain") or "")
        if after_domain and after_domain != before_domain and not is_redirector_host(after_domain):
            resolved += 1
        repaired.append(out)
        if after_domain:
            finals.append(after_domain)
    return repaired, resolved, dropped, finals


def repair_rows(*, dry_run: bool = True) -> dict[str, Any]:
    clear_resolve_cache()
    stats: dict[str, Any] = {
        "dry_run": dry_run,
        "serp_rows_scanned": 0,
        "serp_rows_updated": 0,
        "llm_rows_scanned": 0,
        "llm_rows_updated": 0,
        "citations_resolved": 0,
        "citations_dropped": 0,
        "competitors_ignored": [],
        "competitors_upserted": [],
        "examples": [],
    }

    with db_session() as conn:
            client = None
            serp_rows = fetch_all(
                conn,
                "SELECT run_id, prompt_id, cluster, references_json, competitors_json FROM serp_aio",
            )
            for row in serp_rows:
                stats["serp_rows_scanned"] += 1
                refs = parse_json_field(row.get("references_json")) or []
                if not isinstance(refs, list) or not any(_citation_needs_repair(r) for r in refs):
                    continue
                repaired_refs, resolved, dropped, _finals = _repair_citation_list(refs, client=client)
                competitors = extract_domains_from_sources(repaired_refs)
                stats["citations_resolved"] += resolved
                stats["citations_dropped"] += dropped
                if len(stats["examples"]) < 10:
                    before = [
                        normalize_domain(str(r.get("domain") if isinstance(r, dict) else r) or "")
                        for r in refs
                        if _citation_needs_repair(r)
                    ]
                    stats["examples"].append(
                        {
                            "table": "serp_aio",
                            "run_id": row["run_id"],
                            "prompt_id": row["prompt_id"],
                            "before_domains": before[:5],
                            "after_domains": [r.get("domain") for r in repaired_refs][:5],
                        }
                    )
                if dry_run:
                    stats["serp_rows_updated"] += 1
                    continue
                execute(
                    conn,
                    """
                    UPDATE serp_aio
                    SET references_json = ?, competitors_json = ?
                    WHERE run_id = ? AND prompt_id = ?
                    """,
                    (
                        json_db_value(repaired_refs),
                        json_db_value(competitors),
                        row["run_id"],
                        row["prompt_id"],
                    ),
                )
                stats["serp_rows_updated"] += 1
                cluster = str(row.get("cluster") or "unknown")
                upsert_discovered_domains(
                    conn,
                    competitors,
                    cluster=cluster,
                    seen_at=utc_now(),
                )
                for domain in competitors:
                    if domain and domain not in stats["competitors_upserted"]:
                        stats["competitors_upserted"].append(domain)

            llm_rows = fetch_all(
                conn,
                "SELECT run_id, prompt_id, engine, cluster, sources_json, competitors_json FROM llm_responses",
            )
            for row in llm_rows:
                stats["llm_rows_scanned"] += 1
                sources = parse_json_field(row.get("sources_json")) or []
                if not isinstance(sources, list) or not any(_citation_needs_repair(s) for s in sources):
                    continue
                repaired_sources, resolved, dropped, _finals = _repair_citation_list(
                    sources, client=client
                )
                competitors = extract_domains_from_sources(repaired_sources)
                stats["citations_resolved"] += resolved
                stats["citations_dropped"] += dropped
                if len(stats["examples"]) < 10:
                    before = [
                        normalize_domain(str(s.get("domain") if isinstance(s, dict) else s) or "")
                        for s in sources
                        if _citation_needs_repair(s)
                    ]
                    stats["examples"].append(
                        {
                            "table": "llm_responses",
                            "run_id": row["run_id"],
                            "prompt_id": row["prompt_id"],
                            "engine": row.get("engine"),
                            "before_domains": before[:5],
                            "after_domains": [s.get("domain") for s in repaired_sources][:5],
                        }
                    )
                if dry_run:
                    stats["llm_rows_updated"] += 1
                    continue
                execute(
                    conn,
                    """
                    UPDATE llm_responses
                    SET sources_json = ?, competitors_json = ?
                    WHERE run_id = ? AND prompt_id = ? AND engine = ?
                    """,
                    (
                        json_db_value(repaired_sources),
                        json_db_value(competitors),
                        row["run_id"],
                        row["prompt_id"],
                        row["engine"],
                    ),
                )
                stats["llm_rows_updated"] += 1
                cluster = str(row.get("cluster") or "unknown")
                upsert_discovered_domains(
                    conn,
                    competitors,
                    cluster=cluster,
                    seen_at=utc_now(),
                )
                for domain in competitors:
                    if domain and domain not in stats["competitors_upserted"]:
                        stats["competitors_upserted"].append(domain)

            # Ignore competitor rows that are still redirector hosts.
            competitor_rows = fetch_all(conn, "SELECT domain, status FROM competitors")
            for crow in competitor_rows:
                domain = normalize_domain(str(crow.get("domain") or ""))
                if not domain or not is_redirector_host(domain):
                    continue
                if crow.get("status") == "ignored":
                    continue
                if domain not in stats["competitors_ignored"]:
                    stats["competitors_ignored"].append(domain)
                if not dry_run:
                    update_competitor_status(conn, domain, status="ignored")

    return stats


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Report changes without writing")
    parser.add_argument("--apply", action="store_true", help="Rewrite citation domains in the database")
    args = parser.parse_args(argv)

    if not args.dry_run and not args.apply:
        parser.error("one of --dry-run or --apply is required")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.apply:
        init_db()

    stats = repair_rows(dry_run=bool(args.dry_run))
    print(json.dumps(stats, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
