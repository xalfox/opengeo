"""Cache of executive reports so week/month views stay under a few seconds."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from typing import Any, Callable

from aeo.db import DbConnection, execute, fetch_one, utc_now

logger = logging.getLogger(__name__)

# Bump to invalidate all pre-fix / pre-schema cache rows on next app start.
CACHE_VERSION = "v6"
_CACHE_VERSION_CONFIG_KEY = "report_cache_version"

# Keys the current builders always emit. A cached payload missing one of these
# is stale even when the cache key (and CACHE_VERSION) still match.
REQUIRED_PAYLOAD_KEYS: dict[str, tuple[str, ...]] = {
    "week": ("llm_denominator", "snapshot"),
    "month": ("llm_denominator", "snapshot"),
    "week_share": ("llm_denominator",),
    "today": ("llm_denominator",),
    "clusters": ("items",),
}

# In-process fallback when Postgres advisory locks are unavailable (SQLite tests).
_local_build_locks: dict[str, threading.Lock] = {}
_local_build_locks_guard = threading.Lock()


def ensure_report_cache(conn: DbConnection) -> None:
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS executive_report_cache (
          cache_key TEXT PRIMARY KEY,
          payload TEXT NOT NULL,
          built_at TEXT NOT NULL
        )
        """,
    )


def payload_has_required_keys(grain: str, payload: Any) -> bool:
    """True when `payload` is a dict that carries every key the grain now returns."""
    if not isinstance(payload, dict):
        return False
    required = REQUIRED_PAYLOAD_KEYS.get(grain)
    if not required:
        return True
    return all(key in payload and payload.get(key) is not None for key in required)


def cache_key(*, grain: str, period: str | None, cohort: str, composition: str) -> str:
    """H1: short weeks (W41) and ISO weeks (2026-W41) share one key.

    Normalization happens here so every cached endpoint (citations, executive,
    competitor KPIs, share) hits the warm entry instead of a cold alias build.
    """
    from aeo.canonical import _normalize_period_input

    raw = (period or "").strip()
    normalized = _normalize_period_input(raw) if raw else ""
    return "|".join([CACHE_VERSION, grain, normalized, cohort, composition])


def _read_persisted_cache_version(conn: DbConnection) -> str | None:
    row = fetch_one(
        conn,
        "SELECT value FROM system_config WHERE key = ?",
        (_CACHE_VERSION_CONFIG_KEY,),
    )
    if not row or row.get("value") is None:
        return None
    raw = row["value"]
    if isinstance(raw, str):
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError:
            return str(raw).strip() or None
        return str(decoded).strip() if decoded is not None else None
    return str(raw).strip() or None


def _persist_cache_version(conn: DbConnection, version: str) -> None:
    execute(
        conn,
        """
        INSERT INTO system_config (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
          value = excluded.value,
          updated_at = excluded.updated_at
        """,
        (_CACHE_VERSION_CONFIG_KEY, json.dumps(version), utc_now()),
    )


def purge_all_report_caches(conn: DbConnection) -> None:
    """Delete every derived-report cache table (version mismatch / hard invalidate)."""
    ensure_report_cache(conn)
    execute(conn, "DELETE FROM executive_report_cache")
    ensure_today_digest(conn)
    execute(conn, "DELETE FROM today_digest")
    ensure_kpi_period_facts(conn)
    execute(conn, "DELETE FROM kpi_period_facts")


def ensure_cache_version(conn: DbConnection | None = None) -> bool:
    """If persisted version ≠ CACHE_VERSION, wipe caches and persist the new version.

    Returns True when a purge ran (caller should force warm).
    """
    from aeo.db import db_session

    def _check(active: DbConnection) -> bool:
        # system_config may not exist yet in brand-new sqlite test DBs.
        try:
            current = _read_persisted_cache_version(active)
        except Exception:
            current = None
        if current == CACHE_VERSION:
            return False
        logger.warning(
            "Report cache version %r → %r; purging derived caches",
            current,
            CACHE_VERSION,
        )
        purge_all_report_caches(active)
        try:
            _persist_cache_version(active, CACHE_VERSION)
        except Exception:
            logger.exception("Failed to persist report_cache_version")
        return True

    if conn is not None:
        return _check(conn)
    with db_session() as owned:
        return _check(owned)


def _advisory_lock_id(key: str) -> int:
    """Stable positive int63 for pg_try_advisory_lock from a cache key string."""
    digest = hashlib.md5(f"aeo-report-build:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big") & 0x7FFFFFFFFFFFFFFF


