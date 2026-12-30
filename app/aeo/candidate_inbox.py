"""Group pending prompts into chat/SERP pairs and attach research context."""

from __future__ import annotations

from typing import Any

from aeo.db import DbConnection, fetch_all, get_active_prompts, get_research_session, list_prompt_candidates
from aeo.research import is_hard_duplicate, soft_similarity
from aeo.sov import metric_impact_for_prompts


def pair_base_id(prompt_id: str) -> str | None:
    if prompt_id.endswith("_chat"):
        return prompt_id[: -len("_chat")]
    if prompt_id.endswith("_serp"):
        return prompt_id[: -len("_serp")]
    return None


def recommend_candidate_pair(
    chat: dict[str, Any] | None,
    serp: dict[str, Any] | None,
    active_rows: list[dict[str, Any]],
) -> tuple[str, str]:
    halves = [h for h in (chat, serp) if h]
    if not halves:
        return "review", "Sin texto"
    paired = any(pair_base_id(str(h.get("prompt_id") or "")) for h in halves)
    if paired and (chat is None or serp is None):
        return "review", "Par incompleto"
    for half in halves:
        text = str(half.get("text") or "").strip()
        if len(text) < 3:
            return "review", "Texto muy corto"
        for active in active_rows:
            other = str(active.get("text") or "")
            if not other:
                continue
            if is_hard_duplicate(text, other):
                return "review", f"Duplicado de {active.get('prompt_id')}"
            if soft_similarity(text, other) >= 0.85:
                return "review", f"Similar a {active.get('prompt_id')}"
    ai = max(int(h.get("ai_search_volume") or 0) for h in halves)
    google = max(int(h.get("google_search_volume") or 0) for h in halves)
    if ai <= 0 and google <= 0:
        return "review", "Sin volumen"
    return "promote", "Con volumen y sin duplicado"


def _keyword_context(session: dict[str, Any] | None, source_keyword: str | None) -> dict[str, Any]:
    if not session:
        return {}
    wanted = (source_keyword or "").strip().lower()
    match = None
    for row in session.get("candidates") or []:
        if str(row.get("keyword") or "").strip().lower() == wanted:
            match = row
            break
    return {
        "seed_keyword": session.get("seed_keyword") or session.get("seed"),
        "session_cost_usd": session.get("cost_usd"),
        "has_raw": bool(session.get("has_raw")),
        "intent": (match or {}).get("intent"),
        "sources": (match or {}).get("sources") or [],
        "sample_questions": (match or {}).get("sample_questions") or [],
        "source_counts": session.get("source_counts") or {},
    }


def build_candidate_pairs(conn: DbConnection) -> list[dict[str, Any]]:
    rows = list_prompt_candidates(conn)
    active = get_active_prompts(conn)
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    order: list[tuple[str, str]] = []
    for row in rows:
        pid = str(row.get("prompt_id") or "")
        base = pair_base_id(pid)
        session_id = str(row.get("research_session_id") or "")
        if base:
            key = (base, session_id)
        else:
            key = (pid, session_id)
        if key not in groups:
            groups[key] = {
                "pair_id": key[0],
                "research_session_id": row.get("research_session_id"),
                "chat": None,
                "serp": None,
            }
            order.append(key)
        slot = groups[key]
        if pid.endswith("_chat") or (not base and row.get("type") == "chat"):
            slot["chat"] = row
        elif pid.endswith("_serp") or (not base and row.get("type") == "serp"):
            slot["serp"] = row
        elif slot["chat"] is None:
            slot["chat"] = row
        else:
            slot["serp"] = row

    session_cache: dict[str, dict[str, Any] | None] = {}
    pairs: list[dict[str, Any]] = []
    for key in order:
        slot = groups[key]
        chat = slot["chat"]
        serp = slot["serp"]
        halves = [h for h in (chat, serp) if h]
        recommendation, reason = recommend_candidate_pair(chat, serp, active)
        impact = metric_impact_for_prompts(conn, halves)
        session_id = str(slot.get("research_session_id") or "")
        if session_id and session_id not in session_cache:
            session_cache[session_id] = get_research_session(conn, session_id)
        source_keyword = next(
            (h.get("source_keyword") for h in halves if h.get("source_keyword")),
            None,
        )
        context = _keyword_context(session_cache.get(session_id) if session_id else None, source_keyword)
        pairs.append(
            {
                **slot,
                "recommendation": recommendation,
                "recommendation_reason": reason,
                "metric_impact": impact,
                "source_keyword": source_keyword,
                **context,
            }
        )
    return pairs


def prompts_by_ids(conn: DbConnection, prompt_ids: list[str]) -> list[dict[str, Any]]:
    if not prompt_ids:
        return []
    marks = ", ".join("?" for _ in prompt_ids)
    return fetch_all(
        conn,
        f"SELECT * FROM prompts WHERE prompt_id IN ({marks})",
        tuple(prompt_ids),
    )
