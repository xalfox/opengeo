"""Live-test AEO diagnosis + recommendations (rule candidates + optional LLM enrich)."""

from __future__ import annotations

import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

from aeo.db import DbConnection, fetch_all, fetch_one
from aeo.disambiguation import (
    brand_mentioned,
    brand_name,
    is_owned_domain,
    normalize_domain,
    owned_domain,
)
from aeo.opportunity_engine import (
    FORMAT_SHARE_THRESHOLD,
    classify_and_enrich_with_llm,
    compute_impact_score,
    is_format_platform,
    looks_like_media_domain,
    persist_candidates,
    template_for,
)
from aeo.settings import get_settings

logger = logging.getLogger(__name__)

LIVE_NOTES_TAG = "live_test"
DIAGNOSIS_PREFIX = "diagnosis:"
_TRUTHY = {1, "1", True, "true", "True", "yes", "sí", "si"}


def _as_bool(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "sí", "si", "y"}
    return bool(value)


def _domain_from_ref(ref: Any) -> tuple[str, str]:
    if not isinstance(ref, dict):
        return "", ""
    domain = normalize_domain(str(ref.get("domain") or ""))
    url = str(ref.get("url") or ref.get("link") or "")
    if not domain and url:
        try:
            domain = normalize_domain(urlparse(url).netloc)
        except Exception:
            domain = ""
    return domain, url


def _refs_of(engine_payload: dict[str, Any] | None, *, serp: bool) -> list[Any]:
    if not engine_payload:
        return []
    key = "references" if serp else "sources"
    refs = engine_payload.get(key) or []
    return refs if isinstance(refs, list) else []


def _format_share(refs: list[Any]) -> float:
    domains = []
    for ref in refs:
        domain, _ = _domain_from_ref(ref)
        if domain and not is_owned_domain(domain):
            domains.append(domain)
    if not domains:
        return 0.0
    fmt = sum(1 for d in domains if is_format_platform(d))
    return fmt / len(domains)


def _engine_presence(detail: dict[str, Any]) -> dict[str, dict[str, bool]]:
    """Per-engine mention/cite flags. Keys: google_aio + llm engines."""
    out: dict[str, dict[str, bool]] = {}
    serp = detail.get("serp")
    if serp:
        cited = _as_bool(serp.get("brand_cited"))
        out["google_aio"] = {
            "mentioned": cited,
            "cited": cited,
            "aio_present": _as_bool(serp.get("aio_present")),
        }
    for row in detail.get("llm") or []:
        if not isinstance(row, dict):
            continue
        engine = str(row.get("engine") or "").strip()
        if not engine:
            continue
        out[engine] = {
            "mentioned": _as_bool(row.get("brand_mentioned")),
            "cited": _as_bool(row.get("brand_cited")),
            "mention_signal": str(row.get("mention_signal") or ""),
        }
    return out


def presence_verdict(detail: dict[str, Any]) -> str:
    """Return present | absent | partial."""
    engines = _engine_presence(detail)
    if not engines:
        return "absent"
    flags = []
    for eng, flags_map in engines.items():
        if eng == "google_aio":
            flags.append(bool(flags_map.get("cited")))
        else:
            flags.append(bool(flags_map.get("mentioned") or flags_map.get("cited")))
    if all(flags):
        return "present"
    if any(flags):
        return "partial"
    return "absent"


