"""Regla canónica de series y estado de runs (petición 2026-09-30, Bloque 0).

Decisión del owner (30-sep): D1-A backfill completo · D2-A umbral de errores
máx(5, 1%·planned) · D3-A congelación salvo --force · vistas canónicas en
schema.{postgres,}sql.

Este módulo NO re-implementa la lógica SQL de las vistas: clasifica labels,
deriva el estado de un run (regla D2-A) y audita la serie. La clasificación
usa el mismo patrón que el SQL de las vistas:

  weekly : '20__-W__' o 'llm-20__-W__'   → periodo = últimos 8 chars
  monthly: 'monthly-20__-__%'            → periodo = 7 chars tras 'monthly-'
  orphan : cualquier otra cosa (solo llena semanas sin run semanal canónico)
"""

from __future__ import annotations

from datetime import datetime

import math
from typing import Any

from aeo.db import DbConnection, fetch_all, fetch_one


def root_id(run: dict[str, Any] | None) -> str:
    """Label raíz de un run: su source_run_id si es refill, si no su propio id."""
    if not run:
        return ""
    src = (run.get("source_run_id") or "").strip()
    return src or (run.get("run_id") or "").strip()


def _is_week_period(p: str) -> bool:
    return (
        len(p) == 8
        and p[:4].isdigit()
        and p[4] == "-"
        and p[5] == "W"
        and p[6:8].isdigit()
        and 1 <= int(p[6:8]) <= 53
    )


def _is_month_period(p: str) -> bool:
    return len(p) == 7 and p[:4].isdigit() and p[4] == "-" and p[5:7].isdigit() and 1 <= int(p[5:7]) <= 12


def classify(label: str) -> tuple[str, str | None]:
    """(kind, period) de un label de run raíz. Espejo del patrón SQL de las vistas."""
    label = (label or "").strip()
    if label.startswith("llm-") and len(label) == 12:
        period = label[-8:]
        if _is_week_period(period):
            return "weekly", period
    if len(label) == 8 and _is_week_period(label):
        return "weekly", label
    if label.startswith("monthly-"):
        rest = label[len("monthly-"):]
        if _is_month_period(rest[:7]):
            return "monthly", rest[:7]
    return "orphan", None


def error_threshold(planned_calls: int) -> int:
    """D2-A: umbral de errores = máx(5, 1% de las llamadas planificadas)."""
    if planned_calls <= 0:
        return 5
    return max(5, math.ceil(planned_calls * 0.01))


def _run_row(conn: DbConnection, run_id: str) -> dict[str, Any] | None:
    return fetch_one(conn, "SELECT * FROM runs WHERE run_id = ?", (run_id,))


def latest_complete_week(conn: DbConnection) -> str | None:
    """Última semana ISO con run raíz en status ok (no un relleno hijo)."""
    row = fetch_one(
        conn,
        """
        SELECT run_id FROM runs
        WHERE status = 'ok'
          AND (source_run_id IS NULL OR TRIM(COALESCE(source_run_id, '')) = '')
          AND length(run_id) = 8
          AND run_id LIKE '____-W__'
        ORDER BY run_id DESC
        LIMIT 1
        """,
    )
    rid = (row or {}).get("run_id")
    return str(rid) if rid else None


def _normalize_period_input(raw: str) -> str:
    """F4 (Ronda 7.1): 'W41'/'w41' → '2026-W41' (ISO completo, año actual).

    Acepta también '2026-w41' y '2026W41'. Los meses pasatan tal cual (YYYY-MM).
    """
    import re

    text = raw.strip()
    m = re.fullmatch(r"(?:(\d{4})\s*-?)?\s*[Ww]\s*(\d{1,2})", text)
    if not m:
        return text
    year = m.group(1) or str(datetime.now().isocalendar()[0])
    week = int(m.group(2))
    if not 1 <= week <= 53:
        return text
    return f"{year}-W{week:02d}"


