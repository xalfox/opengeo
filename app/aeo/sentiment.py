"""Mention sentiment (positive / neutral / negative) plus the cited attribute."""

from __future__ import annotations

import json
import logging
from typing import Any

from aeo.db import DbConnection, execute, fetch_all, fetch_one, utc_now
from aeo.disambiguation import owned_domain

logger = logging.getLogger(__name__)

_LABELS = frozenset({"positive", "mixed", "negative"})
_CAP_PER_RUN = 400


def ensure_sentiment_table(conn: DbConnection) -> None:
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS mention_sentiment (
          id INTEGER PRIMARY KEY,
          run_id TEXT,
          prompt_id TEXT,
          engine TEXT,
          domain TEXT,
          sentiment TEXT,
          attribute TEXT,
          created_at TEXT
        )
        """,
    )
    # Postgres rejects INTEGER PRIMARY KEY without SERIAL for inserts that omit id
    # when the table was created that way on SQLite. Recreate the id column only
    # when the postgres table is missing by using a dialect-specific statement below.


def ensure_sentiment_table_dialect(conn: DbConnection) -> None:
    from aeo.sql_dialect import is_postgres

    if is_postgres():
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS mention_sentiment (
              id BIGSERIAL PRIMARY KEY,
              run_id TEXT,
              prompt_id TEXT,
              engine TEXT,
              domain TEXT,
              sentiment TEXT,
              attribute TEXT,
              created_at TEXT
            )
            """,
        )
    else:
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS mention_sentiment (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              run_id TEXT,
              prompt_id TEXT,
              engine TEXT,
              domain TEXT,
              sentiment TEXT,
              attribute TEXT,
              created_at TEXT
            )
            """,
        )
    execute(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_mention_sentiment_engine ON mention_sentiment(engine, domain)",
    )


def sentiment_summary(conn: DbConnection) -> dict[str, Any]:
    ensure_sentiment_table_dialect(conn)
    total = fetch_one(conn, "SELECT COUNT(*) AS n FROM mention_sentiment") or {}
    n = int(total.get("n") or 0)
    if not n:
        return {
            "classified": 0,
            "status": "unclassified",
            "by_engine": [],
            "by_competitor": [],
            "by_prompt": [],
        }
    by_engine = fetch_all(
        conn,
        """
        SELECT engine, sentiment, COUNT(*) AS n
        FROM mention_sentiment
        GROUP BY engine, sentiment
        ORDER BY engine, sentiment
        """,
    )
    by_competitor = fetch_all(
        conn,
        """
        SELECT domain, sentiment, COUNT(*) AS n
        FROM mention_sentiment
        WHERE domain IS NOT NULL AND domain != ''
        GROUP BY domain, sentiment
        ORDER BY COUNT(*) DESC
        LIMIT 40
        """,
    )
    by_prompt = fetch_all(
        conn,
        """
        SELECT prompt_id, sentiment, COUNT(*) AS n
        FROM mention_sentiment
        GROUP BY prompt_id, sentiment
        ORDER BY COUNT(*) DESC
        LIMIT 80
        """,
    )
    return {
        "classified": n,
        "status": "ok",
        "by_engine": by_engine,
        "by_competitor": by_competitor,
        "by_prompt": by_prompt,
    }


async def classify_run_mentions(conn: DbConnection, run_id: str) -> dict[str, Any]:
    """Classify up to a small batch. Without OpenRouter, leave rows unclassified."""
    from aeo.openrouter_client import OpenRouterClient, OpenRouterError

    ensure_sentiment_table_dialect(conn)
    client = OpenRouterClient()
    if not client.configured:
        return {"status": "unclassified", "reason": "OPENROUTER_API_KEY missing", "saved": 0}

    already_row = fetch_one(
        conn,
        "SELECT COUNT(*) AS n FROM mention_sentiment WHERE run_id = ?",
        (run_id,),
    )
    already = int((already_row or {}).get("n") or 0)
    if already > 0:
        return {
            "status": "skipped",
            "reason": "already_classified",
            "saved": 0,
            "existing": already,
            "run_id": run_id,
        }
    rows = fetch_all(
        conn,
        """
        SELECT prompt_id, engine, substr(response_text, 1, 500) AS text, competitors_json
        FROM llm_responses
        WHERE run_id = ? AND (brand_mentioned = 1 OR brand_cited = 1)
        LIMIT ?
        """,
        (run_id, _CAP_PER_RUN),
    )
    if not rows:
        return {
            "status": "empty",
            "reason": "no_mentions",
            "saved": 0,
            "run_id": run_id,
        }
    saved = 0
    for row in rows:
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        try:
            raw = await client.chat_completion(
                [
                    {
                        "role": "system",
                        "content": (
                            "Classify the brand mention. Reply JSON only: "
                            '{"sentiment":"positive|mixed|negative","attribute":"short phrase"}'
                        ),
                    },
                    {"role": "user", "content": text[:500]},
                ],
                max_tokens=80,
                temperature=0,
            )
            parsed = _parse_label(raw)
        except (OpenRouterError, Exception):
            logger.exception("Sentiment classify failed for %s", run_id)
            continue
        domains = _domains(row.get("competitors_json"))
        domain = domains[0] if domains else owned_domain()
        execute(
            conn,
            """
            INSERT INTO mention_sentiment
              (run_id, prompt_id, engine, domain, sentiment, attribute, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                row.get("prompt_id"),
                row.get("engine"),
                domain,
                parsed["sentiment"],
                parsed["attribute"],
                utc_now(),
            ),
        )
        saved += 1
    return {"status": "ok", "saved": saved, "run_id": run_id}


