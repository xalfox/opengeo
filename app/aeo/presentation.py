"""Capa de presentación — Fase 2 (Bloque 1) del rediseño del 30-sep.

Plan: docs/peticiones/2026-09-30-rediseno-presentacion-aeo.md, puntos 1-8.
Lee SOLO las vistas canónicas de Fase 1 (sov_weekly, sov_weekly_prefix,
competitor_sov_weekly) + runs: NUNCA re-agrega llm_responses/serp_aio.

Contratos de la capa:
  - Todo porcentaje viaja como rate_block {n, k, p, lo, hi, low_sample}
    (Wilson 95%). low_sample (n < 10) → la UI lo pinta gris y sin flecha.
  - brand SIEMPRE separado (is_brand): los KPIs generales excluyen
    cluster='brand' y el bloque brand viaja aparte (decisión D4).
  - Cada motor con su denominador; NO existe agregado combinado de motores
    (punto 2: la API no lo devuelve, la UI no puede pintarlo).
  - health por vista: cobertura D2-A (huecos), eventos de error y
    comparable_to_previous (misma cohorte ∧ cobertura ≥95% ∧ run semanal
    canónico en ambas semanas). No comparable → deltas_hidden=true.

Nota UI: "cluster" es campo técnico interno; user-facing = "especialidad".
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from aeo.canonical import derive_run_status, latest_complete_week
from aeo.db import DbConnection, fetch_all, fetch_one
from aeo.disambiguation import owned_domain

Z_95 = 1.959963984540054
LOW_SAMPLE_MIN = 10
ENGINE_ORDER = ("google_aio", "chatgpt", "gemini", "perplexity")
COVERAGE_FLOOR = 0.95


# ---------------------------------------------------------------- pure math

def wilson_ci(k: int, n: int, z: float = Z_95) -> tuple[float | None, float | None]:
    """Intervalo de Wilson al 95% para k éxitos sobre n."""
    if n <= 0:
        return None, None
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = (z / denom) * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    return round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)


def rate_block(k: int, n: int) -> dict[str, Any]:
    lo, hi = wilson_ci(k, n)
    return {
        "n": int(n),
        "k": int(k),
        "p": round(k / n, 4) if n > 0 else None,
        "lo": lo,
        "hi": hi,
        "low_sample": n < LOW_SAMPLE_MIN,
    }


def _iso_widx(week: str) -> int:
    """Índice de semana ISO (lunes) de una etiqueta 'YYYY-Www' — para ventanas
    de CALENDARIO (como RANGE en SQL), no de filas."""
    y, w = week.split("-W")
    return date.fromisocalendar(int(y), int(w), 1).toordinal() // 7


def mma4(points: list[dict[str, Any]]) -> list[float | None]:
    """Ventana móvil de 4 semanas de CALENDARIO (ISO) agregada Σ/Σ — alineada
    con mart_aeo_weekly (MR !120, 04-oct): valor_i = Σk/Σn sobre los puntos de
    las 4 últimas semanas ISO (la propia incluida; huecos no cuentan).

    Nunca promedia rates (regla de denominadores) y una semana sin datos no
    fuerza un 0: simplemente no aporta. Ventana entera sin denominador → None
    (equivale al SAFE_DIVIDE del mart). Valor desde la 1ª semana (ventana
    parcial), también como el mart.
    """
    widx = [_iso_widx(p["week"]) for p in points]
    out: list[float | None] = []
    for i in range(len(points)):
        win = [
            (p["k"], p["n"])
            for j, p in enumerate(points)
            if j <= i and widx[i] - widx[j] <= 3
        ]
        num = sum(k for k, _ in win)
        den = sum(n for _, n in win)
        out.append(round(num / den, 4) if den else None)
    return out


# ------------------------------------------------------------------ helpers

def _default_week(conn: DbConnection, cohort: str) -> str | None:
    """Última semana completa; si no hay run ok, la última con filas en la vista."""
    return latest_complete_week(conn) or _latest_week(conn, cohort)


def resolve_overview_period(
    conn: DbConnection,
    *,
    week: str | None = None,
    period: str | None = None,
    cohort: str = "d2_base",
) -> str | None:
    """Resolve ``week`` / ``period`` query params to an ISO week for overview KPIs.

    Accepts ``YYYY-Www`` directly and ``YYYY-MM`` by mapping to the last week
    present in ``sov_weekly`` for that calendar month.
    """
    raw = (week or period or "").strip() or None
    if not raw:
        return _default_week(conn, cohort)
    if len(raw) == 8 and raw[4:6] == "-W" and raw[:4].isdigit() and raw[6:].isdigit():
        return raw
    if len(raw) == 7 and raw[4] == "-" and raw[:4].isdigit() and raw[5:].isdigit():
        # Last ISO week label that falls in this month (from data we actually have).
        row = fetch_one(
            conn,
            """
            SELECT MAX(week) AS w FROM sov_weekly
            WHERE cohort = ?
              AND week LIKE '____-W__'
              AND substr(week, 1, 4) = ?
              AND CAST(substr(week, 6, 2) AS INTEGER) BETWEEN 1 AND 53
            """,
            (cohort, raw[:4]),
        )
        # Prefer weeks whose Monday falls in the requested month.
        from datetime import date as _date

        year = int(raw[:4])
        month = int(raw[5:7])
        rows = fetch_all(
            conn,
            """
            SELECT DISTINCT week FROM sov_weekly
            WHERE cohort = ? AND week LIKE '____-W__'
            ORDER BY week DESC
            """,
            (cohort,),
        )
        for r in rows:
            label = str(r.get("week") or "")
            try:
                y, w = label.split("-W")
                monday = _date.fromisocalendar(int(y), int(w), 1)
            except ValueError:
                continue
            if monday.year == year and monday.month == month:
                return label
        return (row or {}).get("w") or _default_week(conn, cohort)
    return raw


def _latest_week(conn: DbConnection, cohort: str) -> str | None:
    row = fetch_one(
        conn, "SELECT MAX(week) AS w FROM sov_weekly WHERE cohort = ?", (cohort,)
    )
    return (row or {}).get("w")


def _weeks_window(conn: DbConnection, cohort: str, limit: int) -> list[str]:
    rows = fetch_all(
        conn,
        "SELECT DISTINCT week FROM sov_weekly WHERE cohort = ? ORDER BY week DESC LIMIT ?",
        (cohort, limit),
    )
    return [r["week"] for r in rows]


def _engine_sort(engines: list[str]) -> list[str]:
    order = [e for e in ENGINE_ORDER if e in engines]
    order += sorted(e for e in engines if e not in ENGINE_ORDER)
    return order


# ------------------------------------------------------------------- health

def get_health(conn: DbConnection, *, week: str, cohort: str = "d2_base") -> dict[str, Any]:
    """Punto 5: cobertura, eventos de error y comparabilidad de la semana."""
    run = fetch_one(
        conn,
        "SELECT run_id, status, finished_at FROM runs WHERE run_id = ?",
        (week,),
    )
    derived = derive_run_status(conn, week) if run else None
    prev = fetch_one(
        conn,
        "SELECT MAX(week) AS w FROM sov_weekly WHERE week < ? AND cohort = ?",
        (week, cohort),
    )
    prev_week = (prev or {}).get("w")
    prev_run = (
        fetch_one(
            conn,
            "SELECT run_id, status FROM runs WHERE run_id = ?",
            (prev_week,),
        )
        if prev_week
        else None
    )
    prev_derived = derive_run_status(conn, prev_week) if prev_run else None
    comparable = bool(
        run
        and prev_run
        and (derived or {}).get("coverage", 0) >= COVERAGE_FLOOR
        and (prev_derived or {}).get("coverage", 0) >= COVERAGE_FLOOR
    )
    return {
        "week": week,
        "run_id": (run or {}).get("run_id"),
        "status": (run or {}).get("status"),
        "coverage": (derived or {}).get("coverage"),
        "huecos": (derived or {}).get("errors"),
        "error_events": (derived or {}).get("error_events"),
        "prev_week": prev_week,
        "prev_status": (prev_run or {}).get("status"),
        "prev_coverage": (prev_derived or {}).get("coverage"),
        "comparable_to_previous": comparable,
        "deltas_hidden": not comparable,
    }


# ----------------------------------------------------------------- overview

def _engine_agg(
    conn: DbConnection, *, week: str, cohort: str, prefix: str | None
) -> dict[str, dict[str, list[int]]]:
    q = (
        "SELECT engine, is_brand, SUM(prompts) AS n, SUM(prompts_visible) AS k "
        "FROM sov_weekly_prefix WHERE week = ? AND cohort = ?"
    )
    params: list[Any] = [week, cohort]
    if prefix:
        q += " AND prefix = ?"
        params.append(prefix)
    q += " GROUP BY engine, is_brand"
    agg: dict[str, dict[str, list[int]]] = {}
    for r in fetch_all(conn, q, tuple(params)):
        slot = "brand" if r["is_brand"] else "non_brand"
        agg.setdefault(r["engine"], {"brand": [0, 0], "non_brand": [0, 0]})[slot] = [
            int(r["n"]),
            int(r["k"]),
        ]
    return agg


def get_overview(
    conn: DbConnection,
    *,
    week: str | None = None,
    cohort: str = "d2_base",
    prefix: str | None = None,
) -> dict[str, Any]:
    """Puntos 1+2+3+5: por motor, brand aparte, n+Wilson y salud."""
    week = week or _default_week(conn, cohort)
    if not week:
        return {"week": None, "cohort": cohort, "prefix": prefix, "health": None, "engines": []}
    health = get_health(conn, week=week, cohort=cohort)
    agg = _engine_agg(conn, week=week, cohort=cohort, prefix=prefix)
    prev_agg: dict[str, dict[str, list[int]]] = {}
    if health["prev_week"]:
        prev_agg = _engine_agg(conn, week=health["prev_week"], cohort=cohort, prefix=prefix)
    engines = []
    for eng in _engine_sort(list(agg)):
        nb, br = agg[eng]["non_brand"], agg[eng]["brand"]
        item: dict[str, Any] = {
            "engine": eng,
            "non_brand": rate_block(nb[1], nb[0]),
            "brand": rate_block(br[1], br[0]),
        }
        if not health["deltas_hidden"]:
            pnb = prev_agg.get(eng, {}).get("non_brand", [0, 0])
            cur_p = item["non_brand"]["p"]
            prev_p = (pnb[1] / pnb[0]) if pnb[0] > 0 else None
            item["delta_pp"] = (
                round((cur_p - prev_p) * 100, 2)
                if cur_p is not None and prev_p is not None
                else None
            )
        else:
            item["delta_pp"] = None
        engines.append(item)
    from aeo.sov import _gap_vs_rival_for_week

    gap = _gap_vs_rival_for_week(conn, week, cohort=cohort)
    return {
        "week": week,
        "cohort": cohort,
        "prefix": prefix,
        "health": health,
        "engines": engines,
        "gap_vs_rival_pp": gap,
        "gap_definition": (
            "Cuota de citas de la marca menos la del competidor tracked con más citas, "
            "misma semana y misma cohorte. No es la presencia por cluster."
        ),
        "sample_n": sum(item["non_brand"]["n"] + item["brand"]["n"] for item in engines),
    }


# ------------------------------------------------------------------- series

def get_series(
    conn: DbConnection,
    *,
    engine: str | None = None,
    cluster: str | None = None,
    cohort: str = "d2_base",
    prefix: str | None = None,
    weeks: int = 12,
    brand: bool = False,
    through_week: str | None = None,
) -> dict[str, Any]:
    """Punto 4 (+8): serie semanal por motor con MMA4 de fondo.

    Only weeks with a closed weekly root run (status=ok, YYYY-Www) are charted.
    ``through_week`` caps the series (e.g. scope 2026-W41 excludes W42).
    """
    from aeo.canonical import latest_complete_week

    closed_cap = through_week or latest_complete_week(conn)
    q = (
        "SELECT week, engine, SUM(prompts) AS n, SUM(prompts_visible) AS k "
        "FROM sov_weekly_prefix WHERE cohort = ? AND is_brand = ?"
    )
    params: list[Any] = [cohort, 1 if brand else 0]
    if engine:
        q += " AND engine = ?"
        params.append(engine)
    if cluster:
        q += " AND cluster = ?"
        params.append(cluster)
    if prefix:
        q += " AND prefix = ?"
        params.append(prefix)
    if closed_cap:
        q += " AND week <= ?"
        params.append(closed_cap)
    # Restrict to closed weekly root runs (exclude open/partial / llm-manual weeks).
    q += (
        " AND week IN ("
        "SELECT run_id FROM runs WHERE status = 'ok' "
        "AND (source_run_id IS NULL OR TRIM(COALESCE(source_run_id, '')) = '') "
        "AND length(run_id) = 8 AND run_id LIKE '____-W__'"
        ")"
    )
    q += " GROUP BY week, engine ORDER BY week DESC LIMIT ?"
    params.append(weeks * 10)
    rows = fetch_all(conn, q, tuple(params))
    by_engine: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_engine.setdefault(r["engine"], []).append(
            {"week": r["week"], "n": int(r["n"]), "k": int(r["k"])}
        )
    out = []
    for eng in _engine_sort(list(by_engine)):
        pts = sorted(by_engine[eng], key=lambda x: x["week"])
        blocks = [rate_block(p["k"], p["n"]) for p in pts]
        for p, b in zip(pts, blocks):
            p.update(b)
        mas = mma4(pts)  # Σ/Σ ventana calendario — pts ya lleva week/n/k
        for p, m in zip(pts, mas):
            p["mma4"] = m
        out.append({"engine": eng, "points": pts})
    return {
        "cohort": cohort,
        "prefix": prefix,
        "brand": brand,
        "through_week": closed_cap,
        "engines": out,
    }


# ---------------------------------------------------------------- direction

def get_direction(
    conn: DbConnection,
    *,
    week: str | None = None,
    cohort: str = "d2_base",
) -> dict[str, Any]:
    """Punto 6: presencia no-marca ×motor · Δ vs rival principal · tendencia 4sem."""
    week = week or _default_week(conn, cohort)
    if not week:
        return {"week": None, "cohort": cohort, "health": None, "engines": []}
    health = get_health(conn, week=week, cohort=cohort)
    window = _weeks_window(conn, cohort, 4)  # DESC: [actual, ...]
    agg = _engine_agg(conn, week=week, cohort=cohort, prefix=None)

    # presencia no-marca por semana (para tendencia 4 semanas)
    trend: dict[str, list[float]] = {}
    for w in sorted(window):
        wa = _engine_agg(conn, week=w, cohort=cohort, prefix=None)
        for eng, slots in wa.items():
            n, k = slots["non_brand"]
            trend.setdefault(eng, []).append((k / n) if n > 0 else 0.0)

    engines = []
    for eng in _engine_sort(list(agg)):
        nb = agg[eng]["non_brand"]
        tr = trend.get(eng, [])
        trend_pp = round((tr[-1] - tr[0]) * 100, 2) if len(tr) >= 2 else None
        rival: dict[str, Any] | None = None
        if len(window) >= 2:
            marks = ",".join("?" * len(window))
            top = fetch_one(
                conn,
                f"""
                SELECT domain, SUM(citations) AS c
                FROM competitor_sov_weekly
                WHERE cohort = ? AND engine = ? AND week IN ({marks})
                  AND domain != ?
                GROUP BY domain ORDER BY c DESC LIMIT 1
                """,
                tuple([cohort, eng, *window, owned_domain()]),
            )
            if top:
                own = fetch_one(
                    conn,
                    f"""
                    SELECT SUM(citations) AS c FROM competitor_sov_weekly
                    WHERE cohort = ? AND engine = ? AND week IN ({marks}) AND domain = ?
                    """,
                    tuple([cohort, eng, *window, owned_domain()]),
                )
                total = fetch_one(
                    conn,
                    f"""
                    SELECT SUM(citations) AS c FROM competitor_sov_weekly
                    WHERE cohort = ? AND engine = ? AND week IN ({marks})
                    """,
                    tuple([cohort, eng, *window]),
                )
                own_c = int((own or {}).get("c") or 0)
                rival_c = int(top["c"])
                total_c = int((total or {}).get("c") or 0)
                week_counts = fetch_all(
                    conn,
                    """
                    SELECT domain, SUM(citations) AS c FROM competitor_sov_weekly
                    WHERE cohort = ? AND engine = ? AND week = ? AND domain IN (?, ?)
                    GROUP BY domain
                    """,
                    (cohort, eng, week, owned_domain(), top["domain"]),
                )
                wc = {r["domain"]: int(r["c"]) for r in week_counts}
                rival = {
                    "domain": top["domain"],
                    "rival_citations_4w": rival_c,
                    "own_citations_4w": own_c,
                    "rival_share_4w": round(rival_c / total_c, 4) if total_c else None,
                    "own_share_4w": round(own_c / total_c, 4) if total_c else None,
                    "delta_citations_week": wc.get(owned_domain(), 0) - wc.get(top["domain"], 0),
                }
        engines.append(
            {
                "engine": eng,
                "presence": rate_block(nb[1], nb[0]),
                "trend_4w_pp": trend_pp,
                "rival": rival,
            }
        )
    return {"week": week, "cohort": cohort, "health": health, "engines": engines}


# -------------------------------------------------------------- operational

def get_operational(
    conn: DbConnection,
    *,
    week: str | None = None,
    cohort: str = "d2_base",
    prefix: str | None = None,
    engine: str | None = None,
    limit_gaps: int = 50,
) -> dict[str, Any]:
    """Punto 7: heatmap especialidad×motor (no-marca) + gaps con URL candidata."""
    week = week or _default_week(conn, cohort)
    if not week:
        return {"week": None, "health": None, "heatmap": [], "gaps": []}
    health = get_health(conn, week=week, cohort=cohort)
    q = (
        "SELECT cluster, engine, SUM(prompts) AS n, SUM(prompts_visible) AS k "
        "FROM sov_weekly_prefix WHERE week = ? AND cohort = ? AND is_brand = 0"
    )
    params: list[Any] = [week, cohort]
    if prefix:
        q += " AND prefix = ?"
        params.append(prefix)
    if engine:
        q += " AND engine = ?"
        params.append(engine)
    q += " GROUP BY cluster, engine ORDER BY cluster, engine"
    heatmap = []
    for r in fetch_all(conn, q, tuple(params)):
        cell = rate_block(int(r["k"]), int(r["n"]))
        cell["cluster"] = r["cluster"]  # técnico; la UI muestra "especialidad"
        cell["engine"] = r["engine"]
        heatmap.append(cell)

    gaps = fetch_all(
        conn,
        """
        SELECT opportunity_id, prompt_id, cluster, engine, rival_domain,
               cited_url, impact_score, status
        FROM opportunities
        WHERE status = 'open'
        ORDER BY CASE WHEN impact_score IS NULL THEN 1 ELSE 0 END, impact_score DESC
        LIMIT ?
        """,
        (limit_gaps,),
    )
    out_gaps = []
    for g in gaps:
        own = fetch_one(
            conn,
            """
            SELECT url FROM serp_organic
            WHERE domain = ? AND cluster = ? AND url IS NOT NULL
            ORDER BY snapshot_date DESC LIMIT 1
            """,
            (owned_domain(), g["cluster"]),
        )
        row = dict(g)
        row["candidate_own_url"] = (own or {}).get("url")
        out_gaps.append(row)
    return {
        "week": week,
        "cohort": cohort,
        "prefix": prefix,
        "health": health,
        "heatmap": heatmap,
        "gaps": out_gaps,
    }