def resolve_display_period(
    conn: DbConnection,
    *,
    grain: str = "week",
    period: str | None = None,
    prefer_complete: bool = True,
) -> dict[str, Any]:
    """Single period resolver for Citas, Ejecutivo, Competidores and Qué cambió.

    Default prefers the latest closed week (ok root run). Partial weeks only when
    the caller passes an explicit period that is newer than the closed week.
    """
    if grain not in ("week", "month"):
        raise ValueError("grain must be 'week' or 'month'")
    from aeo.sov import _latest_month, _latest_week, latest_closed_month

    explicit = bool(period and str(period).strip())
    # F4 (Ronda 7.1): formas cortas (W41) llegan desde links viejos o input
    # libre — normalizar a ISO antes de comparar contra los datos.
    resolved = _normalize_period_input(str(period).strip()) if explicit else None
    partial = False
    if grain == "month":
        closed = latest_closed_month(conn)
        latest = _latest_month(conn)
        if not resolved:
            resolved = closed or latest
        elif prefer_complete and closed and resolved > closed:
            partial = True
        period_closed = bool(resolved and closed and resolved == closed) or bool(
            resolved and latest and resolved < (latest or "")
        )
    else:
        closed = latest_complete_week(conn)
        latest = _latest_week(conn)
        if not resolved:
            resolved = closed or latest
        elif prefer_complete and closed and resolved > closed:
            partial = True
        # Past ISO weeks are closed too. Equality-only left W40 open while
        # the latest complete week was W41.
        period_closed = bool(resolved and closed and resolved <= closed)
    return {
        "grain": grain,
        "period": resolved,
        "partial": partial,
        "period_closed": period_closed and not partial,
        "explicit": explicit,
        "complete_week": latest_complete_week(conn) if grain == "week" else None,
    }


def _planned_prompt_ids(row: dict[str, Any]) -> list[str]:
    from aeo.sql_dialect import parse_json_field

    raw = parse_json_field(row.get("planned_prompt_ids"))
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if str(item).strip()]


def _count_results(
    conn: DbConnection,
    run_id: str,
    prompt_ids: list[str] | None,
    *,
    serp: bool,
) -> int:
    if prompt_ids is not None and not prompt_ids:
        return 0
    if serp:
        sql = "SELECT COUNT(*) AS n FROM (SELECT DISTINCT prompt_id FROM serp_aio WHERE run_id = ?"
    else:
        sql = (
            "SELECT COUNT(*) AS n FROM ("
            "SELECT DISTINCT prompt_id, engine FROM llm_responses WHERE run_id = ?"
        )
    params: list[Any] = [run_id]
    if prompt_ids is not None:
        marks = ",".join("?" * len(prompt_ids))
        sql += f" AND prompt_id IN ({marks})"
        params.extend(prompt_ids)
    sql += ")"
    row = fetch_one(conn, sql, tuple(params))
    return int((row or {}).get("n") or 0)


