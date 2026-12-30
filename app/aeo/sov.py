from __future__ import annotations

import json
from datetime import date
from typing import Any

from aeo.db import DbConnection, fetch_all, fetch_one
from aeo.disambiguation import owned_domain, is_owned_domain, normalize_domain
from aeo.sql_dialect import (
    cited_domains_cte,
    cited_domains_params,
    month_expr,
    parse_json_field,
    week_expr,
)


def _brand_visibility_from_engines(engines: list[dict[str, Any]]) -> float:
    """Pooled presence: Σ visible / Σ prompts across engines (digest «General»)."""
    total_prompts = sum(int(e.get("prompts") or 0) for e in engines)
    total_visible = sum(int(e.get("visible") or 0) for e in engines)
    if total_prompts:
        return total_visible / total_prompts
    rates = [float(e.get("presence_rate") or 0) for e in engines]
    return (sum(rates) / len(rates)) if rates else 0.0


def _competitor_domains_from_json(raw: Any) -> list[str]:
    items = parse_json_field(raw)
    if not isinstance(items, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, str):
            d = normalize_domain(item)
        elif isinstance(item, dict):
            d = normalize_domain(item.get("domain") or item.get("url") or "")
        else:
            continue
        if not d or is_owned_domain(d) or d in seen:
            continue
        seen.add(d)
        out.append(d)
    return out


def _mention_sov_from_counts(brand_mentions: int, competitor_mentions: int) -> float:
    total = brand_mentions + competitor_mentions
    return (brand_mentions / total) if total else 0.0


def _accumulate_mention_counts(
    *,
    brand_visible: bool,
    competitors_json: Any,
    brand_mentions: int,
    competitor_mentions: int,
) -> tuple[int, int]:
    if brand_visible:
        brand_mentions += 1
    competitor_mentions += len(_competitor_domains_from_json(competitors_json))
    return brand_mentions, competitor_mentions


def _mention_sov_for_run(
    conn: DbConnection,
    run_id: str,
    *,
    prompt_ids: list[str] | None = None,
    cohort: str | None = None,
) -> float:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    if prompt_ids is not None and not prompt_ids:
        return 0.0
    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    brand_n = 0
    comp_n = 0
    serp_q = (
        "SELECT brand_cited, competitors_json FROM serp_aio "
        "WHERE run_id = ? AND COALESCE(cohort, ?) = ?"
    )
    serp_params: list[Any] = [run_id, DEFAULT_COHORT, cohort_key]
    if prompt_ids is not None:
        placeholders = ",".join("?" * len(prompt_ids))
        serp_q += f" AND prompt_id IN ({placeholders})"
        serp_params.extend(prompt_ids)
    for row in fetch_all(conn, serp_q, tuple(serp_params)):
        brand_n, comp_n = _accumulate_mention_counts(
            brand_visible=bool(row.get("brand_cited")),
            competitors_json=row.get("competitors_json"),
            brand_mentions=brand_n,
            competitor_mentions=comp_n,
        )
    llm_q = (
        "SELECT brand_mentioned, brand_cited, competitors_json "
        "FROM llm_responses WHERE run_id = ? AND COALESCE(cohort, ?) = ?"
    )
    llm_params: list[Any] = [run_id, DEFAULT_COHORT, cohort_key]
    if prompt_ids is not None:
        placeholders = ",".join("?" * len(prompt_ids))
        llm_q += f" AND prompt_id IN ({placeholders})"
        llm_params.extend(prompt_ids)
    for row in fetch_all(conn, llm_q, tuple(llm_params)):
        visible = bool(row.get("brand_mentioned")) or bool(row.get("brand_cited"))
        brand_n, comp_n = _accumulate_mention_counts(
            brand_visible=visible,
            competitors_json=row.get("competitors_json"),
            brand_mentions=brand_n,
            competitor_mentions=comp_n,
        )
    return _mention_sov_from_counts(brand_n, comp_n)


def _mention_sov_for_runs(
    conn: DbConnection,
    serp_run_id: str | None,
    llm_run_id: str | None,
    *,
    serp_ids: list[str] | None = None,
    llm_ids: list[str] | None = None,
    cohort: str | None = None,
) -> float:
    """Mention SoV across a hybrid SERP+LLM run pair."""
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    brand_n = 0
    comp_n = 0
    if serp_run_id:
        if serp_ids is not None and not serp_ids:
            pass
        else:
            q = (
                "SELECT brand_cited, competitors_json FROM serp_aio "
                "WHERE run_id = ? AND COALESCE(cohort, ?) = ?"
            )
            params: list[Any] = [serp_run_id, DEFAULT_COHORT, cohort_key]
            if serp_ids is not None:
                placeholders = ",".join("?" * len(serp_ids))
                q += f" AND prompt_id IN ({placeholders})"
                params.extend(serp_ids)
            for row in fetch_all(conn, q, tuple(params)):
                brand_n, comp_n = _accumulate_mention_counts(
                    brand_visible=bool(row.get("brand_cited")),
                    competitors_json=row.get("competitors_json"),
                    brand_mentions=brand_n,
                    competitor_mentions=comp_n,
                )
    llm_id = llm_run_id or serp_run_id
    if llm_id:
        if llm_ids is not None and not llm_ids:
            pass
        else:
            q = (
                "SELECT brand_mentioned, brand_cited, competitors_json "
                "FROM llm_responses WHERE run_id = ? AND COALESCE(cohort, ?) = ?"
            )
            params = [llm_id, DEFAULT_COHORT, cohort_key]
            if llm_ids is not None:
                placeholders = ",".join("?" * len(llm_ids))
                q += f" AND prompt_id IN ({placeholders})"
                params.extend(llm_ids)
            for row in fetch_all(conn, q, tuple(params)):
                visible = bool(row.get("brand_mentioned")) or bool(row.get("brand_cited"))
                brand_n, comp_n = _accumulate_mention_counts(
                    brand_visible=visible,
                    competitors_json=row.get("competitors_json"),
                    brand_mentions=brand_n,
                    competitor_mentions=comp_n,
                )
    return _mention_sov_from_counts(brand_n, comp_n)


def _mention_sov_for_period(
    conn: DbConnection, *, period: str, grain: str = "week", cohort: str | None = None
) -> float:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    period_sql = week_expr("snapshot_date") if grain == "week" else month_expr("snapshot_date")
    brand_n = 0
    comp_n = 0
    for row in fetch_all(
        conn,
        f"""
        WITH latest AS (
          SELECT brand_cited, competitors_json,
                 ROW_NUMBER() OVER (PARTITION BY prompt_id ORDER BY snapshot_date DESC) AS rn
          FROM serp_aio
          WHERE {period_sql} = ?
            AND COALESCE(cohort, ?) = ?
            AND NOT EXISTS (
              SELECT 1 FROM runs r
              WHERE r.run_id = serp_aio.run_id
                AND COALESCE(r.status, '') IN ('aborted', 'error')
            )
        )
        SELECT brand_cited, competitors_json FROM latest WHERE rn = 1
        """,
        (period, DEFAULT_COHORT, cohort_key),
    ):
        brand_n, comp_n = _accumulate_mention_counts(
            brand_visible=bool(row.get("brand_cited")),
            competitors_json=row.get("competitors_json"),
            brand_mentions=brand_n,
            competitor_mentions=comp_n,
        )
    for row in fetch_all(
        conn,
        f"""
        WITH latest AS (
          SELECT brand_mentioned, brand_cited, competitors_json,
                 ROW_NUMBER() OVER (
                   PARTITION BY prompt_id, engine
                   ORDER BY snapshot_date DESC
                 ) AS rn
          FROM llm_responses
          WHERE {period_sql} = ?
            AND COALESCE(cohort, ?) = ?
            AND NOT EXISTS (
              SELECT 1 FROM runs r
              WHERE r.run_id = llm_responses.run_id
                AND COALESCE(r.status, '') IN ('aborted', 'error')
            )
        )
        SELECT brand_mentioned, brand_cited, competitors_json
        FROM latest
        WHERE rn = 1
        """,
        (period, DEFAULT_COHORT, cohort_key),
    ):
        visible = bool(row.get("brand_mentioned")) or bool(row.get("brand_cited"))
        brand_n, comp_n = _accumulate_mention_counts(
            brand_visible=visible,
            competitors_json=row.get("competitors_json"),
            brand_mentions=brand_n,
            competitor_mentions=comp_n,
        )
    return _mention_sov_from_counts(brand_n, comp_n)


def _mention_sov_for_week(conn: DbConnection, week: str, *, cohort: str | None = None) -> float:
    return _mention_sov_for_period(conn, period=week, grain="week", cohort=cohort)


def _mention_sov_for_month(conn: DbConnection, month: str, *, cohort: str | None = None) -> float:
    return _mention_sov_for_period(conn, period=month, grain="month", cohort=cohort)


def _attach_executive_totals(
    totals: dict[str, Any],
    engines: list[dict[str, Any]],
    *,
    mention_sov: float,
) -> dict[str, Any]:
    """Add brand visibility, mention SoV, and citation SoV alias."""
    citation = float(totals.get("share_of_voice") or 0.0)
    totals["brand_visibility_rate"] = _brand_visibility_from_engines(engines)
    totals["mention_share_of_voice"] = mention_sov
    totals["citation_share_of_voice"] = citation
    return totals