def try_acquire_build_lock(conn: DbConnection, key: str) -> bool:
    """Non-blocking lock so cold 504 retries do not spawn duplicate builds."""
    from aeo.sql_dialect import is_postgres

    if is_postgres():
        row = fetch_one(
            conn,
            "SELECT pg_try_advisory_lock(?) AS locked",
            (_advisory_lock_id(key),),
        )
        return bool(row and row.get("locked"))
    with _local_build_locks_guard:
        lock = _local_build_locks.setdefault(key, threading.Lock())
    return lock.acquire(blocking=False)


def release_build_lock(conn: DbConnection, key: str) -> None:
    from aeo.sql_dialect import is_postgres

    if is_postgres():
        try:
            execute(conn, "SELECT pg_advisory_unlock(?)", (_advisory_lock_id(key),))
        except Exception:
            logger.exception("Failed to release report build lock %s", key)
        return
    with _local_build_locks_guard:
        lock = _local_build_locks.get(key)
    if lock is not None:
        try:
            lock.release()
        except RuntimeError:
            pass


def spawn_cached_build(
    *,
    key: str,
    build: Callable[[], dict[str, Any]],
    store: Callable[[dict[str, Any]], None],
    holder_key: str = "payload",
    thread_name: str = "report-build",
    join_s: float = 8.0,
) -> dict[str, Any] | None:
    """Spawn at most one build per key. Returns payload if finished within join_s.

    Postgres advisory locks are session-scoped: the worker keeps the lock
    connection open until the build finishes (or fails).
    """
    from aeo.db import db_session

    holder: dict[str, Any] = {}
    started = threading.Event()

    def _run() -> None:
        with db_session() as lock_conn:
            if not try_acquire_build_lock(lock_conn, key):
                holder["skipped"] = True
                started.set()
                return
            started.set()
            try:
                payload = build()
                store(payload)
                holder[holder_key] = payload
            except Exception:
                logger.exception("Cached report build failed for %s", key)
            finally:
                release_build_lock(lock_conn, key)

    worker = threading.Thread(target=_run, name=thread_name, daemon=True)
    worker.start()
    # Wait until lock attempt finishes so a contended key returns 504 without waiting.
    started.wait(timeout=max(join_s, 1.0))
    if holder.get("skipped"):
        return None
    worker.join(join_s)
    return holder.get(holder_key) if holder_key in holder else None


def load_cached_report(conn: DbConnection, key: str) -> dict[str, Any] | None:
    ensure_report_cache(conn)
    row = fetch_one(
        conn,
        "SELECT payload FROM executive_report_cache WHERE cache_key = ?",
        (key,),
    )
    if not row or not row.get("payload"):
        return None
    try:
        data = json.loads(row["payload"])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def store_cached_report(conn: DbConnection, key: str, payload: dict[str, Any]) -> None:
    ensure_report_cache(conn)
    execute(
        conn,
        """
        INSERT INTO executive_report_cache (cache_key, payload, built_at)
        VALUES (?, ?, ?)
        ON CONFLICT(cache_key) DO UPDATE SET
          payload = excluded.payload,
          built_at = excluded.built_at
        """,
        (key, json.dumps(payload, default=str), utc_now()),
    )


def invalidate_executive_cache(conn: DbConnection | None = None) -> None:
    from aeo.db import db_session

    def _wipe(active: DbConnection) -> None:
        purge_all_report_caches(active)

    if conn is not None:
        _wipe(conn)
        return
    with db_session() as owned:
        _wipe(owned)


def _warm_commit(conn: DbConnection) -> None:
    """Release row locks between warm phases so API cold-builds are not blocked."""
    try:
        conn.commit()
    except Exception:
        logger.exception("Warm phase commit failed")


