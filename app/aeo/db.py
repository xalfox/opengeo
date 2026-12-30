from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Union

from aeo.settings import get_settings
from aeo.sql_dialect import (
    adapt_sql,
    is_postgres,
    json_db_value,
    month_start_filter,
    parse_json_field,
    stale_run_cutoff_sql,
    upsert_hidden_sql,
)

logger = logging.getLogger(__name__)
SCHEMA_SQLITE = Path(__file__).resolve().parent.parent / "sql" / "schema.sql"
SCHEMA_POSTGRES = Path(__file__).resolve().parent.parent / "sql" / "schema.postgres.sql"

DbConnection = Union[sqlite3.Connection, Any]


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def redact_db_target(target: str) -> str:
    """Host and database name only. Never log a password."""
    text = (target or "").strip()
    if "://" not in text:
        return text
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(text)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    user = parts.username or ""
    auth = f"{user}:***@" if user or parts.password else ""
    return urlunsplit((parts.scheme, f"{auth}{host}{port}", parts.path, "", ""))


def get_connection() -> DbConnection:
    settings = get_settings()
    from aeo.dataset import effective_database_url, effective_db_path

    if settings.database_url:
        import psycopg
        from psycopg.rows import dict_row

        from aeo.dataset import ensure_demo_postgres_database

        ensure_demo_postgres_database()
        conn = psycopg.connect(effective_database_url(settings.database_url), row_factory=dict_row)
        return conn

    db_path = Path(effective_db_path(settings.db_path))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _register_sqlite_aeo_week(conn)
    return conn


def _register_sqlite_aeo_week(conn: sqlite3.Connection) -> None:
    """ISO week UDF so SQLite views match Postgres aeo_week / Python isocalendar."""
    from datetime import date as date_cls

    from aeo.schedule import iso_week_label

    def _aeo_week(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        if len(text) < 10:
            return None
        try:
            return iso_week_label(date_cls.fromisoformat(text[:10]))
        except ValueError:
            return None

    conn.create_function("aeo_week", 1, _aeo_week)

    def _aeo_month(value: Any) -> str | None:
        """Espejo sqlite de aeo_month de Postgres: to_char(d::date, 'YYYY-MM')."""
        text = str(value or "")
        return text[:7] if len(text) >= 7 else None

    conn.create_function("aeo_month", 1, _aeo_month)

    def _map_citation_domain(raw_domain: Any, raw_url: Any) -> str | None:
        from aeo.domain_roles import map_citation_domain

        return map_citation_domain(raw_domain, raw_url)

    conn.create_function("aeo_map_citation_domain", 2, _map_citation_domain)


def _execute(conn: DbConnection, query: str, params: tuple[Any, ...] = ()) -> Any:
    sql = adapt_sql(query)
    if is_postgres():
        return conn.execute(sql, params)
    return conn.execute(sql, params)


def _executescript(conn: DbConnection, script: str) -> None:
    if is_postgres():
        import os
        import subprocess
        import tempfile

        from aeo.dataset import effective_database_url, ensure_demo_postgres_database

        ensure_demo_postgres_database()
        url = effective_database_url(get_settings().database_url)
        with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False, encoding="utf-8") as handle:
            handle.write(script)
            path = handle.name
        try:
            subprocess.run(
                ["psql", url, "-v", "ON_ERROR_STOP=1", "-f", path],
                check=True,
            )
        except FileNotFoundError:
            # Test hosts may not ship the psql client. Apply the same script
            # through the open connection instead of skipping schema setup.
            conn.execute(script)
        finally:
            os.unlink(path)
    else:
        conn.executescript(script)


@contextmanager
def db_session() -> Iterator[DbConnection]:
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    schema_path = SCHEMA_POSTGRES if is_postgres() else SCHEMA_SQLITE
    schema = schema_path.read_text(encoding="utf-8")
    if is_postgres():
        from aeo.disambiguation import owned_domain

        # The SQL function ships with the placeholder owned domain.
        own = owned_domain().replace("'", "''")
        if own and own != "acme.example":
            schema = schema.replace("acme.example", own)
    with db_session() as conn:
        _executescript(conn, schema)
    from aeo.dataset import effective_database_url, effective_db_path

    settings = get_settings()
    target = effective_database_url(settings.database_url) or effective_db_path(settings.db_path)
    logger.info("Database initialized at %s", redact_db_target(target))


_RUN_EXTRA_COLUMNS: tuple[tuple[str, str], ...] = (
    ("n_serp_planned", "INTEGER"),
    ("n_llm_planned", "INTEGER"),
    ("scope", "TEXT"),
    ("scope_cluster", "TEXT"),
    ("last_progress_at", "TEXT"),
    ("error_summary", "TEXT"),
    ("planned_prompt_ids", "TEXT"),
    ("source_run_id", "TEXT"),
    ("api_error_count", "INTEGER"),
    ("cancel_requested_at", "TEXT"),
    ("cadence", "TEXT"),
    ("status_reason", "TEXT"),
    ("cost_estimated_usd_original", "REAL"),
    ("cost_actual_usd_original", "REAL"),
    ("actor", "TEXT"),
    ("origin", "TEXT"),
    ("data_class", "TEXT"),
)


def _ensure_run_prompt_errors_table(conn: DbConnection) -> None:
    if is_postgres():
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS run_prompt_errors (
              id BIGSERIAL PRIMARY KEY,
              run_id TEXT NOT NULL,
              prompt_id TEXT NOT NULL,
              phase TEXT NOT NULL,
              engine TEXT,
              error_type TEXT,
              dfs_status_code INTEGER,
              message TEXT,
              created_at TEXT
            )
            """
        )
        conn.execute(
            "ALTER TABLE run_prompt_errors ADD COLUMN IF NOT EXISTS dfs_status_code INTEGER"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_run_prompt_errors_run ON run_prompt_errors(run_id)"
        )
        return
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS run_prompt_errors (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          run_id TEXT NOT NULL,
          prompt_id TEXT NOT NULL,
          phase TEXT NOT NULL,
          engine TEXT,
          error_type TEXT,
          dfs_status_code INTEGER,
          message TEXT,
          created_at TEXT
        )
        """
    )
    cols = {row[1] for row in conn.execute("PRAGMA table_info(run_prompt_errors)").fetchall()}
    if cols and "dfs_status_code" not in cols:
        conn.execute("ALTER TABLE run_prompt_errors ADD COLUMN dfs_status_code INTEGER")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_run_prompt_errors_run ON run_prompt_errors(run_id)"
    )


def _ensure_trace_tables(conn: DbConnection) -> None:
    if is_postgres():
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS run_events (
              id BIGSERIAL PRIMARY KEY,
              run_id TEXT NOT NULL,
              at TEXT NOT NULL,
              event TEXT NOT NULL,
              detail JSONB
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_run_events_run ON run_events(run_id, at)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_log (
              id BIGSERIAL PRIMARY KEY,
              at TEXT NOT NULL,
              actor TEXT,
              action TEXT NOT NULL,
              detail JSONB
            )
            """
        )
        return
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS run_events (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          run_id TEXT NOT NULL,
          at TEXT NOT NULL,
          event TEXT NOT NULL,
          detail TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_run_events_run ON run_events(run_id, at)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_log (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          at TEXT NOT NULL,
          actor TEXT,
          action TEXT NOT NULL,
          detail TEXT
        )
        """
    )


def insert_run_event(
    conn: DbConnection,
    run_id: str,
    event: str,
    detail: dict[str, Any] | None = None,
    *,
    source_run_id: str | None = None,
) -> None:
    payload = dict(detail or {})
    if source_run_id and "source_run_id" not in payload:
        payload["source_run_id"] = source_run_id
    _execute(
        conn,
        """
        INSERT INTO run_events (run_id, at, event, detail)
        VALUES (?, ?, ?, ?)
        """,
        (run_id, utc_now(), event, json_db_value(payload)),
    )
    logger.info(
        "run_event run_id=%s source_run_id=%s event=%s",
        run_id,
        payload.get("source_run_id") or "",
        event,
    )


