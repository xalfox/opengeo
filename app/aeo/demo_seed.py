"""Synthetic demo dataset. Every row is labeled as demonstration data."""

from __future__ import annotations

import logging

from aeo.db import db_session, execute, fetch_one, utc_now
from aeo.markets import BASE_MARKET_ID, ensure_market_schema
from aeo.settings import get_settings

logger = logging.getLogger(__name__)

DEMO_BRAND_NAME = "Northwind Analytics"
DEMO_BRAND_DOMAIN = "northwind.example"
DEMO_COMPETITORS = (
    ("contoso.example", "Contoso Insights"),
    ("fabrikam.example", "Fabrikam Research"),
)

DEMO_PROMPTS = (
    ("demo-p1", "best analytics platform for mid-market finance teams", "commercial"),
    ("demo-p2", "what is generative engine optimization", "informational"),
    ("demo-p3", "northwind analytics vs contoso insights", "comparison"),
)


def seed_demo_if_needed() -> None:
    settings = get_settings()
    if not settings.aeo_demo_mode:
        return
    with db_session() as conn:
        ensure_market_schema(conn)
        brand = fetch_one(conn, "SELECT brand_id, name, domain FROM brands ORDER BY created_at ASC LIMIT 1")
        if brand:
            name = str(brand.get("name") or "").strip().lower()
            domain = str(brand.get("domain") or "").strip().lower()
            if name in {"", "acme", "brand"} or domain in {"", "acme.example", "example.com"}:
                execute(
                    conn,
                    "UPDATE brands SET name = ?, domain = ? WHERE brand_id = ?",
                    (DEMO_BRAND_NAME, DEMO_BRAND_DOMAIN, brand["brand_id"]),
                )
        existing = fetch_one(conn, "SELECT COUNT(*) AS n FROM prompts")
        now = utc_now()
        if not existing or int(existing["n"] or 0) == 0:
            for prompt_id, text, intent in DEMO_PROMPTS:
                execute(
                    conn,
                    """
                    INSERT INTO prompts (
                      prompt_id, cluster, text, type, status, source, intent,
                      market_id, created_at, updated_at
                    )
                    VALUES (?, 'demo', ?, 'both', 'active', 'demo-seed', ?, ?, ?, ?)
                    """,
                    (prompt_id, text, intent, BASE_MARKET_ID, now, now),
                )
            logger.info("Seeded synthetic demo prompts for market %s", BASE_MARKET_ID)
        for domain, name in DEMO_COMPETITORS:
            found = fetch_one(
                conn,
                "SELECT domain FROM competitors WHERE domain = ?",
                (domain,),
            )
            if found:
                continue
            execute(
                conn,
                """
                INSERT INTO competitors (market_id, domain, name, status, first_seen, last_seen)
                VALUES (?, ?, ?, 'tracked', ?, ?)
                """,
                (BASE_MARKET_ID, domain, name, now, now),
            )
        logger.info(
            "Demo dataset ready for fictional brand %s (%s)",
            DEMO_BRAND_NAME,
            DEMO_BRAND_DOMAIN,
        )