def warm_prior_week_citations(conn: DbConnection, cite_period: str, built: list[str]) -> None:
    """Warm the previous closed week so the common 'last week' visit is a cache hit.

    Stores only the resolved period key. The empty-period key stays on the
    current closed week.
    """
    from aeo.citations import aggregate_citations, citations_summary, prepare_citations_rows
    from aeo.source_types import cited_social
    from aeo.sov import previous_period

    prev = previous_period(conn, grain="week", period=cite_period)
    if not prev or prev == cite_period:
        return

    for own_variant in ("all", "own", "competitor"):
        cite = citations_summary(conn, grain="week", period=prev, ownership=own_variant)
        grain_key = (
            "citations_summary" if own_variant == "all" else f"citations_summary|{own_variant}|"
        )
        store_cached_report(
            conn,
            cache_key(grain=grain_key, period=prev, cohort="d2_base", composition="lfl"),
            cite,
        )
        built.append(f"citations_summary:{own_variant}:{prev}")
    _warm_commit(conn)

    for group in ("url", "domain"):
        full = aggregate_citations(
            conn,
            group=group,
            grain="week",
            period=prev,
            ownership="all",
            limit=20000,
            offset=0,
        )
        store_cached_report(
            conn,
            cache_key(
                grain=f"citations_agg_full|{group}|all|",
                period=prev,
                cohort="d2_base",
                composition="lfl",
            ),
            full,
        )
        built.append(f"citations_agg_full:{group}:all:{prev}")
        _warm_commit(conn)

    rows, meta = prepare_citations_rows(
        conn,
        grain="week",
        period=prev,
        ownership="all",
        scan_limit=20000,
    )
    store_cached_report(
        conn,
        cache_key(
            grain="citations_items|all|||",
            period=prev,
            cohort="d2_base",
            composition="lfl",
        ),
        {"rows": rows, **meta},
    )
    built.append(f"citations_items:all:{prev}")
    _warm_commit(conn)

    social = cited_social(conn, grain="week", period=prev)
    store_cached_report(
        conn,
        cache_key(grain="citations_social", period=prev, cohort="d2_base", composition="lfl"),
        social,
    )
    built.append(f"citations_social:{prev}")
    _warm_commit(conn)