def list_run_events(
    conn: DbConnection,
    run_id: str,
    *,
    limit: int = 200,
) -> list[dict[str, Any]]:
    rows = fetch_all(
        conn,
        """
        SELECT id, run_id, at, event, detail
        FROM run_events
        WHERE run_id = ?
        ORDER BY at DESC, id DESC
        LIMIT ?
        """,
        (run_id, limit),
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["detail"] = parse_json_field(item.get("detail")) or {}
        out.append(item)
    return out


def insert_audit_log(
    conn: DbConnection,
    *,
    action: str,
    actor: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    _execute(
        conn,
        """
        INSERT INTO audit_log (at, actor, action, detail)
        VALUES (?, ?, ?, ?)
        """,
        (utc_now(), actor, action, json_db_value(detail or {})),
    )
    logger.info("audit action=%s actor=%s", action, actor or "")


def _ensure_runs_extra_columns(conn: DbConnection) -> None:
    if is_postgres():
        for col, ddl in _RUN_EXTRA_COLUMNS:
            pg_ddl = "JSONB" if col == "planned_prompt_ids" else ddl
            conn.execute(f"ALTER TABLE runs ADD COLUMN IF NOT EXISTS {col} {pg_ddl}")
        return

    run_cols = {row[1] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
    if not run_cols:
        return
    if "mode" not in run_cols:
        conn.execute("ALTER TABLE runs ADD COLUMN mode TEXT")
        logger.info("Added runs.mode column")
        run_cols.add("mode")
    for col, ddl in _RUN_EXTRA_COLUMNS:
        if col not in run_cols:
            conn.execute(f"ALTER TABLE runs ADD COLUMN {col} {ddl}")
            logger.info("Added runs.%s column", col)


def _derive_cadence(run_id: str) -> str:
    """Cadencia por defecto derivada del run_id (monthly-*, YYYY-Www, resto manual)."""
    rid = (run_id or "").strip()
    if rid.startswith("monthly-"):
        return "monthly"
    core = rid[4:] if rid.startswith("llm-") else rid
    if core.endswith("-smoke"):
        core = core[:-6]
    if (
        len(core) == 8
        and core[4] == "-"
        and core[5] == "W"
        and core[:4].isdigit()
        and core[6:].isdigit()
    ):
        return "weekly"
    return "manual"


def _backfill_runs_cadence(conn: DbConnection) -> None:
    """Rellena runs.cadence para filas existentes (idempotente, sqlite+PG)."""
    for stmt in (
        "UPDATE runs SET cadence = 'monthly' "
        "WHERE run_id LIKE 'monthly-%' AND COALESCE(cadence, '') = ''",
        "UPDATE runs SET cadence = 'weekly' "
        "WHERE (run_id LIKE '____-W__' OR run_id LIKE '____-W__-smoke' "
        "OR run_id LIKE 'llm-____-W__' OR run_id LIKE 'llm-____-W__-smoke') "
        "AND COALESCE(cadence, '') = ''",
        "UPDATE runs SET cadence = 'manual' WHERE COALESCE(cadence, '') = ''",
    ):
        conn.execute(stmt)


def _ensure_prompt_ops_columns(conn: DbConnection) -> None:
    cols = (
        ("icp", "TEXT"),
        ("business_weight", "REAL"),
        ("cohort", "TEXT"),
        ("country", "TEXT"),
    )
    if is_postgres():
        for col, ddl in cols:
            conn.execute(f"ALTER TABLE prompts ADD COLUMN IF NOT EXISTS {col} {ddl}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_prompts_cohort_status ON prompts(cohort, status)"
        )
        return
    prompt_cols = {row[1] for row in conn.execute("PRAGMA table_info(prompts)").fetchall()}
    if not prompt_cols:
        return
    for col, ddl in cols:
        if col not in prompt_cols:
            conn.execute(f"ALTER TABLE prompts ADD COLUMN {col} {ddl}")
            logger.info("Added prompts.%s column", col)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_prompts_cohort_status ON prompts(cohort, status)"
    )


_RESULT_COHORT_COLUMNS = (
    ("cohort", "TEXT"),
    ("country", "TEXT"),
    ("geo_applied", "INTEGER"),
)

_COHORT_MIGRATION_VERSION = "002_cohort_r1"


def _ensure_result_cohort_columns(conn: DbConnection) -> None:
    tables = ("serp_aio", "llm_responses", "serp_organic")
    if is_postgres():
        for table in tables:
            for col, ddl in _RESULT_COHORT_COLUMNS:
                pg_ddl = "SMALLINT" if col == "geo_applied" else ddl
                conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {pg_ddl}")
        return
    for table in tables:
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if not cols:
            continue
        for col, ddl in _RESULT_COHORT_COLUMNS:
            if col not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
                logger.info("Added %s.%s column", table, col)


def _cohort_migration_applied(conn: DbConnection) -> bool:
    if is_postgres():
        row = fetch_one(
            conn,
            "SELECT 1 AS ok FROM schema_migrations WHERE version = ?",
            (_COHORT_MIGRATION_VERSION,),
        )
        return bool(row)
    # SQLite: track in system_config
    row = fetch_one(
        conn,
        "SELECT value FROM system_config WHERE key = ?",
        (_COHORT_MIGRATION_VERSION,),
    )
    return bool(row and row.get("value") == "1")


def _mark_cohort_migration_applied(conn: DbConnection) -> None:
    if is_postgres():
        _execute(
            conn,
            "INSERT INTO schema_migrations (version) VALUES (?) ON CONFLICT (version) DO NOTHING",
            (_COHORT_MIGRATION_VERSION,),
        )
        return
    _execute(
        conn,
        """
        INSERT INTO system_config (key, value, updated_at) VALUES (?, '1', ?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
        """,
        (_COHORT_MIGRATION_VERSION, utc_now()),
    )


def ensure_cohort_schema_and_remediate(conn: DbConnection) -> None:
    """Add cohort/country/geo_applied columns; R1 remediate post-freeze prompts once.

    R1: prompts created after D2 freeze cutoff → cohort=q4_geo + archived if active.
    Freeze set → cohort=d2_base. Backfill result rows from prompts. Does not touch created_at.
    """
    from aeo.cohort import (
        COHORT_D2_BASE,
        COHORT_Q4_GEO,
        D2_FREEZE_CREATED_AT_CUTOFF,
    )

    _ensure_prompt_ops_columns(conn)
    _ensure_result_cohort_columns(conn)

    # Always keep NULLs filled for freeze-set defaults (idempotent, safe).
    _execute(
        conn,
        f"""
        UPDATE prompts
        SET cohort = '{COHORT_D2_BASE}'
        WHERE cohort IS NULL
          AND (created_at IS NULL OR SUBSTR(created_at, 1, 10) <= ?)
        """,
        (D2_FREEZE_CREATED_AT_CUTOFF,),
    )

    if _cohort_migration_applied(conn):
        return

    # Tag + archive post-freeze actives (veredicto B / R1).
    _execute(
        conn,
        f"""
        UPDATE prompts
        SET cohort = '{COHORT_Q4_GEO}',
            status = CASE WHEN status = 'active' THEN 'archived' ELSE status END,
            updated_at = COALESCE(updated_at, created_at)
        WHERE created_at IS NOT NULL
          AND SUBSTR(created_at, 1, 10) > ?
        """,
        (D2_FREEZE_CREATED_AT_CUTOFF,),
    )
    _execute(
        conn,
        f"""
        UPDATE prompts
        SET cohort = '{COHORT_D2_BASE}'
        WHERE cohort IS NULL
           OR (created_at IS NULL OR SUBSTR(created_at, 1, 10) <= ?)
        """,
        (D2_FREEZE_CREATED_AT_CUTOFF,),
    )

    for table in ("serp_aio", "llm_responses", "serp_organic"):
        if is_postgres():
            _execute(
                conn,
                f"""
                UPDATE {table} AS t
                SET cohort = p.cohort,
                    country = p.country
                FROM prompts p
                WHERE t.prompt_id = p.prompt_id
                  AND (t.cohort IS NULL OR t.cohort = '')
                """,
            )
        else:
            _execute(
                conn,
                f"""
                UPDATE {table}
                SET cohort = (
                      SELECT p.cohort FROM prompts p WHERE p.prompt_id = {table}.prompt_id
                    ),
                    country = (
                      SELECT p.country FROM prompts p WHERE p.prompt_id = {table}.prompt_id
                    )
                WHERE cohort IS NULL OR cohort = ''
                """,
            )
        _execute(
            conn,
            f"""
            UPDATE {table}
            SET cohort = '{COHORT_D2_BASE}'
            WHERE cohort IS NULL OR cohort = ''
            """,
        )

    _mark_cohort_migration_applied(conn)
    logger.info("Applied cohort migration %s (R1 remediación)", _COHORT_MIGRATION_VERSION)


def _ensure_competitor_type_column(conn: DbConnection) -> None:
    if is_postgres():
        conn.execute("ALTER TABLE competitors ADD COLUMN IF NOT EXISTS competitor_type TEXT")
        return
    cols = {row[1] for row in conn.execute("PRAGMA table_info(competitors)").fetchall()}
    if cols and "competitor_type" not in cols:
        conn.execute("ALTER TABLE competitors ADD COLUMN competitor_type TEXT")
        logger.info("Added competitors.competitor_type column")


def _ensure_serp_aio_content_status(conn: DbConnection) -> None:
    """Additive column: ok | async_pending | empty — async_pending is not a known citation."""
    if is_postgres():
        conn.execute("ALTER TABLE serp_aio ADD COLUMN IF NOT EXISTS aio_content_status TEXT")
        return
    cols = {row[1] for row in conn.execute("PRAGMA table_info(serp_aio)").fetchall()}
    if cols and "aio_content_status" not in cols:
        conn.execute("ALTER TABLE serp_aio ADD COLUMN aio_content_status TEXT")
        logger.info("Added serp_aio.aio_content_status column")

_RESEARCH_JOB_COLUMNS = (
    ("status", "TEXT"),
    ("job_kind", "TEXT"),
    ("started_at", "TEXT"),
    ("finished_at", "TEXT"),
    ("last_progress_at", "TEXT"),
    ("cancel_requested_at", "TEXT"),
    ("phase", "TEXT"),
    ("n_planned", "INTEGER"),
    ("n_done", "INTEGER"),
    ("error_summary", "TEXT"),
    ("request_json", "TEXT"),
    ("research_raw_json", "TEXT"),
)


def _ensure_research_job_columns(conn: DbConnection) -> None:
    if is_postgres():
        for col, ddl in _RESEARCH_JOB_COLUMNS:
            pg_ddl = "JSONB" if col in {"request_json", "research_raw_json"} else ddl
            conn.execute(f"ALTER TABLE research_sessions ADD COLUMN IF NOT EXISTS {col} {pg_ddl}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_research_sessions_status "
            "ON research_sessions(status, last_progress_at)"
        )
        return
    cols = {row[1] for row in conn.execute("PRAGMA table_info(research_sessions)").fetchall()}
    if not cols:
        return
    for col, ddl in _RESEARCH_JOB_COLUMNS:
        if col not in cols:
            conn.execute(f"ALTER TABLE research_sessions ADD COLUMN {col} {ddl}")
            logger.info("Added research_sessions.%s column", col)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_research_sessions_status "
        "ON research_sessions(status, last_progress_at)"
    )


_COST_REPAIR_BEFORE = "2026-08-01"


def repair_inflated_run_costs(conn: DbConnection) -> dict[str, Any]:
    """Clear pre-August cost_actual values that stored the DataForSEO balance.

    July SERP rows show ~340 $ with a sane cost_estimated (~0.43 $) and the
    figure falls a little each day: that is the account balance, not the
    delta. The old number is kept in cost_actual_usd_original and the column
    is cleared so the ledger uses the estimate. August onward is left as stored.
    Idempotent.
    """
    from aeo.settings import get_settings

    settings = get_settings()
    serp_unit = float(settings.serp_unit_cost)
    llm_unit = float(settings.llm_response_unit)
    rows = fetch_all(
        conn,
        """
        SELECT run_id, started_at, n_serp_calls, n_llm_calls, n_serp_planned,
               cost_estimated_usd, cost_actual_usd
        FROM runs
        WHERE cost_actual_usd IS NOT NULL
          AND cost_actual_usd_original IS NULL
          AND COALESCE(started_at, '') < ?
        """,
        (_COST_REPAIR_BEFORE,),
    )
    changes: list[dict[str, Any]] = []
    for row in rows:
        actual = float(row.get("cost_actual_usd") or 0)
        serp_n = int(row.get("n_serp_calls") or 0)
        if serp_n == 0:
            serp_n = int(row.get("n_serp_planned") or 0)
        llm_n = int(row.get("n_llm_calls") or 0)
        expected = serp_n * serp_unit + llm_n * llm_unit
        anchor = float(row.get("cost_estimated_usd") or 0) or expected
        if actual <= max(20.0, anchor * 8, expected * 8):
            continue
        _execute(
            conn,
            """
            UPDATE runs
            SET cost_actual_usd_original = ?, cost_actual_usd = NULL
            WHERE run_id = ? AND cost_actual_usd_original IS NULL
            """,
            (actual, row["run_id"]),
        )
        changes.append(
            {
                "run_id": row["run_id"],
                "before_actual": actual,
                "estimate_kept": float(row.get("cost_estimated_usd") or 0),
                "started_at": row.get("started_at"),
            }
        )
    if changes:
        insert_audit_log(
            conn,
            action="runs.repair_inflated_cost",
            actor="migrate",
            detail={"updated": len(changes), "changes": changes[:50]},
        )
        logger.info("Rewrote %d inflated run cost estimates from before %s", len(changes), _COST_REPAIR_BEFORE)
    return {"updated": len(changes), "changes": changes}


def repair_llm_pair_counters(conn: DbConnection) -> int:
    """Rewrite runs whose LLM counter counts retries above unique prompt×engine pairs."""
    from aeo.sov import get_run_coverage

    rows = fetch_all(
        conn,
        """
        SELECT run_id FROM runs
        WHERE COALESCE(n_llm_planned, 0) > 0
          AND COALESCE(n_llm_calls, 0) > COALESCE(n_llm_planned, 0)
        """,
    )
    updated = 0
    for row in rows:
        cov = get_run_coverage(conn, row["run_id"])
        llm = (cov or {}).get("llm_coverage") or {}
        done = int(llm.get("done") or 0)
        planned = int(llm.get("planned") or 0)
        if planned <= 0:
            continue
        execute(
            conn,
            "UPDATE runs SET n_llm_calls = ?, n_llm_planned = ? WHERE run_id = ?",
            (done, planned, row["run_id"]),
        )
        updated += 1
    return updated


def _ensure_snapshot_indexes(conn: DbConnection) -> None:
    execute(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_serp_aio_snapshot ON serp_aio(snapshot_date)",
    )
    execute(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_llm_snapshot ON llm_responses(snapshot_date)",
    )


def _column_names(conn: DbConnection, table: str) -> set[str]:
    if is_postgres():
        rows = fetch_all(
            conn,
            """
            SELECT column_name AS name
            FROM information_schema.columns
            WHERE table_name = ?
            """,
            (table,),
        )
        return {str(row["name"]) for row in rows}
    try:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    except Exception:
        return set()


def migrate_db() -> None:
    """Apply additive migrations. Safe to re-run."""
    from aeo.dataset import assert_dataset_isolation, ensure_demo_postgres_database

    ensure_demo_postgres_database()
    if is_postgres():
        # Fresh DBs have no tables yet: apply base schema before additive ALTERs.
        # (CREATE TABLE IF NOT EXISTS is a no-op on existing DBs; column ensures below
        # still add anything init_db's CREATE missed.)
        init_db()
        with db_session() as conn:
            from aeo.clusters import ensure_clusters_migrated

            ensure_clusters_migrated(conn)
            _ensure_runs_extra_columns(conn)
            _backfill_runs_cadence(conn)
            _ensure_run_prompt_errors_table(conn)
            _ensure_trace_tables(conn)
            repair_inflated_run_costs(conn)
            _ensure_prompt_ops_columns(conn)
            ensure_cohort_schema_and_remediate(conn)
            _ensure_competitor_type_column(conn)
            _ensure_serp_aio_content_status(conn)
            _ensure_research_job_columns(conn)
            from aeo.opportunities import ensure_opportunities_table
            from aeo.insights import ensure_run_insights_table
            from aeo.auth_users import ensure_auth_tables

            ensure_opportunities_table(conn)
            ensure_run_insights_table(conn)
            ensure_auth_tables(conn)
            from aeo.domain_roles import ensure_domain_roles, ensure_prompt_events
            from aeo.sentiment import ensure_sentiment_table_dialect
            from aeo.geo_audit import ensure_geo_audits
            from aeo.report_cache import ensure_report_cache

            ensure_domain_roles(conn)
            ensure_prompt_events(conn)
            ensure_sentiment_table_dialect(conn)
            ensure_geo_audits(conn)
            ensure_report_cache(conn)
            from aeo.brand_citations import ensure_brand_citation_tables
            from aeo.markets import ensure_market_schema

            ensure_brand_citation_tables(conn)
            ensure_market_schema(conn)
            _ensure_runs_extra_columns(conn)
            _ensure_snapshot_indexes(conn)
            repair_llm_pair_counters(conn)
            assert_dataset_isolation(conn)
            try:
                from aeo.annotations import note_auto

                note_auto(conn, kind="deploy", note="Despliegue de la aplicación")
            except Exception:
                logger.exception("deploy annotation failed")
        from aeo.auth_users import bootstrap_admin_if_needed

        logger.info("Migration complete (postgres)")
        bootstrap_admin_if_needed()
        from aeo.demo_seed import seed_demo_if_needed
        from aeo.install_token import announce_install_token, issue_install_token_if_needed

        seed_demo_if_needed()
        token = issue_install_token_if_needed()
        if token:
            announce_install_token(token)
        return

    # Fresh SQLite DBs have no tables yet: apply the base schema before market DDL/indexes.
    init_db()

    with db_session() as conn:
        from aeo.markets import ensure_market_schema

        ensure_market_schema(conn)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
        if cols and "mode" not in cols:
            conn.execute("ALTER TABLE runs ADD COLUMN mode TEXT")
            logger.info("Added runs.mode column")

        prompt_cols = {row[1] for row in conn.execute("PRAGMA table_info(prompts)").fetchall()}
        if prompt_cols:
            for col, ddl in (
                ("google_search_volume", "INTEGER"),
                ("source_keyword", "TEXT"),
                ("research_session_id", "TEXT"),
                ("intent", "TEXT"),
                ("icp", "TEXT"),
                ("business_weight", "REAL"),
                ("cohort", "TEXT"),
                ("country", "TEXT"),
            ):
                if col not in prompt_cols:
                    conn.execute(f"ALTER TABLE prompts ADD COLUMN {col} {ddl}")
                    logger.info("Added prompts.%s column", col)

        _ensure_serp_aio_content_status(conn)
        _ensure_result_cohort_columns(conn)

    with db_session() as conn:
        from aeo.clusters import ensure_clusters_migrated

        ensure_clusters_migrated(conn)
        prompt_cols = {row[1] for row in conn.execute("PRAGMA table_info(prompts)").fetchall()}
        if prompt_cols and "research_session_id" in prompt_cols:
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_prompts_research_session ON prompts(research_session_id)"
            )

        _ensure_runs_extra_columns(conn)
        _backfill_runs_cadence(conn)
        _ensure_run_prompt_errors_table(conn)
        _ensure_trace_tables(conn)
        repair_inflated_run_costs(conn)
        _ensure_prompt_ops_columns(conn)
        ensure_cohort_schema_and_remediate(conn)
        _ensure_competitor_type_column(conn)
        _ensure_serp_aio_content_status(conn)
        _ensure_research_job_columns(conn)
        from aeo.opportunities import ensure_opportunities_table
        from aeo.insights import ensure_run_insights_table

        ensure_opportunities_table(conn)
        ensure_run_insights_table(conn)
        from aeo.auth_users import ensure_auth_tables, bootstrap_admin_if_needed

        ensure_auth_tables(conn)
        from aeo.domain_roles import ensure_domain_roles, ensure_prompt_events
        from aeo.sentiment import ensure_sentiment_table_dialect
        from aeo.geo_audit import ensure_geo_audits
        from aeo.report_cache import ensure_report_cache

        ensure_domain_roles(conn)
        ensure_prompt_events(conn)
        ensure_sentiment_table_dialect(conn)
        ensure_geo_audits(conn)
        ensure_report_cache(conn)
        from aeo.brand_citations import ensure_brand_citation_tables
        from aeo.markets import ensure_market_schema

        ensure_brand_citation_tables(conn)
        ensure_market_schema(conn)
        _ensure_snapshot_indexes(conn)
        repair_llm_pair_counters(conn)
        from aeo.dataset import assert_dataset_isolation

        assert_dataset_isolation(conn)
        try:
            from aeo.annotations import note_auto

            note_auto(conn, kind="deploy", note="Despliegue de la aplicación")
        except Exception:
            logger.exception("deploy annotation failed")

    logger.info("Migration complete at %s", get_settings().db_path)
    bootstrap_admin_if_needed()
    from aeo.demo_seed import seed_demo_if_needed
    from aeo.install_token import announce_install_token, issue_install_token_if_needed

    seed_demo_if_needed()
    token = issue_install_token_if_needed()
    if token:
        announce_install_token(token)