def build_live_diagnosis(detail: dict[str, Any]) -> list[str]:
    """Rule-based Spanish diagnosis bullets for a single PromptDetail."""
    bullets: list[str] = []
    verdict = presence_verdict(detail)
    engines = _engine_presence(detail)
    prompt = detail.get("prompt") or {}
    cluster = prompt.get("cluster") or "—"

    if verdict == "absent":
        bullets.append(
            f"{brand_name()} no aparece en ninguna respuesta analizada (cluster {cluster})."
        )
    elif verdict == "partial":
        present = [
            e
            for e, f in engines.items()
            if (f.get("cited") or f.get("mentioned"))
        ]
        missing = [
            e
            for e, f in engines.items()
            if not (f.get("cited") or f.get("mentioned"))
        ]
        bullets.append(
            f"Presencia parcial: visible en {', '.join(present) or '—'}; "
            f"ausente en {', '.join(missing) or '—f'}."
        )
    else:
        bullets.append(
            f"{brand_name()} aparece en las respuestas analizadas (cluster {cluster}). "
            "Hay margen para reforzar citabilidad y cobertura."
        )

    serp = detail.get("serp")
    if serp is not None:
        if not _as_bool(serp.get("aio_present")):
            bullets.append("Google AIO no está presente para este prompt.")
        elif not _as_bool(serp.get("brand_cited")):
            bullets.append(f"Hay AIO pero {brand_name()} no está citado en las referencias.")
            rank = serp.get("aio_rank_absolute")
            if rank is not None:
                bullets.append(f"Rank AIO absoluto: {rank}.")
        else:
            rank = serp.get("aio_rank_absolute")
            if rank is not None:
                bullets.append(f"{brand_name()} citado en AIO (rank {rank}).")

    status_by_domain: dict[str, str] = {}
    # Competitors list is domains only on detail; tracked status filled in collect.
    rival_hits: list[str] = []
    media_hits: list[str] = []
    format_hits: list[str] = []

    def _scan(refs: list[Any], competitors: Any) -> None:
        for ref in refs:
            domain, _ = _domain_from_ref(ref)
            if not domain or is_owned_domain(domain):
                continue
            if is_format_platform(domain):
                if domain not in format_hits:
                    format_hits.append(domain)
            elif looks_like_media_domain(domain):
                if domain not in media_hits:
                    media_hits.append(domain)
            elif domain not in rival_hits:
                rival_hits.append(domain)
        if isinstance(competitors, list):
            for c in competitors:
                d = normalize_domain(str(c or ""))
                if d and not is_owned_domain(d) and d not in rival_hits and not is_format_platform(d):
                    rival_hits.append(d)

    if serp:
        _scan(_refs_of(serp, serp=True), serp.get("competitors"))
        share = _format_share(_refs_of(serp, serp=True))
        if share >= FORMAT_SHARE_THRESHOLD:
            bullets.append(
                f"Las plataformas de vídeo/social concentran ~{share * 100:.0f}% de las refs AIO."
            )

    for row in detail.get("llm") or []:
        if not isinstance(row, dict):
            continue
        engine = str(row.get("engine") or "")
        mentioned = _as_bool(row.get("brand_mentioned"))
        cited = _as_bool(row.get("brand_cited"))
        signal = str(row.get("mention_signal") or "")
        if signal == "none" and not mentioned and not cited:
            # Ambiguous bare brand name may have been filtered — soft signal only if text has it
            text = str(row.get("response_text") or "").lower()
            if brand_mentioned(text):
                bullets.append(
                    f"{engine}: aparece el nombre de la marca sin anclas de marca "
                    "(posible falso positivo descartado)."
                )
        if mentioned and not cited:
            bullets.append(
                f"{engine}: {brand_name()} mencionado pero sin cita a {owned_domain()}."
            )
        if not mentioned and not cited:
            comps = row.get("competitors") or []
            if comps:
                top = ", ".join(str(c) for c in comps[:3])
                bullets.append(f"{engine}: sin {brand_name()}; competidores citados: {top}.")
        _scan(_refs_of(row, serp=False), row.get("competitors"))
        share = _format_share(_refs_of(row, serp=False))
        if share >= FORMAT_SHARE_THRESHOLD:
            bullets.append(
                f"{engine}: ~{share * 100:.0f}% de fuentes son plataformas de formato."
            )

    if rival_hits:
        bullets.append(
            "Dominios rivales en fuentes: " + ", ".join(rival_hits[:5]) + ("…" if len(rival_hits) > 5 else "") + "."
        )
    if media_hits:
        bullets.append(
            "Medios citados: " + ", ".join(media_hits[:4]) + ". Valorar PR / link building."
        )
    if format_hits and verdict != "present":
        bullets.append(
            "Fuentes de formato (vídeo/social): "
            + ", ".join(format_hits[:4])
            + ". Crear assets citables en ese formato."
        )

    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for b in bullets:
        if b not in seen:
            seen.add(b)
            unique.append(b)
    return unique[:8]


