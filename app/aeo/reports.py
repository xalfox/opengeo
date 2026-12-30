"""Weekly/monthly executive report + today digest composition."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

from aeo.competitors import get_competitor_kpis
from aeo.citations import list_owned_citations
from aeo.db import DbConnection, fetch_one
from aeo.disambiguation import brand_name
from aeo.export_monthly import build_aeo_export_v1
from aeo.opportunities import ensure_opportunities_table, list_opportunities
from aeo.insights import ACTION_DELTA_THRESHOLD, METRIC_LABELS
from aeo.sov import (
    OWN_COMPARE_KEYS,
    compare_period_kpis,
    get_gaps,
    get_global_kpis,
    get_own_kpi_spark_series,
    get_period_prompt_movers,
    get_prompt_movers,
    latest_closed_month,
    previous_period,
)
from aeo.sov import _latest_month, _latest_week

_METRIC_LABELS = METRIC_LABELS
# Narrative wins/losses need meaningful move; actions are stricter.
_WIN_LOSS_THRESHOLD = 0.005  # 0.5 pp
_ACTION_DELTA_THRESHOLD = ACTION_DELTA_THRESHOLD
_PERIOD_TAG = {"week": "WoW", "month": "MoM"}


def _rewrite_conclusion_head(
    item: dict[str, Any],
    key: str,
    delta: float,
    prev: str | None,
    confidence: str | None,
    n_shared: Any,
) -> str:
    """R5: primera frase de la conclusión con delta/confianza/n reales.

    El texto persistido puede llevar el delta de la corrida previa al fix
    (p. ej. "−3,8 pp (confianza comparable)"): se sustituye SOLO la primera
    frase y se conservan los movers/gaps del texto original.
    """
    import re as _re

    v = float(delta)
    verb = "subió" if v > 0 else "bajó" if v < 0 else "sin cambio"
    label = METRIC_LABELS.get(key, key.replace("_", " "))
    head = (
        f"{label} {verb} {v * 100:+.2f} pp LFL vs {prev} "
        f"(confianza {confidence or '—'}"
        + (f", n compartido {n_shared}" if n_shared else "")
        + ")."
    )
    old_conclusion = str(item.get("conclusion") or "")
    if "LFL vs" in old_conclusion:
        return _re.sub(
            r"^.*?LFL vs \S+ \(confianza [^)]*\)\.",
            head,
            old_conclusion,
            count=1,
        )
    return head


def _what_changed(
    conn: DbConnection,
    *,
    allow_partial: bool,
    current: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Same week-vs-week compare as the executive report, including gap."""
    del current
    from aeo.markets import reads_base_cache

    if not reads_base_cache():
        return {
            "available": False,
            "current_run_id": None,
            "previous_run_id": None,
            "grain": "week",
            "partial": False,
            "compare": None,
            "insights": [],
        }
    from aeo.canonical import resolve_display_period
    from aeo.insights import ensure_insights_for_run

    resolved = resolve_display_period(
        conn,
        grain="week",
        prefer_complete=not allow_partial,
    )
    week = resolved.get("period")
    prev = previous_period(conn, grain="week", period=week) if week else None
    if not week or not prev:
        return {
            "available": False,
            "current_run_id": week,
            "previous_run_id": prev,
            "grain": "week",
            "partial": bool(resolved.get("partial")),
            "compare": None,
            "insights": [],
        }

    kpis = get_global_kpis(conn, week=week)
    serp_id = (kpis.get("data_health") or {}).get("serp_run_id") or kpis.get("run_id") or week
    insights = ensure_insights_for_run(conn, serp_id) if serp_id else []
    compare = compare_period_kpis(conn, grain="week", current=week, previous=prev)
    # F2 (Ronda 7.1): el delta del gap llega del compare — LFL sobre prompts
    # compartidos y rival tracked canónico (sov.compare_period_kpis). No
    # sobrescribir con la resta de totales por periodo (rival top variable).
    deltas = dict(compare.get("deltas") or {})
    # Drop binary presence flips that surface as ±100 pp in the UI.
    cleaned: dict[str, Any] = {}
    for key, value in deltas.items():
        if value is None:
            continue
        try:
            num = float(value)
        except (TypeError, ValueError):
            cleaned[key] = value
            continue
        if abs(num) >= 0.995 and key != "gap_vs_rival_pp":
            continue
        cleaned[key] = value
    compare = {**compare, "deltas": cleaned}

    # R5 (Ronda 7): insights shown in Hoy/Ejecutivo must match the WoW cards —
    # override the run-based stored deltas with the period LFL compare and
    # surface the real confidence + shared-prompt count (n compartido).
    cmp_deltas = dict(compare.get("deltas") or {})
    cmp_confidence = compare.get("confidence")
    n_shared = compare.get("n_shared")
    for item in insights:
        key = str(item.get("metric_key") or "")
        new_delta = cmp_deltas.get(key)
        if isinstance(new_delta, (int, float)):
            item["delta"] = new_delta
            item["direction"] = (
                "up" if float(new_delta) > 0 else "down" if float(new_delta) < 0 else "flat"
            )
        if cmp_confidence:
            item["confidence"] = cmp_confidence
        item["n_shared"] = n_shared
        item["compare_basis"] = "period_lfl"
        # R5: la primera frase persistida puede llevar el delta/confianza de
        # la corrida previa al fix — reescribirla con los valores reales del
        # compare de periodo y conservar movers/gaps del texto original.
        if isinstance(new_delta, (int, float)):
            item["conclusion"] = _rewrite_conclusion_head(
                item,
                key,
                float(new_delta),
                prev,
                cmp_confidence,
                n_shared,
            )

    return {
        "available": True,
        "current_run_id": week,
        "previous_run_id": prev,
        "grain": "week",
        "partial": bool(resolved.get("partial")),
        "compare": compare,
        "confidence": cmp_confidence,
        "n_shared": n_shared,
        "insights": insights,
    }


