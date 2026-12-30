"""Monthly AEO JSON export (`aeo-export-v1`).

Aditivo al markdown ejecutivo: mismo periodo, mismos números, sin alterar
`render_executive_markdown`. El hub de reporting consume este JSON para evitar
parseo por regex.

Versionado
----------
- `schema` fija el contrato (`aeo-export-v1`).
- Renombrar, eliminar o cambiar el tipo de una clave = bump a `aeo-export-v2`.
- Añadir claves nuevas es compatible hacia atrás dentro de v1 solo si el
  consumidor ignora desconocidas; preferir bump si el hub es estricto.

Reglas
------
- Números como JSON numbers (nunca strings). Porcentajes en 0–100 con `unit`.
- Claves ausentes prohibidas: usar `null` o `[]`.
- No inventar: lo no calculable va a null y se declara en `coverage.notes`.
"""

from __future__ import annotations

import calendar
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from aeo import __version__ as TOOL_VERSION
from aeo.competitors import competitor_leaderboard_for_period
from aeo.db import DbConnection, fetch_all, fetch_one
from aeo.settings import load_prompts_config
from aeo.sov import citation_counts_for_period
from aeo.sql_dialect import (
    json_array_elements,
    json_domain,
    json_url,
    month_expr,
    owned_host_predicate,
    week_expr,
)

SCHEMA_ID = "aeo-export-v1"
SOV_COHERENCE_MAX_PP = 0.15
WIN_LOSS_THRESHOLD_PP = 0.5

# Internal KPI key (0–1 fraction) → export indicator
_INDICATORS: list[dict[str, str]] = [
    {
        "key": "brand_visibility_pct",
        "internal": "brand_visibility_rate",
        "label": "Visibilidad de marca",
        "definition": "Porcentaje de prompts donde la marca aparece (mención o cita) en algún motor.",
    },
    {
        "key": "mention_share_pct",
        "internal": "mention_share_of_voice",
        "label": "Cuota menciones",
        "definition": "Cuota de menciones de la marca frente al total de menciones de marcas en las respuestas.",
    },
    {
        "key": "citation_sov_pct",
        "internal": "share_of_voice",
        "label": "Citation SoV",
        "definition": "Cuota de citas a dominios de la marca sobre el universo de citas de todas las marcas.",
    },
    {
        "key": "classic_serp_sov_pct",
        "internal": "classic_sov",
        "label": "Classic SERP SoV",
        "definition": "Share of voice orgánico clásico (top-20 ponderado por posición y volumen).",
    },
    {
        "key": "aio_availability_pct",
        "internal": "aio_present_rate",
        "label": "AIO availability",
        "definition": "Porcentaje de prompts SERP donde Google muestra AI Overview.",
    },
    {
        "key": "brand_citation_in_aio_pct",
        "internal": "serp_citation_rate",
        "label": "Brand citation in AIO",
        "definition": "Porcentaje de prompts SERP donde la marca es citada en el AI Overview.",
    },
    {
        "key": "llm_mentions_pct",
        "internal": "llm_mention_rate",
        "label": "LLM mentions",
        "definition": "Porcentaje de respuestas LLM donde la marca es mencionada.",
    },
    {
        "key": "llm_citations_pct",
        "internal": "llm_citation_rate",
        "label": "LLM citations",
        "definition": "Porcentaje de respuestas LLM donde la marca es citada con URL.",
    },
]

_FAMILY_LABELS = {
    "h2": "rol o especialidad",
    "ge": "genérico",
    "br": "marca",
}


def _pct(value: Any) -> float | None:
    if not isinstance(value, (int, float)):
        return None
    return round(float(value) * 100, 10)


def _month_bounds(month: str) -> tuple[str, str]:
    year_s, month_s = month.split("-", 1)
    year, mon = int(year_s), int(month_s)
    last = calendar.monthrange(year, mon)[1]
    return f"{year:04d}-{mon:02d}-01", f"{year:04d}-{mon:02d}-{last:02d}"


def _date_only(value: Any) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text[:10]


