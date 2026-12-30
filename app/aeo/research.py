from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from typing import Any

from aeo.db import (
    add_research_session_cost,
    db_session,
    fetch_all,
    finish_research_session,
    get_research_session,
    is_research_cancel_requested,
    save_research_raw,
    save_research_session,
    update_research_progress,
    upsert_prompt,
)
from aeo.dfs_client import (
    DataForSEOClient,
    check_research_discover_budget,
    check_research_generate_budget,
)
from aeo.disambiguation import owned_domain, normalize_domain
from aeo.generate import reformulate_keyword
from aeo.openrouter_client import OpenRouterClient, OpenRouterError
from aeo.serp_aio import build_research_serp_task, parse_serp_landscape
from aeo.settings import cluster_terms, get_settings, load_denylist, load_prompts_config

logger = logging.getLogger(__name__)

LOCATION_CODE_SPAIN = 2724
LANGUAGE_CODE_ES = "es"
STRATEGY_FOCUSED = "focused"
MAX_DEEP_SERP = 3


class ResearchCancelledError(Exception):
    """Raised when a research job is cooperatively cancelled."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        super().__init__(f"Research session cancelled: {session_id}")


def _raise_if_cancelled(session_id: str | None) -> None:
    if not session_id:
        return
    with db_session() as conn:
        if is_research_cancel_requested(conn, session_id):
            raise ResearchCancelledError(session_id)


def _set_phase(session_id: str | None, phase: str, n_done: int) -> None:
    if not session_id:
        return
    with db_session() as conn:
        update_research_progress(conn, session_id, phase=phase, n_done=n_done)


def _stable_id_part(text: str, *, n: int = 8) -> str:
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:n]


@dataclass
class RawCandidate:
    keyword: str
    google_volume: int = 0
    ai_volume: int = 0
    sources: set[str] = field(default_factory=set)
    sample_questions: list[str] = field(default_factory=list)
    intent: str | None = None


def relevance_to_seed(seed: str, keyword: str) -> float:
    seed_l = seed.lower().strip()
    kw_l = keyword.lower().strip()
    if not seed_l or not kw_l:
        return 0.0
    if seed_l in kw_l or kw_l in seed_l:
        return 1.0
    seed_words = set(seed_l.split())
    kw_words = set(kw_l.split())
    if not seed_words:
        return 0.0
    overlap = len(seed_words & kw_words) / len(seed_words)
    return min(1.0, overlap)


_PUNCT_RE = re.compile(r"[¿?¡!.,;:\"'`´]+")
_WS_RE = re.compile(r"\s+")


def normalize_prompt_text(text: str) -> str:
    """Lowercase, strip accents/punctuation, collapse whitespace for similarity checks."""
    t = (text or "").lower().strip()
    t = unicodedata.normalize("NFD", t)
    t = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
    t = _PUNCT_RE.sub(" ", t)
    t = _WS_RE.sub(" ", t).strip()
    return t


def _token_set(text: str) -> set[str]:
    return {t for t in normalize_prompt_text(text).split() if t}


def _length_ratio(a: str, b: str) -> float:
    na, nb = len(a), len(b)
    if not na or not nb:
        return 0.0
    return min(na, nb) / max(na, nb)


def jaccard_tokens(a: str, b: str) -> float:
    ta, tb = _token_set(a), _token_set(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def is_hard_duplicate(a: str, b: str) -> bool:
    """True when texts are equal/near-identical (not just topical overlap)."""
    na, nb = normalize_prompt_text(a), normalize_prompt_text(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    shorter, longer = (na, nb) if len(na) <= len(nb) else (nb, na)
    if shorter in longer and _length_ratio(na, nb) >= 0.85:
        return True
    if jaccard_tokens(na, nb) >= 0.8 and _length_ratio(na, nb) >= 0.7:
        return True
    return False


def soft_similarity(a: str, b: str) -> float:
    """Topical overlap (can be high for related but non-duplicate prompts)."""
    return max(
        relevance_to_seed(a, b),
        relevance_to_seed(b, a),
        jaccard_tokens(a, b),
    )


def score_candidate(
    candidate: dict[str, Any],
    *,
    max_ai: int,
    max_google: int,
) -> float:
    ai = int(candidate.get("ai_volume") or 0)
    google = int(candidate.get("google_volume") or 0)
    rel = float(candidate.get("relevance") or 0)
    ai_norm = ai / max_ai if max_ai else 0.0
    google_norm = google / max_google if max_google else 0.0
    question_bonus = 0.1 if candidate.get("sample_questions") else 0.0
    return 0.35 * ai_norm + 0.25 * google_norm + 0.25 * rel + question_bonus


def _research_phrase() -> str:
    from aeo.db import db_session
    from aeo.markets import current_market, research_language_phrase

    with db_session() as conn:
        return research_language_phrase(conn, current_market())


def _labs_task_base(locale: dict[str, Any]) -> dict[str, Any]:
    return {
        "location_code": locale.get("location_code", LOCATION_CODE_SPAIN),
        "language_code": locale.get("language_code", LANGUAGE_CODE_ES),
    }


def _extract_google_volume(item: dict[str, Any]) -> int:
    info = item.get("keyword_info") or {}
    return int(info.get("search_volume") or 0)


def _parse_suggestions(resp: dict[str, Any]) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for task in resp.get("tasks") or []:
        for result in task.get("result") or []:
            for item in result.get("items") or []:
                kw = item.get("keyword")
                if kw:
                    out.append((kw, _extract_google_volume(item)))
    return out


def _parse_related(resp: dict[str, Any]) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for task in resp.get("tasks") or []:
        for result in task.get("result") or []:
            for item in result.get("items") or []:
                data = item.get("keyword_data") or item
                kw = data.get("keyword") or item.get("keyword")
                if kw:
                    out.append((kw, _extract_google_volume(data)))
    return out


def _parse_llm_mentions(resp: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract questions and fan-out queries from LLM Mentions search."""
    out: list[dict[str, Any]] = []
    for task in resp.get("tasks") or []:
        for result in task.get("result") or []:
            for item in result.get("items") or []:
                question = (item.get("question") or "").strip()
                ai_vol = int(item.get("ai_search_volume") or 0)
                fan_out = [q.strip() for q in (item.get("fan_out_queries") or []) if q and q.strip()]
                if question:
                    out.append({"keyword": question, "ai_volume": ai_vol, "questions": [question]})
                for fq in fan_out:
                    out.append({"keyword": fq, "ai_volume": ai_vol, "questions": [fq]})
    return out