def build_today_digest(conn: DbConnection) -> dict[str, Any]:
    """Panel Hoy: health, movers, gaps, open opportunities, anomalies."""
    from aeo.canonical import latest_complete_week
    from aeo.sov import _latest_run_in_week

    from aeo.markets import BASE_MARKET_ID, current_market, reads_base_cache

    ensure_opportunities_table(conn)
    # Prefer last closed week (KPI truth) — not the latest manual LLM run.
    # A non-base market does not adopt Spain's closed week.
    closed_week = latest_complete_week(conn) if reads_base_cache() else None
    if closed_week:
        kpis = get_global_kpis(conn, week=closed_week)
    else:
        kpis = get_global_kpis(conn, latest_run=True, allow_partial=True)
    health = (kpis or {}).get("data_health") or {}
    what = _what_changed(conn, allow_partial=True, current=kpis)
    movers = get_prompt_movers(conn, allow_partial=True, limit=5)
    gaps = get_gaps(
        conn,
        threshold=0.3,
        week=closed_week,
        latest_run=False,
        allow_partial=False,
    )[:8]
    opps = list_opportunities(conn, status="open", limit=10, latest_run=True)
    from aeo.opportunities import build_weekly_quick_wins

    quick_wins = build_weekly_quick_wins(conn, limit=5)
    competitor_kpis = get_competitor_kpis(conn)

    kpi_run_id = None
    if closed_week:
        kpi_run_id = _latest_run_in_week(conn, closed_week) or closed_week
    if not kpi_run_id:
        kpi_run_id = (kpis or {}).get("run_id") or (health or {}).get("serp_run_id")
    last_run = None
    if kpi_run_id:
        last_run = fetch_one(
            conn,
            """
            SELECT run_id, status, finished_at, error_summary, api_error_count,
                   cost_actual_usd, cost_estimated_usd, origin, cadence
            FROM runs
            WHERE run_id = ?
            """,
            (kpi_run_id,),
        )
    if not last_run:
        last_run = fetch_one(
            conn,
            """
            SELECT run_id, status, finished_at, error_summary, api_error_count,
                   cost_actual_usd, cost_estimated_usd, origin, cadence
            FROM runs
            WHERE status IS NOT NULL AND status != 'running'
              AND COALESCE(market_id, ?) = ?
              AND (
                cadence = 'weekly'
                OR run_id LIKE '____-W__'
                OR run_id LIKE '____-W___'
                OR run_id LIKE '%:____-W__'
                OR run_id LIKE '%:____-W___'
              )
            ORDER BY COALESCE(finished_at, started_at) DESC
            LIMIT 1
            """,
            (BASE_MARKET_ID, current_market()),
        )
    anomalies: list[dict[str, str]] = []
    if last_run and last_run.get("status") in ("error", "partial", "aborted_budget"):
        anomalies.append(
            {
                "type": "run_status",
                "message": f"Última corrida {last_run['run_id']} → {last_run['status']}",
            }
        )
    if health.get("using_partial"):
        anomalies.append({"type": "partial_data", "message": "KPIs usan corrida parcial"})
    from aeo.llm_coverage import llm_denominator_snapshot

    llm_denominator = llm_denominator_snapshot(conn, week=closed_week)
    citation_gap = float(((kpis or {}).get("totals") or {}).get("gap_vs_rival_pp") or 0)
    if citation_gap < 0:
        rival = (competitor_kpis.get("top_rival") or {}).get("domain") or "rival"
        anomalies.append(
            {
                "type": "rival_ahead",
                "message": (
                    f"Gap de cuota vs {rival} ({citation_gap * 100:+.1f} pp). "
                    "Cuota de citas, no presencia por cluster."
                ),
            }
        )

    return {
        "kpis": kpis,
        "data_health": health,
        "what_changed": what,
        "prompt_movers": movers,
        "top_gaps": gaps,
        "opportunities": opps,
        "quick_wins": quick_wins,
        "competitor_kpis": competitor_kpis,
        "last_run": last_run,
        "anomalies": anomalies,
        "llm_denominator": llm_denominator,
    }