def _json_float(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def get_sov_series(
    conn: DbConnection,
    *,
    cluster: str | None = None,
    engine: str | None = None,
    weeks: int = 8,
    cohort: str | None = "d2_base",
    until_week: str | None = None,
) -> list[dict[str, Any]]:
    # B0.2 (01-oct): la vista lleva cohort como dimensión; sin filtro, W39+
    # devuelve (week, cluster, engine) DUPLICADas (d2_base + q4_geo). Default:
    # una fila por clave con el cohort canonico d2_base; cohort=None/"all" trae todo.
    # Default caps at last closed week so partial open weeks do not leak.
    from aeo.canonical import latest_complete_week
    from aeo.markets import reads_base_cache

    if not reads_base_cache():
        return []

    cap = until_week or latest_complete_week(conn)
    query = """
        SELECT week, cluster, engine, prompts, prompts_visible, presence_rate
        FROM sov_weekly
        WHERE 1=1
    """
    params: list[Any] = []
    if cohort and cohort != "all":
        query += " AND cohort = ?"
        params.append(cohort)
    if cluster:
        query += " AND cluster = ?"
        params.append(cluster)
    if engine:
        query += " AND engine = ?"
        params.append(engine)
    if cap:
        query += " AND week <= ?"
        params.append(cap)
    query += " ORDER BY week DESC, cluster, engine LIMIT ?"
    params.append(weeks * 50)
    rows = fetch_all(conn, query, tuple(params))

    citation_rows = get_citation_share_series(conn, cluster=cluster, engine=engine, weeks=weeks)
    citation_map = {
        (r["week"], r["cluster"], r["engine"]): r["citation_share"]
        for r in citation_rows
    }
    for row in rows:
        key = (row["week"], row["cluster"], row["engine"])
        row["citation_share"] = citation_map.get(key, 0.0)
    return rows


def get_citation_share_series(
    conn: DbConnection,
    *,
    cluster: str | None = None,
    engine: str | None = None,
    weeks: int = 8,
    cohort: str | None = "d2_base",
) -> list[dict[str, Any]]:
    query = """
        SELECT week, cluster, engine, share AS citation_share
        FROM competitor_sov_weekly
        WHERE domain = ?"""
    params: list[Any] = [owned_domain()]
    if cohort and cohort != "all":
        query += " AND cohort = ?"
        params.append(cohort)
    if cluster:
        query += " AND cluster = ?"
        params.append(cluster)
    if engine:
        query += " AND engine = ?"
        params.append(engine)
    query += " ORDER BY week DESC LIMIT ?"
    params.append(weeks * 50)
    return fetch_all(conn, query, tuple(params))


def _latest_week(conn: DbConnection) -> str | None:
    row = fetch_one(conn, "SELECT MAX(week) AS week FROM sov_weekly")
    return row["week"] if row and row["week"] else None


def _latest_month(conn: DbConnection) -> str | None:
    row = fetch_one(conn, "SELECT MAX(month) AS month FROM sov_monthly")
    return row["month"] if row and row.get("month") else None


def latest_closed_month(conn: DbConnection, *, today: date | None = None) -> str | None:
    """Latest month closed as of `today`.

    Closes on day 1 of the next month once the anchor week (last ISO week
    whose Monday falls in the month) has an ok root run. A later month already
    present in sov_monthly also keeps older months closed. An ok anchor week
    does not close the month before that day 1.
    """
    from aeo.schedule import closed_month_as_of

    return closed_month_as_of(conn, today=today)


def previous_period(conn: DbConnection, *, grain: str, period: str) -> str | None:
    """Return the latest period key strictly before `period` that has SoV data."""
    if grain == "month":
        row = fetch_one(
            conn,
            "SELECT MAX(month) AS period FROM sov_monthly WHERE month < ?",
            (period,),
        )
    else:
        row = fetch_one(
            conn,
            "SELECT MAX(week) AS period FROM sov_weekly WHERE week < ?",
            (period,),
        )
    return row["period"] if row and row.get("period") else None


def _latest_run_id(
    conn: DbConnection,
    *,
    allow_partial: bool = False,
    serp: bool = False,
    llm: bool = False,
) -> str | None:
    """Latest finished non-hidden run. Prefers ok; optional partial fallback."""
    mode_filter = ""
    if serp:
        mode_filter = """
          AND (
            mode IN ('serp', 'all')
            OR COALESCE(n_serp_calls, 0) > 0
          )
        """
    elif llm:
        mode_filter = """
          AND (
            mode IN ('llm', 'all')
            OR COALESCE(n_llm_calls, 0) > 0
          )
        """

    def _pick(status_sql: str) -> str | None:
        row = fetch_one(
            conn,
            f"""
            SELECT run_id
            FROM runs
            WHERE finished_at IS NOT NULL
              AND {status_sql}
              AND run_id NOT IN (SELECT run_id FROM runs_hidden)
              AND (source_run_id IS NULL OR source_run_id = '')
              AND COALESCE(cadence, '') <> 'monthly'
              AND (scope IS NULL OR scope = '' OR scope = 'all')
              {mode_filter}
            ORDER BY finished_at DESC, started_at DESC
            LIMIT 1
            """,
        )
        return row["run_id"] if row else None

    if allow_partial:
        # Latest finished among ok|partial (may be a newer partial).
        return _pick("status IN ('ok', 'partial')")
    return _pick("status = 'ok'")


def _latest_completed_run_id(conn: DbConnection, *, allow_partial: bool = True) -> str | None:
    """Backward-compatible helper: by default includes partial (legacy callers)."""
    return _latest_run_id(conn, allow_partial=allow_partial)


def _latest_completed_serp_run_id(conn: DbConnection, *, allow_partial: bool = True) -> str | None:
    return _latest_run_id(conn, allow_partial=allow_partial, serp=True)


def _latest_completed_llm_run_id(conn: DbConnection, *, allow_partial: bool = True) -> str | None:
    return _latest_run_id(conn, allow_partial=allow_partial, llm=True)


def _run_row(conn: DbConnection, run_id: str | None) -> dict[str, Any] | None:
    if not run_id:
        return None
    return fetch_one(conn, "SELECT * FROM runs WHERE run_id = ?", (run_id,))


def _run_is_partial(conn: DbConnection, run_id: str | None) -> bool:
    row = _run_row(conn, run_id)
    return bool(row and row.get("status") == "partial")


def _resolve_latest_run_pair(
    conn: DbConnection,
    *,
    allow_partial: bool = False,
) -> tuple[str | None, str | None, bool]:
    """
    Resolve SERP + LLM run ids for latest_run scope.

    Prefers status=ok per side. Falls back to partial when allow_partial or when
    no ok run exists. Returns (serp_run_id, llm_run_id, using_partial).
    """
    if allow_partial:
        serp_id = _latest_run_id(conn, allow_partial=True, serp=True) or _latest_run_id(
            conn, allow_partial=True
        )
        llm_id = _latest_run_id(conn, allow_partial=True, llm=True)
    else:
        serp_id = _latest_run_id(conn, allow_partial=False, serp=True)
        llm_id = _latest_run_id(conn, allow_partial=False, llm=True)
        if not serp_id and not llm_id:
            serp_id = _latest_run_id(conn, allow_partial=True, serp=True) or _latest_run_id(
                conn, allow_partial=True
            )
            llm_id = _latest_run_id(conn, allow_partial=True, llm=True)
        else:
            if not serp_id:
                serp_id = _latest_run_id(conn, allow_partial=True, serp=True) or _latest_run_id(
                    conn, allow_partial=True
                )
            if not llm_id:
                # Attach latest LLM (may be partial) so hybrid KPIs stay populated.
                llm_id = _latest_run_id(conn, allow_partial=True, llm=True)

    using_partial = _run_is_partial(conn, serp_id) or _run_is_partial(conn, llm_id)
    return serp_id, llm_id, using_partial


def _coverage_bucket(done: int, planned: int) -> dict[str, Any]:
    done_i = max(0, int(done))
    planned_i = max(0, int(planned))
    if planned_i > 0:
        done_i = min(done_i, planned_i)
    rate = (done_i / planned_i) if planned_i else (1.0 if done_i else 0.0)
    return {"done": done_i, "planned": planned_i, "rate": round(min(rate, 1.0), 4)}


def _freshness_hours(conn: DbConnection, *run_ids: str | None) -> float | None:
    ids = [r for r in run_ids if r]
    if not ids:
        return None
    placeholders = ",".join("?" * len(ids))
    row = fetch_one(
        conn,
        f"""
        SELECT MAX(finished_at) AS finished_at
        FROM runs
        WHERE run_id IN ({placeholders})
        """,
        tuple(ids),
    )
    finished = (row or {}).get("finished_at")
    if not finished:
        return None
    from datetime import datetime, timezone

    try:
        text = str(finished).replace("Z", "+00:00")
        ts = datetime.fromisoformat(text)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        return round(max(0.0, (now - ts).total_seconds() / 3600.0), 2)
    except ValueError:
        return None


def _previous_ok_run_id(
    conn: DbConnection,
    *,
    before_run_id: str | None,
    serp: bool = False,
    llm: bool = False,
) -> str | None:
    mode_filter = ""
    if serp:
        mode_filter = """
          AND (
            mode IN ('serp', 'all')
            OR COALESCE(n_serp_calls, 0) > 0
          )
        """
    elif llm:
        mode_filter = """
          AND (
            mode IN ('llm', 'all')
            OR COALESCE(n_llm_calls, 0) > 0
          )
        """
    params: list[Any] = []
    before_clause = ""
    if before_run_id:
        before_clause = """
          AND (finished_at, started_at) < (
            SELECT finished_at, started_at FROM runs WHERE run_id = ?
          )
        """
        params.append(before_run_id)
    row = fetch_one(
        conn,
        f"""
        SELECT run_id
        FROM runs
        WHERE finished_at IS NOT NULL
          AND status = 'ok'
          AND run_id NOT IN (SELECT run_id FROM runs_hidden)
          AND (source_run_id IS NULL OR source_run_id = '')
          AND COALESCE(cadence, '') <> 'monthly'
          AND COALESCE(run_id, '') NOT LIKE 'monthly-%'
          AND (scope IS NULL OR scope = '' OR scope = 'all')
          {mode_filter}
          {before_clause}
        ORDER BY finished_at DESC, started_at DESC
        LIMIT 1
        """,
        tuple(params),
    )
    return row["run_id"] if row else None


def previous_ok_run_id(
    conn: DbConnection,
    *,
    before_run_id: str | None,
    serp: bool = False,
    llm: bool = False,
) -> str | None:
    return _previous_ok_run_id(
        conn, before_run_id=before_run_id, serp=serp, llm=llm
    )


def _comparable_to_previous(conn: DbConnection, serp_run_id: str | None) -> bool:
    if not serp_run_id:
        return False
    prev = _previous_ok_run_id(conn, before_run_id=serp_run_id, serp=True)
    if not prev:
        return False
    a = _prompt_ids_for_run_serp(conn, prev)
    b = _prompt_ids_for_run_serp(conn, serp_run_id)
    if not a or not b:
        return False
    shared = len(a & b)
    denom = max(len(a), len(b))
    return (shared / denom) >= 0.8 if denom else False


def build_data_health(
    conn: DbConnection,
    *,
    serp_run_id: str | None,
    llm_run_id: str | None,
    using_partial: bool,
) -> dict[str, Any]:
    from aeo.run import LLM_ENGINES

    serp_row = _run_row(conn, serp_run_id)
    llm_row = _run_row(conn, llm_run_id if llm_run_id != serp_run_id else None) or serp_row
    serp_done = int((serp_row or {}).get("n_serp_calls") or 0)
    serp_planned = int((serp_row or {}).get("n_serp_planned") or 0)
    if llm_run_id and llm_run_id != serp_run_id:
        llm_done = int((llm_row or {}).get("n_llm_calls") or 0)
        llm_planned = int((llm_row or {}).get("n_llm_planned") or 0)
        if llm_run_id:
            llm_done = len(_llm_pairs_for_run(conn, llm_run_id))
        if llm_planned and llm_done > llm_planned:
            llm_planned = llm_planned * max(1, len(LLM_ENGINES))
        llm_status = (llm_row or {}).get("status")
    else:
        llm_done = int((serp_row or {}).get("n_llm_calls") or 0)
        llm_planned = int((serp_row or {}).get("n_llm_planned") or 0)
        if llm_run_id:
            llm_done = len(_llm_pairs_for_run(conn, llm_run_id))
        if llm_planned and llm_done > llm_planned:
            llm_planned = llm_planned * max(1, len(LLM_ENGINES))
        llm_status = (serp_row or {}).get("status") if llm_run_id else None
    return {
        "serp_run_id": serp_run_id,
        "llm_run_id": llm_run_id,
        "serp_status": (serp_row or {}).get("status"),
        "llm_status": llm_status,
        "serp_coverage": _coverage_bucket(serp_done, serp_planned),
        "llm_coverage": _coverage_bucket(llm_done, llm_planned),
        "active_catalog": _active_catalog_count(conn),
        "using_partial": bool(using_partial),
        "comparable_to_previous": _comparable_to_previous(conn, serp_run_id),
        "freshness_hours": _freshness_hours(conn, serp_run_id, llm_run_id),
    }


def _week_for_run(conn: DbConnection, run_id: str) -> str | None:
    from aeo.schedule import week_label_from_run_id

    labeled = week_label_from_run_id(run_id)
    if labeled:
        return labeled
    row = fetch_one(
        conn,
        f"SELECT {week_expr('started_at')} AS week FROM runs WHERE run_id = ?",
        (run_id,),
    )
    return row["week"] if row and row.get("week") else None


def _classic_sov_for_week(conn: DbConnection, week: str) -> float:
    """Overall classic SERP SoV for the owned brand in a week (visibility-score weighted)."""
    return _classic_sov_for_period(conn, period=week, grain="week")


def _classic_sov_for_month(conn: DbConnection, month: str) -> float:
    return _classic_sov_for_period(conn, period=month, grain="month")


def _classic_sov_for_period(
    conn: DbConnection, *, period: str, grain: str, cohort: str | None = None
) -> float:
    """Overall classic SERP SoV for the owned brand in a week/month (visibility-score weighted)."""
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    view = "serp_sov_weekly" if grain == "week" else "serp_sov_monthly"
    col = "week" if grain == "week" else "month"
    row = fetch_one(
        conn,
        f"""
        SELECT CAST(SUM(visibility_score) AS REAL) /
               NULLIF((SELECT SUM(visibility_score) FROM {view}
                       WHERE {col} = ? AND COALESCE(cohort, ?) = ?), 0) AS sov
        FROM {view}
        WHERE {col} = ? AND domain = ? AND COALESCE(cohort, ?) = ?
        """,
        (period, DEFAULT_COHORT, cohort_key, period, owned_domain(), DEFAULT_COHORT, cohort_key),
    )
    return float((row or {}).get("sov") or 0.0)


def _classic_sov_for_run(
    conn: DbConnection,
    run_id: str,
    *,
    prompt_ids: list[str] | None = None,
    cohort: str | None = None,
) -> float:
    """Classic SERP SoV for a single run from serp_organic (same scoring as serp_sov_weekly)."""
    if prompt_ids is not None and not prompt_ids:
        return 0.0
    params: list[Any] = [run_id]
    prompt_filter = ""
    if prompt_ids is not None:
        placeholders = ",".join("?" * len(prompt_ids))
        prompt_filter = f" AND prompt_id IN ({placeholders})"
        params.extend(prompt_ids)
    params.append(owned_domain())
    row = fetch_one(
        conn,
        f"""
        WITH scored AS (
          SELECT domain,
                 SUM((21 - rank_absolute) * COALESCE(ai_search_volume, 1)) AS visibility_score
          FROM serp_organic
          WHERE run_id = ?
            AND rank_absolute IS NOT NULL
            AND rank_absolute <= 20
            {prompt_filter}
          GROUP BY domain
        )
        SELECT CAST(SUM(CASE WHEN domain = ? THEN visibility_score ELSE 0 END) AS REAL)
               / NULLIF(SUM(visibility_score), 0) AS sov
        FROM scored
        """,
        tuple(params),
    )
    return float((row or {}).get("sov") or 0.0)


def _citation_share_for_run(
    conn: DbConnection,
    run_id: str,
    engine: str,
    *,
    prompt_ids: list[str] | None = None,
    cohort: str | None = None,
) -> float:
    if prompt_ids is not None and not prompt_ids:
        return 0.0
    cte = cited_domains_cte(
        run_id=run_id,
        serp_only_engine=engine,
        engine=engine,
        prompt_ids=prompt_ids,
    )
    params = cited_domains_params(
        run_id=run_id,
        serp_only_engine=engine,
        engine=engine,
        prompt_ids=prompt_ids,
    )
    row = fetch_one(
        conn,
        cte
        + """
        SELECT
          SUM(CASE WHEN domain = ? THEN 1 ELSE 0 END) AS brand_hits,
          COUNT(*) AS total
        FROM normalized
        """,
        (*params, owned_domain()),
    )
    if not row:
        return 0.0
    total = int(row.get("total") or 0)
    brand = int(row.get("brand_hits") or 0)
    return (brand / total) if total else 0.0


def overlap_if_added(prev_ids: set[str], new_ids: set[str]) -> tuple[float | None, bool | None]:
    """Shared / max(previous, previous ∪ new). None when there is no previous run."""
    if not prev_ids:
        return None, None
    nxt = prev_ids | new_ids
    denom = max(len(prev_ids), len(nxt))
    if not denom:
        return None, None
    ratio = len(prev_ids & nxt) / denom
    return round(ratio, 4), ratio >= 0.8


def _observed_prompt_ids(conn: DbConnection, run_id: str | None) -> set[str]:
    if not run_id:
        return set()
    return _prompt_ids_for_run_serp(conn, run_id) | _prompt_ids_for_run_llm(conn, run_id)


def week_has_weekly_run(conn: DbConnection, week: str | None = None) -> bool:
    """True when this ISO week already has a canonical weekly run (SoV prio < 99)."""
    from datetime import date

    from aeo.schedule import iso_week_label, week_label_from_run_id

    label = week or iso_week_label(date.today())
    rows = fetch_all(
        conn,
        """
        SELECT run_id, source_run_id
        FROM runs
        WHERE COALESCE(status, '') NOT IN ('aborted', 'error')
          AND (
            run_id LIKE ?
            OR COALESCE(source_run_id, '') LIKE ?
          )
        """,
        (f"%{label}%", f"%{label}%"),
    )
    for row in rows:
        root = str(row.get("source_run_id") or "") or str(row.get("run_id") or "")
        if week_label_from_run_id(root) == label or week_label_from_run_id(str(row.get("run_id") or "")) == label:
            return True
    return False


def metric_impact_for_prompts(conn: DbConnection, prompts: list[dict[str, Any]]) -> dict[str, Any]:
    """Declare how promoting these prompts would move global indicators.

    Does not write metrics. Rates stay on the latest scope=all run until the next weekly.
    """
    from aeo.run import LLM_ENGINES
    from aeo.settings import get_settings

    settings = get_settings()
    serp_run = _latest_run_id(conn, serp=True)
    llm_run = _latest_run_id(conn, llm=True)
    prev_ids = _observed_prompt_ids(conn, serp_run) | _observed_prompt_ids(conn, llm_run)
    new_prompts = [p for p in prompts if str(p.get("prompt_id") or "") not in prev_ids]
    catalog_delta = sum(1 for p in prompts if (p.get("status") or "candidate") != "active")
    serp_delta = sum(1 for p in new_prompts if p.get("type") in ("serp", "both"))
    chat_n = sum(1 for p in new_prompts if p.get("type") in ("chat", "both"))
    llm_delta = chat_n * len(LLM_ENGINES)
    cost = serp_delta * float(settings.serp_unit_cost) + llm_delta * float(settings.llm_response_unit)
    new_ids = {str(p.get("prompt_id")) for p in new_prompts if p.get("prompt_id")}
    overlap, comparable = overlap_if_added(prev_ids, new_ids)
    enters = "no" if week_has_weekly_run(conn) else "only_if_no_weekly_run"
    return {
        "now": {"active_catalog_delta": catalog_delta},
        "next_weekly": {
            "serp_prompts_delta": serp_delta,
            "llm_responses_delta": llm_delta,
            "cost_delta_usd": round(cost, 4),
            "overlap_if_added": overlap,
            "comparable_if_added": comparable,
        },
        "manual_execute": {
            "enters_headline_kpis": False,
            "enters_week_sov": enters,
        },
    }


def _active_catalog_count(conn: DbConnection, *, cohort: str | None = None) -> int:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    row = fetch_one(
        conn,
        """
        SELECT COUNT(*) AS n FROM prompts
        WHERE status = 'active' AND COALESCE(cohort, ?) = ?
        """,
        (DEFAULT_COHORT, cohort_key),
    )
    return int((row or {}).get("n") or 0)


def _prompt_set_meta(
    conn: DbConnection,
    *,
    serp_observed: int,
    llm_observed: int,
    cohort: str | None = None,
) -> dict[str, int]:
    return {
        "serp_observed": int(serp_observed),
        "llm_observed": int(llm_observed),
        "active_catalog": _active_catalog_count(conn, cohort=cohort),
    }


def _gap_from_domain_counts(
    by_domain: dict[str, int],
    *,
    eligible_rivals: set[str] | None = None,
) -> float:
    """brand_share − top eligible rival share. Prefer rival_gap_detail_from_counts."""
    from aeo.rival_gap import rival_gap_from_counts

    info = rival_gap_from_counts(by_domain, eligible_rivals=eligible_rivals or set())
    gap = info.get("gap_pp")
    return float(gap) if isinstance(gap, (int, float)) else 0.0


def rival_gap_detail_from_counts(
    by_domain: dict[str, int],
    *,
    eligible_rivals: set[str],
) -> dict[str, Any]:
    """Public wrapper — same payload for KPIs, Competidores, alerts, opportunities."""
    from aeo.rival_gap import rival_gap_from_counts

    return rival_gap_from_counts(by_domain, eligible_rivals=eligible_rivals)


def _gap_detail_for_week(
    conn: DbConnection, week: str, *, cohort: str | None = None
) -> dict[str, Any]:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort
    from aeo.rival_gap import load_eligible_rival_domains, rival_gap_from_counts

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    rows = fetch_all(
        conn,
        """
        SELECT domain, SUM(citations) AS citations
        FROM competitor_sov_weekly
        WHERE week = ? AND COALESCE(cohort, ?) = ?
        GROUP BY domain
        """,
        (week, DEFAULT_COHORT, cohort_key),
    )
    by_domain = {r["domain"]: int(r.get("citations") or 0) for r in rows}
    return rival_gap_from_counts(
        by_domain, eligible_rivals=load_eligible_rival_domains(conn)
    )


def _gap_vs_rival_for_week(
    conn: DbConnection, week: str, *, cohort: str | None = None
) -> float | None:
    gap = _gap_detail_for_week(conn, week, cohort=cohort).get("gap_pp")
    return float(gap) if isinstance(gap, (int, float)) else None


def _gap_detail_for_run(
    conn: DbConnection,
    run_id: str,
    *,
    prompt_ids: list[str] | None = None,
    cohort: str | None = None,
) -> dict[str, Any]:
    from aeo.rival_gap import load_eligible_rival_domains, rival_gap_from_counts

    if prompt_ids is not None and not prompt_ids:
        return rival_gap_from_counts({}, eligible_rivals=set())
    cte = cited_domains_cte(run_id=run_id, prompt_ids=prompt_ids)
    params = cited_domains_params(run_id=run_id, prompt_ids=prompt_ids)
    rows = fetch_all(
        conn,
        cte
        + """
        SELECT domain, COUNT(*) AS citations
        FROM normalized
        GROUP BY domain
        """,
        params,
    )
    by_domain = {r["domain"]: int(r.get("citations") or 0) for r in rows}
    return rival_gap_from_counts(
        by_domain, eligible_rivals=load_eligible_rival_domains(conn)
    )


def _gap_vs_rival_for_run(
    conn: DbConnection,
    run_id: str,
    *,
    prompt_ids: list[str] | None = None,
    cohort: str | None = None,
) -> float | None:
    gap = _gap_detail_for_run(
        conn, run_id, prompt_ids=prompt_ids, cohort=cohort
    ).get("gap_pp")
    return float(gap) if isinstance(gap, (int, float)) else None


def _attach_rival_gap_fields(totals: dict[str, Any], detail: dict[str, Any]) -> None:
    gap = detail.get("gap_pp")
    totals["gap_vs_rival_pp"] = float(gap) if isinstance(gap, (int, float)) else None
    totals["rival_domain"] = detail.get("rival_domain")
    totals["rival_share"] = float(detail.get("rival_share") or 0.0)


def _overall_citation_counts_for_run(
    conn: DbConnection,
    run_id: str,
    *,
    prompt_ids: list[str] | None = None,
    cohort: str | None = None,
) -> dict[str, int]:
    """Own and universe citation occurrences for one run. Same CTE as citation SoV."""
    if prompt_ids is not None and not prompt_ids:
        return {"own": 0, "universe": 0}
    cte = cited_domains_cte(run_id=run_id, prompt_ids=prompt_ids)
    params = cited_domains_params(run_id=run_id, prompt_ids=prompt_ids)
    overall_row = fetch_one(
        conn,
        cte
        + """
        SELECT
          SUM(CASE WHEN domain = ? THEN 1 ELSE 0 END) AS brand_hits,
          COUNT(*) AS total
        FROM normalized
        """,
        (*params, owned_domain()),
    ) or {}
    return {
        "own": int(overall_row.get("brand_hits") or 0),
        "universe": int(overall_row.get("total") or 0),
    }


def _overall_citation_share_for_run(
    conn: DbConnection,
    run_id: str,
    *,
    prompt_ids: list[str] | None = None,
    cohort: str | None = None,
) -> float:
    counts = _overall_citation_counts_for_run(
        conn, run_id, prompt_ids=prompt_ids, cohort=cohort
    )
    total = counts["universe"]
    return (counts["own"] / total) if total else 0.0


def get_global_kpis(
    conn: DbConnection,
    *,
    week: str | None = None,
    month: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
    cohort: str | None = None,
    market_id: str | None = None,
) -> dict[str, Any]:
    """
    Aggregate global visibility KPIs.

    - By default uses the latest week (existing behavior).
    - If month is provided (and not week/run), aggregates calendar month YYYY-MM.
    - If run_id is provided, computes KPIs for that run only.
    - If latest_run=True, merges SERP from the latest SERP run with LLM
      metrics from the latest LLM-capable run (daily SERP crons have no LLM rows).
      Prefers status=ok; use allow_partial=True to force latest ok|partial.
    - cohort defaults to d2_base; metrics never sum across cohorts.
    """
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort
    from aeo.markets import BASE_MARKET_ID, current_market, market_kpi_payload

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    mid = market_id or current_market()
    if mid != BASE_MARKET_ID:
        payload = market_kpi_payload(
            conn,
            mid,
            grain="month" if month and not week and not run_id else "week",
            period=month or week,
            cohort=cohort_key,
        )
        payload["cohort"] = cohort_key
        return payload
    if latest_run and not run_id and not month:
        serp_run_id, llm_run_id, using_partial = _resolve_latest_run_pair(
            conn, allow_partial=allow_partial
        )
        if not serp_run_id and not llm_run_id:
            empty = {
                "scope": "run",
                "week": None,
                "month": None,
                "run_id": None,
                "llm_run_id": None,
                "cohort": cohort_key,
                "engines": [],
                "totals": {},
                "prompt_set": _prompt_set_meta(conn, serp_observed=0, llm_observed=0),
                "data_health": build_data_health(
                    conn, serp_run_id=None, llm_run_id=None, using_partial=False
                ),
            }
            return empty
        if not serp_run_id and llm_run_id:
            payload = _get_global_kpis_for_run(conn, llm_run_id, cohort=cohort_key)
            payload["llm_run_id"] = llm_run_id
            payload["cohort"] = cohort_key
            payload["data_health"] = build_data_health(
                conn,
                serp_run_id=None,
                llm_run_id=llm_run_id,
                using_partial=using_partial,
            )
            return payload
        assert serp_run_id is not None
        payload = _merge_latest_run_kpis(conn, serp_run_id, llm_run_id, cohort=cohort_key)
        payload["cohort"] = cohort_key
        payload["data_health"] = build_data_health(
            conn,
            serp_run_id=serp_run_id,
            llm_run_id=llm_run_id or serp_run_id,
            using_partial=using_partial,
        )
        return payload
    if run_id:
        payload = _get_global_kpis_for_run(conn, run_id, cohort=cohort_key)
        payload["cohort"] = cohort_key
        payload["data_health"] = build_data_health(
            conn,
            serp_run_id=run_id,
            llm_run_id=run_id,
            using_partial=_run_is_partial(conn, run_id),
        )
        return payload

    if month and not week:
        payload = _get_global_kpis_for_period(conn, period=month, grain="month", cohort=cohort_key)
        payload["cohort"] = cohort_key
        return payload

    if not week:
        from aeo.canonical import latest_complete_week, resolve_display_period

        resolved = resolve_display_period(conn, grain="week", period=None, prefer_complete=True)
        week = str(resolved.get("period") or "") or latest_complete_week(conn) or _latest_week(conn)
    if not week:
        return {
            "scope": "week",
            "week": None,
            "month": None,
            "run_id": None,
            "cohort": cohort_key,
            "engines": [],
            "totals": {},
            "prompt_set": _prompt_set_meta(conn, serp_observed=0, llm_observed=0),
            "data_health": build_data_health(
                conn, serp_run_id=None, llm_run_id=None, using_partial=False
            ),
        }
    payload = _get_global_kpis_for_period(conn, period=week, grain="week", cohort=cohort_key)
    payload["cohort"] = cohort_key
    return payload


def _get_global_kpis_for_period(
    conn: DbConnection, *, period: str, grain: str, cohort: str | None = None
) -> dict[str, Any]:
    """Aggregate KPIs for a calendar week (YYYY-Www) or month (YYYY-MM)."""
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    period_sql = week_expr("snapshot_date") if grain == "week" else month_expr("snapshot_date")
    sov_view = "sov_weekly" if grain == "week" else "sov_monthly"
    cite_view = "competitor_sov_weekly" if grain == "week" else "competitor_sov_monthly"
    period_col = "week" if grain == "week" else "month"

    serp = fetch_one(
        conn,
        f"""
        WITH latest AS (
          SELECT prompt_id, aio_present, brand_cited,
                 ROW_NUMBER() OVER (PARTITION BY prompt_id ORDER BY snapshot_date DESC) AS rn
          FROM serp_aio
          WHERE {period_sql} = ?
            AND COALESCE(cohort, ?) = ?
            AND COALESCE(aio_content_status, 'ok') != 'async_pending'
            AND brand_cited IS NOT NULL
            AND NOT EXISTS (
              SELECT 1 FROM runs r_mkt
              WHERE r_mkt.run_id = serp_aio.run_id
                AND COALESCE(r_mkt.market_id, 'es') <> 'es'
            )
            AND NOT EXISTS (
              SELECT 1 FROM runs r
              WHERE r.run_id = serp_aio.run_id
                AND COALESCE(r.status, '') IN ('aborted', 'error')
            )
        )
        SELECT COUNT(*) AS prompts,
               SUM(aio_present) AS aio_present,
               SUM(brand_cited) AS brand_cited
        FROM latest WHERE rn = 1
        """,
        (period, DEFAULT_COHORT, cohort_key),
    ) or {}

    llm = fetch_one(
        conn,
        f"""
        WITH latest AS (
          SELECT prompt_id, brand_mentioned, brand_cited,
                 ROW_NUMBER() OVER (
                   PARTITION BY prompt_id, engine
                   ORDER BY snapshot_date DESC
                 ) AS rn
          FROM llm_responses
          WHERE {period_sql} = ?
            AND COALESCE(cohort, ?) = ?
            AND NOT EXISTS (
              SELECT 1 FROM runs r_mkt
              WHERE r_mkt.run_id = llm_responses.run_id
                AND COALESCE(r_mkt.market_id, 'es') <> 'es'
            )
            AND NOT EXISTS (
              SELECT 1 FROM runs r
              WHERE r.run_id = llm_responses.run_id
                AND COALESCE(r.status, '') IN ('aborted', 'error')
            )
        )
        SELECT COUNT(*) AS responses,
               COUNT(DISTINCT prompt_id) AS prompts,
               SUM(brand_mentioned) AS mentioned,
               SUM(brand_cited) AS cited
        FROM latest
        WHERE rn = 1
        """,
        (period, DEFAULT_COHORT, cohort_key),
    ) or {}

    per_engine = fetch_all(
        conn,
        f"""
        SELECT engine,
               SUM(prompts) AS prompts,
               SUM(prompts_visible) AS visible,
               CAST(SUM(prompts_visible) AS REAL) / NULLIF(SUM(prompts), 0) AS presence_rate
        FROM {sov_view}
        WHERE {period_col} = ?
          AND COALESCE(cohort, ?) = ?
        GROUP BY engine
        ORDER BY engine
        """,
        (period, DEFAULT_COHORT, cohort_key),
    )

    for row in per_engine:
        share = fetch_one(
            conn,
            f"""
            SELECT CAST(SUM(citations) AS REAL) /
                   NULLIF((SELECT SUM(citations) FROM {cite_view}
                           WHERE {period_col} = ? AND engine = ?
                             AND COALESCE(cohort, ?) = ?), 0) AS sov
            FROM {cite_view}
            WHERE {period_col} = ? AND engine = ? AND domain = ?
              AND COALESCE(cohort, ?) = ?
            """,
            (
                period,
                row["engine"],
                DEFAULT_COHORT,
                cohort_key,
                period,
                row["engine"],
                owned_domain(),
                DEFAULT_COHORT,
                cohort_key,
            ),
        )
        row["share_of_voice"] = (share or {}).get("sov") or 0.0

    total_serp = serp.get("prompts") or 0
    total_llm = llm.get("responses") or 0
    aio_present = serp.get("aio_present") or 0
    serp_cited = serp.get("brand_cited") or 0
    llm_mentioned = llm.get("mentioned") or 0
    llm_cited = llm.get("cited") or 0

    overall_share = fetch_one(
        conn,
        f"""
        SELECT CAST(SUM(citations) AS REAL) /
               NULLIF((SELECT SUM(citations) FROM {cite_view}
                       WHERE {period_col} = ? AND COALESCE(cohort, ?) = ?), 0) AS sov
        FROM {cite_view}
        WHERE {period_col} = ? AND domain = ? AND COALESCE(cohort, ?) = ?
        """,
        (period, DEFAULT_COHORT, cohort_key, period, owned_domain(), DEFAULT_COHORT, cohort_key),
    )

    classic_sov = _classic_sov_for_period(conn, period=period, grain=grain, cohort=cohort_key)
    llm_observed = int(llm.get("prompts") or 0)
    citation = float((overall_share or {}).get("sov") or 0.0)
    cite_counts = citation_counts_for_period(conn, grain=grain, period=period, cohort=cohort_key)
    totals = {
        "serp_prompts": total_serp,
        "aio_present": aio_present,
        "aio_present_rate": (aio_present / total_serp) if total_serp else 0.0,
        "serp_cited": serp_cited,
        "serp_citation_rate": (serp_cited / total_serp) if total_serp else 0.0,
        "llm_responses": total_llm,
        "llm_mentioned": llm_mentioned,
        "llm_mention_rate": (llm_mentioned / total_llm) if total_llm else 0.0,
        "llm_cited": llm_cited,
        "llm_citation_rate": (llm_cited / total_llm) if total_llm else 0.0,
        "share_of_voice": citation,
        "citation_own": cite_counts["own"],
        "citation_universe": cite_counts["universe"],
        "classic_sov": classic_sov,
    }
    gap_detail = (
        _gap_detail_for_week(conn, period, cohort=cohort_key)
        if grain == "week"
        else _gap_detail_for_month(conn, period, cohort=cohort_key)
    )
    _attach_rival_gap_fields(totals, gap_detail)
    mention_sov = (
        _mention_sov_for_week(conn, period, cohort=cohort_key)
        if grain == "week"
        else _mention_sov_for_month(conn, period, cohort=cohort_key)
    )
    _attach_executive_totals(totals, per_engine, mention_sov=mention_sov)

    payload: dict[str, Any] = {
        "scope": grain,
        "week": period if grain == "week" else None,
        "month": period if grain == "month" else None,
        "run_id": None,
        "cohort": cohort_key,
        "engines": per_engine,
        "prompt_set": _prompt_set_meta(
            conn, serp_observed=total_serp, llm_observed=llm_observed, cohort=cohort_key
        ),
        "data_health": None,
        "totals": totals,
    }
    return payload


def _gap_detail_for_month(
    conn: DbConnection, month: str, *, cohort: str | None = None
) -> dict[str, Any]:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort
    from aeo.rival_gap import load_eligible_rival_domains, rival_gap_from_counts

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    rows = fetch_all(
        conn,
        """
        SELECT domain, SUM(citations) AS citations
        FROM competitor_sov_monthly
        WHERE month = ? AND COALESCE(cohort, ?) = ?
        GROUP BY domain
        """,
        (month, DEFAULT_COHORT, cohort_key),
    )
    by_domain = {r["domain"]: int(r.get("citations") or 0) for r in rows}
    return rival_gap_from_counts(
        by_domain, eligible_rivals=load_eligible_rival_domains(conn)
    )


def _gap_vs_rival_for_month(
    conn: DbConnection, month: str, *, cohort: str | None = None
) -> float | None:
    gap = _gap_detail_for_month(conn, month, cohort=cohort).get("gap_pp")
    return float(gap) if isinstance(gap, (int, float)) else None


def citation_counts_for_period(
    conn: DbConnection,
    *,
    grain: str,
    period: str,
    cohort: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
) -> dict[str, int]:
    """Raw own + universe citation counts for a week or month.

    Same source as period ``share_of_voice`` (competitor_sov_weekly|monthly):
    latest snapshot per prompt × engine × cohort, SERP and LLM together,
    one row per citation occurrence, domain after aeo_map_citation_domain.
    Own is the owned (brand) domain. Optional engine and cluster narrow that universe.
    """
    if grain not in ("week", "month"):
        raise ValueError(f"Unsupported grain: {grain}")
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort) if cohort else None
    cite_view = "competitor_sov_weekly" if grain == "week" else "competitor_sov_monthly"
    period_col = "week" if grain == "week" else "month"
    filters = [f"{period_col} = ?"]
    params: list[Any] = [owned_domain(), period]
    if cohort_key:
        filters.append("COALESCE(cohort, ?) = ?")
        params.extend([DEFAULT_COHORT, cohort_key])
    engine_name = (engine or "").strip()
    if engine_name and engine_name != "all":
        from aeo.llm_responses import normalize_llm_engine

        aliases = {engine_name, normalize_llm_engine(engine_name)}
        if "chatgpt" in aliases or "chat_gpt" in aliases:
            aliases.update({"chatgpt", "chat_gpt"})
        marks = ", ".join("?" for _ in aliases)
        filters.append(f"engine IN ({marks})")
        params.extend(sorted(aliases))
    if cluster:
        filters.append("cluster = ?")
        params.append(cluster)
    row = fetch_one(
        conn,
        f"""
        SELECT
          COALESCE(SUM(CASE WHEN domain = ? THEN citations ELSE 0 END), 0) AS own,
          COALESCE(SUM(citations), 0) AS universe
        FROM {cite_view}
        WHERE {" AND ".join(filters)}
        """,
        tuple(params),
    ) or {}
    return {
        "own": int(row.get("own") or 0),
        "universe": int(row.get("universe") or 0),
    }


