"""One-time migration: copy data from SQLite file into PostgreSQL."""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Json

logger = logging.getLogger(__name__)

TABLES = [
    "prompts",
    "clusters",
    "runs",
    "runs_hidden",
    "run_prompt_errors",
    "research_sessions",
    "serp_aio",
    "serp_organic",
    "llm_responses",
    "competitors",
]

JSON_COLUMNS = {
    "research_sessions": {"candidates_json", "research_raw_json"},
    "serp_aio": {"references_json", "competitors_json"},
    "llm_responses": {"sources_json", "competitors_json"},
    "clusters": {"terms_json"},
    "competitors": {"clusters_json"},
}


def _read_sqlite(path: Path, table: str) -> list[dict[str, Any]]:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(f"SELECT * FROM {table}").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _pg_value(table: str, col: str, value: Any) -> Any:
    if col in JSON_COLUMNS.get(table, set()):
        if value is None or value == "":
            return Json([])
        if isinstance(value, (list, dict)):
            return Json(value)
        return Json(json.loads(value))
    return value


def migrate(source: Path, target_url: str, *, truncate: bool = True) -> dict[str, int]:
    counts: dict[str, int] = {}
    with psycopg.connect(target_url, row_factory=dict_row) as pg:
        if truncate:
            for table in reversed(TABLES):
                pg.execute(f"TRUNCATE TABLE {table} CASCADE")
            pg.execute("DELETE FROM schema_migrations")
            pg.commit()

        for table in TABLES:
            rows = _read_sqlite(source, table)
            if not rows:
                counts[table] = 0
                continue
            cols = list(rows[0].keys())
            placeholders = ", ".join(["%s"] * len(cols))
            col_list = ", ".join(cols)
            sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})"
            with pg.cursor() as cur:
                for row in rows:
                    values = tuple(_pg_value(table, c, row[c]) for c in cols)
                    cur.execute(sql, values)
            counts[table] = len(rows)
            logger.info("Migrated %s: %d rows", table, len(rows))

        pg.execute(
            "INSERT INTO schema_migrations (version) VALUES ('001_initial') ON CONFLICT DO NOTHING"
        )
        pg.commit()
    return counts


def verify(target_url: str) -> dict[str, int]:
    with psycopg.connect(target_url, row_factory=dict_row) as pg:
        out: dict[str, int] = {}
        for table in TABLES:
            row = pg.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
            out[table] = int(row["n"]) if row else 0
        return out


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Migrate SQLite aeo.db into PostgreSQL")
    parser.add_argument("--source", required=True, help="Path to source aeo.db")
    parser.add_argument("--target", required=True, help="PostgreSQL DATABASE_URL")
    parser.add_argument("--no-truncate", action="store_true", help="Append instead of replace")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()

    if args.verify_only:
        counts = verify(args.target)
        for table, n in counts.items():
            print(f"{table}: {n}")
        return

    source = Path(args.source)
    if not source.exists():
        raise SystemExit(f"Source not found: {source}")

    counts = migrate(source, args.target, truncate=not args.no_truncate)
    print("Migration complete:")
    for table, n in counts.items():
        print(f"  {table}: {n}")


if __name__ == "__main__":
    main()
