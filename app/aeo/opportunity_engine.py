"""Post-run opportunity generation: rule candidates + optional LLM enrichment."""

from __future__ import annotations

import json
import logging
import math
import re
from typing import Any

from aeo.db import DbConnection, db_session, fetch_all, fetch_one
from aeo.disambiguation import brand_name, is_owned_domain, normalize_domain
from aeo.opportunities import (
    OPP_TYPES,
    create_opportunity,
    find_open_opportunity,
)
from aeo.settings import get_settings
from aeo.sql_dialect import parse_json_field

logger = logging.getLogger(__name__)

# Editorial / press only — platforms (youtube, linkedin, …) are format_signal, not PR rivals.
MEDIA_DOMAIN_HINTS = frozenset(
    {
        "elpais",
        "elmundo",
        "expansion",
        "elespanol",
        "lavanguardia",
        "abc",
        "forbes",
        "techcrunch",
        "medium",
        "substack",
        "wired",
        "businessinsider",
        "reuters",
        "bloomberg",
        "nytimes",
        "theguardian",
        "ft",
        "wsj",
        "xataka",
        "genbeta",
        "hipertextual",
        "elconfidencial",
        "cincodias",
        "larazon",
        "20minutos",
        "publico",
        "infobae",
        "bbc",
        "cnn",
    }
)

FORMAT_PLATFORM_DOMAINS = frozenset(
    {
        "youtube.com",
        "youtu.be",
        "tiktok.com",
        "instagram.com",
        "linkedin.com",
        "twitter.com",
        "x.com",
        "vimeo.com",
    }
)

TYPE_LABELS = {
    "mejorar_contenido": "Mejorar contenido",
    "pr_lb_medios": "PR / LB con medios",
    "replicar_estrategia": "Replicar estrategia",
    "recuperar_caida": "Recuperar caída",
    "gap_visibilidad": "Gap de visibilidad",
    "format_signal": "Señal de formato",
    "cubrir_gap_rival": "Cubrir gap de rival",
    "dominio_emergente": "Dominio emergente a valorar",
}

# Higher = preferred when collapsing multiple types into one row.
TYPE_PRIORITY = {
    "recuperar_caida": 60,
    "mejorar_contenido": 50,
    "replicar_estrategia": 40,
    "pr_lb_medios": 30,
    "gap_visibilidad": 20,
    "format_signal": 10,
    "cubrir_gap_rival": 55,
    "dominio_emergente": 15,
}

ENGINE_WEIGHTS = {
    "google_aio": 1.0,
    "gemini": 0.65,
    "chatgpt": 0.65,
    "perplexity": 0.55,
}

DROP_DELTA_THRESHOLD = -0.15
RIVAL_SHARE_THRESHOLD = 0.25
DEFAULT_GAP_THRESHOLD = 0.3
# R4 (Ronda 7): discovered domains need this many prompt appearances
# to surface as "dominio_emergente".
DOMINIO_EMERGENTE_MIN_PRESENCE = 3
FORMAT_SHARE_THRESHOLD = 0.25
PERSISTENCE_LOOKBACK = 3
DROP_CONSECUTIVE_N = 2


def looks_like_media_domain(domain: str | None, competitor_type: str | None = None) -> bool:
    if competitor_type and str(competitor_type).strip().lower() in {
        "media",
        "publisher",
        "press",
        "pr",
        "lb",
        "linkbuilding",
    }:
        return True
    d = normalize_domain(domain or "")
    if not d or is_format_platform(d):
        return False
    base = d.split(".")[0]
    if base in MEDIA_DOMAIN_HINTS or d in MEDIA_DOMAIN_HINTS:
        return True
    for hint in MEDIA_DOMAIN_HINTS:
        if hint in d:
            return True
    return False


def is_format_platform(domain: str | None) -> bool:
    d = normalize_domain(domain or "")
    if not d:
        return False
    if d in FORMAT_PLATFORM_DOMAINS:
        return True
    return any(d == p or d.endswith(f".{p}") for p in FORMAT_PLATFORM_DOMAINS)


def template_for(candidate: dict[str, Any]) -> tuple[str, str]:
    """Return (title, action) Spanish templates for a candidate."""
    opp_type = candidate.get("opportunity_type") or "gap_visibilidad"
    cluster = candidate.get("cluster") or "—"
    engine = candidate.get("engine") or "—"
    rival_raw = normalize_domain(candidate.get("rival_domain") or "") or str(
        candidate.get("rival_domain") or ""
    ).strip()
    rival = rival_raw or None
    label = TYPE_LABELS.get(opp_type, opp_type)

    if opp_type == "recuperar_caida":
        delta = candidate.get("delta")
        delta_s = ""
        if isinstance(delta, (int, float)) and abs(float(delta)) < 0.995:
            delta_s = f" ({delta * 100:+.1f} pp)"
        title = f"{label}: caída en {engine}{delta_s}"
        action = (
            f"Revisar respuesta y fuentes del prompt en {engine}; "
            f"actualizar contenido citable y re-testear."
        )
    elif opp_type == "mejorar_contenido":
        if not rival:
            return "", ""
        title = f"{label}: citabilidad vs {rival}"
        url = candidate.get("cited_url")
        action = (
            f"Mejorar/crear contenido citable frente a {rival}"
            + (f" (ref: {url})" if url else "")
            + f" en cluster {cluster}."
        )
    elif opp_type == "pr_lb_medios":
        if not rival:
            return "", ""
        title = f"{label}: {rival}"
        action = (
            f"Explorar PR o link building con {rival} "
            f"(aparece citado en {engine} / {cluster})."
        )
    elif opp_type == "replicar_estrategia":
        if not rival:
            return "", ""
        share = candidate.get("top_competitor_share")
        share_s = f" ({share * 100:.0f}% share)" if isinstance(share, (int, float)) else ""
        title = f"{label}: {rival}{share_s} en {cluster}"
        action = (
            f"Analizar ángulos y fuentes de {rival} en {cluster}/{engine} "
            f"y replicar con contenido propio."
        )
    elif opp_type == "cubrir_gap_rival":
        if not rival:
            return "", ""
        url = candidate.get("cited_url")
        owned = candidate.get("owned_url")
        title = f"{label}: {rival} en {cluster}"
        action = (
            f"{brand_name()} no aparece y {rival} sí. Cubrir el prompt con contenido citable"
            + (f" (rival: {url})" if url else "")
            + (f". URL propia a reforzar: {owned}" if owned else ".")
        )
    elif opp_type == "dominio_emergente":
        if not rival:
            return "", ""
        presence = candidate.get("emergente_presence") or 0
        presence_s = f" ({presence} prompts)" if presence else ""
        title = f"{label}: {rival}{presence_s} en {cluster}"
        action = (
            f"Dominio descubierto (no tracked) citado {presence or 'varias'} veces "
            f"en {cluster}/{engine}. Valorar si entra al radar de competidores."
        )
    elif opp_type == "format_signal":
        share = candidate.get("format_share") or candidate.get("top_competitor_share")
        share_s = f" ({share * 100:.0f}% share)" if isinstance(share, (int, float)) else ""
        title = f"{label}: vídeo/plataforma{share_s} en {cluster}"
        action = (
            f"El formato vídeo/plataforma se come el espacio de citación en {cluster}/{engine}. "
            f"Crear o optimizar assets de vídeo citable (no PR con la plataforma)."
        )
    else:
        presence = candidate.get("presence_rate")
        presence_s = f" ({presence * 100:.0f}% presence)" if isinstance(presence, (int, float)) else ""
        title = f"{label}: {cluster}/{engine}{presence_s}"
        action = (
            f"Cerrar gap de visibilidad en {cluster} · {engine}"
            + (f" frente a {rival}" if candidate.get("rival_domain") else "")
            + "."
        )
    return title[:160], action[:400]