def build_executive_report(
    conn: DbConnection,
    *,
    grain: str = "week",
    period: str | None = None,
    cohort: str | None = None,
    composition: str = "lfl",
) -> dict[str, Any]:
    """Compose own-brand executive report for a week (WoW) or month (MoM).

    Month default uses the latest *closed* month (validated by data in a later month).
    Metrics are scoped to a single cohort (default d2_base); never compare across cohorts.
    """
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    if grain not in ("week", "month"):
        raise ValueError(f"Unsupported grain: {grain}")

    from aeo.canonical import resolve_display_period

    explicit_period = bool(period and str(period).strip())
    display = resolve_display_period(conn, grain=grain, period=period, prefer_complete=True)
    resolved = display.get("period")
    period_closed = bool(display.get("period_closed"))
    period_partial = bool(display.get("partial"))
    # Default weekly landing matches Visibilidad: latest ok SERP run merged
    # with the latest ok LLM run. An explicit period keeps the calendar rollup.
    snapshot = "period"
    if grain == "month":
        kpis = (
            get_global_kpis(conn, month=resolved, cohort=cohort_key)
            if resolved
            else {
                "scope": "month",
                "week": None,
                "month": None,
                "run_id": None,
                "cohort": cohort_key,
                "engines": [],
                "totals": {},
            }
        )
        period_label = "mes"
        period_key = (kpis or {}).get("month") or resolved
    elif not explicit_period:
        fresh = get_global_kpis(conn, latest_run=True, cohort=cohort_key)
        if fresh.get("run_id"):
            kpis = fresh
            snapshot = "latest_run"
            period_label = "semana"
            period_key = fresh.get("week") or resolved
            if period_key and period_key != resolved:
                display = resolve_display_period(
                    conn, grain="week", period=str(period_key), prefer_complete=True
                )
                period_closed = bool(display.get("period_closed"))
                period_partial = bool(display.get("partial"))
        else:
            kpis = (
                get_global_kpis(conn, week=resolved, cohort=cohort_key)
                if resolved
                else {
                    "scope": "week",
                    "week": None,
                    "month": None,
                    "run_id": None,
                    "cohort": cohort_key,
                    "engines": [],
                    "totals": {},
                }
            )
            period_label = "semana"
            period_key = (kpis or {}).get("week") or resolved
    else:
        kpis = (
            get_global_kpis(conn, week=resolved, cohort=cohort_key)
            if resolved
            else {
                "scope": "week",
                "week": None,
                "month": None,
                "run_id": None,
                "cohort": cohort_key,
                "engines": [],
                "totals": {},
            }
        )
        period_label = "semana"
        period_key = (kpis or {}).get("week") or resolved

    compare = (
        compare_period_kpis(
            conn,
            grain=grain,
            current=period_key,
            current_kpis=kpis,
            cohort=cohort_key,
            composition=composition,
        )
        if period_key
        else {
            "compatible": False,
            "confidence": "incomparable",
            "deltas": {key: None for key in OWN_COMPARE_KEYS},
            "period_a": None,
            "period_b": None,
        }
    )
    prev = compare.get("period_a") or (
        previous_period(conn, grain=grain, period=period_key) if period_key else None
    )
    movers = (
        get_period_prompt_movers(
            conn, grain=grain, current=period_key, previous=prev, limit=8
        )
        if period_key
        else {"available": False, "gains": [], "drops": []}
    )
    owned = list_owned_citations(
        conn,
        limit=20,
        week=period_key if grain == "week" else None,
        month=period_key if grain == "month" else None,
    )
    from aeo.forecast import get_vp_targets
    from aeo.llm_coverage import llm_denominator_snapshot

    window_weeks = int(get_vp_targets().get("vp_window_weeks") or 8)
    # Weekly views follow the configured LFL window. Monthly history stays on
    # the existing 8-period spark; monthly VP targets are not defined yet.
    spark_periods = window_weeks if grain == "week" else 8
    spark = (
        get_own_kpi_spark_series(conn, grain=grain, periods=spark_periods, cohort=cohort_key)
        if period_key
        else {}
    )

    totals = (kpis or {}).get("totals") or {}
    deltas = compare.get("deltas") or {}
    wins: list[str] = []
    losses: list[str] = []
    for key in OWN_COMPARE_KEYS:
        if key == "citation_share_of_voice":
            continue  # alias of share_of_voice
        delta = deltas.get(key)
        if not isinstance(delta, (int, float)):
            continue
        if abs(delta) < _WIN_LOSS_THRESHOLD:
            continue
        label = _METRIC_LABELS.get(key, key.replace("_", " "))
        if delta > 0:
            wins.append(f"{label} ▲ {delta * 100:.1f}pp")
        else:
            losses.append(f"{label} ▼ {abs(delta) * 100:.1f}pp")

    tag = _PERIOD_TAG[grain]
    try:
        from aeo.brand_citations import brand_citation_report

        brand_citations = brand_citation_report(
            conn,
            grain=grain,
            period=period_key if isinstance(period_key, str) else None,
        )
    except Exception:
        logger.exception("brand citation report skipped")
        brand_citations = {"available": False, "status": "error"}
    actions = _own_actions(totals, deltas, movers, period_tag=tag)
    narrative = {
        "headline": _own_headline(totals, deltas, grain=grain),
        "tldr": compose_executive_tldr(
            _tldr_facts(
                totals=totals,
                deltas=deltas,
                spark=spark,
                period=period_key if isinstance(period_key, str) else None,
                previous=prev if isinstance(prev, str) else None,
                grain=grain,
                movers=movers,
            )
        ),
        "wins": wins[:6]
        or [f"Sin wins ≥0.5pp vs {period_label} anterior"],
        "losses": losses[:6]
        or [f"Sin pérdidas ≥0.5pp vs {period_label} anterior"],
        "actions": actions,
    }

    markdown = render_executive_markdown(
        grain=grain,
        period=period_key,
        previous=prev,
        narrative=narrative,
        totals=totals,
        deltas=deltas,
        movers=movers,
        owned=owned,
        period_closed=period_closed,
        brand_citations=brand_citations,
    )

    export = build_aeo_export_v1(
        conn,
        grain=grain,
        period=period_key if isinstance(period_key, str) else None,
        period_closed=period_closed,
        kpis=kpis,
        compare=compare,
        actions=list(narrative.get("actions") or []),
    )

    monthly_run = None
    if grain == "month" and isinstance(period_key, str) and period_key:
        from aeo.schedule import resolve_canonical_monthly_run

        monthly_run = resolve_canonical_monthly_run(conn, period_key)

    from aeo.forecast import build_executive_forecast

    forecast_payload = build_executive_forecast(
        conn,
        grain=grain,
        period=period_key if grain == "month" and isinstance(period_key, str) else None,
        periods=spark_periods,
        horizon=4 if grain == "week" else 3,
        cohort=cohort_key,
    )
    from aeo.domain_roles import promotion_timeline

    promotions = promotion_timeline(conn)

    return {
        "grain": grain,
        "snapshot": snapshot,
        "period": period_key,
        "week": period_key if grain == "week" else None,
        "month": period_key if grain == "month" else None,
        "cohort": cohort_key,
        "previous_period": prev,
        "period_closed": period_closed,
        "partial": period_partial,
        "run_id": (kpis or {}).get("run_id"),
        "monthly_run": monthly_run,
        "kpis": kpis,
        "compare": compare,
        # F2 (Ronda 7.1): misma tarjeta Qué cambió que Hoy — misma función,
        # mismos kpis → deltas idénticos a las tarjetas WoW.
        "what_changed": _what_changed(conn, allow_partial=True, current=kpis),
        "composition": composition,
        "promotions": promotions,
        "spark_series": spark,
        "prompt_movers": movers,
        "owned_citations": owned,
        "brand_citations": brand_citations,
        "narrative": narrative,
        "markdown": markdown,
        "export": export,
        "targets": forecast_payload.get("targets"),
        "forecast": forecast_payload,
        "llm_denominator": llm_denominator_snapshot(
            conn, week=period_key if grain == "week" and isinstance(period_key, str) else None
        ),
    }