def _merge_latest_run_kpis(
    conn: DbConnection,
    serp_run_id: str,
    llm_run_id: str | None,
    *,
    cohort: str | None = None,
) -> dict[str, Any]:
    """SERP/AIO from serp_run_id; LLM mention/citation KPIs from llm_run_id when distinct."""
    serp_kpis = _get_global_kpis_for_run(conn, serp_run_id, cohort=cohort)
    serp_kpis["llm_run_id"] = llm_run_id if llm_run_id else None

    if not llm_run_id or llm_run_id == serp_run_id:
        return serp_kpis

    llm_kpis = _get_global_kpis_for_run(conn, llm_run_id, cohort=cohort)
    serp_totals = serp_kpis["totals"]
    llm_totals = llm_kpis["totals"]
    for key in (
        "llm_responses",
        "llm_mentioned",
        "llm_mention_rate",
        "llm_cited",
        "llm_citation_rate",
    ):
        serp_totals[key] = llm_totals[key]

    serp_engines = [e for e in serp_kpis["engines"] if e.get("engine") == "google_aio"]
    llm_engines = [e for e in llm_kpis["engines"] if e.get("engine") != "google_aio"]
    serp_kpis["engines"] = serp_engines + llm_engines

    serp_ps = serp_kpis.get("prompt_set") or {}
    llm_ps = llm_kpis.get("prompt_set") or {}
    serp_kpis["prompt_set"] = _prompt_set_meta(
        conn,
        serp_observed=int(serp_ps.get("serp_observed") or 0),
        llm_observed=int(llm_ps.get("llm_observed") or 0),
        cohort=cohort,
    )
    mention = _mention_sov_for_runs(conn, serp_run_id, llm_run_id, cohort=cohort)
    _attach_executive_totals(serp_kpis["totals"], serp_kpis["engines"], mention_sov=mention)
    return serp_kpis