def _sample_prompt_for_gap(
    conn: DbConnection,
    *,
    cluster: str,
    engine: str,
    run_id: str | None,
) -> dict[str, Any] | None:
    from aeo.sov import get_gap_prompts

    detail = get_gap_prompts(
        conn,
        cluster=cluster,
        engine=engine,
        run_id=run_id,
        latest_run=not run_id,
        allow_partial=True,
        limit=5,
    )
    prompts = detail.get("prompts") or []
    if not prompts:
        return None
    return prompts[0]


def _rival_cited_url(
    conn: DbConnection,
    *,
    run_id: str | None,
    cluster: str,
    engine: str,
    rival_domain: str,
) -> str | None:
    if not run_id or not rival_domain:
        return None
    rival = normalize_domain(rival_domain)
    if engine == "google_aio":
        rows = fetch_all(
            conn,
            """
            SELECT references_json FROM serp_aio
            WHERE run_id = ? AND cluster = ?
              AND COALESCE(aio_content_status, 'ok') != 'async_pending'
            LIMIT 40
            """,
            (run_id, cluster),
        )
        for row in rows:
            for ref in parse_json_field(row.get("references_json")) or []:
                url = ref.get("url") or ref.get("domain") or ""
                if rival and rival in normalize_domain(url):
                    return url if url.startswith("http") else None
    else:
        rows = fetch_all(
            conn,
            """
            SELECT sources_json FROM llm_responses
            WHERE run_id = ? AND cluster = ? AND engine = ?
            LIMIT 40
            """,
            (run_id, cluster, engine),
        )
        for row in rows:
            for src in parse_json_field(row.get("sources_json")) or []:
                url = src.get("url") or src.get("domain") or ""
                if rival and rival in normalize_domain(url):
                    return url if url.startswith("http") else None
    return None


def _competitor_type(conn: DbConnection, domain: str | None) -> str | None:
    if not domain:
        return None
    row = fetch_one(
        conn,
        "SELECT competitor_type FROM competitors WHERE domain = ?",
        (normalize_domain(domain),),
    )
    return (row or {}).get("competitor_type")


def _prompt_commercial(conn: DbConnection, prompt_id: str) -> float:
    row = fetch_one(
        conn,
        "SELECT ai_search_volume, business_weight FROM prompts WHERE prompt_id = ?",
        (prompt_id,),
    )
    if not row:
        return 0.4
    bw = row.get("business_weight")
    if bw is not None:
        try:
            return max(0.15, min(1.0, float(bw)))
        except (TypeError, ValueError):
            pass
    vol = row.get("ai_search_volume")
    if vol is None:
        return 0.4
    try:
        v = float(vol)
    except (TypeError, ValueError):
        return 0.4
    if v <= 0:
        return 0.35
    # log1p scale into ~0.35–0.95
    return max(0.35, min(0.95, 0.35 + 0.15 * math.log1p(v)))


def _engine_weight(engine: str | None) -> float:
    return ENGINE_WEIGHTS.get(str(engine or ""), 0.6)


def _rival_factor(
    rival: str | None,
    rival_share: float,
    *,
    tracked: bool,
    has_cited: bool,
) -> float:
    if not rival:
        return 0.25
    base = 0.35 + 0.65 * max(0.0, min(1.0, rival_share))
    if tracked:
        base = min(1.0, base + 0.08)
    if has_cited:
        base = min(1.0, base + 0.05)
    return base


def _persistence_factor(
    conn: DbConnection,
    *,
    prompt_id: str,
    engine: str,
    serp_run_id: str | None,
    llm_run_id: str | None,
    gap_threshold: float = DEFAULT_GAP_THRESHOLD,
) -> float:
    """Fraction of last K known observations below gap threshold (min 0.5 if only one)."""
    from aeo.sov import _previous_ok_run_id, _prompt_presence_map_for_run

    rates: list[float] = []
    serp = serp_run_id
    llm = llm_run_id
    for _ in range(PERSISTENCE_LOOKBACK):
        if not serp and not llm:
            break
        pmap = _prompt_presence_map_for_run(conn, serp_run_id=serp, llm_run_id=llm)
        row = pmap.get(prompt_id)
        if row and int(row.get("observations") or 0) > 0:
            if engine == "google_aio":
                eng = (row.get("engines") or {}).get("google_aio")
                if eng is not None:
                    rates.append(1.0 if eng else 0.0)
                else:
                    rates.append(float(row.get("presence_rate") or 0))
            else:
                eng = (row.get("engines") or {}).get(engine)
                if eng is not None:
                    rates.append(1.0 if eng else 0.0)
                else:
                    rates.append(float(row.get("presence_rate") or 0))
        serp = _previous_ok_run_id(conn, before_run_id=serp, serp=True) if serp else None
        llm = _previous_ok_run_id(conn, before_run_id=llm, llm=True) if llm else None

    if not rates:
        return 0.5
    low = sum(1 for r in rates if r < gap_threshold)
    frac = low / len(rates)
    if len(rates) == 1:
        return max(0.5, frac)
    return max(0.35, min(1.0, frac))