def derive_run_status(
    conn: DbConnection,
    run_id: str,
    *,
    coverage_floor: float = 0.95,
    errors_override: int | None = None,
) -> dict[str, Any]:
    """Regla D2-A: ok ⇔ cobertura ≥ 95% ∧ huecos ≤ máx(5, 1%·planned).

    Con resultados en BD, ambos se miden sobre lo EJECUTADO: cobertura =
    resultados/planned y errores = huecos (planned − resultados). Un error
    reintentado con éxito NO es hueco (contrato del auto-retry,
    test_run_unify_retry; monthly-2026-09 acabó 537/537 con 229 eventos).
    Sin datos aún → fórmula planificada−errores sobre n_serp_planned +
    n_llm_planned (n_prompts actúa de proxy). No escribe nada.
    errors_override permite a finish_run pasar el conteo de EVENTOS que va a
    persistir (telemetría, no huecos).
    """
    row = _run_row(conn, run_id)
    if not row:
        return {"run_id": run_id, "derived": "unknown", "reason": "run no encontrado"}
    planned = int(row.get("n_serp_planned") or 0) + int(row.get("n_llm_planned") or 0)
    if planned <= 0:
        planned = int(row.get("n_prompts") or 0)
    if errors_override is not None:
        events = int(errors_override)
    else:
        events = row.get("api_error_count")
        if events is None:
            err_row = fetch_one(
                conn, "SELECT COUNT(*) AS n FROM run_prompt_errors WHERE run_id = ?", (run_id,)
            )
            events = int((err_row or {}).get("n") or 0)
    events = int(events or 0)
    # Un relleno escribe en la semana raíz. Contar filas del hijo (cero) haría
    # que los eventos de reintento contaran como huecos.
    source = str(row.get("source_run_id") or "").strip()
    measured_run = run_id
    prompt_filter: list[str] | None = None
    if source:
        from aeo.db import resolve_root_run_id

        measured_run = resolve_root_run_id(conn, run_id)
        prompt_filter = _planned_prompt_ids(row)
    n_serp_planned = int(row.get("n_serp_planned") or 0)
    n_llm_planned = int(row.get("n_llm_planned") or 0)
    if prompt_filter is not None:
        want_serp = n_serp_planned > 0 or n_llm_planned == 0
        want_llm = n_llm_planned > 0 or n_serp_planned == 0
        serp_done = _count_results(conn, measured_run, prompt_filter, serp=True) if want_serp else 0
        llm_done = _count_results(conn, measured_run, prompt_filter, serp=False) if want_llm else 0
        executed = serp_done + llm_done
    else:
        # Cobertura sobre RESULTADOS reales (un error reintentado con éxito no es
        # falta de cobertura): prompts con fila en serp_aio + prompt×engine en
        # llm_responses del run. Sin datos aún → fórmula planificada−errores.
        res = fetch_one(
            conn,
            "SELECT (SELECT COUNT(*) FROM (SELECT DISTINCT prompt_id FROM serp_aio WHERE run_id = ?)) AS s,"
            "       (SELECT COUNT(*) FROM (SELECT DISTINCT prompt_id, engine FROM llm_responses WHERE run_id = ?)) AS l",
            (run_id, run_id),
        )
        executed = int((res or {}).get("s") or 0) + int((res or {}).get("l") or 0)
    if executed > 0:
        coverage = min(1.0, executed / planned) if planned > 0 else 1.0
        coverage_src = f"resultados {executed}/{planned}"
        # Errores EFECTIVOS = huecos sin resultado. Los eventos de error
        # (reintentos) quedan solo como telemetría en la razón.
        errors = max(0, planned - executed)
    else:
        coverage = 1.0 - (events / planned) if planned > 0 else 0.0
        coverage_src = f"planificada−errores ({planned - events}/{planned})"
        errors = events
    threshold = error_threshold(planned)
    ok = planned > 0 and coverage >= coverage_floor and errors <= threshold
    # Monitoring status (admin / Sistema). Retries that already produced a row
    # stay out of the persisted run status — refine_status only writes ok|partial.
    # They do flip this derived field so 77 events against a threshold of 6
    # is not reported as ok.
    derived = "ok" if ok else "partial"
    if ok and events > threshold:
        derived = "alert"
    reason = (
        f"cobertura {coverage:.1%} {'>=' if coverage >= coverage_floor else '<'} 95% ({coverage_src}) - "
        f"errores efectivos {errors} {'<=' if errors <= threshold else '>'} umbral {threshold}"
    )
    if events != errors:
        reason += f" (eventos de error: {events})"
    if derived == "alert":
        reason += f" — eventos de error {events} > umbral {threshold}"
    if measured_run != run_id:
        reason += f" (medido en {measured_run})"
    return {
        "run_id": run_id,
        "measured_run_id": measured_run,
        "planned": planned,
        "errors": errors,
        "error_events": events,
        "threshold": threshold,
        "coverage": round(coverage, 4),
        "derived": derived,
        "reason": reason,
    }


def refine_status(
    conn: DbConnection, run_id: str, caller_status: str, *, errors_override: int | None = None
) -> str:
    """Aplica D2-A al estado que reporta el ejecutor en finish_run.

    - aborted/error pasan tal cual (no son estados de calidad de datos).
    - un ok que no cumple la regla baja a partial; un partial se respeta
      (el ejecutor sabe por qué lo marcó: prompts saltados sin error, etc.).
    """
    if caller_status != "ok":
        return caller_status
    derived = derive_run_status(conn, run_id, errors_override=errors_override)
    return derived["derived"] if derived["derived"] in ("ok", "partial") else caller_status


def audit_series(conn: DbConnection) -> dict[str, Any]:
    """Resumen de la serie canónica: semanas con run semanal y huérfanas."""
    runs = fetch_all(conn, "SELECT run_id, source_run_id FROM runs")
    weekly: set[str] = set()
    orphan_runs = 0
    orphan_periods: set[str] = set()
    for r in runs:
        kind, period = classify(root_id(r))
        if kind == "weekly":
            weekly.add(period or "")
        else:
            orphan_runs += 1
            if period:
                orphan_periods.add(period)
    return {
        "weekly_labels": sorted(weekly),
        "runs_no_semanales": orphan_runs,
        "semanas_sin_canonico_con_datos": sorted(orphan_periods - weekly),
    }