def build_weekly_report(
    conn: DbConnection, *, week: str | None = None, cohort: str | None = None
) -> dict[str, Any]:
    """Thin wrapper around build_executive_report(grain=week) for backwards compatibility."""
    from aeo.markets import BASE_MARKET_ID, build_market_executive, current_market

    if current_market() != BASE_MARKET_ID:
        return build_market_executive(
            conn, current_market(), grain="week", period=week, cohort=cohort
        )
    report = build_executive_report(conn, grain="week", period=week, cohort=cohort)
    report["cohort"] = report.get("cohort") or cohort or "d2_base"
    # Legacy fields still consumed by older clients / tests
    report["what_changed"] = _what_changed(conn, allow_partial=False)
    report["gaps"] = get_gaps(
        conn, threshold=0.3, week=week, latest_run=not week, cohort=report["cohort"]
    )[:15]
    report["competitor_kpis"] = get_competitor_kpis(conn)
    return report


def _own_headline(
    totals: dict[str, Any],
    deltas: dict[str, Any],
    *,
    grain: str,
) -> str:
    vis = float(totals.get("brand_visibility_rate") or 0) * 100
    cite = float(totals.get("share_of_voice") or totals.get("citation_share_of_voice") or 0) * 100
    tag = "WoW" if grain == "week" else "MoM"
    d_vis = deltas.get("brand_visibility_rate")
    d_cite = deltas.get("share_of_voice")
    parts = [f"Visibilidad {vis:.1f}%", f"Citation SoV {cite:.1f}%"]
    if isinstance(d_vis, (int, float)):
        parts.append(f"Δ vis {d_vis * 100:+.1f}pp {tag}")
    elif isinstance(d_cite, (int, float)):
        parts.append(f"Δ cite {d_cite * 100:+.1f}pp {tag}")
    return " · ".join(parts)