def compute_impact_score(
    *,
    commercial: float,
    engine: str | None,
    persistence: float,
    rival_f: float,
) -> float:
    raw = commercial * _engine_weight(engine) * persistence * rival_f
    return round(max(0.05, min(0.98, raw)), 4)


def opportunity_dedup_key(
    *,
    opportunity_type: str | None = None,
    cited_url: str | None = None,
    owned_url: str | None = None,
    rival_domain: str | None = None,
    prompt_id: str | None = None,
) -> str:
    """Canonical dedup: tipo + URL + rival + prompt (Ronda 4 F4)."""
    from aeo.url_resolve import canonical_page

    url = canonical_page(str(cited_url or owned_url or ""))
    rival = normalize_domain(rival_domain or "") or ""
    return f"{opportunity_type or ''}|{url}|{rival}|{prompt_id or ''}"


def _candidate_key(c: dict[str, Any]) -> str:
    """Dedup key for merge/persist: tipo|url|rival|prompt."""
    return opportunity_dedup_key(
        opportunity_type=str(c.get("opportunity_type") or "") or None,
        cited_url=c.get("cited_url"),
        owned_url=c.get("owned_url"),
        rival_domain=c.get("rival_domain"),
        prompt_id=str(c.get("prompt_id") or "") or None,
    )


def _merge_type_notes(existing_notes: str | None, types: list[str]) -> str:
    base = (existing_notes or "").strip()
    tag = f"types={','.join(types)}"
    if "types=" in base:
        base = re.sub(r"types=[^\s·]+", tag, base)
        return base
    if base:
        return f"{base} · {tag}"
    return tag


def _pick_primary_type(types: list[str]) -> str:
    return max(types, key=lambda t: TYPE_PRIORITY.get(t, 0))


def _format_platform_share(
    conn: DbConnection,
    *,
    run_id: str | None,
    cluster: str,
    engine: str,
) -> tuple[float, str | None]:
    """Share of citations from video/social platforms; returns (share, top_platform)."""
    if not run_id:
        return 0.0, None
    from aeo.sql_dialect import cited_domains_cte, cited_domains_params

    params = cited_domains_params(
        run_id=run_id,
        cluster=cluster,
        serp_only_engine=engine,
        engine=engine,
    )
    rows = fetch_all(
        conn,
        cited_domains_cte(
            run_id=run_id,
            cluster=cluster,
            serp_only_engine=engine,
            engine=engine,
        )
        + """
        , counts AS (
          SELECT domain, COUNT(*) AS citations
          FROM normalized
          GROUP BY domain
        )
        SELECT domain, citations,
               CAST(citations AS REAL) / NULLIF(SUM(citations) OVER (), 0) AS share
        FROM counts
        ORDER BY citations DESC
        LIMIT 40
        """,
        params,
    )
    if not rows:
        return 0.0, None
    total_share = 0.0
    top_dom: str | None = None
    top_share = 0.0
    for row in rows:
        d = normalize_domain(str(row.get("domain") or ""))
        if not is_format_platform(d):
            continue
        share = float(row.get("share") or 0)
        total_share += share
        if share > top_share:
            top_share = share
            top_dom = d
    return total_share, top_dom


def _is_sustained_drop(
    conn: DbConnection,
    *,
    prompt_id: str,
    movers: dict[str, Any],
    delta: float,
) -> bool:
    """Require DROP_CONSECUTIVE_N consecutive known-run drops (needs 3 presence maps)."""
    if delta > DROP_DELTA_THRESHOLD:
        return False
    from aeo.sov import _previous_ok_run_id, _prompt_presence_map_for_run

    serp_cur = movers.get("current_serp_run_id")
    llm_cur = movers.get("current_llm_run_id")
    serp_prev = movers.get("previous_serp_run_id")
    llm_prev = movers.get("previous_llm_run_id")
    if not (serp_prev or llm_prev):
        return False

    serp_prev2 = (
        _previous_ok_run_id(conn, before_run_id=serp_prev, serp=True) if serp_prev else None
    )
    llm_prev2 = (
        _previous_ok_run_id(conn, before_run_id=llm_prev, llm=True) if llm_prev else None
    )
    if not serp_prev2 and not llm_prev2:
        return False

    cur_map = _prompt_presence_map_for_run(
        conn, serp_run_id=serp_cur, llm_run_id=llm_cur
    )
    prev_map = _prompt_presence_map_for_run(
        conn, serp_run_id=serp_prev, llm_run_id=llm_prev
    )
    prev2_map = _prompt_presence_map_for_run(
        conn, serp_run_id=serp_prev2, llm_run_id=llm_prev2
    )
    if prompt_id not in cur_map or prompt_id not in prev_map or prompt_id not in prev2_map:
        return False
    # Skip if current/prev observation sets are empty (all async unknown)
    if int(cur_map[prompt_id].get("observations") or 0) < 1:
        return False
    if int(prev_map[prompt_id].get("observations") or 0) < 1:
        return False
    if int(prev2_map[prompt_id].get("observations") or 0) < 1:
        return False

    cur = float(cur_map[prompt_id].get("presence_rate") or 0)
    prev = float(prev_map[prompt_id].get("presence_rate") or 0)
    prev2 = float(prev2_map[prompt_id].get("presence_rate") or 0)
    delta1 = cur - prev
    delta2 = prev - prev2
    return delta1 <= DROP_DELTA_THRESHOLD and delta2 <= DROP_DELTA_THRESHOLD


def _first_rival_ref(refs: Any) -> tuple[str, str]:
    """Return (domain, url) for the first non-owned citation in a refs/sources list."""
    from aeo.sql_dialect import parse_json_field

    parsed = parse_json_field(refs) if not isinstance(refs, list) else refs
    if not isinstance(parsed, list):
        return "", ""
    for ref in parsed:
        if not isinstance(ref, dict):
            continue
        domain = str(ref.get("domain") or "")
        url = str(ref.get("url") or ref.get("link") or "")
        if not domain and url:
            try:
                from urllib.parse import urlparse

                domain = urlparse(url).netloc
            except Exception:
                domain = ""
        domain = normalize_domain(domain)
        if not domain or is_owned_domain(domain):
            continue
        return domain, url
    return "", ""


def _owned_url_for_cluster(conn: DbConnection, cluster: str | None) -> str | None:
    from aeo.sql_dialect import parse_json_field

    if not cluster:
        return None
    owned_row = fetch_one(
        conn,
        """
        SELECT references_json FROM serp_aio
        WHERE cluster = ? AND brand_cited = 1
        ORDER BY snapshot_date DESC
        LIMIT 1
        """,
        (cluster,),
    )
    owned_refs = parse_json_field((owned_row or {}).get("references_json")) or []
    if isinstance(owned_refs, list):
        for ref in owned_refs:
            if isinstance(ref, dict) and is_owned_domain(
                str(ref.get("domain") or ref.get("url") or "")
            ):
                return str(ref.get("url") or "") or None
    return None