def resolve_run_id_for_week(conn: DbConnection, week: str) -> str | None:
    """Pick the llm run_id that has la marca mentions for a week label."""
    ensure_sentiment_table_dialect(conn)
    week = (week or "").strip()
    for run_id in (week, f"llm-{week}"):
        n = fetch_one(
            conn,
            """
            SELECT COUNT(*) AS n FROM llm_responses
            WHERE run_id = ? AND (brand_mentioned = 1 OR brand_cited = 1)
            """,
            (run_id,),
        )
        if int((n or {}).get("n") or 0) > 0:
            return run_id
    row = fetch_one(
        conn,
        """
        SELECT run_id, COUNT(*) AS n FROM llm_responses
        WHERE run_id LIKE ? AND (brand_mentioned = 1 OR brand_cited = 1)
        GROUP BY run_id
        ORDER BY n DESC
        LIMIT 1
        """,
        (f"%{week}%",),
    )
    return str(row["run_id"]) if row else None


def _parse_label(raw: str) -> dict[str, str]:
    text = (raw or "").strip()
    start = text.find("{")
    end = text.rfind("}")
    payload: dict[str, Any] = {}
    if start >= 0 and end > start:
        try:
            loaded = json.loads(text[start : end + 1])
            if isinstance(loaded, dict):
                payload = loaded
        except json.JSONDecodeError:
            payload = {}
    sentiment = str(payload.get("sentiment") or "mixed").lower()
    if sentiment == "neutral":
        sentiment = "mixed"
    if sentiment not in _LABELS:
        sentiment = "mixed"
    attribute = str(payload.get("attribute") or "").strip()[:80]
    return {"sentiment": sentiment, "attribute": attribute}


def _domains(raw: Any) -> list[str]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return []
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        if isinstance(item, str) and item:
            out.append(item)
        elif isinstance(item, dict) and item.get("domain"):
            out.append(str(item["domain"]))
    return out


def main() -> None:
    import argparse
    import asyncio

    from aeo.db import db_session

    parser = argparse.ArgumentParser(prog="aeo.sentiment")
    parser.add_argument("--run-id", help="Exact run_id to classify")
    parser.add_argument("--week", help="Week label e.g. 2026-W40")
    args = parser.parse_args()
    if not args.run_id and not args.week:
        parser.error("Provide --run-id or --week")
    with db_session() as conn:
        run_id = args.run_id
        if not run_id:
            run_id = resolve_run_id_for_week(conn, args.week)
            if not run_id:
                print({"status": "empty", "reason": "no_mentions", "week": args.week, "saved": 0})
                return
        result = asyncio.run(classify_run_mentions(conn, run_id))
        print(result)


if __name__ == "__main__":
    main()
