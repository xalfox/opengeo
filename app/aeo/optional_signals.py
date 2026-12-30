"""Optional signals: AI crawler hits, extra engines, and obvious brand contradictions."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from aeo.db import DbConnection, execute, fetch_all, utc_now
from aeo.disambiguation import brand_mentioned, brand_name

AI_CRAWLERS = ("GPTBot", "OAI-SearchBot", "PerplexityBot", "Google-Extended", "ClaudeBot", "GoogleOther")
OPTIONAL_ENGINES = ("copilot", "claude", "grok")


def crawler_hits() -> dict[str, Any]:
    path = os.environ.get("AEO_NGINX_LOG", "").strip()
    if not path or not Path(path).is_file():
        return {"available": False, "reason": "Sin acceso al access log de nginx ni a GA4 en este proceso."}
    counts = {name: 0 for name in AI_CRAWLERS}
    scanned = 0
    with Path(path).open(encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            scanned += 1
            if scanned > 200000:
                break
            for name in AI_CRAWLERS:
                if name in line:
                    counts[name] += 1
    return {"available": True, "scanned_lines": scanned, "crawlers": counts, "ga4": "no configurado"}


def ensure_hallucination_table(conn: DbConnection) -> None:
    from aeo.sql_dialect import is_postgres

    id_sql = "BIGSERIAL PRIMARY KEY" if is_postgres() else "INTEGER PRIMARY KEY AUTOINCREMENT"
    execute(
        conn,
        f"""
        CREATE TABLE IF NOT EXISTS hallucination_flags (
          id {id_sql},
          run_id TEXT,
          prompt_id TEXT,
          engine TEXT,
          reason TEXT NOT NULL,
          created_at TEXT NOT NULL
        )
        """,
    )


def scan_hallucinations(conn: DbConnection, *, run_id: str | None = None) -> dict[str, Any]:
    """Flag answers that contradict known brand facts. Does not invent a verdict model."""
    ensure_hallucination_table(conn)
    params: list[Any] = []
    where = "WHERE response_text IS NOT NULL"
    if run_id:
        where += " AND run_id = ?"
        params.append(run_id)
    rows = fetch_all(
        conn,
        f"""
        SELECT run_id, prompt_id, engine, substr(response_text, 1, 800) AS text
        FROM llm_responses
        {where}
        ORDER BY snapshot_date DESC
        LIMIT 300
        """,
        tuple(params),
    )
    needles = (
        ("no existe", f"niega que {brand_name()} exista"),
        ("restaurante", f"describe a {brand_name()} como restaurante"),
        ("banco ", f"describe a {brand_name()} como banco"),
    )
    saved = 0
    for row in rows:
        text = str(row.get("text") or "").lower()
        if not brand_mentioned(text):
            continue
        for needle, reason in needles:
            if needle in text:
                execute(
                    conn,
                    """
                    INSERT INTO hallucination_flags (run_id, prompt_id, engine, reason, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (row.get("run_id"), row.get("prompt_id"), row.get("engine"), reason, utc_now()),
                )
                saved += 1
                break
    flags = fetch_all(
        conn,
        "SELECT run_id, prompt_id, engine, reason, created_at FROM hallucination_flags ORDER BY id DESC LIMIT 50",
    )
    return {"scanned": len(rows), "flagged": saved, "flags": flags}


def optional_engines() -> dict[str, Any]:
    return {
        "engines": list(OPTIONAL_ENGINES),
        "enabled": False,
        "reason": "Apagados por defecto. Activarlos dispara coste DataForSEO/OpenRouter y exige presupuesto.",
    }