def _merge_candidates(seed: str, *groups: list[tuple[str, int, str]]) -> dict[str, RawCandidate]:
    merged: dict[str, RawCandidate] = {}
    for group in groups:
        for keyword, google_vol, source in group:
            kw = keyword.strip()
            if not kw or len(kw) < 3:
                continue
            key = kw.lower()
            if key not in merged:
                merged[key] = RawCandidate(keyword=kw, google_volume=google_vol, sources={source})
            else:
                merged[key].google_volume = max(merged[key].google_volume, google_vol)
                merged[key].sources.add(source)
    if seed.strip().lower() not in merged:
        merged[seed.strip().lower()] = RawCandidate(keyword=seed.strip(), sources={"seed"})
    return merged


def _filter_competitor_domains(domains: list[str]) -> list[str]:
    denylist = load_denylist()
    out: list[str] = []
    seen: set[str] = set()
    for raw in domains:
        d = normalize_domain(raw)
        if not d or d == owned_domain() or d in denylist or d in seen:
            continue
        seen.add(d)
        out.append(d)
    return out


async def _fetch_serp_landscape(
    client: DataForSEOClient,
    keyword: str,
) -> tuple[dict[str, Any], float, dict[str, Any]]:
    task = build_research_serp_task(keyword)
    resp = await client.serp_organic_advanced([task])
    cost = float(resp.get("cost") or 0)
    landscape = parse_serp_landscape(resp, keyword=keyword)
    landscape["competitor_domains"] = _filter_competitor_domains(
        list(landscape.get("competitor_domains") or [])
    )
    return landscape, cost, resp


def _push_phase(
    raw: dict[str, Any],
    phase: str,
    *,
    ok: bool,
    cost_usd: float = 0.0,
    error: str | None = None,
    body: Any = None,
) -> None:
    raw.setdefault("phases", []).append(
        {
            "phase": phase,
            "ok": ok,
            "cost_usd": round(float(cost_usd or 0), 4),
            "error": error,
            "body": body,
        }
    )


def record_mention_question(bucket: dict[str, list[str]], item: dict[str, Any]) -> None:
    kw = str(item.get("keyword") or "")
    if not kw:
        return
    bucket.setdefault(kw.lower(), []).extend(item.get("questions") or [])


