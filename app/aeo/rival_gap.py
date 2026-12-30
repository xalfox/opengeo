"""Canonical citation-gap vs rival — one function for Hoy / Visibilidad / Competidores / Ejecutivo / alerts / opportunities."""

from __future__ import annotations

from typing import Any

from aeo.db import DbConnection, fetch_all
from aeo.disambiguation import owned_domain, normalize_domain

# Platforms / media are never the gap rival, even if present in competitor_sov_*.
NON_RIVAL_SOURCE_TYPES = frozenset(
    {
        "youtube",
        "reddit",
        "foro_ugc",
        "directorio_review",
        "medio",
        "blog",
        "propio",
    }
)


def rival_gap_from_counts(
    by_domain: dict[str, int],
    *,
    eligible_rivals: set[str],
) -> dict[str, Any]:
    """brand_share − top eligible rival share.

    ``gap_pp`` is in **percentage points** (e.g. 2.02), not a fraction.
    Shares remain fractions in [0, 1]. ``eligible_rivals`` must already exclude
    youtube/reddit/media/blog/review. Universe denominator = all domains in
    ``by_domain``. When no eligible rival has citations, ``rival_domain`` and
    ``gap_pp`` are null (gap must be hidden, not shown as la marca share).
    """
    total = sum(int(v) for v in by_domain.values())
    if not total:
        return {
            "gap_pp": None,
            "brand_share": 0.0,
            "brand_citations": 0,
            "rival_domain": None,
            "rival_share": 0.0,
            "rival_citations": 0,
            "total_citations": 0,
        }

    brand_citations = int(by_domain.get(owned_domain(), 0) or 0)
    brand_share = brand_citations / total

    rival_domain: str | None = None
    rival_citations = 0
    eligible_norm = {normalize_domain(d) for d in eligible_rivals if d}
    for domain, citations in by_domain.items():
        host = normalize_domain(str(domain))
        if not host or host == owned_domain():
            continue
        if host not in eligible_norm and domain not in eligible_rivals:
            continue
        cites = int(citations or 0)
        if cites > rival_citations:
            rival_citations = cites
            rival_domain = host or str(domain)

    if not rival_domain:
        return {
            "gap_pp": None,
            "brand_share": brand_share,
            "brand_citations": brand_citations,
            "rival_domain": None,
            "rival_share": 0.0,
            "rival_citations": 0,
            "total_citations": total,
        }

    rival_share = rival_citations / total
    return {
        "gap_pp": (brand_share - rival_share) * 100.0,
        "brand_share": brand_share,
        "brand_citations": brand_citations,
        "rival_domain": rival_domain,
        "rival_share": rival_share,
        "rival_citations": rival_citations,
        "total_citations": total,
    }


def load_eligible_rival_domains(conn: DbConnection) -> set[str]:
    """Tracked competitors that are not platform/media source types (not discovered)."""
    from aeo.competitors import is_denied
    from aeo.settings import load_denylist
    from aeo.source_types import classify_source

    rows = fetch_all(
        conn,
        """
        SELECT domain, status
        FROM competitors
        WHERE status = 'tracked'
        """,
    )
    listed = {
        normalize_domain(str(r["domain"]))
        for r in rows
        if r.get("domain")
    }
    listed.discard("")
    deny = load_denylist()
    out: set[str] = set()
    for domain in listed:
        if is_denied(domain, deny):
            continue
        kind = classify_source(domain, competitors=listed)
        if kind in NON_RIVAL_SOURCE_TYPES:
            continue
        out.add(domain)
    return out