def assert_citation_sov_coherence(
    *,
    own: int | None,
    universe: int | None,
    citation_sov_pct: float | None,
    max_pp: float = SOV_COHERENCE_MAX_PP,
) -> None:
    """Fail hard when own/universe disagree with citation_sov_pct by ≥ max_pp."""
    if own is None or universe is None or citation_sov_pct is None:
        return
    if universe <= 0:
        if own != 0 or abs(float(citation_sov_pct)) > max_pp:
            raise ValueError(
                f"citation SoV incoherent with empty universe: "
                f"own={own} universe={universe} sov={citation_sov_pct}"
            )
        return
    derived = (own / universe) * 100.0
    if abs(derived - float(citation_sov_pct)) >= max_pp:
        raise ValueError(
            f"citation SoV coherence failed: own/universe*100={derived:.4f} "
            f"vs citation_sov_pct={citation_sov_pct} (max Δ {max_pp}pp)"
        )


def _weights_version_proxy() -> str:
    cfg = load_prompts_config()
    version = cfg.get("version")
    if version is None:
        return ""
    return str(version)


def _prompt_growth_meta(
    conn: DbConnection, *, month: str, cohort: str | None = None
) -> dict[str, Any]:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    start, end = _month_bounds(month)
    last = fetch_one(
        conn,
        """
        SELECT MAX(created_at) AS last_grown
        FROM prompts
        WHERE status = 'active'
          AND COALESCE(cohort, ?) = ?
          AND created_at IS NOT NULL
        """,
        (DEFAULT_COHORT, cohort_key),
    )
    added = fetch_one(
        conn,
        """
        SELECT COUNT(*) AS n
        FROM prompts
        WHERE status = 'active'
          AND COALESCE(cohort, ?) = ?
          AND created_at IS NOT NULL
          AND SUBSTR(created_at, 1, 10) >= ?
          AND SUBSTR(created_at, 1, 10) <= ?
        """,
        (DEFAULT_COHORT, cohort_key, start, end),
    )
    active = fetch_one(
        conn,
        """
        SELECT COUNT(*) AS n FROM prompts
        WHERE status = 'active' AND COALESCE(cohort, ?) = ?
        """,
        (DEFAULT_COHORT, cohort_key),
    )
    return {
        "last_grown": _date_only((last or {}).get("last_grown")),
        "prompts_added_this_month": int((added or {}).get("n") or 0),
        "active_prompts": int((active or {}).get("n") or 0),
        "cohort": cohort_key,
    }


def _family_id(prompt_id: str) -> str | None:
    if not prompt_id or "_" not in prompt_id:
        return None
    prefix = prompt_id.split("_", 1)[0].lower()
    if prefix in _FAMILY_LABELS:
        return prefix
    return None


def _families_from_catalog(conn: DbConnection) -> list[dict[str, Any]]:
    rows = fetch_all(
        conn,
        "SELECT prompt_id FROM prompts WHERE status = 'active'",
    )
    counts: Counter[str] = Counter()
    for row in rows:
        fam = _family_id(str(row.get("prompt_id") or ""))
        if fam:
            counts[fam] += 1
    return [
        {"id": fam_id, "label": label, "prompts": int(counts.get(fam_id, 0))}
        for fam_id, label in _FAMILY_LABELS.items()
    ]


def _engines_consulted(kpis: dict[str, Any] | None) -> list[str]:
    engines = (kpis or {}).get("engines") or []
    out: list[str] = []
    seen: set[str] = set()
    for row in engines:
        if isinstance(row, dict):
            eng = str(row.get("engine") or "").strip().lower()
        else:
            eng = str(row or "").strip().lower()
        if not eng or eng in seen:
            continue
        seen.add(eng)
        out.append(eng)
    return out