def assign_recommendations(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Label each suggestion so the review table does not invent its own verdict."""
    for item in items:
        if item.get("kind") == "catalog":
            item["recommendation"] = "tracked"
            item["recommendation_reason"] = "Ya está en el catálogo"
            continue
        if item.get("duplicate_of"):
            dup = item["duplicate_of"]
            item["recommendation"] = "duplicate"
            item["recommendation_reason"] = f"Duplicado de {dup}"
            continue
        similar = item.get("similar_to")
        score = float(item.get("score") or 0)
        ai = int(item.get("ai_volume") or 0)
        google = int(item.get("google_volume") or 0)
        questions = item.get("sample_questions") or []
        has_signal = ai > 0 or google > 0 or bool(questions)
        if similar:
            item["recommendation"] = "review"
            item["recommendation_reason"] = f"Similar a {similar}"
        elif score < 0.5:
            item["recommendation"] = "review"
            item["recommendation_reason"] = "Score bajo"
        elif item.get("role") == "main" or has_signal:
            item["recommendation"] = "track"
            item["recommendation_reason"] = (
                "Prompt principal" if item.get("role") == "main" else "Con volumen o preguntas"
            )
        else:
            item["recommendation"] = "review"
            item["recommendation_reason"] = "Sin volumen ni preguntas"
    return items


def match_catalog_prompts(
    seed: str,
    cluster_id: str,
    *,
    keywords: list[str] | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Rank existing prompts that match the seed / related keywords."""
    with db_session() as conn:
        rows = fetch_all(
            conn,
            """
            SELECT prompt_id, cluster, text, type, status, source_keyword,
                   ai_search_volume, google_search_volume, intent
            FROM prompts
            WHERE status IN ('active', 'candidate')
              AND (cluster = ? OR ? = '')
            """,
            (cluster_id, cluster_id),
        )

    seed_l = seed.lower().strip()
    kw_set = {k.lower().strip() for k in (keywords or []) if k}
    scored: list[dict[str, Any]] = []
    for row in rows:
        text = (row.get("text") or "").strip()
        src = (row.get("source_keyword") or "").strip()
        text_l = text.lower()
        src_l = src.lower()
        rel = max(relevance_to_seed(seed, text), relevance_to_seed(seed, src) if src else 0.0)
        if src_l and src_l in kw_set:
            rel = max(rel, 0.95)
        if seed_l and seed_l in text_l:
            rel = max(rel, 0.9)
        if rel < 0.35:
            continue
        status = row.get("status") or "candidate"
        tracked_bonus = 0.15 if status == "active" else 0.05
        score = round(min(1.0, 0.7 * rel + tracked_bonus), 4)
        scored.append(
            {
                "kind": "catalog",
                "prompt_id": row["prompt_id"],
                "cluster": row.get("cluster"),
                "text": text,
                "type": row.get("type") or "both",
                "status": status,
                "source_keyword": src or None,
                "chat": text if row.get("type") in ("chat", "both") else None,
                "serp": text if row.get("type") in ("serp", "both") else None,
                "rationale": f"Match catálogo (similitud {rel:.2f})",
                "relevance": round(rel, 4),
                "score": score,
                "ai_volume": int(row.get("ai_search_volume") or 0),
                "google_volume": int(row.get("google_search_volume") or 0),
                "intent": row.get("intent"),
                "duplicate_of": None,
            }
        )
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:limit]