def _pick_tracked_rival(
    refs: list[Any],
    status_map: dict[str, str],
) -> tuple[str, str]:
    for ref in refs:
        domain, url = _domain_from_ref(ref)
        if not domain or is_owned_domain(domain):
            continue
        if (status_map.get(domain) or "unknown") == "tracked":
            return domain, url
    return "", ""


def _pick_media_rival(refs: list[Any]) -> tuple[str, str]:
    for ref in refs:
        domain, url = _domain_from_ref(ref)
        if not domain or is_owned_domain(domain):
            continue
        if is_format_platform(domain):
            continue
        if looks_like_media_domain(domain):
            return domain, url
    return "", ""


def _pick_any_rival(refs: list[Any], competitors: Any) -> tuple[str, str]:
    for ref in refs:
        domain, url = _domain_from_ref(ref)
        if domain and not is_owned_domain(domain) and not is_format_platform(domain):
            return domain, url
    if isinstance(competitors, list):
        for c in competitors:
            d = normalize_domain(str(c or ""))
            if d and not is_owned_domain(d) and not is_format_platform(d):
                return d, ""
    return "", ""


def _encode_diagnosis_notes(diagnosis: list[str]) -> str:
    encoded = " | ".join(diagnosis)
    return f"{LIVE_NOTES_TAG} · {DIAGNOSIS_PREFIX} {encoded}"


def _parse_diagnosis_from_notes(notes: str | None) -> list[str] | None:
    if not notes or DIAGNOSIS_PREFIX not in notes:
        return None
    raw = notes.split(DIAGNOSIS_PREFIX, 1)[1]
    # Strip trailing tags like · effort=… · llm_enriched:…
    raw = re.split(r"\s·\s(?:effort=|llm_|owned_url=)", raw, maxsplit=1)[0]
    parts = [p.strip() for p in raw.split(" | ") if p.strip()]
    return parts or None


def _already_generated(conn: DbConnection, *, run_id: str, prompt_id: str) -> list[dict[str, Any]]:
    rows = fetch_all(
        conn,
        """
        SELECT *
        FROM opportunities
        WHERE source_run_id = ?
          AND prompt_id = ?
          AND notes LIKE ?
        ORDER BY created_at ASC
        """,
        (run_id, prompt_id, f"%{LIVE_NOTES_TAG}%"),
    )
    return [dict(r) for r in rows]