def _collect_rival_citation_gaps(
    conn: DbConnection,
    *,
    run_id: str | None,
    limit: int,
    upsert: Any,
) -> None:
    """Prompts where a rival is cited and the owned brand is not (AIO + LLM engines).

    R4 (Ronda 7): "Cubrir gap de rival" is emitted ONLY for tracked rivals.
    Discovered domains with repeated presence (>= DOMINIO_EMERGENTE_MIN_PRESENCE
    prompts) are emitted separately as "dominio_emergente" (Dominio emergente a
    valorar) so the actionables surface stays rival-tracked.
    """
    from aeo.competitors import competitor_status_map

    status_map = competitor_status_map(conn)
    seen: set[str] = set()
    made = 0
    emergente_presence: dict[str, int] = {}
    emergente_ctx: dict[str, dict[str, Any]] = {}

    def _emit(
        *,
        pid: str,
        cluster: Any,
        engine: str,
        rival_domain: str,
        rival_url: str,
        note: str,
        opp_type: str = "cubrir_gap_rival",
    ) -> None:
        nonlocal made
        if made >= limit or not pid or pid in seen or not rival_domain:
            return
        owned_url = _owned_url_for_cluster(conn, cluster if isinstance(cluster, str) else None)
        seen.add(pid)
        made += 1
        notes = note
        if owned_url:
            notes = f"{notes} · owned_url={owned_url}"
        commercial = _prompt_commercial(conn, pid)
        impact = compute_impact_score(
            commercial=commercial,
            engine=engine,
            persistence=0.7,
            rival_f=_rival_factor(rival_domain, 0.1, tracked=True, has_cited=bool(rival_url)),
        )
        upsert(
            {
                "prompt_id": pid,
                "cluster": cluster,
                "engine": engine,
                "rival_domain": rival_domain,
                "cited_url": rival_url or None,
                "owned_url": owned_url,
                "impact_score": impact,
                "opportunity_type": opp_type,
                "source_run_id": run_id,
                "notes": notes,
            }
        )

    def _pick_tracked_rival(refs: Any) -> tuple[str, str]:
        """First tracked rival (domain, url) in a refs/sources list (R4)."""
        parsed = parse_json_field(refs) if not isinstance(refs, list) else refs
        if not isinstance(parsed, list):
            return "", ""
        for ref in parsed:
            if not isinstance(ref, dict):
                continue
            domain = str(ref.get("domain") or "")
            url = str(ref.get("url") or ref.get("link") or "")
            if not domain and url:
                try:
                    from urllib.parse import urlparse

                    domain = urlparse(url).netloc
                except Exception:
                    domain = ""
            domain = normalize_domain(domain)
            if not domain:
                continue
            if (status_map.get(domain) or "unknown") == "tracked":
                return domain, url
        return "", ""

    def _tally_discovered(refs: Any, cluster: Any, engine: str, pid: str) -> None:
        """Count discovered-domain presence for 'dominio_emergentef' (R4)."""
        parsed = parse_json_field(refs) if not isinstance(refs, list) else refs
        if not isinstance(parsed, list):
            return
        for ref in parsed:
            if not isinstance(ref, dict):
                continue
            domain = normalize_domain(str(ref.get("domain") or ""))
            if not domain:
                continue
            if (status_map.get(domain) or "unknown") != "discovered":
                continue
            emergente_presence[domain] = emergente_presence.get(domain, 0) + 1
            emergente_ctx.setdefault(
                domain,
                {"pid": pid, "cluster": cluster, "engine": engine},
            )

    aio_rows = fetch_all(
        conn,
        """
        SELECT prompt_id, cluster, references_json
        FROM serp_aio
        WHERE brand_cited = 0
          AND references_json IS NOT NULL
          AND (CAST(? AS TEXT) IS NULL OR run_id = ?)
        ORDER BY snapshot_date DESC
        LIMIT 80
        """,
        (run_id, run_id),
    )
    for row in aio_rows:
        refs = row.get("references_json")
        pid = str(row.get("prompt_id") or "")
        _tally_discovered(refs, row.get("cluster"), "google_aio", pid)
        rival_domain, rival_url = _pick_tracked_rival(refs)
        _emit(
            pid=pid,
            cluster=row.get("cluster"),
            engine="google_aio",
            rival_domain=rival_domain,
            rival_url=rival_url,
            note=f"Auto · unused_citation · rival citado, {brand_name()} ausente",
        )

    llm_rows = fetch_all(
        conn,
        """
        SELECT prompt_id, cluster, engine, sources_json, brand_mentioned
        FROM llm_responses
        WHERE sources_json IS NOT NULL
          AND COALESCE(brand_mentioned, 0) = 0
          AND (CAST(? AS TEXT) IS NULL OR run_id = ?)
        ORDER BY snapshot_date DESC
        LIMIT 80
        """,
        (run_id, run_id),
    )
    for row in llm_rows:
        engine = str(row.get("engine") or "")
        if engine not in ("chatgpt", "gemini", "perplexity"):
            continue
        sources = row.get("sources_json")
        pid = str(row.get("prompt_id") or "")
        _tally_discovered(sources, row.get("cluster"), engine, pid)
        rival_domain, rival_url = _pick_tracked_rival(sources)
        _emit(
            pid=pid,
            cluster=row.get("cluster"),
            engine=engine,
            rival_domain=rival_domain,
            rival_url=rival_url,
            note=f"Auto · unused_citation · rival citado en LLM, {brand_name()} ausente",
        )

    # R4: discovered domains with strong presence → their own opportunity type.
    for domain, presence in emergente_presence.items():
        if presence < DOMINIO_EMERGENTE_MIN_PRESENCE:
            continue
        ctx = emergente_ctx.get(domain) or {}
        if made >= limit:
            break
        made += 1
        upsert(
            {
                "prompt_id": str(ctx.get("pid") or ""),
                "cluster": ctx.get("cluster"),
                "engine": str(ctx.get("engine") or "google_aio"),
                "rival_domain": domain,
                "cited_url": None,
                "owned_url": None,
                "impact_score": compute_impact_score(
                    commercial=False,
                    engine=str(ctx.get("engine") or "google_aio"),
                    persistence=0.5,
                    rival_f=_rival_factor(domain, 0.05, tracked=False, has_cited=True),
                ),
                "opportunity_type": "dominio_emergente",
                "source_run_id": run_id,
                "emergente_presence": presence,
                "notes": f"Auto · dominio_descubierto · {presence} prompts con presencia",
            }
        )