def _get_global_kpis_for_run(
    conn: DbConnection, run_id: str, *, cohort: str | None = None
) -> dict[str, Any]:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    run_week = _week_for_run(conn, run_id)

    serp = fetch_one(
        conn,
        """
        SELECT COUNT(*) AS prompts,
               SUM(aio_present) AS aio_present,
               SUM(brand_cited) AS brand_cited
        FROM serp_aio
        WHERE run_id = ?
          AND COALESCE(cohort, ?) = ?
        """,
        (run_id, DEFAULT_COHORT, cohort_key),
    ) or {}

    llm = fetch_one(
        conn,
        """
        SELECT COUNT(*) AS responses,
               COUNT(DISTINCT prompt_id) AS prompts,
               SUM(brand_mentioned) AS mentioned,
               SUM(brand_cited) AS cited
        FROM llm_responses
        WHERE run_id = ?
          AND COALESCE(cohort, ?) = ?
        """,
        (run_id, DEFAULT_COHORT, cohort_key),
    ) or {}

    # Presence rates per engine from run tables (no weekly view).
    engines: list[dict[str, Any]] = []

    # google_aio (SERP)
    serp_engine = fetch_one(
        conn,
        """
        SELECT COUNT(DISTINCT prompt_id) AS prompts,
               SUM(brand_cited) AS visible
        FROM serp_aio
        WHERE run_id = ?
          AND COALESCE(cohort, ?) = ?
          AND COALESCE(aio_content_status, 'ok') != 'async_pending'
          AND brand_cited IS NOT NULL
        """,
        (run_id, DEFAULT_COHORT, cohort_key),
    ) or {}
    serp_prompts = int(serp_engine.get("prompts") or 0)
    serp_visible = int(serp_engine.get("visible") or 0)
    engines.append(
        {
            "engine": "google_aio",
            "prompts": serp_prompts,
            "visible": serp_visible,
            "presence_rate": (serp_visible / serp_prompts) if serp_prompts else 0.0,
            "share_of_voice": _citation_share_for_run(
                conn, run_id, "google_aio", cohort=cohort_key
            ),
        }
    )

    # LLM engines
    for row in fetch_all(
        conn,
        """
        SELECT engine,
               COUNT(DISTINCT prompt_id) AS prompts,
               SUM(CASE WHEN brand_cited=1 OR brand_mentioned=1 THEN 1 ELSE 0 END) AS visible
        FROM llm_responses
        WHERE run_id = ?
          AND COALESCE(cohort, ?) = ?
        GROUP BY engine
        ORDER BY engine
        """,
        (run_id, DEFAULT_COHORT, cohort_key),
    ):
        prompts = int(row.get("prompts") or 0)
        visible = int(row.get("visible") or 0)
        engine = row.get("engine")
        engines.append(
            {
                "engine": engine,
                "prompts": prompts,
                "visible": visible,
                "presence_rate": (visible / prompts) if prompts else 0.0,
                "share_of_voice": _citation_share_for_run(
                    conn, run_id, str(engine), cohort=cohort_key
                ),
            }
        )

    total_serp = int(serp.get("prompts") or 0)
    total_llm = int(llm.get("responses") or 0)
    aio_present = int(serp.get("aio_present") or 0)
    serp_cited = int(serp.get("brand_cited") or 0)
    llm_mentioned = int(llm.get("mentioned") or 0)
    llm_cited = int(llm.get("cited") or 0)
    llm_observed = int(llm.get("prompts") or 0)

    run_counts = _overall_citation_counts_for_run(conn, run_id, cohort=cohort_key)
    overall_share = (
        (run_counts["own"] / run_counts["universe"]) if run_counts["universe"] else 0.0
    )
    totals = {
        "serp_prompts": total_serp,
        "aio_present": aio_present,
        "aio_present_rate": (aio_present / total_serp) if total_serp else 0.0,
        "serp_cited": serp_cited,
        "serp_citation_rate": (serp_cited / total_serp) if total_serp else 0.0,
        "llm_responses": total_llm,
        "llm_mentioned": llm_mentioned,
        "llm_mention_rate": (llm_mentioned / total_llm) if total_llm else 0.0,
        "llm_cited": llm_cited,
        "llm_citation_rate": (llm_cited / total_llm) if total_llm else 0.0,
        "share_of_voice": overall_share,
        "citation_own": run_counts["own"],
        "citation_universe": run_counts["universe"],
        "classic_sov": _classic_sov_for_run(conn, run_id, cohort=cohort_key),
    }
    _attach_rival_gap_fields(
        totals, _gap_detail_for_run(conn, run_id, cohort=cohort_key)
    )
    _attach_executive_totals(
        totals, engines, mention_sov=_mention_sov_for_run(conn, run_id, cohort=cohort_key)
    )

    return {
        "scope": "run",
        "week": run_week,
        "cohort": cohort_key,
        "run_id": run_id,
        "llm_run_id": None,
        "engines": engines,
        "prompt_set": _prompt_set_meta(
            conn, serp_observed=total_serp, llm_observed=llm_observed, cohort=cohort_key
        ),
        "totals": totals,
    }


def _active_prompts_for_market(
    conn: DbConnection, cluster: str | None
) -> list[dict[str, Any]]:
    from aeo.markets import BASE_MARKET_ID, current_market

    sql = (
        "SELECT prompt_id, cluster, text, type FROM prompts "
        "WHERE status = 'active' AND COALESCE(market_id, ?) = ?"
    )
    params: list[Any] = [BASE_MARKET_ID, current_market()]
    if cluster == "":
        sql += " AND (cluster IS NULL OR cluster = '')"
    elif cluster:
        sql += " AND cluster = ?"
        params.append(cluster)
    sql += " ORDER BY cluster, prompt_id"
    return fetch_all(conn, sql, tuple(params))


def get_prompt_visibility(
    conn: DbConnection,
    *,
    cluster: str | None = None,
    engine: str | None = None,
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
) -> list[dict[str, Any]]:
    """Per-prompt visibility for the latest (or given) week: SERP + LLM signals."""
    if latest_run and not run_id:
        serp_run_id, llm_run_id, _ = _resolve_latest_run_pair(conn, allow_partial=allow_partial)
        if not serp_run_id and not llm_run_id:
            latest_run = False
            run_id = None
        if serp_run_id and llm_run_id and serp_run_id != llm_run_id:
            return _get_prompt_visibility_hybrid(
                conn,
                serp_run_id=serp_run_id,
                llm_run_id=llm_run_id,
                cluster=cluster,
                engine=engine,
            )
        run_id = serp_run_id or llm_run_id
    if run_id:
        return _get_prompt_visibility_for_run(conn, cluster=cluster, engine=engine, run_id=run_id)

    week = week or _latest_week(conn)
    if not week:
        return []

    prompts = _active_prompts_for_market(conn, cluster)

    serp_rows = {
        r["prompt_id"]: r
        for r in fetch_all(
            conn,
            f"""
            SELECT prompt_id, aio_present, aio_rank_absolute, brand_cited
            FROM serp_aio WHERE {week_expr('snapshot_date')} = ?
            """,
            (week,),
        )
    }

    llm_rows: dict[str, list[dict[str, Any]]] = {}
    for r in fetch_all(
        conn,
        f"""
        SELECT prompt_id, engine, brand_mentioned, brand_cited, mention_signal
        FROM llm_responses WHERE {week_expr('snapshot_date')} = ?
        """
        + (" AND engine = ?" if engine else ""),
        (week, engine) if engine else (week,),
    ):
        llm_rows.setdefault(r["prompt_id"], []).append(r)

    out: list[dict[str, Any]] = []
    for p in prompts:
        pid = p["prompt_id"]
        serp = serp_rows.get(pid)
        llm = llm_rows.get(pid, [])
        out.append(
            {
                "prompt_id": pid,
                "cluster": p["cluster"],
                "text": p["text"],
                "type": p["type"],
                "serp": {
                    "aio_present": bool(serp and serp["aio_present"]),
                    "aio_rank": serp["aio_rank_absolute"] if serp else None,
                    "brand_cited": bool(serp and serp["brand_cited"]),
                }
                if p["type"] in ("serp", "both")
                else None,
                "llm": [
                    {
                        "engine": r["engine"],
                        "mentioned": bool(r["brand_mentioned"]),
                        "cited": bool(r["brand_cited"]),
                        "signal": r["mention_signal"],
                    }
                    for r in sorted(llm, key=lambda x: x["engine"])
                ],
            }
        )
    return out


def _get_prompt_visibility_for_run(
    conn: DbConnection,
    *,
    run_id: str,
    cluster: str | None = None,
    engine: str | None = None,
) -> list[dict[str, Any]]:
    return _get_prompt_visibility_hybrid(
        conn,
        serp_run_id=run_id,
        llm_run_id=run_id,
        cluster=cluster,
        engine=engine,
    )


def _get_prompt_visibility_hybrid(
    conn: DbConnection,
    *,
    serp_run_id: str,
    llm_run_id: str,
    cluster: str | None = None,
    engine: str | None = None,
) -> list[dict[str, Any]]:
    prompts = _active_prompts_for_market(conn, cluster)

    serp_rows = {
        r["prompt_id"]: r
        for r in fetch_all(
            conn,
            """
            SELECT prompt_id, aio_present, aio_rank_absolute, brand_cited
            FROM serp_aio WHERE run_id = ?
            """,
            (serp_run_id,),
        )
    }

    llm_rows: dict[str, list[dict[str, Any]]] = {}
    for r in fetch_all(
        conn,
        """
        SELECT prompt_id, engine, brand_mentioned, brand_cited, mention_signal
        FROM llm_responses WHERE run_id = ?
        """
        + (" AND engine = ?" if engine else ""),
        (llm_run_id, engine) if engine else (llm_run_id,),
    ):
        llm_rows.setdefault(r["prompt_id"], []).append(r)

    out: list[dict[str, Any]] = []
    for p in prompts:
        pid = p["prompt_id"]
        serp = serp_rows.get(pid)
        llm = llm_rows.get(pid, [])
        out.append(
            {
                "prompt_id": pid,
                "cluster": p["cluster"],
                "text": p["text"],
                "type": p["type"],
                "serp": {
                    "aio_present": bool(serp and serp["aio_present"]),
                    "aio_rank": serp["aio_rank_absolute"] if serp else None,
                    "brand_cited": bool(serp and serp["brand_cited"]),
                }
                if p["type"] in ("serp", "both")
                else None,
                "llm": [
                    {
                        "engine": r["engine"],
                        "mentioned": bool(r["brand_mentioned"]),
                        "cited": bool(r["brand_cited"]),
                        "signal": r["mention_signal"],
                    }
                    for r in sorted(llm, key=lambda x: x["engine"])
                ],
            }
        )
    return out


def get_prompt_detail(
    conn: DbConnection,
    prompt_id: str,
    *,
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
) -> dict[str, Any] | None:
    """Full detail for one prompt: metadata + SERP AIO text/refs + LLM responses/sources."""
    prompt = fetch_one(conn, "SELECT * FROM prompts WHERE prompt_id = ?", (prompt_id,))
    if not prompt:
        return None
    serp_run_id = run_id
    llm_run_id = run_id
    if latest_run and not run_id:
        serp_run_id, llm_run_id, _ = _resolve_latest_run_pair(conn, allow_partial=allow_partial)
        run_id = serp_run_id or llm_run_id
    week = None if (serp_run_id or llm_run_id) else (week or _latest_week(conn))

    serp = fetch_one(
        conn,
        """
        SELECT run_id, keyword, snapshot_date, aio_present, aio_rank_absolute,
               aio_text, references_json, brand_cited, competitors_json
        FROM serp_aio
        WHERE prompt_id = ?"""
        + (" AND run_id = ?" if serp_run_id else (f" AND {week_expr('snapshot_date')} = ?" if week else ""))
        + " ORDER BY snapshot_date DESC LIMIT 1",
        (prompt_id, serp_run_id) if serp_run_id else ((prompt_id, week) if week else (prompt_id,)),
    )
    if serp:
        serp["references"] = parse_json_field(serp.pop("references_json"))
        serp["competitors"] = parse_json_field(serp.pop("competitors_json"))

    llm_filter_id = llm_run_id or serp_run_id
    llm = fetch_all(
        conn,
        """
        SELECT run_id, engine, model, snapshot_date, response_text, sources_json,
               brand_mentioned, brand_cited, mention_signal, competitors_json
        FROM llm_responses
        WHERE prompt_id = ?"""
        + (" AND run_id = ?" if llm_filter_id else (f" AND {week_expr('snapshot_date')} = ?" if week else ""))
        + " ORDER BY snapshot_date DESC, engine",
        (prompt_id, llm_filter_id) if llm_filter_id else ((prompt_id, week) if week else (prompt_id,)),
    )
    for r in llm:
        r["sources"] = parse_json_field(r.pop("sources_json"))
        r["competitors"] = parse_json_field(r.pop("competitors_json"))

    return {
        "prompt": prompt,
        "week": week,
        "serp": serp,
        "llm": llm,
        "run_id": run_id,
        "serp_run_id": serp_run_id,
        "llm_run_id": llm_run_id,
    }



def get_classic_sov_series(
    conn: DbConnection,
    *,
    cluster: str | None = None,
    weeks: int = 8,
    top: int = 10,
) -> list[dict[str, Any]]:
    """Classic SERP SoV by domain from serp_sov_weekly."""
    from aeo.markets import reads_base_cache

    if not reads_base_cache():
        return []
    query = """
        SELECT week, cluster, domain, visibility_score, sov
        FROM serp_sov_weekly
        WHERE 1=1
    """
    params: list[Any] = []
    if cluster:
        query += " AND cluster = ?"
        params.append(cluster)
    query += " ORDER BY week DESC, cluster, sov DESC LIMIT ?"
    params.append(weeks * 50 * top)
    rows = fetch_all(conn, query, tuple(params))

    if not cluster:
        return rows

    out: list[dict[str, Any]] = []
    by_week: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_week.setdefault(row["week"], []).append(row)
    for week_key in sorted(by_week.keys(), reverse=True)[:weeks]:
        out.extend(by_week[week_key][:top])
    return out


def get_classic_sov_by_cluster(conn: DbConnection, week: str | None = None) -> dict[str, float]:
    week = week or _latest_classic_week(conn)
    if not week:
        return {}
    rows = fetch_all(
        conn,
        """
        SELECT cluster, sov FROM serp_sov_weekly
        WHERE week = ? AND domain = ?
        """,
        (week, owned_domain()),
    )
    return {r["cluster"]: r["sov"] for r in rows}


def _latest_classic_week(conn: DbConnection) -> str | None:
    row = fetch_one(conn, "SELECT MAX(week) AS week FROM serp_sov_weekly")
    return row["week"] if row and row["week"] else None


def get_aio_overlap(
    conn: DbConnection,
    *,
    cluster: str | None = None,
    week: str | None = None,
) -> list[dict[str, Any]]:
    from aeo.markets import reads_base_cache

    if not reads_base_cache():
        return []
    week = week or _latest_classic_week(conn) or _latest_week(conn)
    if not week:
        return []
    query = """
        SELECT week, cluster, domain, aio_citations, avg_organic_rank
        FROM aio_organic_overlap
        WHERE week = ?
    """
    params: list[Any] = [week]
    if cluster:
        query += " AND cluster = ?"
        params.append(cluster)
    query += " ORDER BY aio_citations DESC, avg_organic_rank ASC"
    rows = fetch_all(conn, query, tuple(params))
    for row in rows:
        row["is_brand"] = is_owned_domain(row.get("domain") or "")
    return rows


