from __future__ import annotations

import logging
from datetime import date
from typing import Any

from aeo.disambiguation import classify, extract_domains_from_sources
from aeo.settings import brand_anchors, cluster_terms, get_settings
from aeo.url_resolve import normalize_citation

logger = logging.getLogger(__name__)

DEFAULT_MODELS = {
    # gpt-4o removed from DataForSEO account catalogs (40501 Invalid Field model_name).
    "chat_gpt": "gpt-4.1",
    "perplexity": "sonar",
    "gemini": "gemini-2.5-flash",
}

# Engines that benefit from live web citations for AEO scoring.
WEB_SEARCH_ENGINES = frozenset({"chat_gpt", "gemini"})

MAX_PROMPT_CHARS = 500

# DataForSEO / pipeline use chat_gpt; llm_responses.engine stores chatgpt.
_ENGINE_STORAGE_ALIASES = {
    "chat_gpt": "chatgpt",
    "chatgpt": "chatgpt",
}


def normalize_llm_engine(engine: str) -> str:
    """Canonical engine id as stored in llm_responses (and used in coverage checks)."""
    e = (engine or "").strip()
    return _ENGINE_STORAGE_ALIASES.get(e, e)


def resolve_llm_model(engine: str, model: str | None = None) -> str:
    """Resolve the DataForSEO model_name for an LLM engine."""
    if model:
        return model
    settings = get_settings()
    if engine in ("chat_gpt", "chatgpt"):
        override = (settings.llm_chatgpt_model or "").strip()
        if override:
            return override
        return DEFAULT_MODELS["chat_gpt"]
    if engine == "gemini":
        override = (settings.llm_gemini_model or "").strip()
        if override:
            return override
    if engine in DEFAULT_MODELS:
        return DEFAULT_MODELS[engine]
    raise ValueError(f"No default model configured for LLM engine {engine!r}")


def build_llm_task(prompt: dict[str, Any], engine: str, model: str | None = None) -> tuple[dict[str, Any], bool]:
    """Build DataForSEO LLM task. Returns (task, geo_applied)."""
    from aeo.cohort import apply_llm_geo

    model_name = resolve_llm_model(engine, model)
    text = (prompt["text"] or "")[:MAX_PROMPT_CHARS]
    task: dict[str, Any] = {
        "user_prompt": text,
        "model_name": model_name,
        "tag": f"cluster:{prompt['cluster']}|prompt:{prompt['prompt_id']}|engine:{engine}",
    }
    if engine in WEB_SEARCH_ENGINES:
        task["web_search"] = True
    geo_applied = apply_llm_geo(task, prompt, engine)
    return task, geo_applied


def parse_llm_response(
    api_response: dict[str, Any],
    *,
    run_id: str,
    prompt: dict[str, Any],
    engine: str,
    snapshot_date: str | None = None,
    geo_applied: bool = False,
) -> dict[str, Any]:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort, normalize_country

    snapshot = snapshot_date or date.today().isoformat()
    anchors = brand_anchors()
    terms = cluster_terms(prompt["cluster"])

    response_text = ""
    sources: list[dict[str, Any]] = []
    model = None

    for task in api_response.get("tasks") or []:
        for result in task.get("result") or []:
            model = result.get("model_name") or model
            response_text = _extract_response_text(result) or response_text
            sources.extend(_extract_sources(result))

    mentioned, cited, signal = classify(response_text, sources, terms, anchors)
    competitors = extract_domains_from_sources(sources)
    country = prompt.get("country")
    return {
        "run_id": run_id,
        "prompt_id": prompt["prompt_id"],
        "cluster": prompt["cluster"],
        "engine": normalize_llm_engine(engine),
        "model": model,
        "prompt": prompt["text"],
        "snapshot_date": snapshot,
        "response_text": response_text,
        "sources": sources,
        "brand_mentioned": 1 if mentioned else 0,
        "brand_cited": 1 if cited else 0,
        "mention_signal": signal,
        "competitors": competitors,
        "cohort": normalize_cohort(prompt.get("cohort") or DEFAULT_COHORT),
        "country": normalize_country(country) if country else None,
        "geo_applied": bool(geo_applied),
    }


def _sections_from_item(item: dict[str, Any]) -> list[dict[str, Any]]:
    """DataForSEO returns sections under item.message (legacy) or directly on item."""
    message = item.get("message") or {}
    return message.get("sections") or item.get("sections") or []


def _extract_response_text(result: dict[str, Any]) -> str:
    if result.get("response_text"):
        return result["response_text"]
    if result.get("text"):
        return result["text"]
    if result.get("markdown"):
        return result["markdown"]

    parts: list[str] = []
    for item in result.get("items") or []:
        for section in _sections_from_item(item):
            if section.get("type") == "text" and section.get("text"):
                parts.append(section["text"])
    return "\n".join(parts)


def _extract_sources(result: dict[str, Any]) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    for src in result.get("sources") or result.get("references") or []:
        normalized = _normalize_source(src)
        if normalized:
            sources.append(normalized)

    for item in result.get("items") or []:
        for section in _sections_from_item(item):
            for ann in section.get("annotations") or []:
                normalized = _normalize_source(ann)
                if normalized:
                    sources.append(normalized)
    return sources


def _normalize_source(src: dict[str, Any]) -> dict[str, Any] | None:
    return normalize_citation(src, url_keys=("url", "link", "source"))