def execute(conn: DbConnection, query: str, params: tuple[Any, ...] = ()) -> Any:
    return _execute(conn, query, params)


def fetch_all(conn: DbConnection, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    rows = _execute(conn, query, params).fetchall()
    return [dict(r) for r in rows]


def fetch_one(conn: DbConnection, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    row = _execute(conn, query, params).fetchone()
    return dict(row) if row else None


def upsert_prompt(
    conn: DbConnection,
    *,
    prompt_id: str,
    cluster: str | None,
    text: str,
    ptype: str,
    status: str = "active",
    source: str | None = "manual",
    ai_search_volume: int | None = None,
    google_search_volume: int | None = None,
    source_keyword: str | None = None,
    research_session_id: str | None = None,
    intent: str | None = None,
    cohort: str | None = None,
    country: str | None = None,
    market_id: str | None = None,
    origin_prompt_id: str | None = None,
) -> None:
    from aeo.clusters import normalize_cluster_id
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort, normalize_country
    from aeo.markets import BASE_MARKET_ID, current_market

    cluster_value = normalize_cluster_id(cluster)
    cohort_value = normalize_cohort(cohort) if cohort is not None else DEFAULT_COHORT
    country_value = normalize_country(country) if country else None
    market_value = (market_id or current_market() or BASE_MARKET_ID).strip().lower()
    if market_value != BASE_MARKET_ID and not country_value:
        row = fetch_one(conn, "SELECT country_iso FROM markets WHERE market_id = ?", (market_value,))
        if row and row.get("country_iso"):
            country_value = normalize_country(str(row["country_iso"]))
    now = utc_now()
    _execute(
        conn,
        """
        INSERT INTO prompts (
          prompt_id, cluster, text, type, status, source,
          ai_search_volume, google_search_volume, source_keyword,
          research_session_id, intent, cohort, country, market_id, origin_prompt_id,
          created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(prompt_id) DO UPDATE SET
          cluster=excluded.cluster,
          text=excluded.text,
          type=excluded.type,
          status=CASE
            WHEN prompts.status = 'active' THEN prompts.status
            ELSE excluded.status
          END,
          source=COALESCE(excluded.source, prompts.source),
          ai_search_volume=COALESCE(excluded.ai_search_volume, prompts.ai_search_volume),
          google_search_volume=COALESCE(excluded.google_search_volume, prompts.google_search_volume),
          source_keyword=COALESCE(excluded.source_keyword, prompts.source_keyword),
          research_session_id=COALESCE(excluded.research_session_id, prompts.research_session_id),
          intent=COALESCE(excluded.intent, prompts.intent),
          cohort=COALESCE(excluded.cohort, prompts.cohort),
          country=COALESCE(excluded.country, prompts.country),
          origin_prompt_id=COALESCE(prompts.origin_prompt_id, excluded.origin_prompt_id),
          updated_at=excluded.updated_at
        """,
        (
            prompt_id,
            cluster_value,
            text,
            ptype,
            status,
            source,
            ai_search_volume,
            google_search_volume,
            source_keyword,
            research_session_id,
            intent,
            cohort_value,
            country_value,
            market_value,
            origin_prompt_id,
            now,
            now,
        ),
    )


def save_research_session(
    conn: DbConnection,
    *,
    session_id: str,
    seed_keyword: str,
    cluster: str,
    strategy: str,
    candidates: list[dict[str, Any]],
    cost_usd: float,
    location_code: int,
    language_code: str,
    landscape: dict[str, Any] | None = None,
    prompt_suggestions: list[dict[str, Any]] | None = None,
    source_counts: dict[str, int] | None = None,
    status: str | None = None,
) -> None:
    from aeo.markets import current_market

    now = utc_now()
    market_id = current_market()
    if landscape is not None or prompt_suggestions is not None or source_counts is not None:
        payload: dict[str, Any] | list[dict[str, Any]] = {
            "_v": 2,
            "keywords": candidates,
            "landscape": landscape or {},
            "prompts": prompt_suggestions or [],
            "source_counts": source_counts or {},
        }
    else:
        payload = candidates
    if status is not None:
        _execute(
            conn,
            """
            INSERT INTO research_sessions (
              session_id, seed_keyword, cluster, strategy, candidates_json,
              cost_usd, location_code, language_code, status, created_at, updated_at,
              market_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
              candidates_json=excluded.candidates_json,
              cost_usd=excluded.cost_usd,
              status=excluded.status,
              updated_at=excluded.updated_at
            """,
            (
                session_id,
                seed_keyword,
                cluster,
                strategy,
                json_db_value(payload),
                cost_usd,
                location_code,
                language_code,
                status,
                now,
                now,
                market_id,
            ),
        )
        return
    _execute(
        conn,
        """
        INSERT INTO research_sessions (
          session_id, seed_keyword, cluster, strategy, candidates_json,
          cost_usd, location_code, language_code, created_at, updated_at,
          market_id
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
          candidates_json=excluded.candidates_json,
          cost_usd=excluded.cost_usd,
          updated_at=excluded.updated_at
        """,
        (
            session_id,
            seed_keyword,
            cluster,
            strategy,
            json_db_value(payload),
            cost_usd,
            location_code,
            language_code,
            now,
            now,
            market_id,
        ),
    )


def insert_research_job(
    conn: DbConnection,
    *,
    session_id: str,
    seed_keyword: str,
    cluster: str,
    strategy: str = "focused",
    job_kind: str = "discover",
    n_planned: int = 1,
    request: dict[str, Any] | None = None,
    location_code: int | None = None,
    language_code: str | None = None,
) -> None:
    from aeo.markets import current_market

    now = utc_now()
    market_id = current_market()
    empty_payload = json_db_value({"_v": 2, "keywords": [], "landscape": {}, "prompts": [], "source_counts": {}})
    _execute(
        conn,
        """
        INSERT INTO research_sessions (
          session_id, seed_keyword, cluster, strategy, candidates_json,
          cost_usd, location_code, language_code,
          status, job_kind, started_at, finished_at, last_progress_at,
          cancel_requested_at, phase, n_planned, n_done, error_summary, request_json,
          created_at, updated_at, market_id
        )
        VALUES (?, ?, ?, ?, ?, 0, ?, ?, 'running', ?, ?, NULL, ?, NULL, 'starting', ?, 0, NULL, ?, ?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
          seed_keyword=excluded.seed_keyword,
          cluster=excluded.cluster,
          strategy=excluded.strategy,
          status='running',
          job_kind=excluded.job_kind,
          started_at=excluded.started_at,
          finished_at=NULL,
          last_progress_at=excluded.last_progress_at,
          cancel_requested_at=NULL,
          phase='starting',
          n_planned=excluded.n_planned,
          n_done=0,
          error_summary=NULL,
          request_json=excluded.request_json,
          updated_at=excluded.updated_at
        """,
        (
            session_id,
            seed_keyword,
            cluster,
            strategy,
            empty_payload,
            location_code,
            language_code,
            job_kind,
            now,
            now,
            n_planned,
            json_db_value(request or {}),
            now,
            now,
            market_id,
        ),
    )


def mark_research_job_running(
    conn: DbConnection,
    session_id: str,
    *,
    job_kind: str,
    n_planned: int,
    request: dict[str, Any] | None = None,
) -> None:
    """Flip an existing session to running without wiping preview payload."""
    now = utc_now()
    _execute(
        conn,
        """
        UPDATE research_sessions
        SET status = 'running',
            job_kind = ?,
            started_at = ?,
            finished_at = NULL,
            last_progress_at = ?,
            cancel_requested_at = NULL,
            phase = 'starting',
            n_planned = ?,
            n_done = 0,
            error_summary = NULL,
            request_json = ?,
            updated_at = ?
        WHERE session_id = ?
        """,
        (
            job_kind,
            now,
            now,
            n_planned,
            json_db_value(request or {}),
            now,
            session_id,
        ),
    )


def update_research_progress(
    conn: DbConnection,
    session_id: str,
    *,
    phase: str | None = None,
    n_done: int | None = None,
    n_planned: int | None = None,
) -> None:
    sets = ["last_progress_at = ?", "updated_at = ?"]
    params: list[Any] = [utc_now(), utc_now()]
    if phase is not None:
        sets.append("phase = ?")
        params.append(phase)
    if n_done is not None:
        sets.append("n_done = ?")
        params.append(n_done)
    if n_planned is not None:
        sets.append("n_planned = ?")
        params.append(n_planned)
    params.append(session_id)
    _execute(
        conn,
        f"UPDATE research_sessions SET {', '.join(sets)} WHERE session_id = ?",
        tuple(params),
    )


def request_research_cancel(conn: DbConnection, session_id: str) -> bool:
    row = fetch_one(
        conn,
        "SELECT status FROM research_sessions WHERE session_id = ?",
        (session_id,),
    )
    if not row or row.get("status") != "running":
        return False
    _execute(
        conn,
        """
        UPDATE research_sessions
        SET cancel_requested_at = ?, updated_at = ?
        WHERE session_id = ? AND status = 'running'
        """,
        (utc_now(), utc_now(), session_id),
    )
    return True


def is_research_cancel_requested(conn: DbConnection, session_id: str) -> bool:
    row = fetch_one(
        conn,
        "SELECT cancel_requested_at FROM research_sessions WHERE session_id = ?",
        (session_id,),
    )
    return bool(row and row.get("cancel_requested_at"))


def finish_research_session(
    conn: DbConnection,
    session_id: str,
    *,
    status: str,
    error_summary: str | None = None,
    cost_usd: float | None = None,
    phase: str | None = None,
    n_done: int | None = None,
) -> None:
    now = utc_now()
    sets = [
        "status = ?",
        "finished_at = ?",
        "last_progress_at = ?",
        "updated_at = ?",
        "cancel_requested_at = NULL",
    ]
    params: list[Any] = [status, now, now, now]
    if error_summary is not None:
        sets.append("error_summary = ?")
        params.append(error_summary)
    if cost_usd is not None:
        sets.append("cost_usd = ?")
        params.append(cost_usd)
    if phase is not None:
        sets.append("phase = ?")
        params.append(phase)
    if n_done is not None:
        sets.append("n_done = ?")
        params.append(n_done)
    params.append(session_id)
    _execute(
        conn,
        f"UPDATE research_sessions SET {', '.join(sets)} WHERE session_id = ?",
        tuple(params),
    )


def save_research_raw(conn: DbConnection, session_id: str, raw: dict[str, Any]) -> None:
    """Persist vendor payloads separately from the editable preview blob."""
    _execute(
        conn,
        """
        UPDATE research_sessions
        SET research_raw_json = ?, updated_at = ?
        WHERE session_id = ?
        """,
        (json_db_value(raw), utc_now(), session_id),
    )


def get_research_raw(conn: DbConnection, session_id: str) -> dict[str, Any] | None:
    from aeo.markets import BASE_MARKET_ID, current_market

    row = fetch_one(
        conn,
        "SELECT research_raw_json, market_id FROM research_sessions WHERE session_id = ?",
        (session_id,),
    )
    if not row:
        return None
    if str(row.get("market_id") or BASE_MARKET_ID) != current_market():
        return None
    parsed = parse_json_field(row.get("research_raw_json"))
    if isinstance(parsed, dict) and (parsed.get("phases") is not None or parsed.get("openrouter") is not None):
        return parsed
    if isinstance(parsed, dict) and parsed:
        return parsed
    return {"phases": [], "openrouter": None}


def patch_research_preview(
    conn: DbConnection,
    session_id: str,
    *,
    candidates: list[dict[str, Any]] | None = None,
    prompt_suggestions: list[dict[str, Any]] | None = None,
    landscape: dict[str, Any] | None = None,
    source_counts: dict[str, int] | None = None,
) -> dict[str, Any] | None:
    session = get_research_session(conn, session_id)
    if not session:
        return None
    status = session.get("status") or "ok"
    if status == "running":
        raise ValueError("Cannot edit preview while job is running")
    kw = candidates if candidates is not None else session.get("candidates") or []
    prompts = prompt_suggestions if prompt_suggestions is not None else session.get("prompt_suggestions") or []
    land = landscape if landscape is not None else session.get("landscape") or {}
    counts = source_counts if source_counts is not None else session.get("source_counts") or {}
    payload = {
        "_v": 2,
        "keywords": kw,
        "landscape": land,
        "prompts": prompts,
        "source_counts": counts,
    }
    _execute(
        conn,
        """
        UPDATE research_sessions
        SET candidates_json = ?, updated_at = ?
        WHERE session_id = ?
        """,
        (json_db_value(payload), utc_now(), session_id),
    )
    return get_research_session(conn, session_id)


def get_active_research_sessions(
    conn: DbConnection, *, cluster: str | None = None
) -> list[dict[str, Any]]:
    from aeo.markets import BASE_MARKET_ID, current_market

    query = """
        SELECT session_id, seed_keyword, cluster, strategy, cost_usd, status, job_kind,
               phase, n_planned, n_done, started_at, last_progress_at, error_summary, created_at
        FROM research_sessions
        WHERE status = 'running' AND COALESCE(market_id, ?) = ?
    """
    params: list[Any] = [BASE_MARKET_ID, current_market()]
    if cluster:
        query += " AND cluster = ?"
        params.append(cluster)
    query += " ORDER BY started_at DESC"
    return fetch_all(conn, query, tuple(params))


def release_all_running_research(
    conn: DbConnection,
    *,
    status: str = "aborted",
    error_summary: str | None = None,
) -> list[str]:
    rows = fetch_all(
        conn,
        "SELECT session_id FROM research_sessions WHERE status = 'running'",
    )
    summary = error_summary or (
        "Released as aborted on API startup (in-flight workers do not survive process restart)"
    )
    released: list[str] = []
    for row in rows:
        sid = str(row["session_id"])
        finish_research_session(conn, sid, status=status, error_summary=summary, phase="aborted")
        released.append(sid)
        logger.warning("Released running research session %s as %s on startup", sid, status)
    return released


def add_research_session_cost(conn: DbConnection, session_id: str, extra_cost_usd: float) -> None:
    _execute(
        conn,
        """
        UPDATE research_sessions
        SET cost_usd = COALESCE(cost_usd, 0) + ?, updated_at = ?
        WHERE session_id = ?
        """,
        (extra_cost_usd, utc_now(), session_id),
    )


def _unpack_research_payload(
    raw: Any,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]], dict[str, int]]:
    if isinstance(raw, dict) and raw.get("_v") == 2:
        keywords = raw.get("keywords") or []
        landscape = raw.get("landscape") or {}
        prompts = raw.get("prompts") or []
        counts = raw.get("source_counts") or {}
        return (
            keywords if isinstance(keywords, list) else [],
            landscape if isinstance(landscape, dict) else {},
            prompts if isinstance(prompts, list) else [],
            counts if isinstance(counts, dict) else {},
        )
    if isinstance(raw, list):
        return raw, {}, [], {}
    return [], {}, [], {}