def build_owned_cited_urls(
    conn: DbConnection,
    *,
    grain: str,
    period: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Own URLs cited in the period with volume, prompt text; no engine cutoff.

    Returns (rows, engines_that_contributed_at_least_one_url).
    """
    if grain == "month":
        serp_expr = month_expr("serp_aio.snapshot_date")
        llm_expr = month_expr("llm_responses.snapshot_date")
    elif grain == "week":
        serp_expr = week_expr("serp_aio.snapshot_date")
        llm_expr = week_expr("llm_responses.snapshot_date")
    else:
        raise ValueError(f"Unsupported grain: {grain}")

    serp_domain = json_domain("ref")
    serp_url = json_url("ref")
    llm_domain = json_domain("src")
    llm_url = json_url("src")
    serp_own = owned_host_predicate(serp_domain, serp_url)
    llm_own = owned_host_predicate(llm_domain, llm_url)
    counted = fetch_all(
        conn,
        f"""
        SELECT url, engine, prompt_id, COUNT(*) AS citations
        FROM (
          SELECT TRIM({serp_url}) AS url,
                 'google_aio' AS engine,
                 serp_aio.prompt_id AS prompt_id
          FROM serp_aio, {json_array_elements("serp_aio.references_json", "ref")}
          WHERE serp_aio.brand_cited = 1
            AND {serp_expr} = ?
            AND {serp_own}
          UNION ALL
          SELECT TRIM({llm_url}) AS url,
                 COALESCE(NULLIF(LOWER(TRIM(llm_responses.engine)), ''), 'unknown') AS engine,
                 llm_responses.prompt_id AS prompt_id
          FROM llm_responses, {json_array_elements("llm_responses.sources_json", "src")}
          WHERE llm_responses.brand_cited = 1
            AND {llm_expr} = ?
            AND {llm_own}
        ) cited
        WHERE url IS NOT NULL AND url <> ''
        GROUP BY url, engine, prompt_id
        ORDER BY citations DESC, url, engine, prompt_id
        """,
        (period, period),
    )
    counts: dict[tuple[str, str, str], int] = {
        (str(row["url"]), str(row["engine"]), str(row["prompt_id"])): int(row.get("citations") or 0)
        for row in counted
        if row.get("url") and row.get("prompt_id")
    }

    prompt_ids = {pid for (_, _, pid) in counts}
    texts: dict[str, str] = {}
    if prompt_ids:
        placeholders = ",".join("?" * len(prompt_ids))
        text_rows = fetch_all(
            conn,
            f"SELECT prompt_id, text FROM prompts WHERE prompt_id IN ({placeholders})",
            tuple(sorted(prompt_ids)),
        )
        texts = {
            str(r["prompt_id"]): str(r.get("text") or "")
            for r in text_rows
            if r.get("prompt_id")
        }

    rows: list[dict[str, Any]] = []
    engines_with_urls: set[str] = set()
    for (url, engine, prompt_id), n in sorted(
        counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1], item[0][2])
    ):
        engines_with_urls.add(engine)
        rows.append(
            {
                "url": url,
                "engine": engine,
                "prompt_id": prompt_id,
                "prompt_text": texts.get(prompt_id) or None,
                "citations": int(n),
                "position": None,
            }
        )
    return rows, sorted(engines_with_urls)


def build_aeo_export_v1(
    conn: DbConnection,
    *,
    grain: str,
    period: str | None,
    period_closed: bool,
    kpis: dict[str, Any] | None,
    compare: dict[str, Any] | None,
    actions: list[str],
) -> dict[str, Any] | None:
    """Build the hub-facing monthly export. Only for grain=month; else None."""
    if grain != "month" or not period:
        return None

    totals = (kpis or {}).get("totals") or {}
    compare = compare or {}
    prev_totals = ((compare.get("a") or {}).get("totals") or {}) if compare.get("a") else {}
    deltas = compare.get("deltas") or {}

    start, end = _month_bounds(period)
    growth = _prompt_growth_meta(conn, month=period, cohort="d2_base")
    growth_q4 = _prompt_growth_meta(conn, month=period, cohort="q4_geo")
    weights_version = _weights_version_proxy()

    engines = _engines_consulted(kpis)
    prompts_evaluated = int(totals.get("serp_prompts") or 0)

    cite = citation_counts_for_period(conn, grain="month", period=period)
    own = int(cite["own"])
    universe = int(cite["universe"])
    citation_sov_pct = _pct(totals.get("share_of_voice"))
    if citation_sov_pct is None and universe > 0:
        citation_sov_pct = round((own / universe) * 100, 10)
    elif citation_sov_pct is None:
        citation_sov_pct = 0.0

    assert_citation_sov_coherence(
        own=own, universe=universe, citation_sov_pct=citation_sov_pct
    )

    prev_period = compare.get("period_a")
    own_prev: int | None = None
    universe_prev: int | None = None
    if prev_period:
        prev_cite = citation_counts_for_period(conn, grain="month", period=prev_period)
        own_prev = int(prev_cite["own"])
        universe_prev = int(prev_cite["universe"])

    indicators: list[dict[str, Any]] = []
    wins: list[dict[str, Any]] = []
    losses: list[dict[str, Any]] = []
    for spec in _INDICATORS:
        internal = spec["internal"]
        value = _pct(totals.get(internal))
        prev = _pct(prev_totals.get(internal)) if prev_totals else None
        delta_raw = deltas.get(internal)
        delta_pp = _pct(delta_raw) if isinstance(delta_raw, (int, float)) else None
        # Prefer recomputed delta when both sides present
        if value is not None and prev is not None:
            delta_pp = round(value - prev, 10)
        indicators.append(
            {
                "key": spec["key"],
                "label": spec["label"],
                "value": value if value is not None else 0.0,
                "unit": "pct",
                "prev": prev,
                "delta_pp": delta_pp,
                "definition": spec["definition"],
            }
        )
        if delta_pp is not None and abs(delta_pp) >= WIN_LOSS_THRESHOLD_PP:
            mover = {
                "key": spec["key"],
                "label": spec["label"],
                "from": prev if prev is not None else 0.0,
                "to": value if value is not None else 0.0,
                "delta_pp": delta_pp,
            }
            if delta_pp > 0:
                wins.append(mover)
            else:
                losses.append(mover)

    cited_urls, url_engines = build_owned_cited_urls(
        conn, grain="month", period=period
    )
    competitors = competitor_leaderboard_for_period(
        conn, grain="month", period=period, limit=25
    )

    coverage_notes = [
        "weights_version es proxy de prompts.yaml#version; no hay historial de ponderaciones por mes.",
        "last_grown y prompts_added_this_month se derivan de prompts.created_at (no hay evento de crecimiento).",
        "prompt_base.prompts cuenta prompts SERP evaluados en el mes (última snapshot por prompt_id).",
        "cited_urls[].position no está modelado en references_json/sources_json.",
    ]
    if not any(e != "google_aio" for e in url_engines):
        coverage_notes.append(
            "En este periodo no hay URLs propias citadas por motores LLM "
            "(sources_json vacío o sin dominio de la marca); llm_citations_pct mide presencia, no lista de URLs."
        )

    return {
        "schema": SCHEMA_ID,
        "tool_version": TOOL_VERSION,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "period": {
            "month": period,
            "start": start,
            "end": end,
            "closed": bool(period_closed),
        },
        "prompt_base": {
            "cohort": "d2_base",
            "prompts": prompts_evaluated,
            "active_prompts": growth.get("active_prompts"),
            "weights_version": weights_version,
            "engines": engines,
            "last_grown": growth["last_grown"],
            "prompts_added_this_month": growth["prompts_added_this_month"],
            "families": _families_from_catalog(conn),
        },
        "prompt_base_q4": {
            "cohort": "q4_geo",
            "active_prompts": growth_q4.get("active_prompts"),
            "last_grown": growth_q4["last_grown"],
            "prompts_added_this_month": growth_q4["prompts_added_this_month"],
        },
        "indicators": indicators,
        "citations": {
            "own": own,
            "universe": universe,
            "citation_sov_pct": citation_sov_pct if citation_sov_pct is not None else 0.0,
            "own_prev": own_prev,
            "universe_prev": universe_prev,
        },
        "competitors": competitors,
        "cited_urls": cited_urls,
        "movers": {
            "threshold_pp": WIN_LOSS_THRESHOLD_PP,
            "wins": wins,
            "losses": losses,
        },
        "actions": list(actions) if actions else [],
        "coverage": {
            "url_detail_engines": url_engines,
            "notes": coverage_notes,
        },
    }