def _enrich_gap_rows(
    conn: DbConnection,
    rows: list[dict[str, Any]],
    *,
    threshold: float,
    week: str | None = None,
    run_id: str | None = None,
) -> list[dict[str, Any]]:
    from aeo.competitors import competitor_status_map, pick_preferred_rival
    from aeo.settings import load_gap_excluded_domains

    excluded = load_gap_excluded_domains(conn)
    status_map = competitor_status_map(conn)
    top_n = 40

    for row in rows:
        row["presence_rate"] = float(row.get("presence_rate") or 0)
        if run_id:
            top = fetch_all(
                conn,
                cited_domains_cte(
                    run_id=run_id,
                    cluster=row["cluster"],
                    serp_only_engine=row["engine"],
                    engine=row["engine"],
                )
                + """,
                counts AS (
                  SELECT domain, COUNT(*) AS citations
                  FROM normalized
                  WHERE domain != ?
                  GROUP BY domain
                )
                SELECT domain,
                       CAST(citations AS REAL) / SUM(citations) OVER () AS share
                FROM counts
                ORDER BY citations DESC
                LIMIT ?
                """,
                (
                    *cited_domains_params(
                        run_id=run_id,
                        cluster=row["cluster"],
                        serp_only_engine=row["engine"],
                        engine=row["engine"],
                    ),
                    owned_domain(),
                    top_n,
                ),
            )
        else:
            top = fetch_all(
                conn,
                """
                SELECT domain, share
                FROM competitor_sov_weekly
                WHERE week = ? AND cluster = ? AND engine = ? AND domain != ?
                ORDER BY share DESC
                LIMIT ?
                """,
                (row["week"], row["cluster"], row["engine"], owned_domain(), top_n),
            )
        domain, share, status = pick_preferred_rival(
            top,
            excluded=excluded,
            status_by_domain=status_map,
            tracked_only=True,  # R4 (Ronda 7): gaps show tracked rivals only
        )
        row["top_competitor"] = domain
        row["top_competitor_share"] = share
        row["top_competitor_status"] = status if domain else None

        if row["engine"] == "google_aio":
            if run_id:
                org = fetch_one(
                    conn,
                    """
                    SELECT AVG(rank_absolute) AS avg_rank
                    FROM serp_organic
                    WHERE run_id = ? AND cluster = ? AND domain = ? AND serp_feature = 'organic'
                    """,
                    (run_id, row["cluster"], owned_domain()),
                )
            else:
                org = fetch_one(
                    conn,
                    f"""
                    SELECT AVG(rank_absolute) AS avg_rank
                    FROM serp_organic
                    WHERE {week_expr('snapshot_date')} = ?
                      AND cluster = ? AND domain = ? AND serp_feature = 'organic'
                    """,
                    (row["week"], row["cluster"], owned_domain()),
                )
            avg_rank = _json_float((org or {}).get("avg_rank"))
            row["organic_rank"] = avg_rank
            row["aeo_divergence"] = bool(
                avg_rank is not None and avg_rank <= 20 and row["presence_rate"] < threshold
            )
        else:
            row["organic_rank"] = None
            row["aeo_divergence"] = False
    return rows


def _llm_engines_in_run(conn: DbConnection, run_id: str) -> list[str]:
    rows = fetch_all(
        conn,
        "SELECT DISTINCT engine FROM llm_responses WHERE run_id = ? ORDER BY engine",
        (run_id,),
    )
    return [str(r["engine"]) for r in rows if r.get("engine")]


def _get_gaps_for_runs(
    conn: DbConnection,
    *,
    serp_run_id: str,
    llm_run_id: str | None,
    threshold: float,
    cohort: str | None = None,
) -> list[dict[str, Any]]:
    """Gaps using SERP run for google_aio and LLM run for chat engines (hybrid-safe)."""
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    run_week = _week_for_run(conn, serp_run_id) or ""
    llm_id = llm_run_id or serp_run_id
    engines = _llm_engines_in_run(conn, llm_id)
    if engines:
        engine_union = " UNION ALL ".join(f"SELECT '{e}' AS engine" for e in engines)
        llm_cte = f"""
        llm_rows AS (
          SELECT p.cluster, e.engine, p.prompt_id,
                 CASE WHEN COALESCE(r.brand_cited, 0) = 1 OR COALESCE(r.brand_mentioned, 0) = 1 THEN 1 ELSE 0 END AS visible
          FROM prompts p
          CROSS JOIN ({engine_union}) e
          INNER JOIN llm_responses r
            ON r.run_id = ? AND r.prompt_id = p.prompt_id AND r.engine = e.engine
          WHERE p.status='active' AND p.type IN ('chat', 'both')
            AND p.cluster != ''
            AND COALESCE(p.cohort, ?) = ?
            AND COALESCE(r.cohort, ?) = ?
        ),
        """
        llm_union = "UNION ALL SELECT cluster, engine, prompt_id, visible FROM llm_rows"
        params: tuple[Any, ...] = (
            serp_run_id,
            DEFAULT_COHORT,
            cohort_key,
            DEFAULT_COHORT,
            cohort_key,
            llm_id,
            DEFAULT_COHORT,
            cohort_key,
            DEFAULT_COHORT,
            cohort_key,
            run_week,
            threshold,
        )
    else:
        llm_cte = "llm_rows AS (SELECT NULL AS cluster, NULL AS engine, NULL AS prompt_id, 0 AS visible WHERE FALSE),"
        llm_union = ""
        params = (
            serp_run_id,
            DEFAULT_COHORT,
            cohort_key,
            DEFAULT_COHORT,
            cohort_key,
            run_week,
            threshold,
        )

    rows = fetch_all(
        conn,
        f"""
        WITH serp_rows AS (
          SELECT p.cluster, p.prompt_id, COALESCE(s.brand_cited, 0) AS visible
          FROM prompts p
          INNER JOIN serp_aio s ON s.run_id = ? AND s.prompt_id = p.prompt_id
          WHERE p.status='active' AND p.type IN ('serp', 'both')
            AND p.cluster != ''
            AND COALESCE(s.aio_content_status, 'ok') != 'async_pending'
            AND s.brand_cited IS NOT NULL
            AND COALESCE(p.cohort, ?) = ?
            AND COALESCE(s.cohort, ?) = ?
        ),
        {llm_cte}
        unified AS (
          SELECT cluster, 'google_aio' AS engine, prompt_id, visible FROM serp_rows
          {llm_union}
        )
        SELECT ? AS week, cluster, engine,
               COUNT(DISTINCT prompt_id) AS prompts,
               SUM(visible) AS prompts_visible,
               CAST(SUM(visible) AS REAL) / COUNT(DISTINCT prompt_id) AS presence_rate
        FROM unified
        WHERE cluster IS NOT NULL AND cluster != ''
        GROUP BY cluster, engine
        HAVING CAST(SUM(visible) AS REAL) / COUNT(DISTINCT prompt_id) < ?
        ORDER BY presence_rate ASC
        """,
        params,
    )
    # Enrich google_aio with serp run; LLM engines with llm run
    enriched: list[dict[str, Any]] = []
    for row in rows:
        enrich_run = serp_run_id if row.get("engine") == "google_aio" else llm_id
        enriched.extend(
            _enrich_gap_rows(conn, [row], threshold=threshold, run_id=enrich_run)
        )
    for row in enriched:
        row["serp_run_id"] = serp_run_id
        row["llm_run_id"] = llm_id
        row["denominator"] = "observed"
    return enriched


def _get_gaps_for_run(
    conn: DbConnection, run_id: str, threshold: float, *, cohort: str | None = None
) -> list[dict[str, Any]]:
    return _get_gaps_for_runs(
        conn, serp_run_id=run_id, llm_run_id=run_id, threshold=threshold, cohort=cohort
    )


def get_gaps(
    conn: DbConnection,
    threshold: float = 0.3,
    *,
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
    cohort: str | None = None,
) -> list[dict[str, Any]]:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort
    from aeo.markets import reads_base_cache

    if not reads_base_cache():
        return []

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    if latest_run and not run_id:
        serp_run_id, llm_run_id, _using = _resolve_latest_run_pair(
            conn, allow_partial=allow_partial
        )
        if not serp_run_id and llm_run_id:
            return _get_gaps_for_runs(
                conn,
                serp_run_id=llm_run_id,
                llm_run_id=llm_run_id,
                threshold=threshold,
                cohort=cohort_key,
            )
        if serp_run_id:
            return _get_gaps_for_runs(
                conn,
                serp_run_id=serp_run_id,
                llm_run_id=llm_run_id,
                threshold=threshold,
                cohort=cohort_key,
            )
        return []
    if run_id:
        return _get_gaps_for_run(conn, run_id, threshold, cohort=cohort_key)

    if week:
        rows = fetch_all(
            conn,
            """
            SELECT week, cluster, engine, presence_rate, prompts, prompts_visible
            FROM sov_weekly
            WHERE week = ? AND presence_rate < ?
              AND COALESCE(cohort, ?) = ?
            ORDER BY presence_rate ASC
            """,
            (week, threshold, DEFAULT_COHORT, cohort_key),
        )
        return _enrich_gap_rows(conn, rows, threshold=threshold)

    rows = fetch_all(
        conn,
        """
        WITH latest AS (
          SELECT cluster, engine, MAX(week) AS max_week
          FROM sov_weekly
          WHERE COALESCE(cohort, ?) = ?
          GROUP BY cluster, engine
        )
        SELECT s.week, s.cluster, s.engine, s.presence_rate, s.prompts, s.prompts_visible
        FROM sov_weekly s
        JOIN latest l ON s.cluster = l.cluster AND s.engine = l.engine AND s.week = l.max_week
        WHERE s.presence_rate < ?
          AND COALESCE(s.cohort, ?) = ?
        ORDER BY s.presence_rate ASC
        """,
        (DEFAULT_COHORT, cohort_key, threshold, DEFAULT_COHORT, cohort_key),
    )
    return _enrich_gap_rows(conn, rows, threshold=threshold)


def _prompt_ids_for_run_serp(
    conn: DbConnection, run_id: str, *, cohort: str | None = None
) -> set[str]:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    rows = fetch_all(
        conn,
        """
        SELECT DISTINCT prompt_id FROM serp_aio
        WHERE run_id = ? AND COALESCE(cohort, ?) = ?
        """,
        (run_id, DEFAULT_COHORT, cohort_key),
    )
    return {str(r["prompt_id"]) for r in rows if r.get("prompt_id")}


def _prompt_ids_for_run_llm(
    conn: DbConnection, run_id: str, *, cohort: str | None = None
) -> set[str]:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    rows = fetch_all(
        conn,
        """
        SELECT DISTINCT prompt_id FROM llm_responses
        WHERE run_id = ? AND COALESCE(cohort, ?) = ?
        """,
        (run_id, DEFAULT_COHORT, cohort_key),
    )
    return {str(r["prompt_id"]) for r in rows if r.get("prompt_id")}


def _llm_pairs_for_run(conn: DbConnection, run_id: str) -> set[tuple[str, str]]:
    from aeo.llm_responses import normalize_llm_engine

    rows = fetch_all(
        conn,
        "SELECT prompt_id, engine FROM llm_responses WHERE run_id = ?",
        (run_id,),
    )
    return {
        (str(r["prompt_id"]), normalize_llm_engine(str(r["engine"])))
        for r in rows
        if r.get("prompt_id") and r.get("engine")
    }


def _totals_for_run_prompt_subset(
    conn: DbConnection,
    run_id: str,
    *,
    serp_ids: list[str],
    llm_ids: list[str],
) -> dict[str, Any]:
    """Recompute KPI totals restricted to prompt_id subsets (like-for-like)."""
    if serp_ids:
        placeholders = ",".join("?" * len(serp_ids))
        serp = fetch_one(
            conn,
            f"""
            SELECT COUNT(*) AS prompts,
                   SUM(aio_present) AS aio_present,
                   SUM(brand_cited) AS brand_cited
            FROM serp_aio
            WHERE run_id = ? AND prompt_id IN ({placeholders})
            """,
            (run_id, *serp_ids),
        ) or {}
    else:
        serp = {"prompts": 0, "aio_present": 0, "brand_cited": 0}

    if llm_ids:
        placeholders = ",".join("?" * len(llm_ids))
        llm = fetch_one(
            conn,
            f"""
            SELECT COUNT(*) AS responses,
                   SUM(brand_mentioned) AS mentioned,
                   SUM(brand_cited) AS cited
            FROM llm_responses
            WHERE run_id = ? AND prompt_id IN ({placeholders})
            """,
            (run_id, *llm_ids),
        ) or {}
    else:
        llm = {"responses": 0, "mentioned": 0, "cited": 0}

    total_serp = int(serp.get("prompts") or 0)
    total_llm = int(llm.get("responses") or 0)
    aio_present = int(serp.get("aio_present") or 0)
    serp_cited = int(serp.get("brand_cited") or 0)
    llm_mentioned = int(llm.get("mentioned") or 0)
    llm_cited = int(llm.get("cited") or 0)

    # Citation SoV / gap: union of serp+llm shared prompts for this run's citations
    all_shared = sorted(set(serp_ids) | set(llm_ids))
    subset_counts = _overall_citation_counts_for_run(conn, run_id, prompt_ids=all_shared)
    totals = {
        "serp_prompts": total_serp,
        "aio_present": aio_present,
        "aio_present_rate": (aio_present / total_serp) if total_serp else 0.0,
        "serp_cited": serp_cited,
        "serp_citation_rate": (serp_cited / total_serp) if total_serp else 0.0,
        "llm_responses": total_llm,
        "llm_mentioned": llm_mentioned,
        "llm_mention_rate": (llm_mentioned / total_llm) if total_llm else 0.0,
        "llm_cited": llm_cited,
        "llm_citation_rate": (llm_cited / total_llm) if total_llm else 0.0,
        "share_of_voice": (
            (subset_counts["own"] / subset_counts["universe"]) if subset_counts["universe"] else 0.0
        ),
        "citation_own": subset_counts["own"],
        "citation_universe": subset_counts["universe"],
        "classic_sov": _classic_sov_for_run(conn, run_id, prompt_ids=serp_ids),
    }
    _attach_rival_gap_fields(
        totals, _gap_detail_for_run(conn, run_id, prompt_ids=all_shared)
    )
    engines: list[dict[str, Any]] = []
    if serp_ids:
        placeholders = ",".join("?" * len(serp_ids))
        serp_engine = fetch_one(
            conn,
            f"""
            SELECT COUNT(DISTINCT prompt_id) AS prompts,
                   SUM(brand_cited) AS visible
            FROM serp_aio
            WHERE run_id = ? AND prompt_id IN ({placeholders})
            """,
            (run_id, *serp_ids),
        ) or {}
        sp = int(serp_engine.get("prompts") or 0)
        sv = int(serp_engine.get("visible") or 0)
        engines.append(
            {
                "engine": "google_aio",
                "prompts": sp,
                "visible": sv,
                "presence_rate": (sv / sp) if sp else 0.0,
            }
        )
    if llm_ids:
        placeholders = ",".join("?" * len(llm_ids))
        for row in fetch_all(
            conn,
            f"""
            SELECT engine,
                   COUNT(DISTINCT prompt_id) AS prompts,
                   SUM(CASE WHEN brand_cited=1 OR brand_mentioned=1 THEN 1 ELSE 0 END) AS visible
            FROM llm_responses
            WHERE run_id = ? AND prompt_id IN ({placeholders})
            GROUP BY engine
            """,
            (run_id, *llm_ids),
        ):
            prompts = int(row.get("prompts") or 0)
            visible = int(row.get("visible") or 0)
            engines.append(
                {
                    "engine": row.get("engine"),
                    "prompts": prompts,
                    "visible": visible,
                    "presence_rate": (visible / prompts) if prompts else 0.0,
                }
            )
    _attach_executive_totals(
        totals,
        engines,
        mention_sov=_mention_sov_for_run(conn, run_id, prompt_ids=all_shared),
    )
    return totals


_COMPARE_KEYS = [
    "brand_visibility_rate",
    "mention_share_of_voice",
    "aio_present_rate",
    "serp_citation_rate",
    "llm_mention_rate",
    "llm_citation_rate",
    "share_of_voice",
    "citation_share_of_voice",
    "classic_sov",
    "gap_vs_rival_pp",
]

_OWN_COMPARE_KEYS = [
    "brand_visibility_rate",
    "mention_share_of_voice",
    "aio_present_rate",
    "serp_citation_rate",
    "llm_mention_rate",
    "llm_citation_rate",
    "share_of_voice",
    "citation_share_of_voice",
    "classic_sov",
]

OWN_COMPARE_KEYS = _OWN_COMPARE_KEYS