def collect_rule_candidates(
    conn: DbConnection,
    *,
    run_id: str | None = None,
    limit: int = 20,
    gap_threshold: float = DEFAULT_GAP_THRESHOLD,
    cohort: str | None = None,
) -> list[dict[str, Any]]:
    """Build typed opportunity candidates from gaps + movers (no DB writes).

    Deduplicates by (prompt_id, engine, rival_domain); opportunity_type is an attribute.
    Scoped to a single cohort (default d2_base).
    """
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort
    from aeo.competitors import is_denied
    from aeo.settings import load_gap_excluded_domains
    from aeo.sov import get_gaps, get_prompt_movers

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)

    # key -> merged candidate
    merged: dict[str, dict[str, Any]] = {}
    deny = load_gap_excluded_domains(conn)

    def _upsert(c: dict[str, Any]) -> None:
        if c.get("opportunity_type") not in OPP_TYPES:
            return
        if not c.get("prompt_id") or not c.get("engine"):
            return
        rival = c.get("rival_domain")
        if rival and is_denied(rival, deny):
            # Denylisted domains never become rivals (format_signal handled separately)
            if c.get("opportunity_type") != "format_signal":
                c = {**c, "rival_domain": None}
                if c.get("opportunity_type") in ("pr_lb_medios", "replicar_estrategia"):
                    return
        if c.get("opportunity_type") in ("pr_lb_medios", "replicar_estrategia") and not c.get(
            "rival_domain"
        ):
            return
        if c.get("opportunity_type") == "pr_lb_medios" and is_format_platform(c.get("rival_domain")):
            return

        key = _candidate_key(c)
        existing = merged.get(key)
        if not existing:
            types = [c["opportunity_type"]]
            title, action = template_for(c)
            if not title:
                return  # no concrete rival / unusable template
            c.setdefault("title", title)
            c.setdefault("action", action)
            c["notes"] = _merge_type_notes(c.get("notes"), types)
            c["_types"] = types
            c["cohort"] = cohort_key
            merged[key] = c
            return

        types = list(existing.get("_types") or [existing.get("opportunity_type")])
        if c["opportunity_type"] not in types:
            types.append(c["opportunity_type"])
        primary = _pick_primary_type(types)
        prev_primary = existing.get("opportunity_type")
        # Keep higher impact; refresh type/title if primary changes
        if float(c.get("impact_score") or 0) > float(existing.get("impact_score") or 0):
            for field in (
                "impact_score",
                "cited_url",
                "presence_rate",
                "top_competitor_share",
                "format_share",
                "delta",
                "source_run_id",
                "source_gap_week",
            ):
                if c.get(field) is not None:
                    existing[field] = c[field]
            if c.get("rival_domain") and not existing.get("rival_domain"):
                existing["rival_domain"] = c["rival_domain"]
        # Prefer notes from higher-priority type (e.g. sustained drop marker)
        if TYPE_PRIORITY.get(c["opportunity_type"], 0) >= TYPE_PRIORITY.get(
            str(prev_primary or ""), 0
        ):
            if c.get("notes"):
                existing["notes"] = c["notes"]
            for field in ("delta", "format_share"):
                if c.get(field) is not None:
                    existing[field] = c[field]
        existing["_types"] = types
        existing["opportunity_type"] = primary
        existing["notes"] = _merge_type_notes(existing.get("notes"), types)
        title, action = template_for(existing)
        existing["title"] = title
        existing["action"] = action

    gap_rows = get_gaps(
        conn,
        threshold=gap_threshold,
        run_id=run_id,
        latest_run=not run_id,
        allow_partial=True,
        cohort=cohort_key,
    ) or []

    for gap in gap_rows:
        cluster = gap.get("cluster")
        engine = gap.get("engine")
        if not cluster or not engine:
            continue
        if engine == "google_aio":
            gap_run = gap.get("serp_run_id") or gap.get("run_id") or run_id
        else:
            gap_run = gap.get("llm_run_id") or gap.get("run_id") or run_id
        sample = _sample_prompt_for_gap(conn, cluster=cluster, engine=engine, run_id=gap_run)
        if not sample:
            continue
        prompt_id = sample["prompt_id"]
        presence = float(gap.get("presence_rate") or 0)
        rival = gap.get("top_competitor")
        rival_share = float(gap.get("top_competitor_share") or 0)
        if rival and is_denied(rival, deny):
            rival = None
            rival_share = 0.0
        if rival and is_format_platform(rival):
            rival = None
            rival_share = 0.0

        cited = _rival_cited_url(
            conn,
            run_id=gap_run,
            cluster=cluster,
            engine=engine,
            rival_domain=rival or "",
        )
        ctype = _competitor_type(conn, rival)
        commercial = _prompt_commercial(conn, prompt_id)
        persistence = _persistence_factor(
            conn,
            prompt_id=prompt_id,
            engine=engine,
            serp_run_id=gap.get("serp_run_id") or (gap_run if engine == "google_aio" else None),
            llm_run_id=gap.get("llm_run_id") or (gap_run if engine != "google_aio" else None),
            gap_threshold=gap_threshold,
        )
        tracked = (gap.get("top_competitor_status") or "") == "tracked"
        rival_f = _rival_factor(rival, rival_share, tracked=tracked, has_cited=bool(cited))
        impact = compute_impact_score(
            commercial=commercial,
            engine=engine,
            persistence=persistence,
            rival_f=rival_f,
        )
        base = {
            "prompt_id": prompt_id,
            "cluster": cluster,
            "engine": engine,
            "rival_domain": rival,
            "impact_score": impact,
            "presence_rate": presence,
            "top_competitor_share": rival_share,
            "cited_url": cited,
            "source_gap_week": gap.get("week"),
            "source_run_id": gap_run,
            "notes": f"Auto · presence={presence:.2f}",
        }

        _upsert({**base, "opportunity_type": "gap_visibilidad"})

        if gap.get("aeo_divergence") or cited:
            _upsert(
                {
                    **base,
                    "opportunity_type": "mejorar_contenido",
                    "impact_score": min(0.98, impact + 0.03),
                }
            )

        if rival_share >= RIVAL_SHARE_THRESHOLD and rival:
            _upsert(
                {
                    **base,
                    "opportunity_type": "replicar_estrategia",
                    "impact_score": min(0.98, impact + rival_share * 0.1),
                }
            )

        if rival and looks_like_media_domain(rival, ctype):
            _upsert(
                {
                    **base,
                    "opportunity_type": "pr_lb_medios",
                    "impact_score": min(0.98, impact + 0.04),
                }
            )

        fmt_share, fmt_dom = _format_platform_share(
            conn, run_id=gap_run, cluster=cluster, engine=engine
        )
        if fmt_share >= FORMAT_SHARE_THRESHOLD:
            fmt_impact = compute_impact_score(
                commercial=commercial,
                engine=engine,
                persistence=persistence,
                rival_f=0.35 + 0.4 * fmt_share,
            )
            _upsert(
                {
                    "prompt_id": prompt_id,
                    "cluster": cluster,
                    "engine": engine,
                    "rival_domain": None,
                    "impact_score": fmt_impact,
                    "format_share": fmt_share,
                    "top_competitor_share": fmt_share,
                    "source_gap_week": gap.get("week"),
                    "source_run_id": gap_run,
                    "opportunity_type": "format_signal",
                    "notes": f"Auto · format={fmt_dom or 'video'} share={fmt_share:.2f}",
                }
            )

    movers = get_prompt_movers(conn, allow_partial=True, limit=max(5, limit // 2))
    for drop in movers.get("drops") or []:
        delta = float(drop.get("delta") or 0)
        if delta > DROP_DELTA_THRESHOLD:
            continue
        prompt_id = drop.get("prompt_id")
        if not prompt_id:
            continue
        if not _is_sustained_drop(conn, prompt_id=prompt_id, movers=movers, delta=delta):
            continue
        prow = fetch_one(conn, "SELECT cluster FROM prompts WHERE prompt_id = ?", (prompt_id,))
        cluster = (prow or {}).get("cluster")
        engine = "google_aio"
        commercial = _prompt_commercial(conn, prompt_id)
        persistence = _persistence_factor(
            conn,
            prompt_id=prompt_id,
            engine=engine,
            serp_run_id=movers.get("current_serp_run_id"),
            llm_run_id=movers.get("current_llm_run_id"),
        )
        impact = compute_impact_score(
            commercial=commercial,
            engine=engine,
            persistence=min(1.0, persistence + 0.15),
            rival_f=0.4 + 0.4 * min(1.0, abs(delta)),
        )
        _upsert(
            {
                "prompt_id": prompt_id,
                "cluster": cluster,
                "engine": engine,
                "rival_domain": None,
                "impact_score": impact,
                "delta": delta,
                "opportunity_type": "recuperar_caida",
                "source_run_id": run_id
                or movers.get("current_serp_run_id")
                or movers.get("current_llm_run_id"),
                "notes": f"Auto · delta={delta:+.3f} · sustained",
            }
        )

    _collect_rival_citation_gaps(conn, run_id=run_id, limit=limit, upsert=_upsert)

    candidates = list(merged.values())
    for c in candidates:
        c.pop("_types", None)
    candidates.sort(key=lambda c: float(c.get("impact_score") or 0), reverse=True)
    return candidates[: max(1, limit)]


def _extract_llm_text(api_response: dict[str, Any]) -> str:
    from aeo.llm_responses import _extract_response_text

    chunks: list[str] = []
    for task in api_response.get("tasks") or []:
        for result in task.get("result") or []:
            text = _extract_response_text(result)
            if text:
                chunks.append(text)
    return "\n".join(chunks).strip()


def _parse_enrichment_json(text: str) -> dict[str, dict[str, str]]:
    """Map opportunity_key -> {title, action, opportunity_type?, effort?} from LLM JSON."""
    if not text:
        return {}
    raw = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
    if fence:
        raw = fence.group(1).strip()
    start = raw.find("[")
    end = raw.rfind("]")
    if start >= 0 and end > start:
        raw = raw[start : end + 1]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Opportunity LLM enrich: invalid JSON")
        return {}
    out: dict[str, dict[str, str]] = {}
    items = data if isinstance(data, list) else data.get("items") or data.get("opportunities") or []
    if isinstance(data, dict) and not items:
        for k, v in data.items():
            if isinstance(v, dict) and ("title" in v or "action" in v or "opportunity_type" in v):
                out[str(k)] = _normalize_llm_hit(v)
        return out
    for item in items:
        if not isinstance(item, dict):
            continue
        key = str(item.get("opportunity_key") or item.get("key") or "")
        if not key:
            continue
        out[key] = _normalize_llm_hit(item)
    return out


def _normalize_llm_hit(item: dict[str, Any]) -> dict[str, str]:
    effort = str(item.get("effort") or "").strip().lower()
    if effort not in ("low", "medium", "high"):
        effort = ""
    opp_type = str(item.get("opportunity_type") or item.get("type") or "").strip()
    return {
        "title": str(item.get("title") or "")[:160],
        "action": str(item.get("action") or "")[:400],
        "opportunity_type": opp_type if opp_type in OPP_TYPES else "",
        "effort": effort,
        "rationale": str(item.get("rationale") or "")[:200],
    }


_FORBIDDEN_ENRICH = re.compile(
    r"\b(SEM|Google Ads|Meta Ads|paid search|compra de keywords|keyword inventad)\b",
    re.I,
)


def _enrichment_allowed(candidate: dict[str, Any], title: str, action: str) -> bool:
    """Reject LLM prose that invents channels/keywords incompatible with the engine."""
    text = f"{title} {action}"
    engine = str(candidate.get("engine") or "")
    if engine in ("chatgpt", "gemini", "perplexity") and _FORBIDDEN_ENRICH.search(text):
        return False
    opp_type = candidate.get("opportunity_type")
    if opp_type == "format_signal" and re.search(r"\bPR\b|link building", text, re.I):
        return False
    return True


def _classify_prompt(candidates: list[dict[str, Any]]) -> str:
    types_list = ", ".join(sorted(OPP_TYPES))
    payload = []
    for c in candidates:
        payload.append(
            {
                "opportunity_key": _candidate_key(c),
                "type": c.get("opportunity_type"),
                "cluster": c.get("cluster"),
                "engine": c.get("engine"),
                "rival": c.get("rival_domain"),
                "impact": c.get("impact_score"),
                "cited_url": c.get("cited_url"),
                "title": c.get("title"),
                "action": c.get("action"),
            }
        )
    return (
        "Eres analista AEO/GEO para " + brand_name() + ". "
        "Para cada oportunidad: (1) valida o reclasifica opportunity_type entre "
        f"[{types_list}]; (2) pulir title (máx 80) y action (máx 200); "
        "(3) effort=low|medium|high; (4) rationale corto opcional. "
        "Reglas: no inventes keywords, rivales ni canales; "
        "no propongas SEM/ads para gaps en LLMs (chatgpt/gemini/perplexity); "
        "para format_signal habla de formato vídeo, nunca PR con YouTube. "
        "Responde SOLO JSON array: "
        '[{"opportunity_key":"...","opportunity_type":"...","title":"...","action":"...",'
        '"effort":"low|medium|high","rationale":"..."}].\n\n'
        f"{json.dumps(payload, ensure_ascii=False)}"
    )[:3200]


def _apply_llm_mapping(
    candidates: list[dict[str, Any]],
    mapping: dict[str, dict[str, str]],
    *,
    provider_tag: str,
) -> int:
    """Apply mapping to candidates in-place. Returns count of applied rows."""
    applied = 0
    for c in candidates:
        hit = mapping.get(_candidate_key(c))
        if not hit:
            continue
        new_type = hit.get("opportunity_type") or ""
        new_title = hit.get("title") or ""
        new_action = hit.get("action") or ""
        if new_type and new_type in OPP_TYPES:
            # Validate enrichment against the *new* type for format_signal rules
            probe = {**c, "opportunity_type": new_type}
            if new_title or new_action:
                if not _enrichment_allowed(probe, new_title or c.get("title") or "", new_action or c.get("action") or ""):
                    logger.warning(
                        "Opportunity LLM classify rejected type/copy for %s (provider=%s)",
                        _candidate_key(c),
                        provider_tag,
                    )
                    continue
            c["opportunity_type"] = new_type
        elif new_title or new_action:
            if not _enrichment_allowed(c, new_title or "", new_action or ""):
                logger.warning(
                    "Opportunity LLM enrich rejected for %s (provider=%s)",
                    _candidate_key(c),
                    provider_tag,
                )
                continue
        else:
            continue
        if new_title:
            c["title"] = new_title
        if new_action:
            c["action"] = new_action
        effort = hit.get("effort") or ""
        notes = (c.get("notes") or "").rstrip()
        notes = f"{notes} · llm_enriched:{provider_tag}".strip(" ·")
        if effort:
            if "effort=" in notes:
                notes = re.sub(r"effort=(low|medium|high)", f"effort={effort}", notes)
            else:
                notes = f"{notes} · effort={effort}"
        c["notes"] = notes
        if effort:
            c["effort"] = effort
        applied += 1
    return applied


async def _classify_via_openrouter(
    candidates: list[dict[str, Any]],
    *,
    model: str,
) -> tuple[dict[str, dict[str, str]], str | None]:
    """Returns (mapping, error). error is None on success with non-empty mapping."""
    from aeo.openrouter_client import OpenRouterClient, OpenRouterError

    client = OpenRouterClient()
    if not client.configured:
        return {}, "OPENROUTER_API_KEY not configured"
    prompt = _classify_prompt(candidates)
    try:
        text = await client.chat_completion(
            [{"role": "user", "content": prompt}],
            model=model,
            prefer_cheap=False,
            max_tokens=1600,
            temperature=0.2,
        )
    except OpenRouterError as exc:
        return {}, str(exc)
    except Exception as exc:
        return {}, f"OpenRouter unexpected error: {exc}"
    mapping = _parse_enrichment_json(text)
    if not mapping:
        return {}, "empty or invalid JSON from OpenRouter"
    return mapping, None


async def _classify_via_dfs(
    candidates: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, str]], str | None]:
    settings = get_settings()
    if not settings.dataforseo_login or not settings.dataforseo_password:
        return {}, "DFS credentials not configured"
    try:
        from aeo.dfs_client import DataForSEOClient
        from aeo.llm_responses import build_llm_task, resolve_llm_model

        engine = "gemini"
        model = resolve_llm_model(engine)
        client = DataForSEOClient()
        task, _geo = build_llm_task(
            {"text": _classify_prompt(candidates), "cluster": "ops", "prompt_id": "opp_enrich"},
            engine,
            model=model,
        )
        task.pop("web_search", None)
        resp = await client.llm_response(engine, [task])
        text = _extract_llm_text(resp)
        mapping = _parse_enrichment_json(text)
        if not mapping:
            return {}, "empty or invalid JSON from DFS Gemini"
        return mapping, None
    except Exception as exc:
        return {}, f"DFS Gemini error: {exc}"


