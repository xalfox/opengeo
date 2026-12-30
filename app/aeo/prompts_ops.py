"""Prompt duplicate detection and clone helpers."""

from __future__ import annotations

import re
from typing import Any, Callable

from aeo.db import DbConnection, fetch_all, fetch_one, upsert_prompt, utc_now

_WS_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)


def normalize_prompt_text(text: str) -> str:
    t = (text or "").strip().lower()
    t = _PUNCT_RE.sub(" ", t)
    t = _WS_RE.sub(" ", t).strip()
    return t


def find_duplicate_prompts(
    conn: DbConnection,
    *,
    status: str | None = "active",
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Group active prompts with identical normalized text."""
    clauses = ["1=1"]
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    rows = fetch_all(
        conn,
        f"""
        SELECT prompt_id, cluster, text, type, status, icp
        FROM prompts
        WHERE {' AND '.join(clauses)}
        ORDER BY prompt_id
        """,
        tuple(params),
    )
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        key = normalize_prompt_text(str(row.get("text") or ""))
        if len(key) < 3:
            continue
        groups.setdefault(key, []).append(dict(row))

    out: list[dict[str, Any]] = []
    for key, items in groups.items():
        if len(items) < 2:
            continue
        out.append(
            {
                "normalized_text": key,
                "count": len(items),
                "prompts": items,
                "canonical_prompt_id": items[0]["prompt_id"],
            }
        )
        if len(out) >= limit:
            break
    out.sort(key=lambda g: (-int(g["count"]), g["canonical_prompt_id"]))
    return out


def duplicate_prompt(
    conn: DbConnection,
    source_prompt_id: str,
    *,
    new_id_fn: Callable[[DbConnection, str | None], str],
    new_prompt_id: str | None = None,
    text: str | None = None,
    cluster: str | None = None,
    ptype: str | None = None,
) -> dict[str, Any]:
    """Clone a prompt into a new prompt_id (manual source)."""
    src = fetch_one(conn, "SELECT * FROM prompts WHERE prompt_id = ?", (source_prompt_id,))
    if not src:
        raise LookupError(f"prompt_id '{source_prompt_id}' not found")

    cluster_id = cluster if cluster is not None else src.get("cluster")
    prompt_id = new_prompt_id or new_id_fn(conn, cluster_id)
    exists = fetch_one(conn, "SELECT 1 FROM prompts WHERE prompt_id = ?", (prompt_id,))
    if exists:
        raise ValueError(f"prompt_id '{prompt_id}' already exists")

    upsert_prompt(
        conn,
        prompt_id=prompt_id,
        cluster=cluster_id,
        text=(text if text is not None else src.get("text") or ""),
        ptype=(ptype if ptype is not None else src.get("type") or "both"),
        status="active",
        source="manual",
    )
    # Preserve ICP / weight when columns exist on the source row.
    sets: list[str] = []
    params: list[Any] = []
    if src.get("icp") is not None:
        sets.append("icp = ?")
        params.append(src.get("icp"))
    if src.get("business_weight") is not None:
        sets.append("business_weight = ?")
        params.append(src.get("business_weight"))
    if sets:
        from aeo.db import execute

        sets.append("updated_at = ?")
        params.append(utc_now())
        params.append(prompt_id)
        execute(
            conn,
            f"UPDATE prompts SET {', '.join(sets)} WHERE prompt_id = ?",
            tuple(params),
        )
    return {
        "status": "ok",
        "prompt_id": prompt_id,
        "duplicated_from": source_prompt_id,
        "created_at": utc_now(),
    }