def compare_kpis(
    conn: DbConnection, run_a: str, run_b: str, *, cohort: str | None = None
) -> dict[str, Any]:
    """Compare KPI totals between two completed runs.

    Absolute values in `a`/`b` use the full prompt set of each run.
    `deltas` are like-for-like (intersection of prompt_ids present in both runs).
    Scoped to a single cohort (default d2_base); never sums cohorts.
    """
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    kpi_a = _get_global_kpis_for_run(conn, run_a, cohort=cohort_key)
    kpi_b = _get_global_kpis_for_run(conn, run_b, cohort=cohort_key)
    totals_a = kpi_a.get("totals") or {}
    totals_b = kpi_b.get("totals") or {}

    serp_a = _prompt_ids_for_run_serp(conn, run_a, cohort=cohort_key)
    serp_b = _prompt_ids_for_run_serp(conn, run_b, cohort=cohort_key)
    llm_a = _prompt_ids_for_run_llm(conn, run_a, cohort=cohort_key)
    llm_b = _prompt_ids_for_run_llm(conn, run_b, cohort=cohort_key)

    serp_shared = sorted(serp_a & serp_b)
    llm_shared = sorted(llm_a & llm_b)
    all_a = serp_a | llm_a
    all_b = serp_b | llm_b
    only_in_a = len(all_a - all_b)
    only_in_b = len(all_b - all_a)

    shared_n = len(serp_shared) + len(llm_shared)
    max_side = max(len(all_a), len(all_b), 1)
    overlap_rate = shared_n / max_side if max_side else 0.0

    row_a = _run_row(conn, run_a) or {}
    row_b = _run_row(conn, run_b) or {}
    mode_a = str(row_a.get("mode") or "")
    mode_b = str(row_b.get("mode") or "")

    has_serp_overlap = bool(serp_shared)
    has_llm_overlap = bool(llm_shared)
    serp_capable = lambda m, n_serp, n_llm_prompts: m in ("serp", "all") or n_serp > 0
    # Incompatible: one side is SERP-only and the other LLM-only with zero shared prompts
    a_serp = serp_capable(mode_a, len(serp_a), len(llm_a))
    a_llm = mode_a in ("llm", "all") or len(llm_a) > 0
    b_serp = serp_capable(mode_b, len(serp_b), len(llm_b))
    b_llm = mode_b in ("llm", "all") or len(llm_b) > 0
    disjoint_modes = (a_serp and not a_llm and b_llm and not b_serp) or (
        b_serp and not b_llm and a_llm and not a_serp
    )

    if shared_n == 0 or disjoint_modes:
        compatible = False
        confidence = "incomparable"
    elif overlap_rate < 0.8:
        compatible = True
        confidence = "weak"
    else:
        compatible = True
        confidence = "comparable"

    lfl_a = _totals_for_run_prompt_subset(
        conn, run_a, serp_ids=serp_shared, llm_ids=llm_shared
    )
    lfl_b = _totals_for_run_prompt_subset(
        conn, run_b, serp_ids=serp_shared, llm_ids=llm_shared
    )

    deltas = {
        key: (float(lfl_b.get(key) or 0) - float(lfl_a.get(key) or 0))
        for key in _COMPARE_KEYS
    }
    deltas_full = {
        key: (float(totals_b.get(key) or 0) - float(totals_a.get(key) or 0))
        for key in _COMPARE_KEYS
    }
    if not compatible:
        deltas = {key: None for key in _COMPARE_KEYS}

    return {
        "run_a": run_a,
        "run_b": run_b,
        "a": kpi_a,
        "b": kpi_b,
        "compatible": compatible,
        "confidence": confidence,
        "overlap_rate": round(overlap_rate, 4),
        "like_for_like": {
            "serp_shared": len(serp_shared),
            "llm_shared": len(llm_shared),
            "only_in_a": only_in_a,
            "only_in_b": only_in_b,
            "a": lfl_a,
            "b": lfl_b,
        },
        "deltas": deltas,
        "deltas_full": deltas_full,
        "has_serp_overlap": has_serp_overlap,
        "has_llm_overlap": has_llm_overlap,
    }


def _prompt_ids_for_period(
    conn: DbConnection, *, grain: str, period: str, cohort: str
) -> tuple[set[str], set[str]]:
    from aeo.cohort import DEFAULT_COHORT

    expr = week_expr("snapshot_date") if grain == "week" else month_expr("snapshot_date")
    serp = {
        str(r["prompt_id"])
        for r in fetch_all(
            conn,
            f"""
            SELECT DISTINCT prompt_id FROM serp_aio
            WHERE {expr} = ? AND COALESCE(cohort, ?) = ?
            """,
            (period, DEFAULT_COHORT, cohort),
        )
        if r.get("prompt_id")
    }
    llm = {
        str(r["prompt_id"])
        for r in fetch_all(
            conn,
            f"""
            SELECT DISTINCT prompt_id FROM llm_responses
            WHERE {expr} = ? AND COALESCE(cohort, ?) = ?
            """,
            (period, DEFAULT_COHORT, cohort),
        )
        if r.get("prompt_id")
    }
    return serp, llm


def _subset_period_totals(
    conn: DbConnection,
    *,
    grain: str,
    period: str,
    cohort: str,
    serp_ids: list[str],
    llm_ids: list[str],
) -> dict[str, float]:
    """Rates on an explicit prompt subset (like-for-like period compare)."""
    from aeo.cohort import DEFAULT_COHORT

    expr = week_expr("snapshot_date") if grain == "week" else month_expr("snapshot_date")
    serp_cited = 0
    serp_n = 0
    aio_n = 0
    if serp_ids:
        placeholders = ",".join("?" * len(serp_ids))
        rows = fetch_all(
            conn,
            f"""
            SELECT prompt_id, brand_cited, aio_present, snapshot_date
            FROM serp_aio
            WHERE {expr} = ? AND COALESCE(cohort, ?) = ?
              AND prompt_id IN ({placeholders})
            ORDER BY snapshot_date DESC
            """,
            (period, DEFAULT_COHORT, cohort, *serp_ids),
        )
        seen: set[str] = set()
        for row in rows:
            pid = str(row.get("prompt_id") or "")
            if not pid or pid in seen:
                continue
            seen.add(pid)
            serp_n += 1
            serp_cited += 1 if row.get("brand_cited") else 0
            aio_n += 1 if row.get("aio_present") else 0
    llm_mentioned = 0
    llm_cited = 0
    llm_n = 0
    if llm_ids:
        placeholders = ",".join("?" * len(llm_ids))
        rows = fetch_all(
            conn,
            f"""
            SELECT prompt_id, engine, brand_mentioned, brand_cited, snapshot_date
            FROM llm_responses
            WHERE {expr} = ? AND COALESCE(cohort, ?) = ?
              AND prompt_id IN ({placeholders})
            ORDER BY snapshot_date DESC
            """,
            (period, DEFAULT_COHORT, cohort, *llm_ids),
        )
        seen_llm: set[tuple[str, str]] = set()
        for row in rows:
            key = (str(row.get("prompt_id") or ""), str(row.get("engine") or ""))
            if not key[0] or key in seen_llm:
                continue
            seen_llm.add(key)
            llm_n += 1
            llm_mentioned += 1 if row.get("brand_mentioned") or row.get("brand_cited") else 0
            llm_cited += 1 if row.get("brand_cited") else 0
    visible = serp_cited + llm_mentioned
    observations = serp_n + llm_n
    cite = _citation_share_for_period_prompts(
        conn, grain=grain, period=period, cohort=cohort, prompt_ids=sorted(set(serp_ids) | set(llm_ids))
    )
    return {
        "brand_visibility_rate": (visible / observations) if observations else 0.0,
        "mention_share_of_voice": 0.0,
        "aio_present_rate": (aio_n / serp_n) if serp_n else 0.0,
        "serp_citation_rate": (serp_cited / serp_n) if serp_n else 0.0,
        "llm_mention_rate": (llm_mentioned / llm_n) if llm_n else 0.0,
        "llm_citation_rate": (llm_cited / llm_n) if llm_n else 0.0,
        "share_of_voice": cite,
        "citation_share_of_voice": cite,
        "classic_sov": 0.0,
    }


def _citation_share_for_period_prompts(
    conn: DbConnection,
    *,
    grain: str,
    period: str,
    cohort: str,
    prompt_ids: list[str],
) -> float:
    if not prompt_ids:
        return 0.0
    from aeo.cohort import DEFAULT_COHORT
    from aeo.domain_roles import map_citation_domain

    expr = week_expr("snapshot_date") if grain == "week" else month_expr("snapshot_date")
    placeholders = ",".join("?" * len(prompt_ids))
    brand = 0
    total = 0

    def _tally(raw: Any) -> None:
        nonlocal brand, total
        items = parse_json_field(raw) or []
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            domain = map_citation_domain(item.get("domain") or "", item.get("url") or item.get("link") or "")
            if not domain or "vertexaisearch" in domain:
                continue
            total += 1
            if domain == owned_domain():
                brand += 1

    for row in fetch_all(
        conn,
        f"""
        WITH latest AS (
          SELECT references_json,
                 ROW_NUMBER() OVER (
                   PARTITION BY prompt_id ORDER BY snapshot_date DESC
                 ) AS rn
          FROM serp_aio
          WHERE {expr} = ? AND COALESCE(cohort, ?) = ?
            AND prompt_id IN ({placeholders})
            AND NOT EXISTS (
              SELECT 1 FROM runs r
              WHERE r.run_id = serp_aio.run_id
                AND COALESCE(r.status, '') IN ('aborted', 'error')
            )
        )
        SELECT references_json FROM latest WHERE rn = 1
        """,
        (period, DEFAULT_COHORT, cohort, *prompt_ids),
    ):
        _tally(row.get("references_json"))
    for row in fetch_all(
        conn,
        f"""
        WITH latest AS (
          SELECT sources_json,
                 ROW_NUMBER() OVER (
                   PARTITION BY prompt_id, engine ORDER BY snapshot_date DESC
                 ) AS rn
          FROM llm_responses
          WHERE {expr} = ? AND COALESCE(cohort, ?) = ?
            AND prompt_id IN ({placeholders})
            AND NOT EXISTS (
              SELECT 1 FROM runs r
              WHERE r.run_id = llm_responses.run_id
                AND COALESCE(r.status, '') IN ('aborted', 'error')
            )
        )
        SELECT sources_json FROM latest WHERE rn = 1
        """,
        (period, DEFAULT_COHORT, cohort, *prompt_ids),
    ):
        _tally(row.get("sources_json"))
    return (brand / total) if total else 0.0


def canonical_gap_rival(conn: DbConnection) -> str | None:
    """F2 (Ronda 7.1): rival tracked canónico para el gap del compare.

    system_config 'canonical_gap_rival' (default 'upwork.com') si es un rival
    elegible; si no, None (el llamador conserva el comportamiento previo).
    """
    from aeo.rival_gap import load_eligible_rival_domains
    from aeo.system_config import get_config_value

    try:
        candidate = str(get_config_value("canonical_gap_rival") or "upwork.com").strip()
    except Exception:
        candidate = "upwork.com"
    if not candidate:
        return None
    eligible = {str(d).lower() for d in load_eligible_rival_domains(conn)}
    return candidate.lower() if candidate.lower() in eligible else None


def _gap_vs_rival_pp_for_prompts(
    conn: DbConnection,
    *,
    run_id: str,
    rival: str,
    prompt_ids: list[str],
) -> float | None:
    """Gap en pp (brand_share − rival_share) sobre un set explícito de prompts.

    Misma convención de universo que rival_gap_from_counts (total de citas),
    pero con el rival FIJO — evita que el rival top cambie entre periodos y
    arrastre el delta (F2, Ronda 7.1). Prompts sin datos en un periodo no
    entran en el cálculo (LFL por construcción).
    """
    from aeo.disambiguation import owned_domain, normalize_domain
    from aeo.sql_dialect import cited_domains_cte, cited_domains_params

    if not prompt_ids:
        return None
    cte = cited_domains_cte(run_id=run_id, prompt_ids=prompt_ids)
    params = cited_domains_params(run_id=run_id, prompt_ids=prompt_ids)
    rows = fetch_all(
        conn,
        cte + " SELECT domain, COUNT(*) AS citations FROM normalized GROUP BY domain",
        params,
    )
    by_domain = {str(r["domain"]): int(r.get("citations") or 0) for r in rows}
    total = sum(by_domain.values())
    if not total:
        return None
    rival_key = next(
        (d for d in by_domain if normalize_domain(d) == rival), None
    )
    brand_n = by_domain.get(owned_domain(), 0)
    rival_n = by_domain.get(rival_key, 0) if rival_key else 0
    return ((brand_n / total) - (rival_n / total)) * 100.0


def _canonical_run_for_period(
    conn: DbConnection, *, grain: str, period: str
) -> str | None:
    """Run canónico del periodo (semana: run_id == week; mes: monthly-*)."""
    if grain == "week":
        return _latest_run_in_week(conn, period)
    row = fetch_one(
        conn,
        """
        SELECT run_id FROM runs
        WHERE status = 'ok'
          AND (source_run_id IS NULL OR TRIM(COALESCE(source_run_id, '')) = '')
          AND (run_id = ? OR run_id LIKE ?)
        ORDER BY run_id DESC
        LIMIT 1
        """,
        (f"monthly-{period}", f"monthly-{period}-%"),
    )
    return str(row["run_id"]) if row and row.get("run_id") else None


def compare_period_kpis(
    conn: DbConnection,
    *,
    grain: str,
    current: str,
    previous: str | None = None,
    current_kpis: dict[str, Any] | None = None,
    cohort: str | None = None,
    composition: str = "lfl",
) -> dict[str, Any]:
    """Compare own-brand KPI totals between two week or month periods.

    Default deltas are like-for-like (prompts present in both periods).
    composition='full' restores the catalogue-wide delta.
    """
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    if grain not in ("week", "month"):
        raise ValueError(f"Unsupported grain: {grain}")

    prev = previous or previous_period(conn, grain=grain, period=current)
    kpi_b = current_kpis or get_global_kpis(
        conn,
        week=current if grain == "week" else None,
        month=current if grain == "month" else None,
        cohort=cohort_key,
    )
    totals_b = kpi_b.get("totals") or {}

    if not prev:
        return {
            "grain": grain,
            "period_a": None,
            "period_b": current,
            "run_a": None,
            "run_b": None,
            "a": None,
            "b": kpi_b,
            "compatible": False,
            "confidence": "incomparable",
            "deltas": {key: None for key in _OWN_COMPARE_KEYS},
            "deltas_full": {key: None for key in _OWN_COMPARE_KEYS},
        }

    kpi_a = get_global_kpis(
        conn,
        week=prev if grain == "week" else None,
        month=prev if grain == "month" else None,
        cohort=cohort_key,
    )
    totals_a = kpi_a.get("totals") or {}

    serp_a, llm_a = _prompt_ids_for_period(conn, grain=grain, period=prev, cohort=cohort_key)
    serp_b, llm_b = _prompt_ids_for_period(conn, grain=grain, period=current, cohort=cohort_key)
    all_a = serp_a | llm_a
    all_b = serp_b | llm_b
    shared = all_a & all_b
    overlap_rate = (len(shared) / max(len(all_a), len(all_b), 1)) if (all_a or all_b) else 1.0
    same_set = serp_a == serp_b and llm_a == llm_b

    obs_a = int(totals_a.get("serp_prompts") or 0) + int(totals_a.get("llm_responses") or 0)
    obs_b = int(totals_b.get("serp_prompts") or 0) + int(totals_b.get("llm_responses") or 0)
    # R5: universes that differ by >±15% (llm_responses or SERP prompts) are not comparable.
    def _rel_diff(a: int, b: int) -> float:
        base = max(a, b, 1)
        return abs(a - b) / base

    llm_a_n = int(totals_a.get("llm_responses") or 0)
    llm_b_n = int(totals_b.get("llm_responses") or 0)
    serp_a_n = int(totals_a.get("serp_prompts") or 0)
    serp_b_n = int(totals_b.get("serp_prompts") or 0)
    universe_mismatch = (
        _rel_diff(llm_a_n, llm_b_n) > 0.15 or _rel_diff(serp_a_n, serp_b_n) > 0.15
    )
    # R6-R7: never blank all deltas on universe mismatch — always compute LFL on
    # the prompt intersection (n_shared visible). Flag mismatch for the UI.
    if universe_mismatch:
        confidence = "weak"
        compatible = True
    elif obs_a < 5 or obs_b < 5 or overlap_rate < 0.8:
        confidence = "weak"
        compatible = True
    else:
        confidence = "comparable"
        compatible = True

    deltas_full = {
        key: (float(totals_b.get(key) or 0) - float(totals_a.get(key) or 0))
        for key in _OWN_COMPARE_KEYS
    }
    serp_shared = sorted(serp_a & serp_b)
    llm_shared = sorted(llm_a & llm_b)
    n_shared = len(set(serp_shared) | set(llm_shared))
    if composition != "lfl" or same_set or not shared:
        lfl_deltas = dict(deltas_full)
    else:
        lfl_a = _subset_period_totals(
            conn,
            grain=grain,
            period=prev,
            cohort=cohort_key,
            serp_ids=serp_shared,
            llm_ids=llm_shared,
        )
        lfl_b = _subset_period_totals(
            conn,
            grain=grain,
            period=current,
            cohort=cohort_key,
            serp_ids=serp_shared,
            llm_ids=llm_shared,
        )
        lfl_deltas = {
            key: (float(lfl_b.get(key) or 0) - float(lfl_a.get(key) or 0))
            for key in _OWN_COMPARE_KEYS
        }
    # On mismatch, still prefer intersection LFL when we have shared prompts.
    if universe_mismatch and shared and composition != "full":
        lfl_a = _subset_period_totals(
            conn,
            grain=grain,
            period=prev,
            cohort=cohort_key,
            serp_ids=serp_shared,
            llm_ids=llm_shared,
        )
        lfl_b = _subset_period_totals(
            conn,
            grain=grain,
            period=current,
            cohort=cohort_key,
            serp_ids=serp_shared,
            llm_ids=llm_shared,
        )
        lfl_deltas = {
            key: (float(lfl_b.get(key) or 0) - float(lfl_a.get(key) or 0))
            for key in _OWN_COMPARE_KEYS
        }
    deltas = lfl_deltas if composition != "full" else deltas_full
    # F2 (Ronda 7.1): gap vs rival tracked canónico (upwork), LFL sobre los
    # prompts compartidos — el rival top por periodo hacía saltar el delta
    # (−70 pp) y mezclaba universos. Unidad: fracción (como el resto de
    # deltas), el pp va al renderizar.
    gap_rival_domain = canonical_gap_rival(conn)
    gap_lfl = None
    if gap_rival_domain and shared and composition != "full":
        run_a_gap = _canonical_run_for_period(conn, grain=grain, period=prev)
        run_b_gap = _canonical_run_for_period(conn, grain=grain, period=current)
        gap_prompt_ids = sorted(shared)
        if run_a_gap and run_b_gap:
            ga = _gap_vs_rival_pp_for_prompts(
                conn, run_id=run_a_gap, rival=gap_rival_domain, prompt_ids=gap_prompt_ids
            )
            gb = _gap_vs_rival_pp_for_prompts(
                conn, run_id=run_b_gap, rival=gap_rival_domain, prompt_ids=gap_prompt_ids
            )
            if ga is not None and gb is not None:
                gap_lfl = {"a_pp": ga, "b_pp": gb}
                deltas["gap_vs_rival_pp"] = (gb - ga) / 100.0
                lfl_deltas["gap_vs_rival_pp"] = (gb - ga) / 100.0
    effects = {
        key: {
            "repeated": lfl_deltas.get(key),
            "added": (deltas_full.get(key) or 0) - (lfl_deltas.get(key) or 0),
        }
        for key in _OWN_COMPARE_KEYS
    }
    citations = citation_counts_for_period(
        conn, grain=grain, period=current, cohort=cohort_key
    )
    gap_context = {
        "rival_domain": gap_rival_domain,
        "basis": "canonical_rival_lfl" if gap_lfl else "period_totals",
    }
    if gap_lfl:
        gap_context.update(gap_lfl)

    return {
        "grain": grain,
        "period_a": prev,
        "period_b": current,
        "run_a": prev,
        "run_b": current,
        "a": kpi_a,
        "b": kpi_b,
        "compatible": compatible,
        "confidence": confidence,
        "composition": "full" if composition == "full" else "lfl",
        "overlap_rate": round(overlap_rate, 4),
        "universe_mismatch": universe_mismatch,
        "n_shared": n_shared,
        "like_for_like": {
            "shared": len(shared),
            "n_shared": n_shared,
            "only_in_a": len(all_a - all_b),
            "only_in_b": len(all_b - all_a),
            "serp_shared": len(serp_a & serp_b),
            "llm_shared": len(llm_a & llm_b),
        },
        "deltas": deltas,
        "deltas_full": deltas_full,
        "effects": effects,
        "citations": citations,
        "gap": gap_context,
    }