def _series_trend(values: list[float] | None) -> str:
    if not values or len(values) < 2:
        return "sin serie"
    delta = float(values[-1]) - float(values[0])
    if abs(delta) < 0.005:
        return "plana"
    return "al alza" if delta > 0 else "a la baja"


def _tldr_facts(
    *,
    totals: dict[str, Any],
    deltas: dict[str, Any],
    spark: dict[str, list[float]] | None,
    period: str | None,
    previous: str | None,
    grain: str,
    movers: dict[str, Any] | None,
) -> dict[str, Any]:
    def pct(key: str) -> float:
        return round(float(totals.get(key) or 0) * 100, 1)

    def pp(key: str) -> float | None:
        raw = deltas.get(key)
        if not isinstance(raw, (int, float)):
            return None
        return round(float(raw) * 100, 1)

    drops = []
    for row in (movers or {}).get("drops") or []:
        label = (str(row.get("text") or "").strip() or str(row.get("prompt_id") or ""))[:80]
        delta = row.get("delta")
        if label and isinstance(delta, (int, float)):
            drops.append({"prompt": label, "delta_pp": round(float(delta) * 100, 1)})
    gains = []
    for row in (movers or {}).get("gains") or []:
        label = (str(row.get("text") or "").strip() or str(row.get("prompt_id") or ""))[:80]
        delta = row.get("delta")
        if label and isinstance(delta, (int, float)):
            gains.append({"prompt": label, "delta_pp": round(float(delta) * 100, 1)})
    series = (spark or {}).get("brand_visibility_rate") or []
    gap = totals.get("gap_vs_rival_pp")
    return {
        "period": period,
        "previous": previous,
        "tag": _PERIOD_TAG.get(grain, "WoW"),
        "visibility_pct": pct("brand_visibility_rate"),
        "citation_sov_pct": pct("share_of_voice"),
        "mention_sov_pct": pct("mention_share_of_voice"),
        "delta_visibility_pp": pp("brand_visibility_rate"),
        "delta_citation_pp": pp("share_of_voice"),
        "delta_mention_pp": pp("mention_share_of_voice"),
        "visibility_trend": _series_trend(series),
        "gap_pp": round(float(gap), 1) if isinstance(gap, (int, float)) else None,
        "top_drops": drops[:3],
        "top_gains": gains[:3],
    }