def warm_default_reports() -> dict[str, Any]:
    """Build default executive + weekly-share + citations_summary payloads (LFL, d2_base)."""
    from aeo.citations import citations_summary
    from aeo.db import db_session
    from aeo.reports import build_executive_report, build_weekly_report

    built: list[str] = []
    cite_period = ""
    with db_session() as conn:
        for grain in ("week", "month"):
            report = build_executive_report(
                conn, grain=grain, cohort="d2_base", composition="lfl"
            )
            period = str(report.get("period") or "")
            key = cache_key(grain=grain, period=period, cohort="d2_base", composition="lfl")
            store_cached_report(conn, key, report)
            # Also store the empty-period key the API uses before resolution.
            store_cached_report(
                conn,
                cache_key(grain=grain, period=None, cohort="d2_base", composition="lfl"),
                report,
            )
            store_kpi_period_facts(conn, report)
            built.append(f"{grain}:{period}")
            _warm_commit(conn)

        # Full weekly share payload (executive + what_changed + gaps + competitor_kpis).
        weekly = build_weekly_report(conn, week=None, cohort="d2_base")
        share_period = str(weekly.get("period") or "")
        store_cached_report(
            conn,
            cache_key(
                grain="week_share",
                period=share_period,
                cohort="d2_base",
                composition="lfl",
            ),
            weekly,
        )
        store_cached_report(
            conn,
            cache_key(
                grain="week_share", period=None, cohort="d2_base", composition="lfl"
            ),
            weekly,
        )
        built.append(f"week_share:{share_period}")
        _warm_commit(conn)

        # Citations summary: default (all) + ownership variants used by the
        # Citas view selector (R2, Ronda 7 — key includes ownership).
        cite_period = ""
        for own_variant in ("all", "own", "competitor"):
            cite = citations_summary(conn, grain="week", period=None, ownership=own_variant)
            cite_period = str(cite.get("period") or "")
            grain_key = (
                "citations_summary"
                if own_variant == "all"
                else f"citations_summary|{own_variant}|"
            )
            for per_key in (cite_period or None, None):
                store_cached_report(
                    conn,
                    cache_key(
                        grain=grain_key,
                        period=per_key,
                        cohort="d2_base",
                        composition="lfl",
                    ),
                    cite,
                )
            built.append(f"citations_summary:{own_variant}:{cite_period}")
        _warm_commit(conn)

        from aeo.citations import aggregate_citations, prepare_citations_rows
        from aeo.competitors import get_competitor_kpis
        from aeo.source_types import cited_social
        from aeo.sov import get_global_kpis

        # KPIs Visibilidad (default closed week).
        kpis = get_global_kpis(conn, week=cite_period or None, cohort="d2_base")
        for per in (cite_period or None, None):
            store_cached_report(
                conn,
                cache_key(grain="kpis", period=per, cohort="d2_base", composition="lfl"),
                kpis,
            )
        built.append(f"kpis:{cite_period}")
        _warm_commit(conn)

        ckpis = get_competitor_kpis(conn, week=cite_period or None)
        for per in (cite_period or None, None):
            store_cached_report(
                conn,
                cache_key(
                    grain="competitor_kpis",
                    period=per,
                    cohort="d2_base",
                    composition="lfl",
                ),
                ckpis,
            )
        built.append(f"competitor_kpis:{cite_period}")
        _warm_commit(conn)

        from aeo.competitors import get_multi_competitor_series, refresh_competitor_cite_weekly

        try:
            refresh_competitor_cite_weekly(conn)
            _warm_commit(conn)
            built.append("competitor_cite_weekly")
        except Exception:
            logger.exception("competitor_cite_weekly warm failed")

        for weeks_n in (8, 12):
            series = get_multi_competitor_series(conn, weeks=weeks_n)
            store_cached_report(
                conn,
                cache_key(
                    grain=f"competitor_series|{weeks_n}|",
                    period=None,
                    cohort="d2_base",
                    composition="lfl",
                ),
                series,
            )
            built.append(f"competitor_series:{weeks_n}")
            _warm_commit(conn)

        # R2 (Ronda 7): full-list aggregates (single cache per group × ownership,
        # pages sliced server-side) + full filtered citation rows for the table.
        # Replaces the per-offset page warming (citations_agg|…|lim|off).
        for group in ("url", "domain"):
            for ownership in ("all", "own", "competitor", "earned"):
                full = aggregate_citations(
                    conn,
                    group=group,
                    grain="week",
                    period=cite_period or None,
                    ownership=ownership,  # type: ignore[arg-type]
                    limit=20000,
                    offset=0,
                )
                agg_key_grain = f"citations_agg_full|{group}|{ownership}|"
                for per in (cite_period or None, None):
                    store_cached_report(
                        conn,
                        cache_key(
                            grain=agg_key_grain,
                            period=per,
                            cohort="d2_base",
                            composition="lfl",
                        ),
                        full,
                    )
                built.append(f"{agg_key_grain}:{cite_period}")
                _warm_commit(conn)

        for ownership in ("all", "own", "competitor"):
            rows, meta = prepare_citations_rows(
                conn,
                grain="week",
                period=cite_period or None,
                ownership=ownership,  # type: ignore[arg-type]
                scan_limit=20000,
            )
            items_payload = {"rows": rows, **meta}
            items_key_grain = f"citations_items|{ownership}|||"
            for per in (cite_period or None, None):
                store_cached_report(
                    conn,
                    cache_key(
                        grain=items_key_grain,
                        period=per,
                        cohort="d2_base",
                        composition="lfl",
                    ),
                    items_payload,
                )
            built.append(f"{items_key_grain}:{cite_period}")
            _warm_commit(conn)

        social = cited_social(conn, grain="week", period=cite_period or None)
        for per in (cite_period or None, None):
            store_cached_report(
                conn,
                cache_key(
                    grain="citations_social",
                    period=per,
                    cohort="d2_base",
                    composition="lfl",
                ),
                social,
            )
        built.append(f"citations_social:{cite_period}")

        from aeo.canonical import latest_complete_week
        from aeo.clusters import clusters_overview

        cluster_period = latest_complete_week(conn) or cite_period or ""
        overview = {"items": clusters_overview(conn), "period": cluster_period}
        for per in (cluster_period or None, None):
            store_cached_report(
                conn,
                cache_key(
                    grain="clusters",
                    period=per,
                    cohort="d2_base",
                    composition="lfl",
                ),
                overview,
            )
        built.append(f"clusters:{cluster_period}")
        _warm_commit(conn)

    # Hoy digest uses the same gap function — must not stay stale after rival-filter changes.
    try:
        refresh_today_digest()
        built.append("today_digest")
    except Exception:
        logger.exception("Today digest warm failed")

    # Previous week after the default caches are committed, so a warm timeout
    # still leaves the closed week in place. W39 stays cold on purpose.
    if cite_period:
        try:
            with db_session() as conn:
                warm_prior_week_citations(conn, cite_period, built)
        except Exception:
            logger.exception("Prior-week citation warm failed")

    logger.info("Warmed executive cache: %s", ", ".join(built))
    return {"warmed": built}