def _research_raw_present(value: Any) -> bool:
    if value is None or value == "" or value == "null":
        return False
    if isinstance(value, dict):
        return bool(value.get("phases") or value.get("openrouter"))
    if isinstance(value, str):
        return value not in ("", "null", "{}", "[]")
    return bool(value)


def research_session_status_payload(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize a research session row for API responses (progress fields)."""
    out = dict(row)
    # Vendor JSON stays off the poll. The preview patch rewrites candidates_json only.
    out["has_raw"] = _research_raw_present(out.pop("research_raw_json", None))
    if "candidates_json" in out:
        keywords, landscape, prompts, source_counts = _unpack_research_payload(
            parse_json_field(out.pop("candidates_json"))
        )
        out["candidates"] = keywords
        out["landscape"] = landscape
        out["prompt_suggestions"] = prompts
        out["source_counts"] = source_counts
    status = out.get("status") or "ok"
    planned = int(out.get("n_planned") or 0)
    done = int(out.get("n_done") or 0)
    progress = min(done / planned, 1.0) if planned else (1.0 if status == "ok" else 0.0)
    if out.get("request_json") is not None:
        out["request"] = parse_json_field(out.pop("request_json"))
    out["status"] = status
    out["progress"] = round(progress, 4)
    out["in_progress"] = status == "running"
    out["seed"] = out.get("seed_keyword")
    return out


def get_research_session(conn: DbConnection, session_id: str) -> dict[str, Any] | None:
    from aeo.markets import BASE_MARKET_ID, current_market

    row = fetch_one(conn, "SELECT * FROM research_sessions WHERE session_id = ?", (session_id,))
    if not row:
        return None
    if str(row.get("market_id") or BASE_MARKET_ID) != current_market():
        return None
    return research_session_status_payload(dict(row))


def list_research_sessions(
    conn: DbConnection, *, cluster: str | None = None, limit: int = 20
) -> list[dict[str, Any]]:
    from aeo.markets import BASE_MARKET_ID, current_market

    query = """
        SELECT session_id, seed_keyword, cluster, strategy, cost_usd, status, job_kind,
               phase, created_at, finished_at
        FROM research_sessions
        WHERE COALESCE(market_id, ?) = ?
    """
    params: list[Any] = [BASE_MARKET_ID, current_market()]
    if cluster:
        query += " AND cluster = ?"
        params.append(cluster)
    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    rows = fetch_all(conn, query, tuple(params))
    for r in rows:
        r["status"] = r.get("status") or "ok"
    return rows


def list_prompt_candidates(conn: DbConnection) -> list[dict[str, Any]]:
    from aeo.markets import BASE_MARKET_ID, current_market

    return fetch_all(
        conn,
        """
        SELECT * FROM prompts
        WHERE status = 'candidate' AND COALESCE(market_id, ?) = ?
        ORDER BY ai_search_volume DESC
        """,
        (BASE_MARKET_ID, current_market()),
    )


def get_active_prompts(
    conn: DbConnection, *, cohort: str | None = None, market_id: str | None = None
) -> list[dict[str, Any]]:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort
    from aeo.markets import BASE_MARKET_ID, current_market

    wanted = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    mid = market_id or current_market()
    return fetch_all(
        conn,
        """
        SELECT * FROM prompts
        WHERE status = 'active'
          AND COALESCE(cohort, ?) = ?
          AND COALESCE(market_id, ?) = ?
        ORDER BY cluster, prompt_id
        """,
        (DEFAULT_COHORT, wanted, BASE_MARKET_ID, mid),
    )


def run_exists(conn: DbConnection, run_id: str, status: str = "ok") -> bool:
    row = fetch_one(conn, "SELECT 1 FROM runs WHERE run_id = ? AND status = ?", (run_id, status))
    return row is not None


def insert_run(
    conn: DbConnection,
    run_id: str,
    n_prompts: int,
    mode: str | None = None,
    *,
    n_serp_planned: int | None = None,
    n_llm_planned: int | None = None,
    scope: str | None = None,
    scope_cluster: str | None = None,
    cost_estimated_usd: float | None = None,
    planned_prompt_ids: list[str] | None = None,
    source_run_id: str | None = None,
    cadence: str | None = None,
    actor: str | None = None,
    origin: str | None = None,
    market_id: str | None = None,
) -> None:
    # cost_estimated_usd is set at insert so in-flight runs count against the
    # monthly budget (monthly_spend_usd includes status='running').
    from aeo.dataset import current_data_class
    from aeo.markets import current_market

    now = utc_now()
    cadence = cadence or _derive_cadence(run_id)
    planned_json = json_db_value(planned_prompt_ids or [])
    market_value = (market_id or current_market() or "es").strip().lower()
    data_class = current_data_class()
    _execute(
        conn,
        """
        INSERT INTO runs (
          run_id, started_at, n_prompts, status, mode,
          n_serp_planned, n_llm_planned, scope, scope_cluster, cost_estimated_usd,
          last_progress_at, planned_prompt_ids, source_run_id, cadence, api_error_count,
          error_summary, cancel_requested_at, actor, origin, market_id, data_class
        )
        VALUES (?, ?, ?, 'running', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, NULL, ?, ?, ?, ?)
        ON CONFLICT(run_id) DO UPDATE SET
          started_at=excluded.started_at,
          status='running',
          mode=excluded.mode,
          n_prompts=excluded.n_prompts,
          n_serp_planned=excluded.n_serp_planned,
          n_llm_planned=excluded.n_llm_planned,
          scope=excluded.scope,
          scope_cluster=excluded.scope_cluster,
          cost_estimated_usd=excluded.cost_estimated_usd,
          last_progress_at=excluded.last_progress_at,
          planned_prompt_ids=excluded.planned_prompt_ids,
          source_run_id=excluded.source_run_id,
          cadence=excluded.cadence,
          api_error_count=0,
          error_summary=NULL,
          cancel_requested_at=NULL,
          finished_at=NULL,
          actor=COALESCE(excluded.actor, runs.actor),
          origin=COALESCE(excluded.origin, runs.origin),
          data_class=excluded.data_class
        """,
        (
            run_id,
            now,
            n_prompts,
            mode,
            n_serp_planned,
            n_llm_planned,
            scope,
            scope_cluster,
            cost_estimated_usd,
            now,
            planned_json,
            source_run_id,
            cadence,
            actor,
            origin,
            market_value,
            data_class,
        ),
    )
    _execute(conn, "DELETE FROM run_prompt_errors WHERE run_id = ?", (run_id,))
    insert_run_event(
        conn,
        run_id,
        "run_started",
        {
            "mode": mode,
            "n_prompts": n_prompts,
            "n_serp_planned": n_serp_planned,
            "n_llm_planned": n_llm_planned,
            "cadence": cadence,
            "actor": actor,
            "origin": origin,
        },
        source_run_id=source_run_id,
    )


def update_run_progress(
    conn: DbConnection, run_id: str, *, n_serp_calls: int, n_llm_calls: int
) -> None:
    _execute(
        conn,
        """
        UPDATE runs
        SET n_serp_calls = ?, n_llm_calls = ?, last_progress_at = ?
        WHERE run_id = ?
        """,
        (n_serp_calls, n_llm_calls, utc_now(), run_id),
    )


def touch_run_heartbeat(conn: DbConnection, run_id: str) -> None:
    """Refresh lease without changing call counters (e.g. after a per-prompt error)."""
    _execute(
        conn,
        "UPDATE runs SET last_progress_at = ? WHERE run_id = ?",
        (utc_now(), run_id),
    )


def insert_run_prompt_error(
    conn: DbConnection,
    *,
    run_id: str,
    prompt_id: str,
    phase: str,
    message: str,
    error_type: str | None = None,
    engine: str | None = None,
    dfs_status_code: int | None = None,
) -> None:
    _execute(
        conn,
        """
        INSERT INTO run_prompt_errors (
          run_id, prompt_id, phase, engine, error_type, dfs_status_code, message, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            prompt_id,
            phase,
            engine,
            error_type or "error",
            dfs_status_code,
            (message or "")[:2000],
            utc_now(),
        ),
    )
    _execute(
        conn,
        """
        UPDATE runs
        SET api_error_count = COALESCE(api_error_count, 0) + 1,
            last_progress_at = ?
        WHERE run_id = ?
        """,
        (utc_now(), run_id),
    )
    insert_run_event(
        conn,
        run_id,
        "prompt_error",
        {
            "prompt_id": prompt_id,
            "phase": phase,
            "engine": engine,
            "error_type": error_type or "error",
            "dfs_status_code": dfs_status_code,
            "message": (message or "")[:300],
        },
    )