def _tag_enrich_failed(candidates: list[dict[str, Any]]) -> None:
    for c in candidates:
        notes = (c.get("notes") or "").rstrip()
        if "llm_enrich_failed" in notes or "llm_enriched:" in notes:
            continue
        c["notes"] = f"{notes} · llm_enrich_failed".strip(" ·")


async def classify_and_enrich_with_llm(
    candidates: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Classify/enrich via OpenRouter eco → OpenRouter default → DFS Gemini.

    Never fails silently: every attempt is recorded; templates kept on total failure.
    """
    settings = get_settings()
    meta: dict[str, Any] = {
        "status": "skipped",
        "provider": None,
        "attempts": [],
    }
    if not settings.opp_llm_enrich:
        meta["status"] = "disabled"
        return candidates, meta
    if not candidates:
        meta["status"] = "skipped"
        return candidates, meta

    attempts: list[dict[str, Any]] = []
    eco = (settings.openrouter_model_opp or "").strip()
    default = (settings.openrouter_model_default or "").strip()
    chain: list[tuple[str, str]] = []
    if eco:
        chain.append(("openrouter_eco", eco))
    if default and default != eco:
        chain.append(("openrouter_default", default))
    chain.append(("dfs", "gemini"))

    for provider_tag, model_name in chain:
        if provider_tag == "dfs":
            mapping, err = await _classify_via_dfs(candidates)
        else:
            mapping, err = await _classify_via_openrouter(candidates, model=model_name)
        attempt = {
            "provider": provider_tag,
            "model": model_name,
            "ok": err is None,
            "error": err,
        }
        attempts.append(attempt)
        if err:
            logger.warning(
                "Opportunity LLM classify failed provider=%s model=%s: %s",
                provider_tag,
                model_name,
                err,
            )
            continue
        applied = _apply_llm_mapping(candidates, mapping, provider_tag=provider_tag)
        if applied == 0:
            msg = "mapping parsed but no rows applied (rejected or key mismatch)"
            attempt["ok"] = False
            attempt["error"] = msg
            logger.warning(
                "Opportunity LLM classify empty apply provider=%s model=%s",
                provider_tag,
                model_name,
            )
            continue
        meta["status"] = "ok" if applied == len(candidates) else "partial"
        meta["provider"] = provider_tag
        meta["applied"] = applied
        meta["attempts"] = attempts
        return candidates, meta

    _tag_enrich_failed(candidates)
    meta["status"] = "failed"
    meta["provider"] = None
    meta["attempts"] = attempts
    logger.warning(
        "Opportunity LLM classify exhausted all providers; using rule templates (%s attempts)",
        len(attempts),
    )
    return candidates, meta


async def enrich_candidates_with_llm(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Backward-compatible wrapper; prefer classify_and_enrich_with_llm."""
    enriched, _meta = await classify_and_enrich_with_llm(candidates)
    return enriched


def _title_url_dedup_key(c: dict[str, Any]) -> str:
    """Cross-host dedup: normalized title + URL path (e.g. /ai-roles on two blogs)."""
    from urllib.parse import urlparse

    from aeo.url_resolve import canonical_page

    title = re.sub(r"\s+", " ", str(c.get("title") or "").strip().lower())
    url = canonical_page(str(c.get("cited_url") or c.get("owned_url") or ""))
    path = ""
    if url:
        path = (urlparse(url).path or "").rstrip("/").lower()
    return f"{title}|{path}"


def _default_owner_for(conn: DbConnection, c: dict[str, Any]) -> str | None:
    """Owner from Sistema JSON opportunity_owner_defaults {by_type, by_cluster}."""
    try:
        from aeo.system_config import get_config_value

        raw = get_config_value("opportunity_owner_defaults", conn=conn)
    except Exception:
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    by_type = data.get("by_type") if isinstance(data.get("by_type"), dict) else {}
    by_cluster = data.get("by_cluster") if isinstance(data.get("by_cluster"), dict) else {}
    opp_type = str(c.get("opportunity_type") or "")
    cluster = str(c.get("cluster") or "")
    owner = by_type.get(opp_type) or by_cluster.get(cluster)
    return str(owner).strip() or None if owner else None


def persist_candidates(
    conn: DbConnection,
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Insert candidates that are not already open/in_progress for same key."""
    from aeo.competitors import is_denied
    from aeo.settings import load_gap_excluded_domains

    deny = load_gap_excluded_domains(conn)
    created: list[dict[str, Any]] = []
    skipped = 0
    seen_title_url: set[str] = set()
    for c in candidates:
        if not c.get("title"):
            skipped += 1
            continue
        rival = c.get("rival_domain")
        if rival and is_denied(rival, deny) and c.get("opportunity_type") != "format_signal":
            skipped += 1
            continue
        if rival and is_format_platform(rival) and c.get("opportunity_type") != "format_signal":
            skipped += 1
            continue
        tu_key = _title_url_dedup_key(c)
        if tu_key in seen_title_url and tu_key != "|":
            skipped += 1
            continue
        existing = find_open_opportunity(
            conn,
            prompt_id=c["prompt_id"],
            engine=c["engine"],
            opportunity_type=c.get("opportunity_type"),
            rival_domain=c.get("rival_domain"),
            cited_url=c.get("cited_url"),
            owned_url=c.get("owned_url"),
        )
        if existing:
            skipped += 1
            continue
        notes = c.get("notes") or ""
        owned = c.get("owned_url")
        if owned and "owned_url=" not in notes:
            notes = f"{notes} · owned_url={owned}".strip(" ·")
        # Persist effort tag if present on candidate but not yet in notes
        effort = c.get("effort")
        if effort and f"effort={effort}" not in notes:
            notes = f"{notes} · effort={effort}".strip(" ·")
        owner = c.get("owner") or _default_owner_for(conn, c)
        row = create_opportunity(
            conn,
            {
                "prompt_id": c["prompt_id"],
                "cluster": c.get("cluster"),
                "engine": c["engine"],
                "rival_domain": c.get("rival_domain"),
                "impact_score": c.get("impact_score"),
                "cited_url": c.get("cited_url"),
                "owner": owner,
                "notes": notes or None,
                "source_gap_week": c.get("source_gap_week"),
                "source_run_id": c.get("source_run_id"),
                "opportunity_type": c.get("opportunity_type"),
                "title": c.get("title"),
                "action": c.get("action"),
                "status": "open",
            },
        )
        seen_title_url.add(tu_key)
        created.append(row)
    return {
        "created": len(created),
        "skipped": skipped,
        "items": created,
    }


async def generate_for_run(
    run_id: str | None = None,
    *,
    limit: int | None = None,
    enrich: bool | None = None,
    dismiss_noisy: bool = True,
    cohort: str | None = None,
) -> dict[str, Any]:
    """Collect → classify/enrich → persist opportunities for a finished run."""
    settings = get_settings()
    lim = limit if limit is not None else int(settings.opp_generate_limit)
    do_enrich = settings.opp_llm_enrich if enrich is None else enrich

    dismissed: dict[str, Any] | None = None
    with db_session() as conn:
        if dismiss_noisy:
            from aeo.opportunities import dismiss_noisy_opportunities

            dismissed = dismiss_noisy_opportunities(conn)
        candidates = collect_rule_candidates(
            conn, run_id=run_id, limit=lim, cohort=cohort
        )

    enrich_meta: dict[str, Any] = {"status": "skipped", "provider": None, "attempts": []}
    if do_enrich and candidates:
        candidates, enrich_meta = await classify_and_enrich_with_llm(candidates)
    elif not do_enrich:
        enrich_meta = {"status": "disabled", "provider": None, "attempts": []}

    with db_session() as conn:
        result = persist_candidates(conn, candidates)
    result["candidates_considered"] = len(candidates)
    result["run_id"] = run_id
    result["llm_enrich"] = enrich_meta
    if dismissed is not None:
        result["dismissed_noisy"] = dismissed
    logger.info(
        "Opportunities for run %s: created=%s skipped=%s considered=%s dismissed=%s llm=%s",
        run_id,
        result["created"],
        result["skipped"],
        result["candidates_considered"],
        (dismissed or {}).get("dismissed"),
        enrich_meta.get("status"),
    )
    return result


async def generate_opportunities_after_run(run_id: str) -> dict[str, Any]:
    """Safe wrapper for pipeline hook."""
    return await generate_for_run(run_id)