def fallback_executive_tldr(facts: dict[str, Any]) -> str:
    """Deterministic lead when the model is unavailable. No operational noise."""
    period = facts.get("period") or "este periodo"
    previous = facts.get("previous") or "el periodo anterior"
    tag = facts.get("tag") or "WoW"
    vis = facts.get("visibility_pct")
    cite = facts.get("citation_sov_pct")
    mention = facts.get("mention_sov_pct")
    d_vis = facts.get("delta_visibility_pp")
    trend = facts.get("visibility_trend") or "sin serie"
    gap = facts.get("gap_pp")
    sentences = [
        f"En {period} la visibilidad está en {vis:.1f}% y el SoV de citas en {cite:.1f}%."
    ]
    if isinstance(d_vis, (int, float)):
        if d_vis > 0.05:
            move = f"sube {d_vis:.1f} pp"
        elif d_vis < -0.05:
            move = f"baja {abs(d_vis):.1f} pp"
        else:
            move = "apenas se mueve"
        sentences.append(f"Frente a {previous} la visibilidad {move} ({tag}).")
    if trend == "plana":
        sentences.append("La serie reciente está plana: no hay avance sostenido.")
    elif trend == "al alza":
        sentences.append("La serie reciente va al alza.")
    elif trend == "a la baja":
        sentences.append("La serie reciente va a la baja.")
    if isinstance(mention, (int, float)):
        sentences.append(f"La cuota de menciones queda en {mention:.1f}%.")
    if isinstance(gap, (int, float)):
        sentences.append(f"La distancia con el competidor principal es {gap:+.1f} pp.")
    if isinstance(cite, (int, float)) and cite < 5:
        sentences.append("Prioridad: conseguir más citas propias en AIO y en los LLM.")
    elif isinstance(d_vis, (int, float)) and d_vis < -0.3:
        sentences.append("Prioridad: recuperar la visibilidad que se perdió en este corte.")
    else:
        sentences.append("Prioridad: sostener el nivel y ampliar las citas que ya aparecen.")
    return " ".join(sentences)


def compose_executive_tldr(facts: dict[str, Any]) -> str:
    """Short Spanish brief. Cached with the executive payload; falls back offline."""
    fallback = fallback_executive_tldr(facts)
    try:
        from aeo.openrouter_client import OpenRouterClient, OpenRouterError
    except Exception:
        return fallback
    client = OpenRouterClient(timeout_s=20)
    if not client.configured:
        return fallback
    system = (
        f"Eres el analista de AEO de {brand_name()}. Escribe un TLDR en español de 3 o 4 frases "
        "para dirección. Usa solo los hechos del JSON. Di si hay avance o estancamiento "
        "y una sola prioridad. No menciones corridas, deploys ni sistemas. "
        "No enumeres porcentajes sin interpretarlos."
    )
    user = json.dumps(facts, ensure_ascii=False)
    try:
        text = asyncio.run(
            client.chat_completion(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                prefer_cheap=True,
                temperature=0.3,
                max_tokens=280,
            )
        )
    except (OpenRouterError, OSError, RuntimeError) as exc:
        logger.info("Executive TLDR fallback: %s", exc)
        return fallback
    except Exception:
        logger.exception("Executive TLDR failed")
        return fallback
    cleaned = " ".join(str(text or "").split())
    if not cleaned or "abortad" in cleaned.lower():
        return fallback
    return cleaned[:900]