def list_run_prompt_errors(
    conn: DbConnection,
    run_id: str,
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    return fetch_all(
        conn,
        """
        SELECT prompt_id, phase, engine, error_type, dfs_status_code, message, created_at
        FROM run_prompt_errors
        WHERE run_id = ?
        ORDER BY created_at DESC, id DESC
        LIMIT ?
        """,
        (run_id, limit),
    )


def summarize_run_prompt_errors(
    conn: DbConnection,
    run_id: str,
) -> list[dict[str, Any]]:
    """Aggregate prompt errors by dfs_status_code × engine × error_type."""
    rows = fetch_all(
        conn,
        """
        SELECT
          COALESCE(dfs_status_code, 0) AS dfs_status_code,
          COALESCE(engine, '') AS engine,
          COALESCE(error_type, 'error') AS error_type,
          COUNT(*) AS count,
          MIN(message) AS sample_message
        FROM run_prompt_errors
        WHERE run_id = ?
        GROUP BY 1, 2, 3
        ORDER BY COUNT(*) DESC, 1, 2
        """,
        (run_id,),
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "dfs_status_code": int(r.get("dfs_status_code") or 0) or None,
                "engine": (r.get("engine") or None) or None,
                "error_type": r.get("error_type") or "error",
                "count": int(r.get("count") or 0),
                "sample_message": (r.get("sample_message") or "")[:200],
            }
        )
    return out


