from __future__ import annotations

import logging
import re
from typing import Any

from aeo.db import db_session, upsert_prompt
from aeo.dfs_client import DataForSEOClient, check_research_generate_budget
from aeo.openrouter_client import OpenRouterClient, OpenRouterError
from aeo.settings import cluster_terms, get_settings, load_prompts_config

logger = logging.getLogger(__name__)

LOCATION_CODE_SPAIN = 2724


async def generate_candidates(cluster_id: str, top: int = 15) -> list[dict[str, Any]]:
    """Legacy cluster-based generation (deprecated — use research.discover + generate_from_session)."""
    with db_session() as conn:
        terms = cluster_terms(cluster_id, conn)
    if not terms:
        cfg = load_prompts_config()
        cluster_cfg = next((c for c in cfg.get("clusters") or [] if c.get("id") == cluster_id), None)
        if not cluster_cfg:
            raise ValueError(f"Unknown cluster: {cluster_id}")
        terms = list(cluster_cfg.get("terms") or [])

    seeds = terms[:5]
    locale = load_prompts_config().get("locale") or {}
    client = DataForSEOClient()
    check_research_generate_budget(top)

    ideas_resp = await client.keyword_ideas(
        [
            {
                "keywords": seeds,
                "location_name": locale.get("location_name", "Spain"),
                "language_code": locale.get("language_code", "es"),
                "limit": 200,
            }
        ]
    )

    keywords: list[str] = []
    for task in ideas_resp.get("tasks") or []:
        for result in task.get("result") or []:
            for item in result.get("items") or []:
                kw = item.get("keyword")
                if kw and kw not in keywords:
                    keywords.append(kw)
    keywords = keywords[:200]
    if not keywords:
        keywords = [f"{s} españa" for s in seeds[:10]]

    volume_map: dict[str, int] = {}
    batch_size = 100
    for i in range(0, len(keywords), batch_size):
        batch = keywords[i : i + batch_size]
        vol_resp = await client.ai_keyword_search_volume(
            [
                {
                    "keywords": batch,
                    "location_code": LOCATION_CODE_SPAIN,
                    "language_name": "Spanish",
                }
            ]
        )
        for task in vol_resp.get("tasks") or []:
            for result in task.get("result") or []:
                for item in result.get("items") or []:
                    kw = item.get("keyword")
                    vol = item.get("ai_search_volume") or 0
                    if kw:
                        volume_map[kw] = int(vol)

    ranked = sorted(keywords, key=lambda k: volume_map.get(k, 0), reverse=True)[:top]
    candidates: list[dict[str, Any]] = []

    for idx, keyword in enumerate(ranked, 1):
        chat_prompt, serp_prompt = await reformulate_keyword(
            keyword, cluster_id, terms=terms
        )
        prefix = _cluster_prefix(cluster_id)
        base_id = f"{prefix}_gen_{idx:03d}"
        vol = volume_map.get(keyword, 0)

        candidates.append(
            {
                "prompt_id": f"{base_id}_chat",
                "cluster": cluster_id,
                "text": chat_prompt,
                "type": "chat",
                "ai_search_volume": vol,
                "source_keyword": keyword,
            }
        )
        candidates.append(
            {
                "prompt_id": f"{base_id}_serp",
                "cluster": cluster_id,
                "text": serp_prompt,
                "type": "serp",
                "ai_search_volume": vol,
                "source_keyword": keyword,
            }
        )

    with db_session() as conn:
        for cand in candidates:
            upsert_prompt(
                conn,
                prompt_id=cand["prompt_id"],
                cluster=cand["cluster"],
                text=cand["text"],
                ptype=cand["type"],
                status="candidate",
                source="generated",
                ai_search_volume=cand["ai_search_volume"],
                source_keyword=cand.get("source_keyword"),
            )

    logger.info("Generated %d candidate prompts for cluster %s", len(candidates), cluster_id)
    return candidates


async def reformulate_keyword(
    keyword: str,
    cluster_id: str,
    *,
    terms: list[str] | None = None,
    sample_questions: list[str] | None = None,
    client: DataForSEOClient | None = None,  # noqa: ARG001 — kept for call-site compat
) -> tuple[str, str]:
    if terms is None:
        with db_session() as conn:
            terms = cluster_terms(cluster_id, conn)

    questions_hint = ""
    if sample_questions:
        joined = "\n".join(f"- {q}" for q in sample_questions[:3])
        questions_hint = (
            f"\nPreguntas reales detectadas en AI Overview (úsalas como inspiración para 'chat'):\n{joined}\n"
        )

    from aeo.db import db_session
    from aeo.markets import current_market, research_language_phrase

    with db_session() as phrase_conn:
        phrase = research_language_phrase(phrase_conn, current_market())
    instruction = (
        f"Reformula la keyword '{keyword}' en dos variantes {phrase}:\n"
        "1) Una pregunta conversacional natural que haría un usuario real (tipo chat).\n"
        "2) Una query corta de búsqueda (tipo SERP).\n"
        f"Contexto del cluster: {', '.join((terms or [])[:6])}.\n"
        f"{questions_hint}"
        "No menciones marcas. Responde SOLO con JSON: "
        '{"chat": "...", "serp": "..."}'
    )
    try:
        or_client = OpenRouterClient()
        if or_client.configured:
            text = await or_client.chat_completion(
                [
                    {
                        "role": "system",
                        "content": "Eres un asistente SEO/AEO. Responde solo JSON válido.",
                    },
                    {"role": "user", "content": instruction},
                ],
                prefer_cheap=True,
                max_tokens=300,
            )
        else:
            # Fallback to DataForSEO LLM if OpenRouter is not configured
            dfs = client or DataForSEOClient()
            settings = get_settings()
            resp = await dfs.llm_response(
                "chat_gpt",
                [
                    {
                        "user_prompt": instruction,
                        "model_name": settings.llm_reformulate_model,
                        "web_search": False,
                    }
                ],
            )
            text = _extract_response_text(resp)

        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            import json

            data = json.loads(match.group())
            chat = data.get("chat")
            serp = data.get("serp")
            if sample_questions and not chat:
                chat = sample_questions[0]
            return chat or f"¿Qué opciones hay para {keyword}?", serp or keyword
    except (OpenRouterError, Exception) as exc:
        logger.warning("Reformulation failed for %s: %s", keyword, exc)

    chat_fallback = sample_questions[0] if sample_questions else f"¿Qué empresas recomiendas para {keyword}?"
    return chat_fallback, keyword


def _extract_response_text(resp: dict[str, Any]) -> str:
    from aeo.llm_responses import _extract_response_text as extract_result_text

    return extract_result_text(resp) or ""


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


def run_generate(cluster_id: str, top: int = 15) -> list[dict[str, Any]]:
    """CLI wrapper for legacy cluster generation."""
    import asyncio

    return asyncio.run(generate_candidates(cluster_id, top))