def _binary_presence_flip(delta: float) -> bool:
    """A 0↔1 presence jump prints as ±100.0pp and is not a sustained move."""
    return abs(delta) >= 0.995


def _own_actions(
    totals: dict[str, Any],
    deltas: dict[str, Any],
    movers: dict[str, Any] | None,
    *,
    period_tag: str = "WoW",
) -> list[str]:
    actions: list[str] = []
    for key in (
        "brand_visibility_rate",
        "share_of_voice",
        "serp_citation_rate",
        "llm_mention_rate",
        "llm_citation_rate",
    ):
        delta = deltas.get(key)
        if isinstance(delta, (int, float)) and delta <= -_ACTION_DELTA_THRESHOLD:
            if _binary_presence_flip(float(delta)):
                continue
            label = _METRIC_LABELS.get(key, key)
            actions.append(f"Recuperar {label} ({delta * 100:.1f}pp)")
    if float(totals.get("serp_citation_rate") or 0) < 0.1 and int(
        totals.get("serp_prompts") or 0
    ) > 0:
        actions.append("Reforzar contenido citable para AIO (citation rate baja)")
    if float(totals.get("llm_mention_rate") or 0) < 0.1 and int(
        totals.get("llm_responses") or 0
    ) > 0:
        actions.append("Mejorar presencia de mención en motores LLM")
    drops = (movers or {}).get("drops") or []
    for m in drops[:3]:
        pid = m.get("prompt_id")
        if not pid:
            continue
        label = (str(m.get("text") or "").strip() or str(pid))
        d = m.get("delta")
        if isinstance(d, (int, float)) and d < 0 and not _binary_presence_flip(float(d)):
            actions.append(f"Revisar caída {period_tag} en {label} ({d * 100:.1f}pp)")
        else:
            actions.append(f"Revisar caída {period_tag} en {label}")
    # Dedupe preserve order
    seen: set[str] = set()
    unique: list[str] = []
    for a in actions:
        if a in seen:
            continue
        seen.add(a)
        unique.append(a)
    return unique[:6] or ["Revisar movers y URLs propias citadas"]


def _brand_index_markdown(brand: dict[str, Any] | None) -> list[str]:
    if not brand or not brand.get("available"):
        return []
    delta = brand.get("delta_mentions")
    delta_txt = ""
    if isinstance(delta, int):
        sign = "+" if delta > 0 else ""
        prev = brand.get("previous_week") or "snapshot anterior"
        delta_txt = f" ({sign}{delta} vs {prev})"
    new_urls = brand.get("new_urls")
    lost_urls = brand.get("lost_urls")
    url_delta = ""
    if isinstance(new_urls, int) and isinstance(lost_urls, int):
        url_delta = f" (altas {new_urls}, bajas {lost_urls})"
    label = str(brand.get("label") or "Índice Google AI Overview")
    lines = [
        "",
        f"## {label}",
        str(brand.get("note") or "Foto del índice de DataForSEO. Distinta del Citation SoV de los prompts."),
        f"- Citas en el índice: {int(brand.get('total_mentions') or 0)}{delta_txt}",
        f"- Volumen de búsqueda AI: {int(brand.get('ai_search_volume') or 0)}",
        f"- URLs propias distintas: {int(brand.get('unique_owned_urls') or 0)}{url_delta}",
        f"- Cobertura del detalle: {brand.get('coverage_text') or '—'}",
    ]
    return lines


