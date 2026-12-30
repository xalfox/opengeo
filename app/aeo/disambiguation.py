from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse


def _brand_from_db() -> dict[str, str] | None:
    """Runtime brand row (DB overrides env). Fail soft when DB is not ready."""
    try:
        from aeo.db import db_session, fetch_one

        with db_session() as conn:
            # Read-only: never run DDL here. A nested write while another
            # connection holds an open transaction deadlocks SQLite.
            row = fetch_one(conn, "SELECT brand_id, name, domain FROM brands ORDER BY created_at ASC LIMIT 1")
            if not row:
                return None
            return {
                "brand_id": str(row.get("brand_id") or ""),
                "name": str(row.get("name") or ""),
                "domain": str(row.get("domain") or ""),
            }
    except Exception:  # noqa: BLE001 — never break citation paths
        return None


def owned_domain() -> str:
    """Owned (brand) domain: brands table first, then env settings."""
    row = _brand_from_db()
    if row and row.get("domain"):
        return normalize_domain(row["domain"])
    from aeo.settings import get_settings

    return normalize_domain(get_settings().brand_domain or "")


def brand_name() -> str:
    row = _brand_from_db()
    if row and (row.get("name") or "").strip():
        return row["name"].strip()
    from aeo.settings import get_settings

    return (get_settings().brand_name or "").strip() or "Brand"


def brand_mentioned(text: str) -> bool:
    text_l = (text or "").lower()
    return any(n in text_l for n in brand_needles())


def brand_needles() -> list[str]:
    """Lowercase strings that count as a brand mention in free text."""
    row = _brand_from_db()
    from aeo.settings import get_settings

    s = get_settings()
    values = []
    if row:
        values.extend([row.get("name"), row.get("brand_id")])
    values.extend([s.brand_name, s.brand_id])
    out: list[str] = []
    for value in values:
        needle = (value or "").strip().lower()
        if needle and needle not in out:
            out.append(needle)
    return out


def is_owned_domain(url_or_domain: str) -> bool:
    domain = normalize_domain(url_or_domain)
    own = owned_domain()
    if not domain or not own:
        return False
    return domain == own or domain.endswith(f".{own}")


def normalize_domain(url_or_domain: str) -> str:
    if not url_or_domain:
        return ""
    value = url_or_domain.strip().lower()
    if "://" in value:
        parsed = urlparse(value)
        value = parsed.netloc or parsed.path
    if value.startswith("www."):
        value = value[4:]
    return value.split("/")[0].split(":")[0]


def windows_around(text: str, needle: str, radius: int = 120) -> list[str]:
    windows: list[str] = []
    start = 0
    needle_l = needle.lower()
    while True:
        idx = text.find(needle_l, start)
        if idx == -1:
            break
        lo = max(0, idx - radius)
        hi = min(len(text), idx + len(needle) + radius)
        windows.append(text[lo:hi])
        start = idx + len(needle)
    return windows


def classify(
    response_text: str,
    sources: list[dict[str, Any]],
    cluster_terms: list[str],
    brand_anchors: list[str],
) -> tuple[bool, bool, str]:
    """Return (mentioned, cited, signal)."""
    src_domains = {normalize_domain(s.get("url") or s.get("domain") or "") for s in sources}
    src_domains.discard("")
    if any(is_owned_domain(d) for d in src_domains):
        return True, True, "citation"

    text_l = (response_text or "").lower()
    needles = [n for n in brand_needles() if n in text_l]
    if not needles:
        return False, False, "none"

    anchors = {a.lower() for a in brand_anchors} | {t.lower() for t in cluster_terms}
    for needle in needles:
        for window in windows_around(text_l, needle, radius=120):
            if any(a in window for a in anchors):
                return True, False, "mention"

    return False, False, "none"


def extract_domains_from_sources(sources: list[dict[str, Any]]) -> list[str]:
    domains: list[str] = []
    seen: set[str] = set()
    for src in sources:
        domain = normalize_domain(src.get("domain") or src.get("url") or "")
        if domain and not is_owned_domain(domain) and domain not in seen:
            seen.add(domain)
            domains.append(domain)
    return domains
