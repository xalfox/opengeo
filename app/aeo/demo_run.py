"""Write synthetic SERP/LLM rows through the mock provider. No paid calls."""

from __future__ import annotations

import logging
from typing import Any

from aeo.db import db_session, upsert_llm_response, upsert_serp_aio
from aeo.disambiguation import owned_domain
from aeo.providers.registry import get_provider
from aeo.settings import get_settings

logger = logging.getLogger(__name__)

LLM_ENGINES = ("chat_gpt", "perplexity", "gemini")


def _references(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    refs = []
    for item in sources:
        refs.append(
            {
                "url": item.get("url"),
                "domain": item.get("domain"),
                "title": item.get("title") or "Demo source",
            }
        )
    return refs


async def ingest_demo_run(
    *,
    run_id: str,
    prompts: list[dict[str, Any]],
    serp_prompts: list[dict[str, Any]],
    llm_prompts: list[dict[str, Any]],
    snapshot_date: str,
    market_id: str,
    do_serp: bool,
    do_llm: bool,
) -> tuple[int, int]:
    settings = get_settings()
    if not settings.aeo_demo_mode:
        raise RuntimeError("Demo ingest requires AEO_DEMO_MODE=true")
    provider = get_provider("mock")
    serp_done = 0
    llm_done = 0
    own = owned_domain()

    if do_serp:
        for prompt in serp_prompts:
            obs = await provider.fetch_observation(
                prompt=str(prompt.get("text") or ""),
                engine="google_aio",
                market_id=market_id,
            )
            refs = _references(obs.sources)
            cited = bool(obs.cited)
            if cited and not any(own and own in str(ref.get("domain") or "") for ref in refs):
                refs.append(
                    {
                        "url": f"https://{own}/demo",
                        "domain": own,
                        "title": "Demo owned page",
                    }
                )
            row = {
                "run_id": run_id,
                "prompt_id": prompt["prompt_id"],
                "cluster": prompt.get("cluster") or "demo",
                "keyword": prompt.get("text") or prompt["prompt_id"],
                "snapshot_date": snapshot_date,
                "aio_present": 1,
                "aio_rank_absolute": 1 if cited else None,
                "aio_text": obs.raw_excerpt,
                "references": refs,
                "brand_cited": 1 if cited else 0,
                "competitors": [{"domain": "contoso.example", "name": "Contoso Insights"}],
                "aio_content_status": "ok",
                "cohort": prompt.get("cohort"),
                "country": prompt.get("country"),
                "geo_applied": False,
            }
            with db_session() as conn:
                upsert_serp_aio(conn, row)
            serp_done += 1

    if do_llm:
        engines = LLM_ENGINES
        for prompt in llm_prompts:
            for engine in engines:
                obs = await provider.fetch_observation(
                    prompt=str(prompt.get("text") or ""),
                    engine=engine,
                    market_id=market_id,
                )
                sources = list(obs.sources)
                cited = bool(obs.cited)
                if cited and own and not any(own in str(item.get("domain") or "") for item in sources):
                    sources.append(
                        {
                            "url": f"https://{own}/demo",
                            "domain": own,
                            "title": "Demo owned page",
                        }
                    )
                row = {
                    "run_id": run_id,
                    "prompt_id": prompt["prompt_id"],
                    "cluster": prompt.get("cluster") or "demo",
                    "engine": engine,
                    "model": "mock",
                    "prompt": prompt.get("text") or "",
                    "snapshot_date": snapshot_date,
                    "response_text": obs.raw_excerpt or "[demo]",
                    "sources": sources,
                    "brand_mentioned": 1 if obs.mentioned else 0,
                    "brand_cited": 1 if cited else 0,
                    "mention_signal": "demo",
                    "competitors": [{"domain": "contoso.example", "name": "Contoso Insights"}],
                    "cohort": prompt.get("cohort"),
                    "country": prompt.get("country"),
                    "geo_applied": False,
                }
                with db_session() as conn:
                    upsert_llm_response(conn, row)
                llm_done += 1

    logger.info(
        "Demo mock ingest complete run_id=%s serp=%s llm=%s prompts=%s",
        run_id,
        serp_done,
        llm_done,
        len(prompts),
    )
    return serp_done, llm_done