def collect_live_candidates(
    conn: DbConnection,
    *,
    run_id: str,
    prompt_id: str,
    detail: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build typed opportunity candidates from a single live PromptDetail."""
    from aeo.competitors import competitor_status_map
    from aeo.opportunity_engine import _competitor_type, _owned_url_for_cluster, _prompt_commercial, _rival_factor

    if detail is None:
        from aeo.sov import get_prompt_detail

        detail = get_prompt_detail(conn, prompt_id, run_id=run_id)
    if not detail:
        return []

    prompt = detail.get("prompt") or {}
    cluster = prompt.get("cluster")
    commercial = _prompt_commercial(conn, prompt_id)
    owned_url = _owned_url_for_cluster(conn, cluster if isinstance(cluster, str) else None)
    status_map = competitor_status_map(conn)
    candidates: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def _add(
        *,
        engine: str,
        opp_type: str,
        rival_domain: str | None = None,
        cited_url: str | None = None,
        notes: str = "",
        format_share: float | None = None,
        presence_rate: float | None = None,
    ) -> None:
        key = f"{engine}|{opp_type}|{normalize_domain(rival_domain or '')}|{cited_url or 'f'}"
        if key in seen_keys:
            return
        seen_keys.add(key)
        tracked = (status_map.get(normalize_domain(rival_domain or "")) or "") == "tracked"
        impact = compute_impact_score(
            commercial=commercial,
            engine=engine,
            persistence=0.65,
            rival_f=_rival_factor(
                rival_domain,
                format_share if format_share is not None else (0.2 if rival_domain else 0.0),
                tracked=tracked,
                has_cited=bool(cited_url),
            ),
        )
        c: dict[str, Any] = {
            "prompt_id": prompt_id,
            "cluster": cluster,
            "engine": engine,
            "rival_domain": rival_domain,
            "cited_url": cited_url or None,
            "owned_url": owned_url,
            "impact_score": impact,
            "opportunity_type": opp_type,
            "source_run_id": run_id,
            "notes": notes,
            "presence_rate": presence_rate,
            "format_share": format_share,
        }
        if format_share is not None:
            c["top_competitor_share"] = format_share
        title, action = template_for(c)
        if not title:
            return
        c["title"] = title
        c["action"] = action
        candidates.append(c)

    # --- SERP / google_aio ---
    serp = detail.get("serp")
    if serp:
        refs = _refs_of(serp, serp=True)
        cited = _as_bool(serp.get("brand_cited"))
        aio_present = _as_bool(serp.get("aio_present"))
        share = _format_share(refs)
        tracked_d, tracked_u = _pick_tracked_rival(refs, status_map)
        media_d, media_u = _pick_media_rival(refs)
        any_d, any_u = _pick_any_rival(refs, serp.get("competitors"))

        if not cited:
            if tracked_d:
                _add(
                    engine="google_aio",
                    opp_type="cubrir_gap_rival",
                    rival_domain=tracked_d,
                    cited_url=tracked_u or None,
                    notes=f"Auto · live · rival citado, {brand_name()} ausente",
                )
            elif media_d:
                ctype = _competitor_type(conn, media_d)
                if looks_like_media_domain(media_d, ctype):
                    _add(
                        engine="google_aio",
                        opp_type="pr_lb_medios",
                        rival_domain=media_d,
                        cited_url=media_u or None,
                        notes=f"Auto · live · medio citado sin {brand_name()}",
                    )
            if share >= FORMAT_SHARE_THRESHOLD:
                _add(
                    engine="google_aio",
                    opp_type="format_signal",
                    format_share=share,
                    notes="Auto · live · formato dominante en refs AIO",
                )
            if not tracked_d and not media_d:
                _add(
                    engine="google_aio",
                    opp_type="gap_visibilidad",
                    rival_domain=any_d or None,
                    cited_url=any_u or None,
                    presence_rate=0.0 if aio_present else 0.0,
                    notes=(
                        f"Auto · live · AIO sin {brand_name()}"
                        if aio_present
                        else f"Auto · live · sin AIO / sin {brand_name()}"
                    ),
                )
        else:
            # Present: strengthen citability vs rivals still appearing
            if tracked_d:
                _add(
                    engine="google_aio",
                    opp_type="mejorar_contenido",
                    rival_domain=tracked_d,
                    cited_url=tracked_u or None,
                    notes=f"Auto · live · {brand_name()} citado; reforzar vs rival",
                )
            elif any_d:
                _add(
                    engine="google_aio",
                    opp_type="mejorar_contenido",
                    rival_domain=any_d,
                    cited_url=any_u or None,
                    notes=f"Auto · live · {brand_name()} citado; rival sigue en fuentes",
                )
            if share >= FORMAT_SHARE_THRESHOLD:
                _add(
                    engine="google_aio",
                    opp_type="format_signal",
                    format_share=share,
                    notes=f"Auto · live · formato fuerte pese a cita {brand_name()}",
                )

    # --- LLM engines ---
    for row in detail.get("llm") or []:
        if not isinstance(row, dict):
            continue
        engine = str(row.get("engine") or "").strip()
        if not engine:
            continue
        refs = _refs_of(row, serp=False)
        mentioned = _as_bool(row.get("brand_mentioned"))
        cited = _as_bool(row.get("brand_cited"))
        present = mentioned or cited
        share = _format_share(refs)
        tracked_d, tracked_u = _pick_tracked_rival(refs, status_map)
        media_d, media_u = _pick_media_rival(refs)
        any_d, any_u = _pick_any_rival(refs, row.get("competitors"))

        if not present:
            if tracked_d:
                _add(
                    engine=engine,
                    opp_type="cubrir_gap_rival",
                    rival_domain=tracked_d,
                    cited_url=tracked_u or None,
                    notes=f"Auto · live · {engine} rival citado, {brand_name()} ausente",
                )
            elif media_d:
                _add(
                    engine=engine,
                    opp_type="pr_lb_medios",
                    rival_domain=media_d,
                    cited_url=media_u or None,
                    notes=f"Auto · live · {engine} medio sin {brand_name()}",
                )
            if share >= FORMAT_SHARE_THRESHOLD:
                _add(
                    engine=engine,
                    opp_type="format_signal",
                    format_share=share,
                    notes=f"Auto · live · {engine} formato dominante",
                )
            if not tracked_d and not media_d:
                _add(
                    engine=engine,
                    opp_type="gap_visibilidad",
                    rival_domain=any_d or None,
                    cited_url=any_u or None,
                    presence_rate=0.0,
                    notes=f"Auto · live · {engine} sin {brand_name()}",
                )
        else:
            if mentioned and not cited:
                rival = tracked_d or any_d or None
                if rival:
                    _add(
                        engine=engine,
                        opp_type="mejorar_contenido",
                        rival_domain=rival,
                        cited_url=(tracked_u or any_u) or None,
                        notes=f"Auto · live · {engine} mention sin cite",
                    )
                else:
                    _add(
                        engine=engine,
                        opp_type="gap_visibilidad",
                        presence_rate=0.5,
                        notes=f"Auto · live · {engine} mention sin cite a dominio propio",
                    )
            elif tracked_d:
                _add(
                    engine=engine,
                    opp_type="mejorar_contenido",
                    rival_domain=tracked_d,
                    cited_url=tracked_u or None,
                    notes=f"Auto · live · {engine} presente; reforzar vs rival",
                )
            elif any_d:
                _add(
                    engine=engine,
                    opp_type="mejorar_contenido",
                    rival_domain=any_d,
                    cited_url=any_u or None,
                    notes=f"Auto · live · {engine} presente; rival en fuentes",
                )
            if share >= FORMAT_SHARE_THRESHOLD:
                _add(
                    engine=engine,
                    opp_type="format_signal",
                    format_share=share,
                    notes=f"Auto · live · {engine} formato fuerte",
                )

    return candidates


async def _refine_diagnosis_with_llm(
    diagnosis: list[str],
    detail: dict[str, Any],
    *,
    presence: str,
) -> tuple[list[str], dict[str, Any]]:
    """Optional LLM polish of diagnosis bullets. Falls back to rules on failure."""
    settings = get_settings()
    meta: dict[str, Any] = {"status": "skipped", "provider": None}
    if not settings.opp_llm_enrich:
        meta["status"] = "disabled"
        return diagnosis, meta
    if not diagnosis:
        return diagnosis, meta

    prompt = detail.get("prompt") or {}
    serp = detail.get("serp") or {}
    summary = {
        "presence": presence,
        "prompt_text": str(prompt.get("text") or "")[:400],
        "cluster": prompt.get("cluster"),
        "aio_present": _as_bool(serp.get("aio_present")) if serp else None,
        "brand_cited_aio": _as_bool(serp.get("brand_cited")) if serp else None,
        "rule_diagnosis": diagnosis,
        "engines": [
            {
                "engine": r.get("engine"),
                "mentioned": _as_bool(r.get("brand_mentioned")),
                "cited": _as_bool(r.get("brand_cited")),
                "competitors": (r.get("competitors") or [])[:5],
            }
            for r in (detail.get("llm") or [])
            if isinstance(r, dict)
        ],
    }
    user = (
        "Eres analista AEO/GEO para " + brand_name() + ". "
        "A partir del veredicto y las señales, escribe 2 a 4 bullets en español "
        f"explicando por qué {brand_name()} aparece o no, y qué priorizar. "
        "No inventes motores, rivales ni URLs. Responde SOLO JSON: "
        '{"diagnosis":["...","..."]}.\n\n'
        f"{json.dumps(summary, ensure_ascii=False)}"
    )[:2800]

    from aeo.openrouter_client import OpenRouterClient, OpenRouterError

    client = OpenRouterClient()
    if not client.configured:
        meta["status"] = "skipped"
        meta["error"] = "OPENROUTER_API_KEY not configured"
        return diagnosis, meta

    model = (settings.openrouter_model_opp or settings.openrouter_model_default or "").strip()
    if not model:
        meta["status"] = "skipped"
        meta["error"] = "no opp model"
        return diagnosis, meta

    try:
        text = await client.chat_completion(
            [{"role": "user", "content": user}],
            model=model,
            prefer_cheap=True,
            max_tokens=600,
            temperature=0.2,
        )
    except OpenRouterError as exc:
        meta["status"] = "failed"
        meta["error"] = str(exc)
        return diagnosis, meta
    except Exception as exc:
        meta["status"] = "failed"
        meta["error"] = str(exc)
        return diagnosis, meta

    try:
        # Extract JSON object
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("no JSON object")
        payload = json.loads(text[start : end + 1])
        refined = payload.get("diagnosis")
        if not isinstance(refined, list) or not refined:
            raise ValueError("empty diagnosis")
        cleaned = [str(x).strip() for x in refined if str(x).strip()][:6]
        if not cleaned:
            raise ValueError("empty cleaned")
        meta["status"] = "ok"
        meta["provider"] = "openrouter"
        return cleaned, meta
    except Exception as exc:
        meta["status"] = "failed"
        meta["error"] = f"parse: {exc}"
        return diagnosis, meta


def _public_opportunity(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "opportunity_id": row.get("opportunity_id"),
        "prompt_id": row.get("prompt_id"),
        "cluster": row.get("cluster"),
        "engine": row.get("engine"),
        "rival_domain": row.get("rival_domain"),
        "impact_score": row.get("impact_score"),
        "cited_url": row.get("cited_url"),
        "status": row.get("status"),
        "notes": row.get("notes"),
        "source_run_id": row.get("source_run_id"),
        "opportunity_type": row.get("opportunity_type"),
        "title": row.get("title"),
        "action": row.get("action"),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


async def generate_live_recommendations(
    conn: DbConnection,
    *,
    run_id: str,
    prompt_id: str,
    enrich: bool | None = None,
) -> dict[str, Any]:
    """Diagnose + create opportunities for a finished live test (idempotent)."""
    from aeo.sov import get_prompt_detail

    existing = _already_generated(conn, run_id=run_id, prompt_id=prompt_id)
    detail = get_prompt_detail(conn, prompt_id, run_id=run_id)
    if not detail:
        return {
            "presence": "absent",
            "diagnosis": ["No hay detalle del prompt para este run."],
            "opportunities": [],
            "enrich_meta": {"status": "skipped"},
            "diagnosis_meta": {"status": "skipped"},
            "created": False,
            "cached": False,
        }

    presence = presence_verdict(detail)
    diagnosis = build_live_diagnosis(detail)

    if existing:
        parsed = _parse_diagnosis_from_notes(existing[0].get("notes"))
        return {
            "presence": presence,
            "diagnosis": parsed or diagnosis,
            "opportunities": [_public_opportunity(r) for r in existing],
            "enrich_meta": {"status": "cached"},
            "diagnosis_meta": {"status": "cached"},
            "created": False,
            "cached": True,
        }

    settings = get_settings()
    do_enrich = settings.opp_llm_enrich if enrich is None else enrich
    candidates = collect_live_candidates(conn, run_id=run_id, prompt_id=prompt_id, detail=detail)

    enrich_meta: dict[str, Any] = {"status": "skipped", "provider": None, "attempts": []}
    if do_enrich and candidates:
        candidates, enrich_meta = await classify_and_enrich_with_llm(candidates)
    elif not do_enrich:
        enrich_meta = {"status": "disabled", "provider": None, "attempts": []}

    diagnosis_meta: dict[str, Any] = {"status": "skipped"}
    if do_enrich:
        diagnosis, diagnosis_meta = await _refine_diagnosis_with_llm(
            diagnosis, detail, presence=presence
        )

    diag_notes = _encode_diagnosis_notes(diagnosis)
    for c in candidates:
        notes = (c.get("notes") or "").strip()
        c["notes"] = f"{diag_notes}" + (f" · {notes}" if notes else "")

    if candidates:
        persist_result = persist_candidates(conn, candidates)
        created_rows = persist_result.get("items") or []
    else:
        # Ensure idempotency marker even with zero typed candidates:
        # create a lightweight gap_visibilidad so next poll hits cache,
        # OR skip and rebuild each time. Prefer no fake opp — use a
        # sentinel row only when we need cache. Plan: return empty opps
        # and rely on re-running collect being cheap; but then LLM would
        # re-fire. Insert a marker opportunity when empty.
        from aeo.opportunities import create_opportunity

        marker = create_opportunity(
            conn,
            {
                "prompt_id": prompt_id,
                "cluster": (detail.get("prompt") or {}).get("cluster"),
                "engine": "google_aio" if detail.get("serp") else (
                    ((detail.get("llm") or [{}])[0] or {}).get("engine") or "chatgpt"
                ),
                "impact_score": 0.2 if presence == "absent" else 0.15,
                "source_run_id": run_id,
                "opportunity_type": (
                    "gap_visibilidad" if presence != "present" else "mejorar_contenido"
                ),
                "title": (
                    f"Gap de visibilidad: sin {brand_name()} en live test"
                    if presence != "present"
                    else "Mejorar contenido: reforzar presencia live"
                ),
                "action": (
                    "Cubrir este prompt con contenido citable propio y re-testear en Live."
                    if presence != "present"
                    else "Reforzar citas y contenido propio; re-testear en Live."
                ),
                "notes": diag_notes + " · marker=live_empty_candidates",
                "status": "open",
            },
        )
        created_rows = [marker]
        persist_result = {"created": 1, "skipped": 0, "items": created_rows}

    # Re-read with live tag for consistent shape
    final_rows = _already_generated(conn, run_id=run_id, prompt_id=prompt_id) or created_rows

    logger.info(
        "Live recommendations run=%s prompt=%s presence=%s created=%s cached=0 llm=%s",
        run_id,
        prompt_id,
        presence,
        len(created_rows),
        enrich_meta.get("status"),
    )
    return {
        "presence": presence,
        "diagnosis": diagnosis,
        "opportunities": [_public_opportunity(r) for r in final_rows],
        "enrich_meta": enrich_meta,
        "diagnosis_meta": diagnosis_meta,
        "created": True,
        "cached": False,
        "persist": {
            "created": persist_result.get("created"),
            "skipped": persist_result.get("skipped"),
        },
    }


async def ensure_live_analysis(
    conn: DbConnection,
    *,
    run_id: str,
    prompt_id: str,
) -> dict[str, Any]:
    """Idempotent entry used by live poll."""
    return await generate_live_recommendations(conn, run_id=run_id, prompt_id=prompt_id)