def get_run(conn: DbConnection, run_id: str) -> dict[str, Any] | None:
    return fetch_one(conn, "SELECT * FROM runs WHERE run_id = ?", (run_id,))


def resolve_root_run_id(conn: DbConnection, run_id: str) -> str:
    """Walk source_run_id until the original (non-retry) run."""
    seen: set[str] = set()
    current = run_id
    while current and current not in seen:
        seen.add(current)
        row = get_run(conn, current)
        if not row:
            return current
        parent = row.get("source_run_id")
        if not parent:
            return current
        current = str(parent)
    return run_id


def resolve_snapshot_date(conn: DbConnection, root_run_id: str) -> str:
    """Snapshot date for unified ingestion.

    Weekly run ids (YYYY-Www / llm-YYYY-Www) land on the Monday of the *measured*
    ISO week (convention A), not the execution calendar day.
    Otherwise: root started_at date, else serp-YYYY-MM-DD, else today.
    """
    from datetime import date as date_cls

    from aeo.schedule import monday_of_iso_week, week_label_from_run_id

    week_label = week_label_from_run_id(root_run_id)
    if week_label:
        return monday_of_iso_week(week_label).isoformat()

    row = get_run(conn, root_run_id)
    if row and row.get("started_at"):
        raw = str(row["started_at"]).strip()
        if len(raw) >= 10 and raw[4] == "-" and raw[7] == "-":
            return raw[:10]
    # Cron ids: serp-YYYY-MM-DD
    if root_run_id.startswith("serp-") and len(root_run_id) >= 15:
        maybe = root_run_id[5:15]
        if maybe[4:5] == "-" and maybe[7:8] == "-":
            return maybe
    return date_cls.today().isoformat()