def get_own_kpi_spark_series(
    conn: DbConnection,
    *,
    grain: str = "week",
    periods: int = 8,
    cohort: str | None = None,
) -> dict[str, list[float]]:
    """Oldest→newest sparkline values for own executive KPIs (view-backed, cheap)."""
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    period_col = "week" if grain == "week" else "month"
    sov_view = "sov_weekly" if grain == "week" else "sov_monthly"
    cite_view = "competitor_sov_weekly" if grain == "week" else "competitor_sov_monthly"
    serp_view = "serp_sov_weekly" if grain == "week" else "serp_sov_monthly"

    # Objetivos / sparklines: never include a partial open week by default.
    closed_cap = ""
    if grain == "week":
        from aeo.canonical import latest_complete_week

        closed = latest_complete_week(conn)
        if closed:
            closed_cap = closed
    if closed_cap:
        rows = fetch_all(
            conn,
            f"""
            SELECT DISTINCT {period_col} AS period FROM {sov_view}
            WHERE COALESCE(cohort, ?) = ? AND {period_col} <= ?
            ORDER BY {period_col} DESC LIMIT ?
            """,
            (DEFAULT_COHORT, cohort_key, closed_cap, periods),
        )
    else:
        rows = fetch_all(
            conn,
            f"""
            SELECT DISTINCT {period_col} AS period FROM {sov_view}
            WHERE COALESCE(cohort, ?) = ?
            ORDER BY {period_col} DESC LIMIT ?
            """,
            (DEFAULT_COHORT, cohort_key, periods),
        )
    keys = [r["period"] for r in rows if r.get("period")]
    keys.reverse()

    series: dict[str, list[float]] = {k: [] for k in _OWN_COMPARE_KEYS}
    if not keys:
        return series

    placeholders = ",".join("?" * len(keys))

    presence_rows = fetch_all(
        conn,
        f"""
        SELECT {period_col} AS period,
               CAST(SUM(prompts_visible) AS REAL) / NULLIF(SUM(prompts), 0) AS brand_visibility_rate
        FROM {sov_view}
        WHERE {period_col} IN ({placeholders})
          AND COALESCE(cohort, ?) = ?
        GROUP BY {period_col}
        """,
        (*keys, DEFAULT_COHORT, cohort_key),
    )
    presence_map = {
        r["period"]: float(r.get("brand_visibility_rate") or 0) for r in presence_rows
    }

    cite_rows = fetch_all(
        conn,
        f"""
        SELECT {period_col} AS period,
               CAST(SUM(CASE WHEN domain = ? THEN citations ELSE 0 END) AS REAL)
                 / NULLIF(SUM(citations), 0) AS share_of_voice
        FROM {cite_view}
        WHERE {period_col} IN ({placeholders})
          AND COALESCE(cohort, ?) = ?
        GROUP BY {period_col}
        """,
        (owned_domain(), *keys, DEFAULT_COHORT, cohort_key),
    )
    cite_map = {r["period"]: float(r.get("share_of_voice") or 0) for r in cite_rows}

    classic_rows = fetch_all(
        conn,
        f"""
        SELECT {period_col} AS period,
               CAST(SUM(CASE WHEN domain = ? THEN visibility_score ELSE 0 END) AS REAL)
                 / NULLIF(SUM(visibility_score), 0) AS classic_sov
        FROM {serp_view}
        WHERE {period_col} IN ({placeholders})
          AND COALESCE(cohort, ?) = ?
        GROUP BY {period_col}
        """,
        (owned_domain(), *keys, DEFAULT_COHORT, cohort_key),
    )
    classic_map = {r["period"]: float(r.get("classic_sov") or 0) for r in classic_rows}

    for key in keys:
        vis = presence_map.get(key, 0.0)
        cite = cite_map.get(key, 0.0)
        classic = classic_map.get(key, 0.0)
        series["brand_visibility_rate"].append(vis)
        series["share_of_voice"].append(cite)
        series["citation_share_of_voice"].append(cite)
        series["classic_sov"].append(classic)

    period_expr = week_expr("snapshot_date") if grain == "week" else month_expr("snapshot_date")
    serp_rates = fetch_all(
        conn,
        f"""
        WITH latest AS (
          SELECT {period_expr} AS period, aio_present, brand_cited,
                 ROW_NUMBER() OVER (
                   PARTITION BY {period_expr}, prompt_id
                   ORDER BY snapshot_date DESC
                 ) AS rn
          FROM serp_aio
          WHERE {period_expr} IN ({placeholders})
            AND COALESCE(cohort, ?) = ?
            AND NOT EXISTS (
              SELECT 1 FROM runs r
              WHERE r.run_id = serp_aio.run_id
                AND COALESCE(r.status, '') IN ('aborted', 'error')
            )
        )
        SELECT period,
               CAST(SUM(aio_present) AS REAL) / NULLIF(COUNT(*), 0) AS aio_present_rate,
               CAST(SUM(brand_cited) AS REAL) / NULLIF(COUNT(*), 0) AS serp_citation_rate
        FROM latest
        WHERE rn = 1
        GROUP BY period
        """,
        (*keys, DEFAULT_COHORT, cohort_key),
    )
    aio_map = {r["period"]: float(r.get("aio_present_rate") or 0) for r in serp_rates}
    serp_cite_map = {r["period"]: float(r.get("serp_citation_rate") or 0) for r in serp_rates}
    llm_rates = fetch_all(
        conn,
        f"""
        WITH latest AS (
          SELECT {period_expr} AS period, brand_mentioned, brand_cited,
                 ROW_NUMBER() OVER (
                   PARTITION BY {period_expr}, prompt_id, engine
                   ORDER BY snapshot_date DESC
                 ) AS rn
          FROM llm_responses
          WHERE {period_expr} IN ({placeholders})
            AND COALESCE(cohort, ?) = ?
            AND NOT EXISTS (
              SELECT 1 FROM runs r
              WHERE r.run_id = llm_responses.run_id
                AND COALESCE(r.status, '') IN ('aborted', 'error')
            )
        )
        SELECT period,
               CAST(SUM(brand_mentioned) AS REAL) / NULLIF(COUNT(*), 0) AS llm_mention_rate,
               CAST(SUM(brand_cited) AS REAL) / NULLIF(COUNT(*), 0) AS llm_citation_rate
        FROM latest
        WHERE rn = 1
        GROUP BY period
        """,
        (*keys, DEFAULT_COHORT, cohort_key),
    )
    llm_mention_map = {r["period"]: float(r.get("llm_mention_rate") or 0) for r in llm_rates}
    llm_cite_map = {r["period"]: float(r.get("llm_citation_rate") or 0) for r in llm_rates}
    for key in keys:
        series["aio_present_rate"].append(aio_map.get(key, 0.0))
        series["serp_citation_rate"].append(serp_cite_map.get(key, 0.0))
        series["llm_mention_rate"].append(llm_mention_map.get(key, 0.0))
        series["llm_citation_rate"].append(llm_cite_map.get(key, 0.0))
        series["mention_share_of_voice"].append(
            _mention_sov_for_period(conn, period=str(key), grain=grain, cohort=cohort_key)
        )
    return series


def _latest_run_in_week(conn: DbConnection, week: str) -> str | None:
    """Prefer canonical weekly run_id == week (convention A); fall back to started_at ISO."""
    row = fetch_one(
        conn,
        f"""
        SELECT run_id
        FROM runs
        WHERE finished_at IS NOT NULL
          AND status IN ('ok', 'partial')
          AND run_id NOT IN (SELECT run_id FROM runs_hidden)
          AND (
            run_id = ?
            OR run_id = ?
            OR run_id = ?
            OR {week_expr('started_at')} = ?
          )
        ORDER BY
          CASE
            WHEN run_id = ? THEN 0
            WHEN run_id = ? OR run_id = ? THEN 1
            ELSE 2
          END,
          finished_at DESC,
          started_at DESC
        LIMIT 1
        """,
        (
            week,
            f"llm-{week}",
            f"{week}-smoke",
            week,
            week,
            f"llm-{week}",
            f"{week}-smoke",
        ),
    )
    return row["run_id"] if row else None


def get_gap_prompts(
    conn: DbConnection,
    *,
    cluster: str,
    engine: str,
    run_id: str | None = None,
    week: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
    limit: int = 300,
) -> dict[str, Any]:
    """
    Drilldown for a single gaps row (cluster+engine) -> prompts not visible.

    Resolves run_id from latest_run, explicit run_id, or latest run in week.
    """
    serp_run_id = run_id
    llm_run_id = run_id
    if latest_run and not run_id:
        serp_run_id, llm_run_id, _ = _resolve_latest_run_pair(conn, allow_partial=allow_partial)
        run_id = serp_run_id if engine == "google_aio" else (llm_run_id or serp_run_id)
    elif week and not run_id:
        run_id = _latest_run_in_week(conn, week)
        serp_run_id = run_id
        llm_run_id = run_id
    if engine == "google_aio":
        run_id = serp_run_id or run_id
    else:
        run_id = llm_run_id or run_id
    if not run_id:
        return {"run_id": None, "cluster": cluster, "engine": engine, "prompts": []}

    # Respect prompt types
    type_filter = "('serp','both')" if engine == "google_aio" else "('chat','both')"

    if engine == "google_aio":
        rows = fetch_all(
            conn,
            f"""
            SELECT p.prompt_id, p.text, p.type,
                   CASE
                     WHEN s.prompt_id IS NULL THEN 1
                     ELSE 0
                   END AS missing_row,
                   CASE
                     WHEN s.prompt_id IS NULL THEN 0
                     WHEN COALESCE(s.aio_content_status, 'ok') = 'async_pending' THEN NULL
                     WHEN s.brand_cited IS NULL THEN NULL
                     WHEN COALESCE(s.brand_cited, 0) = 1 THEN 1
                     ELSE 0
                   END AS visible
            FROM prompts p
            LEFT JOIN serp_aio s
              ON s.run_id = ? AND s.prompt_id = p.prompt_id
            WHERE p.status='active'
              AND p.cluster = ?
              AND p.type IN {type_filter}
            ORDER BY p.prompt_id
            LIMIT ?
            """,
            (run_id, cluster, limit),
        )
    else:
        rows = fetch_all(
            conn,
            f"""
            SELECT p.prompt_id, p.text, p.type,
                   CASE WHEN r.prompt_id IS NULL THEN 1 ELSE 0 END AS missing_row,
                   CASE WHEN COALESCE(r.brand_cited, 0) = 1 OR COALESCE(r.brand_mentioned, 0) = 1 THEN 1 ELSE 0 END AS visible
            FROM prompts p
            LEFT JOIN llm_responses r
              ON r.run_id = ? AND r.prompt_id = p.prompt_id AND r.engine = ?
            WHERE p.status='active'
              AND p.cluster = ?
              AND p.type IN {type_filter}
            ORDER BY p.prompt_id
            LIMIT ?
            """,
            (run_id, engine, cluster, limit),
        )

    # Observed-only for latest_run: drop catalog rows never ingested in this run
    if latest_run:
        rows = [r for r in rows if not (r.get("missing_row") or 0)]

    # visible=NULL (async AIO pending) is unknown — not a gap
    missing = [
        dict(r)
        for r in rows
        if r.get("visible") is not None and int(r.get("visible") or 0) == 0
    ]
    return {
        "run_id": run_id,
        "cluster": cluster,
        "engine": engine,
        "total": len(rows),
        "missing": len(missing),
        "prompts": missing,
    }


def _prompt_presence_map_for_run(
    conn: DbConnection,
    *,
    serp_run_id: str | None,
    llm_run_id: str | None,
) -> dict[str, dict[str, Any]]:
    """prompt_id -> {visible, observations, presence_rate, engines}."""
    by_prompt: dict[str, dict[str, Any]] = {}

    def _touch(prompt_id: str, engine: str, visible: bool) -> None:
        row = by_prompt.setdefault(
            prompt_id,
            {"visible": 0, "observations": 0, "engines": {}},
        )
        row["observations"] += 1
        if visible:
            row["visible"] += 1
        row["engines"][engine] = 1 if visible else 0

    if serp_run_id:
        for row in fetch_all(
            conn,
            """
            SELECT prompt_id, brand_cited, aio_content_status
            FROM serp_aio WHERE run_id = ?
            """,
            (serp_run_id,),
        ):
            if (row.get("aio_content_status") or "ok") == "async_pending":
                continue
            if row.get("brand_cited") is None:
                continue
            _touch(str(row["prompt_id"]), "google_aio", bool(row.get("brand_cited")))
    llm_id = llm_run_id or (serp_run_id if serp_run_id else None)
    if llm_id:
        for row in fetch_all(
            conn,
            """
            SELECT prompt_id, engine, brand_mentioned, brand_cited
            FROM llm_responses WHERE run_id = ?
            """,
            (llm_id,),
        ):
            visible = bool(row.get("brand_mentioned")) or bool(row.get("brand_cited"))
            _touch(str(row["prompt_id"]), str(row.get("engine") or "llm"), visible)

    for prompt_id, row in by_prompt.items():
        obs = int(row["observations"] or 0)
        vis = int(row["visible"] or 0)
        row["presence_rate"] = (vis / obs) if obs else 0.0
    return by_prompt