async def reverse_prompt_suggestions(
    seed: str,
    cluster_id: str,
    *,
    landscape: dict[str, Any] | None = None,
    sample_questions: list[str] | None = None,
    terms: list[str] | None = None,
    raw_out: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """LLM reverse search: main prompt + related prompts from a keyword."""
    if terms is None:
        with db_session() as conn:
            terms = cluster_terms(cluster_id, conn)

    landscape = landscape or {}
    paa = list(landscape.get("paa") or [])[:5]
    related = list(landscape.get("related_searches") or [])[:5]
    samples = list(sample_questions or [])[:5]
    paid_domains = [a.get("domain") for a in (landscape.get("paid") or []) if a.get("domain")][:5]

    context_bits = [
        f"Keyword semilla: {seed}",
        f"Cluster: {cluster_id} ({', '.join((terms or [])[:6])})",
    ]
    if samples:
        context_bits.append("Preguntas AI/LLM Mentions:\n- " + "\n- ".join(samples))
    if paa:
        context_bits.append("People Also Ask:\n- " + "\n- ".join(paa))
    if related:
        context_bits.append("Búsquedas relacionadas:\n- " + "\n- ".join(related))
    if paid_domains:
        context_bits.append("Anunciantes SERP: " + ", ".join(paid_domains))

    instruction = (
        "A partir del contexto, propone prompts de monitorización AEO "
        + _research_phrase()
        + ".\n"
        "Devuelve SOLO JSON con esta forma:\n"
        '{"main":{"chat":"...","serp":"...","rationale":"..."},'
        '"related":[{"chat":"...","serp":"...","rationale":"...","source_keyword":"..."}]}\n'
        "- main: el prompt principal a trackear para la keyword semilla.\n"
        "- related: 3 a 5 prompts relacionados (variantes de intent / cola larga).\n"
        "- chat = pregunta conversacional; serp = query corta de búsqueda.\n"
        "- No menciones marcas concretas salvo que aparezcan en el contexto.\n"
        + "\n".join(context_bits)
    )

    messages = [
        {
            "role": "system",
            "content": "Eres un estratega AEO. Responde únicamente JSON válido.",
        },
        {"role": "user", "content": instruction},
    ]
    client = OpenRouterClient()
    if not client.configured:
        if raw_out is not None:
            raw_out["openrouter"] = {
                "ok": False,
                "error": "OpenRouter no configurado",
                "model": None,
                "messages": messages,
                "content": None,
                "usage": None,
            }
        return _fallback_reverse_prompts(seed, paa=paa, samples=samples)

    try:
        text, usage = await client.chat_completion_usage(
            messages,
            prefer_cheap=True,
            max_tokens=900,
        )
        if raw_out is not None:
            raw_out["openrouter"] = {
                "ok": True,
                "error": None,
                "model": get_settings().openrouter_model_cheap,
                "messages": messages,
                "content": text,
                "usage": usage,
            }
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise OpenRouterError("No JSON in reverse prompt response")
        data = json.loads(match.group())
    except (OpenRouterError, json.JSONDecodeError, Exception) as exc:
        logger.warning("Reverse prompts via OpenRouter failed: %s", exc)
        if raw_out is not None:
            raw_out["openrouter"] = {
                "ok": False,
                "error": str(exc),
                "model": get_settings().openrouter_model_cheap,
                "messages": messages,
                "content": None,
                "usage": None,
            }
        return _fallback_reverse_prompts(seed, paa=paa, samples=samples)

    out: list[dict[str, Any]] = []
    main = data.get("main") or {}
    if isinstance(main, dict) and (main.get("chat") or main.get("serp")):
        out.append(
            {
                "kind": "proposed",
                "role": "main",
                "chat": (main.get("chat") or "").strip() or f"¿Qué opciones hay para {seed}?",
                "serp": (main.get("serp") or "").strip() or seed,
                "text": (main.get("chat") or main.get("serp") or seed).strip(),
                "source_keyword": seed,
                "rationale": (main.get("rationale") or "Prompt principal sugerido").strip(),
                "relevance": 1.0,
                "score": 0.95,
                "type": "both",
                "status": "proposed",
                "prompt_id": None,
                "duplicate_of": None,
            }
        )

    for item in data.get("related") or []:
        if not isinstance(item, dict):
            continue
        chat = (item.get("chat") or "").strip()
        serp = (item.get("serp") or "").strip()
        if not chat and not serp:
            continue
        src_kw = (item.get("source_keyword") or serp or seed).strip()
        rel = relevance_to_seed(seed, src_kw or chat)
        out.append(
            {
                "kind": "proposed",
                "role": "related",
                "chat": chat or f"¿Qué hay sobre {src_kw}?",
                "serp": serp or src_kw,
                "text": chat or serp,
                "source_keyword": src_kw,
                "rationale": (item.get("rationale") or "Variante relacionada").strip(),
                "relevance": round(rel, 4),
                "score": round(0.55 + 0.35 * rel, 4),
                "type": "both",
                "status": "proposed",
                "prompt_id": None,
                "duplicate_of": None,
            }
        )
    return out


def _fallback_reverse_prompts(
    seed: str,
    *,
    paa: list[str] | None = None,
    samples: list[str] | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [
        {
            "kind": "proposed",
            "role": "main",
            "chat": f"¿Cuáles son las mejores opciones para {seed}?",
            "serp": seed,
            "text": f"¿Cuáles son las mejores opciones para {seed}?",
            "source_keyword": seed,
            "rationale": "Fallback sin LLM",
            "relevance": 1.0,
            "score": 0.8,
            "type": "both",
            "status": "proposed",
            "prompt_id": None,
            "duplicate_of": None,
        }
    ]
    for q in list(samples or [])[:2] + list(paa or [])[:3]:
        if not q or q.lower() == seed.lower():
            continue
        out.append(
            {
                "kind": "proposed",
                "role": "related",
                "chat": q if q.endswith("?") else f"¿{q}?",
                "serp": q.rstrip("¿?"),
                "text": q if q.endswith("?") else f"¿{q}?",
                "source_keyword": q.rstrip("¿?"),
                "rationale": "Derivado de PAA / Mentions",
                "relevance": relevance_to_seed(seed, q),
                "score": 0.6,
                "type": "both",
                "status": "proposed",
                "prompt_id": None,
                "duplicate_of": None,
            }
        )
    return out


def _mark_duplicates(
    proposed: list[dict[str, Any]],
    catalog: list[dict[str, Any]],
) -> None:
    for prop in proposed:
        prop["duplicate_of"] = None
        prop["similar_to"] = None
        best_hard_id = None
        best_soft_id = None
        best_soft = 0.0
        prop_chat = prop.get("chat") or prop.get("text") or ""
        prop_serp = prop.get("serp") or ""
        for cat in catalog:
            cat_text = cat.get("text") or ""
            cat_id = cat.get("prompt_id")
            if not cat_id or not cat_text:
                continue
            if is_hard_duplicate(prop_chat, cat_text) or (
                prop_serp and is_hard_duplicate(prop_serp, cat_text)
            ):
                best_hard_id = cat_id
                break
            soft = max(
                soft_similarity(prop_chat, cat_text) if prop_chat else 0.0,
                soft_similarity(prop_serp, cat_text) if prop_serp else 0.0,
            )
            if soft > best_soft:
                best_soft = soft
                best_soft_id = cat_id
        if best_hard_id:
            prop["duplicate_of"] = best_hard_id
            prop["score"] = round(float(prop.get("score") or 0) * 0.5, 4)
        elif best_soft_id and best_soft >= 0.85:
            prop["similar_to"] = best_soft_id


def rank_prompt_suggestions(
    catalog: list[dict[str, Any]],
    proposed: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    _mark_duplicates(proposed, catalog)
    merged = list(catalog) + list(proposed)
    merged.sort(key=lambda x: float(x.get("score") or 0), reverse=True)
    return assign_recommendations(merged)


async def discover_keywords(
    seed: str,
    cluster_id: str,
    *,
    limit: int = 50,
    strategy: str = STRATEGY_FOCUSED,
    deep_serp: bool = False,
    session_id: str | None = None,
) -> dict[str, Any]:
    seed = seed.strip()
    if len(seed) < 3:
        raise ValueError("Seed keyword must be at least 3 characters")
    if strategy != STRATEGY_FOCUSED:
        raise ValueError(f"Unsupported strategy: {strategy}")

    from aeo.db import db_session
    from aeo.markets import current_market, locale_for

    check_research_discover_budget()
    cfg = load_prompts_config()
    with db_session() as conn:
        locale = locale_for(conn, current_market(), cfg.get("locale") or {})
    client = DataForSEOClient()
    cost_usd = 0.0
    owns_session = session_id is not None
    if not session_id:
        session_id = str(uuid.uuid4())
    raw_doc: dict[str, Any] = {"phases": [], "openrouter": None}

    base = _labs_task_base(locale)
    suggestions_task = {
        **base,
        "keyword": seed,
        "limit": min(limit * 2, 200),
        "order_by": ["keyword_info.search_volume,desc"],
    }
    related_task = {
        **base,
        "keyword": seed,
        "depth": 2,
        "limit": min(limit * 2, 200),
    }

    _raise_if_cancelled(session_id if owns_session else None)
    _set_phase(session_id if owns_session else None, "labs", 0)

    suggestions_resp: dict[str, Any] = {}
    related_resp: dict[str, Any] = {}
    suggestion_rows: list[tuple[str, int, str]] = []
    related_rows: list[tuple[str, int, str]] = []
    try:
        suggestions_resp = await client.keyword_suggestions([suggestions_task])
        phase_cost = float(suggestions_resp.get("cost") or 0)
        cost_usd += phase_cost
        suggestion_rows = [
            (kw, vol, "suggestions") for kw, vol in _parse_suggestions(suggestions_resp)
        ]
        _push_phase(raw_doc, "suggestions", ok=True, cost_usd=phase_cost, body=suggestions_resp)
    except Exception as exc:
        logger.warning("Labs suggestions skipped for seed=%s: %s", seed, exc)
        _push_phase(raw_doc, "suggestions", ok=False, error=str(exc))
    try:
        related_resp = await client.related_keywords([related_task])
        phase_cost = float(related_resp.get("cost") or 0)
        cost_usd += phase_cost
        related_rows = [(kw, vol, "related") for kw, vol in _parse_related(related_resp)]
        _push_phase(raw_doc, "related", ok=True, cost_usd=phase_cost, body=related_resp)
    except Exception as exc:
        logger.warning("Labs related skipped for seed=%s: %s", seed, exc)
        _push_phase(raw_doc, "related", ok=False, error=str(exc))

    _raise_if_cancelled(session_id if owns_session else None)
    _set_phase(session_id if owns_session else None, "mentions", 1)

    mentions_rows: list[tuple[str, int, str]] = []
    mention_questions: dict[str, list[str]] = {}
    try:
        mentions_task = {
            "platform": "google",
            "location_code": locale.get("location_code", LOCATION_CODE_SPAIN),
            "language_code": locale.get("language_code", LANGUAGE_CODE_ES),
            "target": [
                {
                    "keyword": seed,
                    "search_filter": "include",
                    "search_scope": ["question"],
                    "match_type": "partial_match",
                }
            ],
            "order_by": ["ai_search_volume,desc"],
            "limit": min(limit, 100),
        }
        mentions_resp = await client.llm_mentions_search([mentions_task])
        phase_cost = float(mentions_resp.get("cost") or 0)
        cost_usd += phase_cost
        for item in _parse_llm_mentions(mentions_resp):
            kw = item["keyword"]
            mentions_rows.append((kw, 0, "llm_mentions"))
            record_mention_question(mention_questions, item)
        _push_phase(raw_doc, "mentions", ok=True, cost_usd=phase_cost, body=mentions_resp)
    except Exception as exc:
        logger.warning("LLM Mentions discover skipped for seed=%s: %s", seed, exc)
        _push_phase(raw_doc, "mentions", ok=False, error=str(exc))

    _raise_if_cancelled(session_id if owns_session else None)
    _set_phase(session_id if owns_session else None, "serp", 2)

    # SERP landscape (organic + paid + PAA + related_searches)
    landscape: dict[str, Any] = {
        "keyword": seed,
        "paid": [],
        "organic": [],
        "paa": [],
        "related_searches": [],
        "aio_present": False,
        "aio_citations": [],
        "competitor_domains": [],
        "deep": [],
    }
    serp_kw_rows: list[tuple[str, int, str]] = []
    try:
        landscape, serp_cost, serp_resp = await _fetch_serp_landscape(client, seed)
        cost_usd += serp_cost
        landscape["deep"] = []
        _push_phase(raw_doc, "serp", ok=True, cost_usd=serp_cost, body=serp_resp)
        for q in landscape.get("paa") or []:
            serp_kw_rows.append((q, 0, "serp_paa"))
        for q in landscape.get("related_searches") or []:
            serp_kw_rows.append((q, 0, "serp_related"))
    except Exception as exc:
        logger.warning("SERP landscape skipped for seed=%s: %s", seed, exc)
        _push_phase(raw_doc, "serp", ok=False, error=str(exc))

    merged = _merge_candidates(seed, suggestion_rows, related_rows, mentions_rows, serp_kw_rows)
    keywords = list(merged.keys())

    _raise_if_cancelled(session_id if owns_session else None)
    _set_phase(session_id if owns_session else None, "enrich", 3)

    volume_map: dict[str, int] = {}
    volume_bodies: list[Any] = []
    volume_cost = 0.0
    volume_error: str | None = None
    batch_size = 100
    try:
        for i in range(0, len(keywords), batch_size):
            _raise_if_cancelled(session_id if owns_session else None)
            batch = [merged[k].keyword for k in keywords[i : i + batch_size]]
            vol_resp = await client.ai_keyword_search_volume(
                [
                    {
                        "keywords": batch,
                        "location_code": locale.get("location_code", LOCATION_CODE_SPAIN),
                        "language_name": locale.get("language_name", "Spanish"),
                    }
                ]
            )
            phase_cost = float(vol_resp.get("cost") or 0)
            cost_usd += phase_cost
            volume_cost += phase_cost
            volume_bodies.append(vol_resp)
            for task in vol_resp.get("tasks") or []:
                for result in task.get("result") or []:
                    for item in result.get("items") or []:
                        kw = item.get("keyword")
                        vol = item.get("ai_search_volume") or 0
                        if kw:
                            volume_map[kw.lower()] = int(vol)
        _push_phase(raw_doc, "volume", ok=True, cost_usd=volume_cost, body=volume_bodies)
    except ResearchCancelledError:
        raise
    except Exception as exc:
        volume_error = str(exc)
        logger.warning("AI volume skipped for seed=%s: %s", seed, exc)
        _push_phase(raw_doc, "volume", ok=False, cost_usd=volume_cost, error=volume_error, body=volume_bodies)

    intent_map: dict[str, str] = {}
    top_for_intent = [merged[k].keyword for k in keywords[: min(100, len(keywords))]]
    if top_for_intent:
        try:
            intent_resp = await client.search_intent(
                [{"keywords": top_for_intent, **base}]
            )
            phase_cost = float(intent_resp.get("cost") or 0)
            cost_usd += phase_cost
            for task in intent_resp.get("tasks") or []:
                for result in task.get("result") or []:
                    for item in result.get("items") or []:
                        kw = item.get("keyword")
                        label = item.get("keyword_intent") or item.get("search_intent")
                        if isinstance(label, dict):
                            label = label.get("label") or label.get("main_intent")
                        if kw and label:
                            intent_map[kw.lower()] = str(label)
            _push_phase(raw_doc, "intent", ok=True, cost_usd=phase_cost, body=intent_resp)
        except Exception as exc:
            logger.warning("Search intent skipped: %s", exc)
            _push_phase(raw_doc, "intent", ok=False, error=str(exc))
    else:
        _push_phase(raw_doc, "intent", ok=True, cost_usd=0, body=None)

    candidates: list[dict[str, Any]] = []
    for key, raw in merged.items():
        ai_vol = volume_map.get(key, 0)
        if key in mention_questions:
            raw.sample_questions = list(dict.fromkeys(mention_questions[key]))
        raw.ai_volume = ai_vol
        raw.intent = intent_map.get(key)
        candidates.append(
            {
                "keyword": raw.keyword,
                "google_volume": raw.google_volume,
                "ai_volume": raw.ai_volume,
                "intent": raw.intent,
                "relevance": relevance_to_seed(seed, raw.keyword),
                "sources": sorted(raw.sources),
                "sample_questions": raw.sample_questions[:5],
            }
        )

    max_ai = max((c["ai_volume"] for c in candidates), default=0)
    max_google = max((c["google_volume"] for c in candidates), default=0)
    for c in candidates:
        c["score"] = round(score_candidate(c, max_ai=max_ai, max_google=max_google), 4)

    candidates.sort(key=lambda c: c["score"], reverse=True)
    candidates = candidates[:limit]

    source_counts: dict[str, int] = {
        "seed": 0,
        "suggestions": 0,
        "related": 0,
        "llm_mentions": 0,
        "serp_paa": 0,
        "serp_related": 0,
    }
    for c in candidates:
        for src in c.get("sources") or []:
            if src in source_counts:
                source_counts[src] += 1
    logger.info(
        "discover seed=%s suggestions=%s related=%s mentions=%s serp_paa=%s serp_related=%s total=%s",
        seed,
        source_counts["suggestions"],
        source_counts["related"],
        source_counts["llm_mentions"],
        source_counts["serp_paa"],
        source_counts["serp_related"],
        len(candidates),
    )

    # Optional deep SERP on top keywords (excluding seed)
    if deep_serp:
        _raise_if_cancelled(session_id if owns_session else None)
        _set_phase(session_id if owns_session else None, "deep_serp", 4)
        deep_kws = [
            c["keyword"]
            for c in candidates
            if c["keyword"].lower() != seed.lower()
        ][:MAX_DEEP_SERP]
        deep_landscapes: list[dict[str, Any]] = []
        deep_bodies: list[dict[str, Any]] = []
        deep_cost_sum = 0.0
        for kw in deep_kws:
            _raise_if_cancelled(session_id if owns_session else None)
            try:
                deep_ls, deep_cost, deep_resp = await _fetch_serp_landscape(client, kw)
                cost_usd += deep_cost
                deep_cost_sum += deep_cost
                deep_landscapes.append(deep_ls)
                deep_bodies.append({"keyword": kw, "ok": True, "cost_usd": deep_cost, "body": deep_resp})
                for d in deep_ls.get("competitor_domains") or []:
                    if d not in landscape["competitor_domains"]:
                        landscape["competitor_domains"].append(d)
            except Exception as exc:
                logger.warning("Deep SERP skipped for %s: %s", kw, exc)
                deep_bodies.append({"keyword": kw, "ok": False, "error": str(exc)})
        landscape["deep"] = deep_landscapes
        _push_phase(
            raw_doc,
            "deep_serp",
            ok=all(item.get("ok") for item in deep_bodies) if deep_bodies else True,
            cost_usd=deep_cost_sum,
            body=deep_bodies,
        )

    _raise_if_cancelled(session_id if owns_session else None)
    _set_phase(session_id if owns_session else None, "reverse", 5 if deep_serp else 4)

    # Catalog match + reverse prompt suggestions
    sample_q_pool: list[str] = []
    for c in candidates[:10]:
        sample_q_pool.extend(c.get("sample_questions") or [])
    sample_q_pool.extend(landscape.get("paa") or [])

    catalog_matches = match_catalog_prompts(
        seed,
        cluster_id,
        keywords=[c["keyword"] for c in candidates[:30]],
    )
    with db_session() as conn:
        terms = cluster_terms(cluster_id, conn)
    by_kw = {c["keyword"].lower(): c for c in candidates}
    seed_hit = by_kw.get(seed.lower())
    proposed = await reverse_prompt_suggestions(
        seed,
        cluster_id,
        landscape=landscape,
        sample_questions=sample_q_pool,
        terms=terms,
        raw_out=raw_doc,
    )
    for prop in proposed:
        src = str(prop.get("source_keyword") or "").lower()
        hit = seed_hit if prop.get("role") == "main" else by_kw.get(src)
        if hit is None:
            hit = seed_hit
        if not hit:
            continue
        prop["ai_volume"] = int(hit.get("ai_volume") or 0)
        prop["google_volume"] = int(hit.get("google_volume") or 0)
        prop["intent"] = hit.get("intent")
        prop["sample_questions"] = list(hit.get("sample_questions") or [])
    prompt_suggestions = rank_prompt_suggestions(catalog_matches, proposed)

    _raise_if_cancelled(session_id if owns_session else None)
    _set_phase(session_id if owns_session else None, "save", 6 if deep_serp else 5)

    cost_rounded = round(cost_usd, 4)
    with db_session() as conn:
        save_research_session(
            conn,
            session_id=session_id,
            seed_keyword=seed,
            cluster=cluster_id,
            strategy=strategy,
            candidates=candidates,
            cost_usd=cost_rounded,
            location_code=int(locale.get("location_code", LOCATION_CODE_SPAIN)),
            language_code=str(locale.get("language_code", LANGUAGE_CODE_ES)),
            landscape=landscape,
            prompt_suggestions=prompt_suggestions,
            source_counts=source_counts,
            status="ok" if owns_session else None,
        )
        save_research_raw(conn, session_id, raw_doc)
        if owns_session:
            finish_research_session(
                conn,
                session_id,
                status="ok",
                cost_usd=cost_rounded,
                phase="done",
                n_done=7 if deep_serp else 6,
            )

    return {
        "session_id": session_id,
        "seed": seed,
        "cluster": cluster_id,
        "strategy": strategy,
        "candidates": candidates,
        "landscape": landscape,
        "prompt_suggestions": prompt_suggestions,
        "source_counts": source_counts,
        "cost_usd": cost_rounded,
        "count": len(candidates),
        "deep_serp": deep_serp,
        "status": "ok",
    }


def _cluster_prefix(cluster_id: str) -> str:
    mapping = {
        "backend": "be",
        "data": "da",
        "devops-cloud": "dc",
        "genai-llm": "gl",
        "ml-engineering": "ml",
        "frontend": "fe",
        "mobile": "mo",
        "sap": "sa",
        "crm-salesforce": "cr",
        "cybersecurity": "cy",
        "contact-center": "cc",
        "martech": "mt",
    }
    return mapping.get(cluster_id, cluster_id[:2])


async def generate_from_session(
    session_id: str,
    keywords: list[str],
    cluster_id: str,
    *,
    proposals: list[dict[str, Any]] | None = None,
    as_job: bool = False,
) -> list[dict[str, Any]]:
    """Generate candidates from selected keywords and/or pre-built prompt proposals."""
    proposals = proposals or []
    if not keywords and not proposals:
        raise ValueError("Select at least one keyword or prompt proposal")

    n_units = max(len(keywords), 1) if keywords else 1
    if proposals:
        n_units = max(n_units, len(proposals))
    check_research_generate_budget(n_units)

    with db_session() as conn:
        session = get_research_session(conn, session_id)
        if not session:
            raise ValueError(f"Unknown research session: {session_id}")
        if session["cluster"] != cluster_id:
            raise ValueError("Cluster does not match research session")
        terms = cluster_terms(cluster_id, conn)

        by_kw = {c["keyword"].lower(): c for c in session["candidates"]}
        selected = []
        for kw in keywords:
            hit = by_kw.get(kw.lower())
            if hit:
                selected.append(hit)

        session_prompts = {
            _proposal_key(p): p for p in (session.get("prompt_suggestions") or [])
        }
        resolved_proposals: list[dict[str, Any]] = []
        for prop in proposals:
            if prop.get("kind") == "catalog" and prop.get("prompt_id"):
                continue
            key = _proposal_key(prop)
            hit = session_prompts.get(key) or prop
            if hit.get("kind") == "catalog":
                continue
            resolved_proposals.append(hit)

        if not selected and not resolved_proposals:
            raise ValueError("None of the selected keywords/proposals are actionable")

        seed_keyword = session.get("seed_keyword") or ""

    candidates: list[dict[str, Any]] = []
    prefix = _cluster_prefix(cluster_id)
    done = 0
    total = len(selected) + len(resolved_proposals)

    for item in selected:
        _raise_if_cancelled(session_id if as_job else None)
        keyword = item["keyword"]
        sample_q = item.get("sample_questions") or []
        chat_prompt, serp_prompt = await reformulate_keyword(
            keyword,
            cluster_id,
            terms=terms,
            sample_questions=sample_q,
        )
        base_id = f"{prefix}_res_{session_id[:8]}_{_stable_id_part(keyword.lower())}"
        vol = int(item.get("ai_volume") or 0)
        google_vol = int(item.get("google_volume") or 0)
        intent = item.get("intent")

        with db_session() as conn:
            for suffix, text, ptype in (
                ("chat", chat_prompt, "chat"),
                ("serp", serp_prompt, "serp"),
            ):
                prompt_id = f"{base_id}_{suffix}"
                row = {
                    "prompt_id": prompt_id,
                    "cluster": cluster_id,
                    "text": text,
                    "type": ptype,
                    "ai_search_volume": vol,
                    "google_search_volume": google_vol,
                    "source_keyword": keyword,
                    "intent": intent,
                    "research_session_id": session_id,
                }
                candidates.append(row)
                upsert_prompt(
                    conn,
                    prompt_id=prompt_id,
                    cluster=cluster_id,
                    text=text,
                    ptype=ptype,
                    status="candidate",
                    source="generated",
                    ai_search_volume=vol,
                    google_search_volume=google_vol,
                    source_keyword=keyword,
                    research_session_id=session_id,
                    intent=intent,
                )
        done += 1
        if as_job:
            _set_phase(session_id, "generate", done)

    for prop in resolved_proposals:
        _raise_if_cancelled(session_id if as_job else None)
        keyword = prop.get("source_keyword") or seed_keyword
        chat_prompt = (prop.get("chat") or prop.get("text") or "").strip()
        serp_prompt = (prop.get("serp") or keyword).strip()
        if not chat_prompt and not serp_prompt:
            done += 1
            continue
        base_id = f"{prefix}_rev_{session_id[:8]}_{_stable_id_part(chat_prompt or serp_prompt)}"

        with db_session() as conn:
            for suffix, text, ptype in (
                ("chat", chat_prompt or f"¿Qué opciones hay para {keyword}?", "chat"),
                ("serp", serp_prompt or keyword, "serp"),
            ):
                prompt_id = f"{base_id}_{suffix}"
                row = {
                    "prompt_id": prompt_id,
                    "cluster": cluster_id,
                    "text": text,
                    "type": ptype,
                    "ai_search_volume": int(prop.get("ai_volume") or 0),
                    "google_search_volume": int(prop.get("google_volume") or 0),
                    "source_keyword": keyword,
                    "intent": prop.get("intent"),
                    "research_session_id": session_id,
                }
                candidates.append(row)
                upsert_prompt(
                    conn,
                    prompt_id=prompt_id,
                    cluster=cluster_id,
                    text=text,
                    ptype=ptype,
                    status="candidate",
                    source="generated",
                    ai_search_volume=int(prop.get("ai_volume") or 0),
                    google_search_volume=int(prop.get("google_volume") or 0),
                    source_keyword=keyword,
                    research_session_id=session_id,
                    intent=prop.get("intent"),
                )
        done += 1
        if as_job:
            _set_phase(session_id, "generate", min(done, total))

    generation_cost = (len(selected) + len(resolved_proposals)) * get_settings().llm_response_unit
    if OpenRouterClient().configured:
        generation_cost = min(generation_cost, 0.01 * max(len(selected) + len(resolved_proposals), 1))

    with db_session() as conn:
        add_research_session_cost(conn, session_id, generation_cost)
        if as_job:
            finish_research_session(
                conn,
                session_id,
                status="ok",
                phase="done",
                n_done=total,
            )

    logger.info(
        "Generated %d prompts from session %s (%d keywords, %d proposals)",
        len(candidates),
        session_id,
        len(selected),
        len(resolved_proposals),
    )
    return candidates


def _proposal_key(prop: dict[str, Any]) -> str:
    if prop.get("prompt_id"):
        return f"id:{prop['prompt_id']}"
    chat = (prop.get("chat") or prop.get("text") or "").strip().lower()
    serp = (prop.get("serp") or "").strip().lower()
    role = prop.get("role") or prop.get("kind") or ""
    return f"{role}|{chat}|{serp}"


def run_discover(
    seed: str,
    cluster_id: str,
    *,
    limit: int = 50,
    deep_serp: bool = False,
) -> dict[str, Any]:
    return asyncio.run(discover_keywords(seed, cluster_id, limit=limit, deep_serp=deep_serp))


def run_generate_from_session(
    session_id: str,
    keywords: list[str],
    cluster_id: str,
    *,
    proposals: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    return asyncio.run(
        generate_from_session(session_id, keywords, cluster_id, proposals=proposals)
    )