def count_serp_rows_for_run(conn: DbConnection, run_id: str) -> int:
    row = fetch_one(
        conn,
        "SELECT COUNT(DISTINCT prompt_id) AS n FROM serp_aio WHERE run_id = ?",
        (run_id,),
    )
    return int((row or {}).get("n") or 0)


def count_llm_rows_for_run(conn: DbConnection, run_id: str) -> int:
    row = fetch_one(
        conn,
        "SELECT COUNT(*) AS n FROM llm_responses WHERE run_id = ?",
        (run_id,),
    )
    return int((row or {}).get("n") or 0)


def refresh_root_run_coverage(conn: DbConnection, root_run_id: str) -> dict[str, Any]:
    """
    Recompute root counters/status from ingested rows vs planned snapshot.
    Used after a child retry finishes writing into the root run_id.
    """
    from aeo.sov import get_run_coverage

    cov = get_run_coverage(conn, root_run_id)
    if not cov.get("found"):
        return cov
    serp_done = int((cov.get("serp_coverage") or {}).get("done") or 0)
    llm_done = int((cov.get("llm_coverage") or {}).get("done") or 0)
    missing = int(cov.get("missing_count") or 0)
    row = get_run(conn, root_run_id)
    if not row:
        return cov
    if missing == 0:
        status = "ok"
        summary: str | None = None
    elif serp_done + llm_done == 0:
        status = "error"
        summary = cov.get("error_summary") or f"{missing} prompt(s) still missing"
    else:
        status = "partial"
        summary = f"{missing} prompt(s) still missing after retry"
    _execute(
        conn,
        """
        UPDATE runs SET
          finished_at = ?,
          status = ?,
          n_serp_calls = ?,
          n_llm_calls = ?,
          error_summary = ?,
          cancel_requested_at = NULL
        WHERE run_id = ?
        """,
        (utc_now(), status, serp_done, llm_done, summary, root_run_id),
    )
    insert_run_event(
        conn,
        root_run_id,
        "root_coverage_refreshed",
        {"status": status, "missing_count": missing, "serp_done": serp_done, "llm_done": llm_done},
    )
    return {**cov, "refreshed_status": status, "missing_count": missing}


_RUN_LIST_COLUMNS = """
    r.run_id, r.started_at, r.finished_at, r.n_prompts, r.n_serp_calls, r.n_llm_calls,
    r.cost_estimated_usd, r.cost_actual_usd, r.cost_estimated_usd_original,
    r.cost_actual_usd_original,
    r.status, r.status_reason, r.mode, r.n_serp_planned, r.n_llm_planned,
    r.scope, r.scope_cluster, r.last_progress_at, r.error_summary, r.source_run_id,
    r.api_error_count, r.cancel_requested_at, r.cadence, r.actor, r.origin
"""


def list_runs(
    conn: DbConnection,
    *,
    limit: int = 200,
    include_hidden: bool = False,
    market_id: str | None = None,
) -> list[dict[str, Any]]:
    from aeo.markets import BASE_MARKET_ID, current_market

    mid = market_id or current_market()
    query = f"""
        SELECT {_RUN_LIST_COLUMNS},
               CASE WHEN h.run_id IS NULL THEN 0 ELSE 1 END AS hidden
        FROM runs r
        LEFT JOIN runs_hidden h ON h.run_id = r.run_id
        WHERE COALESCE(r.market_id, ?) = ?
    """
    params: list[Any] = [BASE_MARKET_ID, mid]
    if not include_hidden:
        query += " AND h.run_id IS NULL"
    query += " ORDER BY r.started_at DESC LIMIT ?"
    params.append(limit)
    return fetch_all(conn, query, tuple(params))


def hide_run(conn: DbConnection, run_id: str) -> None:
    _execute(conn, upsert_hidden_sql(), (run_id, utc_now()))


def unhide_run(conn: DbConnection, run_id: str) -> None:
    _execute(conn, "DELETE FROM runs_hidden WHERE run_id = ?", (run_id,))


def get_running_run(conn: DbConnection) -> dict[str, Any] | None:
    return fetch_one(
        conn,
        "SELECT * FROM runs WHERE status = 'running' ORDER BY started_at DESC LIMIT 1",
    )


def release_stale_running_runs(
    conn: DbConnection,
    *,
    max_age_minutes: int | None = None,
) -> list[str]:
    if max_age_minutes is None:
        max_age_minutes = int(get_settings().run_stale_minutes)
    rows = fetch_all(
        conn,
        f"""
        SELECT run_id, n_serp_calls, n_llm_calls, cost_estimated_usd, api_error_count
        FROM runs
        WHERE status = 'running'
          AND {stale_run_cutoff_sql(max_age_minutes)}
        """,
    )
    released: list[str] = []
    summary = (
        f"Released as partial: no progress heartbeat for >{max_age_minutes} minutes "
        "(process likely crashed or stalled)"
    )
    for row in rows:
        finish_run(
            conn,
            row["run_id"],
            status="partial",
            n_serp_calls=int(row.get("n_serp_calls") or 0),
            n_llm_calls=int(row.get("n_llm_calls") or 0),
            cost_estimated_usd=float(row.get("cost_estimated_usd") or 0),
            api_error_count=int(row.get("api_error_count") or 0),
            error_summary=summary,
        )
        released.append(row["run_id"])
        logger.warning("Released stale running run %s as partial", row["run_id"])
    return released


def release_all_running_runs(
    conn: DbConnection,
    *,
    status: str = "aborted",
    error_summary: str | None = None,
) -> list[str]:
    """Finish every running row (e.g. API container boot — no worker can survive recreate)."""
    rows = fetch_all(
        conn,
        """
        SELECT run_id, n_serp_calls, n_llm_calls, cost_estimated_usd, api_error_count
        FROM runs
        WHERE status = 'running'
        """,
    )
    summary = error_summary or (
        "Released as aborted on API startup (in-flight workers do not survive process restart)"
    )
    released: list[str] = []
    for row in rows:
        finish_run(
            conn,
            row["run_id"],
            status=status,
            n_serp_calls=int(row.get("n_serp_calls") or 0),
            n_llm_calls=int(row.get("n_llm_calls") or 0),
            cost_estimated_usd=float(row.get("cost_estimated_usd") or 0),
            api_error_count=int(row.get("api_error_count") or 0),
            error_summary=summary,
        )
        released.append(row["run_id"])
        logger.warning("Released running run %s as %s on startup", row["run_id"], status)
    return released


def request_run_cancel(conn: DbConnection, run_id: str) -> bool:
    """Mark a running run for cooperative cancel. Returns False if not running."""
    row = get_run(conn, run_id)
    if not row or row.get("status") != "running":
        return False
    _execute(
        conn,
        "UPDATE runs SET cancel_requested_at = ? WHERE run_id = ? AND status = 'running'",
        (utc_now(), run_id),
    )
    return True


def is_run_cancel_requested(conn: DbConnection, run_id: str) -> bool:
    row = fetch_one(
        conn,
        "SELECT cancel_requested_at FROM runs WHERE run_id = ?",
        (run_id,),
    )
    return bool(row and row.get("cancel_requested_at"))


def _ledger_spend_expr() -> str:
    """Roots use actual spend when known, else the estimate.

    Child refills contribute only cost_actual_usd so a retry does not add the
    parent's plan estimate a second time.
    """
    return """
        CASE
          WHEN source_run_id IS NOT NULL AND source_run_id <> '' THEN COALESCE(cost_actual_usd, 0)
          WHEN cost_actual_usd IS NOT NULL THEN cost_actual_usd
          ELSE COALESCE(cost_estimated_usd, 0)
        END
    """