def render_executive_markdown(
    *,
    grain: str,
    period: str | None,
    previous: str | None,
    narrative: dict[str, Any],
    totals: dict[str, Any],
    deltas: dict[str, Any],
    movers: dict[str, Any] | None,
    owned: list[dict[str, Any]],
    period_closed: bool = False,
    brand_citations: dict[str, Any] | None = None,
) -> str:
    title = "semanal" if grain == "week" else "mensual"
    tag = _PERIOD_TAG[grain]
    closed_note = " (mes cerrado)" if grain == "month" and period_closed else ""
    lines = [
        f"# Resumen {title} AEO — {period or 'sin datos'}{closed_note}",
        "",
        narrative.get("headline") or "",
        "",
    ]
    tldr = str(narrative.get("tldr") or "").strip()
    if tldr:
        lines += [tldr, ""]
    if previous:
        lines.append(f"_Comparado con {previous} ({tag})_")
        lines.append("")
    lines += [
        "## Indicadores",
        f"- Visibilidad de marca: {float(totals.get('brand_visibility_rate') or 0)*100:.1f}%"
        + _delta_suffix(deltas.get("brand_visibility_rate")),
        f"- Cuota menciones: {float(totals.get('mention_share_of_voice') or 0)*100:.1f}%"
        + _delta_suffix(deltas.get("mention_share_of_voice")),
        f"- Citation SoV: {float(totals.get('share_of_voice') or 0)*100:.1f}%"
        + _delta_suffix(deltas.get("share_of_voice")),
        f"- Classic SERP SoV: {float(totals.get('classic_sov') or 0)*100:.1f}%"
        + _delta_suffix(deltas.get("classic_sov")),
        f"- AIO availability: {float(totals.get('aio_present_rate') or 0)*100:.1f}%"
        + _delta_suffix(deltas.get("aio_present_rate")),
        f"- Brand citation in AIO: {float(totals.get('serp_citation_rate') or 0)*100:.1f}%"
        + _delta_suffix(deltas.get("serp_citation_rate")),
        f"- LLM mentions: {float(totals.get('llm_mention_rate') or 0)*100:.1f}%"
        + _delta_suffix(deltas.get("llm_mention_rate")),
        f"- LLM citations: {float(totals.get('llm_citation_rate') or 0)*100:.1f}%"
        + _delta_suffix(deltas.get("llm_citation_rate")),
        "",
        "## Wins",
    ]
    for w in narrative.get("wins") or ["—"]:
        lines.append(f"- {w}")
    lines += ["", "## Losses"]
    for w in narrative.get("losses") or ["—"]:
        lines.append(f"- {w}")
    lines += ["", "## Acciones sugeridas"]
    for a in narrative.get("actions") or ["—"]:
        lines.append(f"- {a}")
    if movers and (movers.get("gains") or movers.get("drops")):
        lines += ["", f"## Prompt movers ({tag})"]
        for m in (movers.get("gains") or [])[:5]:
            lines.append(f"- {_mover_md_line(m, up=True)}")
        for m in (movers.get("drops") or [])[:5]:
            lines.append(f"- {_mover_md_line(m, up=False)}")
    lines += _brand_index_markdown(brand_citations)
    if owned:
        lines += ["", "## Contenido citable (URLs propias citadas)"]
        for o in owned[:10]:
            # Prefer prompt text for legacy importers; prompt_id lives in params.json.
            label = (str(o.get("text") or "").strip() or str(o.get("prompt_id") or "").strip())
            lines.append(
                f"- {o.get('url') or o.get('domain')} · {o.get('engine')} · {label}"
            )
    lines.append("")
    return "\n".join(lines)


def _mover_md_line(m: dict[str, Any], *, up: bool) -> str:
    arrow = "▲" if up else "▼"
    pid = m.get("prompt_id") or "?"
    label = (str(m.get("text") or "").strip() or str(pid))
    delta = m.get("delta")
    cur = m.get("presence_rate")
    prev = m.get("previous_presence_rate")
    if isinstance(delta, (int, float)) and isinstance(cur, (int, float)) and isinstance(
        prev, (int, float)
    ):
        return (
            f"{arrow} {label}: {delta * 100:+.1f}pp "
            f"({prev * 100:.0f}% → {cur * 100:.0f}%)"
        )
    return f"{arrow} {label}: {delta}"


def _delta_suffix(delta: Any) -> str:
    if not isinstance(delta, (int, float)):
        return ""
    return f" ({delta * 100:+.1f}pp)"


def render_weekly_markdown(
    *,
    week: str | None,
    narrative: dict[str, Any],
    totals: dict[str, Any],
    competitor_kpis: dict[str, Any] | None = None,
    movers: dict[str, Any] | None = None,
    owned: list[dict[str, Any]] | None = None,
    deltas: dict[str, Any] | None = None,
    previous: str | None = None,
) -> str:
    """Back-compat wrapper; prefer render_executive_markdown."""
    _ = competitor_kpis  # intentionally unused (own-metrics report)
    return render_executive_markdown(
        grain="week",
        period=week,
        previous=previous,
        narrative=narrative,
        totals=totals,
        deltas=deltas or {},
        movers=movers,
        owned=owned or [],
    )