def ensure_today_digest(conn: DbConnection) -> None:
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS today_digest (
          digest_key TEXT PRIMARY KEY,
          payload TEXT NOT NULL,
          built_at TEXT NOT NULL
        )
        """,
    )


def load_today_digest(conn: DbConnection) -> dict[str, Any] | None:
    ensure_today_digest(conn)
    row = fetch_one(
        conn,
        "SELECT payload FROM today_digest WHERE digest_key = ?",
        ("latest",),
    )
    if not row or not row.get("payload"):
        return None
    try:
        data = json.loads(row["payload"])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def store_today_digest(conn: DbConnection, payload: dict[str, Any]) -> None:
    ensure_today_digest(conn)
    execute(
        conn,
        """
        INSERT INTO today_digest (digest_key, payload, built_at)
        VALUES (?, ?, ?)
        ON CONFLICT(digest_key) DO UPDATE SET
          payload = excluded.payload,
          built_at = excluded.built_at
        """,
        ("latest", json.dumps(payload, default=str), utc_now()),
    )


def refresh_today_digest() -> dict[str, Any]:
    from aeo.db import db_session
    from aeo.reports import build_today_digest

    with db_session() as conn:
        payload = build_today_digest(conn)
        store_today_digest(conn, payload)
    return payload


def ensure_kpi_period_facts(conn: DbConnection) -> None:
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS kpi_period_facts (
          grain TEXT NOT NULL,
          period TEXT NOT NULL,
          cohort TEXT NOT NULL,
          metric TEXT NOT NULL,
          value DOUBLE PRECISION,
          n DOUBLE PRECISION,
          universe DOUBLE PRECISION,
          updated_at TEXT NOT NULL,
          PRIMARY KEY (grain, period, cohort, metric)
        )
        """,
    )


def store_kpi_period_facts(conn: DbConnection, report: dict[str, Any]) -> None:
    """Persist headline metrics so later reads do not rescan serp_aio / llm_responses."""
    ensure_kpi_period_facts(conn)
    grain = str(report.get("grain") or "")
    period = str(report.get("period") or "")
    cohort = str(report.get("cohort") or "d2_base")
    if not grain or not period:
        return
    totals = ((report.get("kpis") or {}).get("totals") or {}) if isinstance(report.get("kpis"), dict) else {}
    citations = report.get("compare", {}) if isinstance(report.get("compare"), dict) else {}
    cite = citations.get("citations") if isinstance(citations, dict) else None
    own_n = (cite or {}).get("own") if isinstance(cite, dict) else None
    universe = (cite or {}).get("universe") if isinstance(cite, dict) else None
    rows = {
        "share_of_voice": totals.get("share_of_voice"),
        "brand_visibility_rate": totals.get("brand_visibility_rate"),
        "mention_share_of_voice": totals.get("mention_share_of_voice"),
        "serp_citation_rate": totals.get("serp_citation_rate"),
        "aio_present_rate": totals.get("aio_present_rate"),
        "classic_sov": totals.get("classic_sov"),
        "llm_mention_rate": totals.get("llm_mention_rate"),
        "llm_citation_rate": totals.get("llm_citation_rate"),
        "gap_vs_rival_pp": totals.get("gap_vs_rival_pp"),
        "serp_prompts": totals.get("serp_prompts"),
        "llm_responses": totals.get("llm_responses"),
    }
    now = utc_now()
    for metric, value in rows.items():
        if not isinstance(value, (int, float)):
            continue
        execute(
            conn,
            """
            INSERT INTO kpi_period_facts (grain, period, cohort, metric, value, n, universe, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(grain, period, cohort, metric) DO UPDATE SET
              value = excluded.value,
              n = excluded.n,
              universe = excluded.universe,
              updated_at = excluded.updated_at
            """,
            (grain, period, cohort, metric, float(value), own_n, universe, now),
        )


def load_kpi_period_facts(
    conn: DbConnection, *, grain: str, period: str, cohort: str = "d2_base"
) -> dict[str, float]:
    ensure_kpi_period_facts(conn)
    from aeo.db import fetch_all

    rows = fetch_all(
        conn,
        """
        SELECT metric, value FROM kpi_period_facts
        WHERE grain = ? AND period = ? AND cohort = ?
        """,
        (grain, period, cohort),
    )
    out: dict[str, float] = {}
    for row in rows:
        if isinstance(row.get("value"), (int, float)):
            out[str(row["metric"])] = float(row["value"])
    return out


def refresh_derived_reports() -> None:
    """Overwrite Hoy + executive caches. Does not delete the previous payload first."""
    try:
        warm_default_reports()
    except Exception:
        logger.exception("Executive warm failed")
    try:
        refresh_today_digest()
    except Exception:
        logger.exception("Today digest refresh failed")
    try:
        from aeo.db import db_session
        from aeo.competitors import refresh_competitor_totals

        with db_session() as conn:
            refresh_competitor_totals(conn)
    except Exception:
        logger.exception("Competitor totals refresh failed")