def monthly_spend_usd(conn: DbConnection) -> float:
    """Spend this month: ledger of root runs plus research (discover + generate)."""
    row = fetch_one(
        conn,
        f"""
        SELECT COALESCE(SUM({_ledger_spend_expr()}), 0) AS spent
        FROM runs
        WHERE {month_start_filter()}
          AND status IN ('ok', 'partial', 'running', 'aborted')
        """,
    )
    runs_spent = float((row or {}).get("spent") or 0)
    row = fetch_one(
        conn,
        f"""
        SELECT COALESCE(SUM(cost_usd), 0) AS spent
        FROM research_sessions
        WHERE {month_start_filter('created_at')}
        """,
    )
    research_spent = float((row or {}).get("spent") or 0)
    try:
        from aeo.brand_citations import brand_citation_spend_usd

        index_spent = brand_citation_spend_usd(conn)
    except Exception:
        logger.exception("brand citation spend skipped")
        index_spent = 0.0
    return runs_spent + research_spent + index_spent


def finish_run(
    conn: DbConnection,
    run_id: str,
    *,
    status: str,
    n_serp_calls: int = 0,
    n_llm_calls: int = 0,
    cost_estimated_usd: float = 0.0,
    cost_actual_usd: float | None = None,
    api_error_count: int | None = None,
    error_summary: str | None = None,
) -> None:
    # Regla D2-A (petición 2026-09-30): un ok que no cumple cobertura ≥95%
    # ∧ huecos ≤ máx(5, 1%·planned) baja a partial. aborted/error intactos.
    from aeo.canonical import derive_run_status

    status_reason: str | None = None
    measured_run_id = run_id
    if status == "ok":
        derived = derive_run_status(conn, run_id, errors_override=api_error_count)
        if derived.get("derived") in ("ok", "partial"):
            status = str(derived["derived"])
        status_reason = derived.get("reason")
        measured_run_id = str(derived.get("measured_run_id") or run_id)
    _execute(
        conn,
        """
        UPDATE runs SET
          finished_at = ?,
          status = ?,
          status_reason = COALESCE(?, status_reason),
          n_serp_calls = ?,
          n_llm_calls = ?,
          cost_estimated_usd = ?,
          cost_actual_usd = COALESCE(?, cost_actual_usd),
          api_error_count = COALESCE(?, api_error_count),
          error_summary = COALESCE(?, error_summary),
          cancel_requested_at = NULL
        WHERE run_id = ?
        """,
        (
            utc_now(),
            status,
            status_reason,
            n_serp_calls,
            n_llm_calls,
            cost_estimated_usd,
            cost_actual_usd,
            api_error_count,
            error_summary,
            run_id,
        ),
    )
    if str(status).startswith("aborted"):
        try:
            from aeo.annotations import note_auto

            note_auto(conn, kind="aborted", note=f"Corrida {run_id} abortada ({status})")
        except Exception:
            logger.exception("annotation for aborted run failed")
    row = get_run(conn, run_id)
    insert_run_event(
        conn,
        run_id,
        "run_finished",
        {
            "status": status,
            "status_reason": status_reason,
            "measured_run_id": measured_run_id,
            "n_serp_calls": n_serp_calls,
            "n_llm_calls": n_llm_calls,
            "api_error_count": api_error_count,
            "cost_estimated_usd": cost_estimated_usd,
            "cost_actual_usd": cost_actual_usd,
        },
        source_run_id=(row or {}).get("source_run_id"),
    )


def upsert_serp_organic(conn: DbConnection, rows: list[dict[str, Any]]) -> None:
    from aeo.cohort import DEFAULT_COHORT

    now = utc_now()
    for row in rows:
        _execute(
            conn,
            """
            INSERT INTO serp_organic (
              run_id, prompt_id, cluster, keyword, snapshot_date,
              domain, url, rank_absolute, rank_group, serp_feature,
              ai_search_volume, cohort, country, geo_applied, ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id, prompt_id, domain, rank_absolute) DO UPDATE SET
              cluster=excluded.cluster,
              keyword=excluded.keyword,
              snapshot_date=excluded.snapshot_date,
              url=excluded.url,
              rank_group=excluded.rank_group,
              serp_feature=excluded.serp_feature,
              ai_search_volume=excluded.ai_search_volume,
              cohort=excluded.cohort,
              country=excluded.country,
              geo_applied=excluded.geo_applied,
              ingested_at=excluded.ingested_at
            """,
            (
                row["run_id"],
                row["prompt_id"],
                row["cluster"],
                row["keyword"],
                row["snapshot_date"],
                row["domain"],
                row.get("url"),
                row.get("rank_absolute"),
                row.get("rank_group"),
                row["serp_feature"],
                row.get("ai_search_volume"),
                row.get("cohort") or DEFAULT_COHORT,
                row.get("country"),
                1 if row.get("geo_applied") else 0,
                now,
            ),
        )


def upsert_serp_aio(conn: DbConnection, row: dict[str, Any]) -> None:
    from aeo.cohort import DEFAULT_COHORT

    _execute(
        conn,
        """
        INSERT INTO serp_aio (
          run_id, prompt_id, cluster, keyword, snapshot_date,
          aio_present, aio_rank_absolute, aio_text, references_json,
          brand_cited, competitors_json, aio_content_status,
          cohort, country, geo_applied, ingested_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id, prompt_id) DO UPDATE SET
          cluster=excluded.cluster,
          keyword=excluded.keyword,
          snapshot_date=excluded.snapshot_date,
          aio_present=excluded.aio_present,
          aio_rank_absolute=excluded.aio_rank_absolute,
          aio_text=excluded.aio_text,
          references_json=excluded.references_json,
          brand_cited=excluded.brand_cited,
          competitors_json=excluded.competitors_json,
          aio_content_status=excluded.aio_content_status,
          cohort=excluded.cohort,
          country=excluded.country,
          geo_applied=excluded.geo_applied,
          ingested_at=excluded.ingested_at
        """,
        (
            row["run_id"],
            row["prompt_id"],
            row["cluster"],
            row["keyword"],
            row["snapshot_date"],
            row["aio_present"],
            row.get("aio_rank_absolute"),
            row.get("aio_text"),
            json_db_value(row.get("references") or []),
            row.get("brand_cited"),
            json_db_value(row.get("competitors") or []),
            row.get("aio_content_status") or "ok",
            row.get("cohort") or DEFAULT_COHORT,
            row.get("country"),
            1 if row.get("geo_applied") else 0,
            utc_now(),
        ),
    )


def upsert_llm_response(conn: DbConnection, row: dict[str, Any]) -> None:
    from aeo.cohort import DEFAULT_COHORT

    _execute(
        conn,
        """
        INSERT INTO llm_responses (
          run_id, prompt_id, cluster, engine, model, prompt, snapshot_date,
          response_text, sources_json, brand_mentioned, brand_cited,
          mention_signal, competitors_json, cohort, country, geo_applied, ingested_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id, prompt_id, engine) DO UPDATE SET
          cluster=excluded.cluster,
          model=excluded.model,
          prompt=excluded.prompt,
          snapshot_date=excluded.snapshot_date,
          response_text=excluded.response_text,
          sources_json=excluded.sources_json,
          brand_mentioned=excluded.brand_mentioned,
          brand_cited=excluded.brand_cited,
          mention_signal=excluded.mention_signal,
          competitors_json=excluded.competitors_json,
          cohort=excluded.cohort,
          country=excluded.country,
          geo_applied=excluded.geo_applied,
          ingested_at=excluded.ingested_at
        """,
        (
            row["run_id"],
            row["prompt_id"],
            row["cluster"],
            row["engine"],
            row.get("model"),
            row["prompt"],
            row["snapshot_date"],
            row.get("response_text"),
            json_db_value(row.get("sources") or []),
            row["brand_mentioned"],
            row["brand_cited"],
            row["mention_signal"],
            json_db_value(row.get("competitors") or []),
            row.get("cohort") or DEFAULT_COHORT,
            row.get("country"),
            1 if row.get("geo_applied") else 0,
            utc_now(),
        ),
    )


def upsert_competitor_domain(
    conn: DbConnection,
    *,
    domain: str,
    cluster: str,
    seen_at: str,
) -> None:
    from aeo.markets import BASE_MARKET_ID, current_market

    mid = current_market()
    existing = fetch_one(
        conn,
        "SELECT * FROM competitors WHERE domain = ? AND COALESCE(market_id, ?) = ?",
        (domain, BASE_MARKET_ID, mid),
    )
    if existing:
        clusters = set(parse_json_field(existing.get("clusters_json")))
        clusters.add(cluster)
        _execute(
            conn,
            """
            UPDATE competitors SET last_seen = ?, clusters_json = ?
            WHERE domain = ? AND COALESCE(market_id, ?) = ?
            """,
            (seen_at, json_db_value(sorted(clusters)), domain, BASE_MARKET_ID, mid),
        )
    else:
        _execute(
            conn,
            """
            INSERT INTO competitors (market_id, domain, status, first_seen, last_seen, clusters_json)
            VALUES (?, ?, 'discovered', ?, ?, ?)
            """,
            (mid, domain, seen_at, seen_at, json_db_value([cluster])),
        )


def main() -> None:
    import argparse

    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--migrate", action="store_true")
    args = parser.parse_args()
    target = redact_db_target(get_settings().database_url or get_settings().db_path)
    if args.migrate:
        migrate_db()
        print(f"Migrated {target}")
    elif args.init:
        init_db()
        print(f"Initialized {target}")


if __name__ == "__main__":
    main()