def _mover_row(
    prompt_id: str,
    text: str,
    cur: float,
    prev: float,
    *,
    appeared: bool = False,
    disappeared: bool = False,
) -> dict[str, Any]:
    """Binary appear/disappear is a label, never ±100 pp."""
    delta = cur - prev
    label = None
    exposed: float | None = delta
    if appeared:
        label = "nuevo"
        exposed = None
    elif disappeared:
        label = "sin datos"
        exposed = None
    return {
        "prompt_id": prompt_id,
        "text": text,
        "presence_rate": cur,
        "previous_presence_rate": prev,
        "delta": exposed,
        "change_label": label,
    }


def _split_movers(movers: list[dict[str, Any]], *, limit: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    def _rank(row: dict[str, Any]) -> float:
        if row.get("change_label") == "nuevo":
            return 1.0
        if row.get("change_label") == "sin datos":
            return -1.0
        return float(row.get("delta") or 0)

    gains = sorted(
        [m for m in movers if m.get("change_label") == "nuevo" or _rank(m) > 0],
        key=_rank,
        reverse=True,
    )[: max(1, limit)]
    drops = sorted(
        [m for m in movers if m.get("change_label") == "sin datos" or _rank(m) < 0],
        key=_rank,
    )[: max(1, limit)]
    return gains, drops


def get_prompt_movers(
    conn: DbConnection,
    *,
    allow_partial: bool = False,
    limit: int = 5,
) -> dict[str, Any]:
    """Top prompt presence gains/drops vs previous ok runs (digest «mayores cambios»)."""
    from aeo.markets import reads_base_cache

    if not reads_base_cache():
        return {
            "available": False,
            "current_serp_run_id": None,
            "current_llm_run_id": None,
            "previous_serp_run_id": None,
            "previous_llm_run_id": None,
            "gains": [],
            "drops": [],
            "using_partial": False,
        }
    serp_cur, llm_cur, using_partial = _resolve_latest_run_pair(
        conn, allow_partial=allow_partial
    )
    if not serp_cur and not llm_cur:
        return {
            "available": False,
            "current_serp_run_id": None,
            "current_llm_run_id": None,
            "previous_serp_run_id": None,
            "previous_llm_run_id": None,
            "gains": [],
            "drops": [],
            "using_partial": using_partial,
        }

    serp_prev = (
        _previous_ok_run_id(conn, before_run_id=serp_cur, serp=True) if serp_cur else None
    )
    llm_prev = (
        _previous_ok_run_id(conn, before_run_id=llm_cur, llm=True) if llm_cur else None
    )
    if not serp_prev and not llm_prev:
        return {
            "available": False,
            "current_serp_run_id": serp_cur,
            "current_llm_run_id": llm_cur,
            "previous_serp_run_id": serp_prev,
            "previous_llm_run_id": llm_prev,
            "gains": [],
            "drops": [],
            "using_partial": using_partial,
        }

    cur_map = _prompt_presence_map_for_run(
        conn, serp_run_id=serp_cur, llm_run_id=llm_cur
    )
    prev_map = _prompt_presence_map_for_run(
        conn, serp_run_id=serp_prev, llm_run_id=llm_prev
    )
    all_ids = sorted(set(cur_map) | set(prev_map))
    if not all_ids:
        return {
            "available": False,
            "current_serp_run_id": serp_cur,
            "current_llm_run_id": llm_cur,
            "previous_serp_run_id": serp_prev,
            "previous_llm_run_id": llm_prev,
            "gains": [],
            "drops": [],
            "using_partial": using_partial,
        }

    texts = {
        str(r["prompt_id"]): r.get("text") or ""
        for r in fetch_all(
            conn,
            f"""
            SELECT prompt_id, text FROM prompts
            WHERE prompt_id IN ({",".join("?" * len(all_ids))})
            """,
            tuple(all_ids),
        )
    }

    movers: list[dict[str, Any]] = []
    for prompt_id in all_ids:
        in_cur = prompt_id in cur_map
        in_prev = prompt_id in prev_map
        cur = float(cur_map[prompt_id].get("presence_rate") or 0) if in_cur else 0.0
        prev = float(prev_map[prompt_id].get("presence_rate") or 0) if in_prev else 0.0
        if cur == prev and in_cur and in_prev:
            continue
        movers.append(
            _mover_row(
                prompt_id,
                texts.get(prompt_id, ""),
                cur,
                prev,
                appeared=not in_prev,
                disappeared=not in_cur,
            )
        )

    gains, drops = _split_movers(movers, limit=limit)

    return {
        "available": True,
        "current_serp_run_id": serp_cur,
        "current_llm_run_id": llm_cur,
        "previous_serp_run_id": serp_prev,
        "previous_llm_run_id": llm_prev,
        "gains": gains,
        "drops": drops,
        "using_partial": using_partial,
        "shared_prompts": len(set(cur_map) & set(prev_map)),
    }


def _prompt_presence_map_for_period(
    conn: DbConnection, *, period: str, grain: str
) -> dict[str, dict[str, Any]]:
    """prompt_id -> presence in a calendar week/month (latest snapshot per prompt×engine)."""
    period_sql = week_expr("snapshot_date") if grain == "week" else month_expr("snapshot_date")
    by_prompt: dict[str, dict[str, Any]] = {}

    def _touch(prompt_id: str, engine: str, visible: bool) -> None:
        row = by_prompt.setdefault(
            prompt_id,
            {"visible": 0, "observations": 0, "engines": {}},
        )
        row["observations"] += 1
        if visible:
            row["visible"] += 1
        row["engines"][engine] = 1 if visible else 0

    for row in fetch_all(
        conn,
        f"""
        WITH latest AS (
          SELECT prompt_id, brand_cited, aio_content_status,
                 ROW_NUMBER() OVER (PARTITION BY prompt_id ORDER BY snapshot_date DESC) AS rn
          FROM serp_aio
          WHERE {period_sql} = ?
        )
        SELECT prompt_id, brand_cited, aio_content_status FROM latest WHERE rn = 1
        """,
        (period,),
    ):
        if (row.get("aio_content_status") or "ok") == "async_pending":
            continue
        if row.get("brand_cited") is None:
            continue
        _touch(str(row["prompt_id"]), "google_aio", bool(row.get("brand_cited")))

    for row in fetch_all(
        conn,
        f"""
        WITH latest AS (
          SELECT prompt_id, engine, brand_mentioned, brand_cited,
                 ROW_NUMBER() OVER (
                   PARTITION BY prompt_id, engine ORDER BY snapshot_date DESC
                 ) AS rn
          FROM llm_responses
          WHERE {period_sql} = ?
        )
        SELECT prompt_id, engine, brand_mentioned, brand_cited
        FROM latest WHERE rn = 1
        """,
        (period,),
    ):
        visible = bool(row.get("brand_mentioned")) or bool(row.get("brand_cited"))
        _touch(str(row["prompt_id"]), str(row.get("engine") or "llm"), visible)

    for _pid, row in by_prompt.items():
        obs = int(row["observations"] or 0)
        vis = int(row["visible"] or 0)
        row["presence_rate"] = (vis / obs) if obs else 0.0
    return by_prompt


def get_period_prompt_movers(
    conn: DbConnection,
    *,
    grain: str,
    current: str,
    previous: str | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    """Top prompt presence gains/drops between two week or month periods."""
    if grain not in ("week", "month"):
        raise ValueError(f"Unsupported grain: {grain}")
    prev = previous or previous_period(conn, grain=grain, period=current)
    if not prev:
        return {
            "available": False,
            "grain": grain,
            "period_a": None,
            "period_b": current,
            "gains": [],
            "drops": [],
            "shared_prompts": 0,
        }

    cur_map = _prompt_presence_map_for_period(conn, period=current, grain=grain)
    prev_map = _prompt_presence_map_for_period(conn, period=prev, grain=grain)
    all_ids = sorted(set(cur_map) | set(prev_map))
    if not all_ids:
        return {
            "available": False,
            "grain": grain,
            "period_a": prev,
            "period_b": current,
            "gains": [],
            "drops": [],
            "shared_prompts": 0,
        }

    texts = {
        str(r["prompt_id"]): r.get("text") or ""
        for r in fetch_all(
            conn,
            f"""
            SELECT prompt_id, text FROM prompts
            WHERE prompt_id IN ({",".join("?" * len(all_ids))})
            """,
            tuple(all_ids),
        )
    }

    movers: list[dict[str, Any]] = []
    for prompt_id in all_ids:
        in_cur = prompt_id in cur_map
        in_prev = prompt_id in prev_map
        cur = float(cur_map[prompt_id].get("presence_rate") or 0) if in_cur else 0.0
        prv = float(prev_map[prompt_id].get("presence_rate") or 0) if in_prev else 0.0
        if cur == prv and in_cur and in_prev:
            continue
        movers.append(
            _mover_row(
                prompt_id,
                texts.get(prompt_id, ""),
                cur,
                prv,
                appeared=not in_prev,
                disappeared=not in_cur,
            )
        )

    gains, drops = _split_movers(movers, limit=limit)

    return {
        "available": True,
        "grain": grain,
        "period_a": prev,
        "period_b": current,
        "gains": gains,
        "drops": drops,
        "shared_prompts": len(set(cur_map) & set(prev_map)),
    }


def get_run_coverage(conn: DbConnection, run_id: str) -> dict[str, Any]:
    """Planned vs ingested prompts for a run; list missing prompt_ids."""
    from aeo.db import list_run_prompt_errors, summarize_run_prompt_errors
    from aeo.run import LLM_ENGINES

    row = _run_row(conn, run_id)
    if not row:
        return {"run_id": run_id, "found": False}

    mode = str(row.get("mode") or "all")
    scope = str(row.get("scope") or "all")
    scope_cluster = row.get("scope_cluster")

    snapshot = parse_json_field(row.get("planned_prompt_ids"))
    snapshot_ids = [str(pid) for pid in snapshot] if isinstance(snapshot, list) else []

    if snapshot_ids:
        placeholders = ",".join("?" * len(snapshot_ids))
        planned_rows = fetch_all(
            conn,
            f"""
            SELECT prompt_id, type FROM prompts
            WHERE prompt_id IN ({placeholders})
            ORDER BY prompt_id
            """,
            tuple(snapshot_ids),
        )
        by_id = {str(r["prompt_id"]): r for r in planned_rows}
        # Preserve snapshot order; include ids even if prompt was archived later.
        planned_ids = list(snapshot_ids)
        planned_serp: list[str] = []
        planned_llm: list[str] = []
        for pid in planned_ids:
            ptype = (by_id.get(pid) or {}).get("type")
            if ptype in ("serp", "both"):
                planned_serp.append(pid)
            if ptype in ("chat", "both"):
                planned_llm.append(pid)
            if ptype is None:
                # Deleted/unknown: attribute by run mode.
                if mode in ("serp", "all"):
                    planned_serp.append(pid)
                if mode in ("llm", "all"):
                    planned_llm.append(pid)
    else:
        # Legacy runs without snapshot: reconstruct from catalog, but for
        # scope=prompts avoid inventing the full active set — use ingested + planned counts.
        type_filter = ""
        if mode == "serp":
            type_filter = " AND type IN ('serp', 'both')"
        elif mode == "llm":
            type_filter = " AND type IN ('chat', 'both')"

        cluster_filter = ""
        params: list[Any] = []
        if scope == "cluster" and scope_cluster:
            cluster_filter = " AND cluster = ?"
            params.append(scope_cluster)

        if scope == "prompts":
            serp_done_ids = _prompt_ids_for_run_serp(conn, run_id)
            llm_done_ids = _prompt_ids_for_run_llm(conn, run_id)
            # Without a snapshot we cannot recover the original prompt set;
            # report missing only relative to counters (no inflated catalog).
            serp_planned = int(row.get("n_serp_planned") or 0)
            llm_planned = int(row.get("n_llm_planned") or 0)
            serp_done = int(row.get("n_serp_calls") or len(serp_done_ids))
            llm_done_calls = int(row.get("n_llm_calls") or 0)
            llm_pairs = _llm_pairs_for_run(conn, run_id)
            errors = list_run_prompt_errors(conn, run_id, limit=25)
            error_aggregates = summarize_run_prompt_errors(conn, run_id)
            return {
                "run_id": run_id,
                "found": True,
                "status": row.get("status"),
                "mode": mode,
                "source_run_id": row.get("source_run_id"),
                "error_summary": row.get("error_summary"),
                "api_error_count": int(row.get("api_error_count") or 0),
                "errors": errors,
                "error_aggregates": error_aggregates,
                "serp_coverage": _coverage_bucket(serp_done, serp_planned),
                "llm_coverage": _coverage_bucket(llm_done_calls, llm_planned),
                "missing_prompt_ids": [],
                "missing_serp_prompt_ids": [],
                "missing_llm_prompt_ids": [],
                "missing_llm_pairs": [],
                "missing_count": max(0, (serp_planned - serp_done) + max(0, llm_planned - llm_done_calls)),
                "planned_prompt_ids": sorted(serp_done_ids | llm_done_ids),
                "plan_source": "legacy_counters",
                "note": (
                    "Run has no planned_prompt_ids snapshot; cannot list exact missing "
                    "prompt IDs for scope=prompts. Use call counters or re-run with a new pipeline."
                ),
            }

        planned_rows = fetch_all(
            conn,
            f"""
            SELECT prompt_id, type FROM prompts
            WHERE status = 'active'
            {type_filter}
            {cluster_filter}
            ORDER BY prompt_id
            """,
            tuple(params),
        )
        planned_ids = [str(r["prompt_id"]) for r in planned_rows]
        planned_serp = [
            str(r["prompt_id"]) for r in planned_rows if r.get("type") in ("serp", "both")
        ]
        planned_llm = [
            str(r["prompt_id"]) for r in planned_rows if r.get("type") in ("chat", "both")
        ]

    if mode == "serp":
        planned_llm = []
    elif mode == "llm":
        planned_serp = []

    serp_done_ids = _prompt_ids_for_run_serp(conn, run_id)
    llm_done_ids = _prompt_ids_for_run_llm(conn, run_id)
    llm_done_pairs = _llm_pairs_for_run(conn, run_id)

    missing_serp = sorted(set(planned_serp) - serp_done_ids) if mode in ("serp", "all") else []

    from aeo.llm_responses import normalize_llm_engine

    missing_llm_pairs: list[dict[str, str]] = []
    missing_llm_prompt_ids: set[str] = set()
    if mode in ("llm", "all"):
        for pid in planned_llm:
            for engine in LLM_ENGINES:
                stored = normalize_llm_engine(engine)
                if (pid, stored) not in llm_done_pairs:
                    missing_llm_pairs.append({"prompt_id": pid, "engine": stored})
                    missing_llm_prompt_ids.add(pid)

    missing_llm = sorted(missing_llm_prompt_ids)
    missing = sorted(set(missing_serp) | set(missing_llm))

    serp_planned = int(row.get("n_serp_planned") or len(planned_serp) or 0)
    stored_llm_planned = int(row.get("n_llm_planned") or 0)
    pair_planned = len(planned_llm) * len(LLM_ENGINES)
    llm_planned = pair_planned or stored_llm_planned
    if stored_llm_planned and pair_planned and stored_llm_planned < pair_planned:
        llm_planned = pair_planned
    serp_done = len(serp_done_ids) if serp_done_ids else int(row.get("n_serp_calls") or 0)
    # Count only pipeline engines (exclude google_ai_mode and other side motors).
    pipeline_engines = {normalize_llm_engine(e) for e in LLM_ENGINES}
    llm_done = sum(1 for (_pid, eng) in llm_done_pairs if eng in pipeline_engines)

    errors = list_run_prompt_errors(conn, run_id, limit=25)
    error_aggregates = summarize_run_prompt_errors(conn, run_id)
    permanent_only = bool(error_aggregates) and all(
        (a.get("error_type") == "invalid_model")
        or (int(a.get("dfs_status_code") or 0) == 40501)
        for a in error_aggregates
    )

    return {
        "run_id": run_id,
        "found": True,
        "status": row.get("status"),
        "mode": mode,
        "source_run_id": row.get("source_run_id"),
        "error_summary": row.get("error_summary"),
        "api_error_count": int(row.get("api_error_count") or 0),
        "errors": errors,
        "error_aggregates": error_aggregates,
        "permanent_errors_only": permanent_only and bool(missing_llm_pairs) and not missing_serp,
        "serp_coverage": _coverage_bucket(serp_done, serp_planned),
        "llm_coverage": _coverage_bucket(llm_done, llm_planned),
        "missing_prompt_ids": missing,
        "missing_serp_prompt_ids": missing_serp,
        "missing_llm_prompt_ids": missing_llm,
        "missing_llm_pairs": missing_llm_pairs,
        "missing_llm_pair_count": len(missing_llm_pairs),
        "missing_count": len(missing),
        "planned_prompt_ids": planned_ids,
        "plan_source": "snapshot" if snapshot_ids else "catalog",
    }
