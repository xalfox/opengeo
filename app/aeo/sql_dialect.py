"""SQL dialect helpers: SQLite (tests) vs PostgreSQL (Docker/VPS)."""

from __future__ import annotations

from typing import Any

from aeo.settings import get_settings


def is_postgres() -> bool:
    return bool(get_settings().database_url)


def adapt_sql(query: str) -> str:
    if is_postgres():
        # psycopg uses % placeholders; escape literal % in LIKE/ILIKE before ? → %s
        escaped = query.replace("%", "%%")
        return escaped.replace("?", "%s")
    return query


def week_expr(column: str) -> str:
    # True ISO week via aeo_week() on both backends (PG SQL fn / SQLite Python UDF).
    return f"aeo_week({column})"


def month_expr(column: str) -> str:
    if is_postgres():
        return f"aeo_month({column})"
    return f"strftime('%Y-%m', {column})"


def strip_www(domain_col: str) -> str:
    if is_postgres():
        return f"SUBSTRING(LOWER({domain_col}) FROM 5)"
    return f"SUBSTR(LOWER({domain_col}), 5)"


def _owned_literal() -> str:
    """Owned domain safe to inline in a SQL string literal (no params in this helper)."""
    from aeo.disambiguation import owned_domain

    return owned_domain().replace("'", "''").replace("%", "").replace("_", "")


def normalize_domain_case(domain_col: str = "raw_domain") -> str:
    www = strip_www(domain_col)
    own = _owned_literal()
    return f"""
            CASE
              WHEN LOWER({domain_col}) = '{own}'
                OR LOWER({domain_col}) LIKE '%.{own}'
                THEN '{own}'
              WHEN LOWER({domain_col}) LIKE 'www.%'
                THEN {www}
              ELSE LOWER({domain_col})
            END"""


def serp_refs_json_each(alias: str = "ref") -> str:
    if is_postgres():
        return (
            f"jsonb_array_elements(COALESCE(serp_aio.references_json, '[]'::jsonb)) AS {alias}(value)"
        )
    return f"json_each(serp_aio.references_json) {alias}"


def llm_sources_json_each(alias: str = "src") -> str:
    if is_postgres():
        return (
            f"jsonb_array_elements(COALESCE(llm_responses.sources_json, '[]'::jsonb)) AS {alias}(value)"
        )
    return f"json_each(llm_responses.sources_json) {alias}"


def json_domain(ref_alias: str) -> str:
    if is_postgres():
        return f"({ref_alias}.value)->>'domain'"
    return f"json_extract({ref_alias}.value,'$.domain')"


def json_url(ref_alias: str) -> str:
    if is_postgres():
        return (
            f"COALESCE(({ref_alias}.value)->>'url', ({ref_alias}.value)->>'link', '')"
        )
    return (
        f"COALESCE(json_extract({ref_alias}.value,'$.url'), "
        f"json_extract({ref_alias}.value,'$.link'), '')"
    )


def json_title(ref_alias: str) -> str:
    if is_postgres():
        return f"({ref_alias}.value)->>'title'"
    return f"json_extract({ref_alias}.value, '$.title')"


def json_array_elements(column_expr: str, alias: str = "ref") -> str:
    """Expand a JSON array in SQL. Non-arrays yield zero elements (no error)."""
    if is_postgres():
        return (
            f"jsonb_array_elements(CASE WHEN jsonb_typeof({column_expr}) = 'array' "
            f"THEN {column_expr} ELSE '[]'::jsonb END) AS {alias}(value)"
        )
    return (
        f"json_each(CASE WHEN json_valid({column_expr}) "
        f"AND json_type({column_expr}) = 'array' THEN {column_expr} ELSE '[]' END) {alias}"
    )


def owned_host_predicate(domain_sql: str, url_sql: str) -> str:
    """SQL form of is_owned_domain(domain) or owned domain in url."""
    host = normalize_domain_case(domain_sql)
    own = _owned_literal()
    return (
        f"({host} = '{own}' OR {host} LIKE '%.{own}' "
        f"OR LOWER(COALESCE({url_sql}, '')) LIKE '%{own}%')"
    )


def cited_domains_cte(
    *,
    run_id: str | None = None,
    cluster: str | None = None,
    engine: str | None = None,
    serp_only_engine: str | None = None,
    prompt_ids: list[str] | None = None,
) -> str:
    """Build cited CTE body (SELECT ... UNION ALL SELECT ...).

    Param order for bind values (when present):
      serp: run_id, cluster, serp_only_engine, *prompt_ids
      llm:  run_id, cluster, engine, *prompt_ids
    """
    serp_where = ["serp_aio.references_json IS NOT NULL"]
    llm_where = ["llm_responses.sources_json IS NOT NULL"]
    if run_id:
        serp_where.append("serp_aio.run_id = ?")
        llm_where.append("llm_responses.run_id = ?")
    if cluster:
        serp_where.append("serp_aio.cluster = ?")
        llm_where.append("llm_responses.cluster = ?")
    if serp_only_engine is not None:
        serp_where.append("? = 'google_aio'")
    if engine is not None:
        llm_where.append("llm_responses.engine = ?")
    if prompt_ids is not None:
        placeholders = ",".join("?" * len(prompt_ids)) if prompt_ids else "?"
        # Empty list: force zero rows with a never-true IN.
        if not prompt_ids:
            serp_where.append("1 = 0")
            llm_where.append("1 = 0")
        else:
            serp_where.append(f"serp_aio.prompt_id IN ({placeholders})")
            llm_where.append(f"llm_responses.prompt_id IN ({placeholders})")

    serp_clause = " AND ".join(serp_where)
    llm_clause = " AND ".join(llm_where)
    ref_domain = json_domain("ref")
    src_domain = json_domain("src")
    ref_url = json_url("ref")
    src_url = json_url("src")

    return f"""
        WITH cited AS (
          SELECT {ref_domain} AS raw_domain, {ref_url} AS raw_url
          FROM serp_aio, {serp_refs_json_each("ref")}
          WHERE {serp_clause}
          UNION ALL
          SELECT {src_domain} AS raw_domain, {src_url} AS raw_url
          FROM llm_responses, {llm_sources_json_each("src")}
          WHERE {llm_clause}
        ),
        normalized AS (
          SELECT aeo_map_citation_domain(raw_domain, COALESCE(raw_url, '')) AS domain
          FROM cited
          WHERE raw_domain IS NOT NULL
            AND TRIM(CAST(raw_domain AS TEXT)) <> ''
            AND LOWER(CAST(raw_domain AS TEXT)) NOT LIKE '%vertexaisearch%'
        )"""


def cited_domains_params(
    *,
    run_id: str | None = None,
    cluster: str | None = None,
    engine: str | None = None,
    serp_only_engine: str | None = None,
    prompt_ids: list[str] | None = None,
) -> tuple[Any, ...]:
    """Bind values matching cited_domains_cte filters (serp branch then llm branch)."""
    serp: list[Any] = []
    llm: list[Any] = []
    if run_id:
        serp.append(run_id)
        llm.append(run_id)
    if cluster:
        serp.append(cluster)
        llm.append(cluster)
    if serp_only_engine is not None:
        serp.append(serp_only_engine)
    if engine is not None:
        llm.append(engine)
    if prompt_ids:
        serp.extend(prompt_ids)
        llm.extend(prompt_ids)
    return tuple(serp + llm)


def stale_run_cutoff_sql(max_age_minutes: int) -> str:
    """True when the run's last heartbeat (or started_at fallback) is older than max_age.

    Uses COALESCE(last_progress_at, started_at) so healthy long runs that keep
    updating progress are never released solely because wall-clock duration is long.
    """
    if is_postgres():
        return (
            "(COALESCE(last_progress_at, started_at)::timestamptz) "
            f"< NOW() - INTERVAL '{max_age_minutes} minutes'"
        )
    return (
        "datetime(replace(substr(COALESCE(last_progress_at, started_at), 1, 19), 'T', ' ')) "
        f"< datetime('now', '-{max_age_minutes} minutes')"
    )


def month_start_filter(column: str = "started_at") -> str:
    if is_postgres():
        return (
            f"{column} >= to_char(date_trunc('month', CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), "
            "'YYYY-MM-DD')"
        )
    return f"{column} >= date('now', 'start of month')"


def upsert_hidden_sql() -> str:
    if is_postgres():
        return """
        INSERT INTO runs_hidden (run_id, hidden_at) VALUES (?, ?)
        ON CONFLICT (run_id) DO UPDATE SET hidden_at = EXCLUDED.hidden_at
        """
    return "INSERT OR REPLACE INTO runs_hidden (run_id, hidden_at) VALUES (?, ?)"


def parse_json_field(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, (list, dict)):
        return value
    if isinstance(value, str):
        import json

        return json.loads(value or "[]")
    return value


def json_db_value(value: Any) -> Any:
    """Serialize JSON for DB insert (SQLite TEXT vs Postgres JSONB)."""
    import json

    if is_postgres():
        from psycopg.types.json import Json

        if isinstance(value, (list, dict)):
            return Json(value)
        if isinstance(value, str):
            return Json(json.loads(value or "[]"))
        return Json(value or [])
    if isinstance(value, str):
        return value
    return json.dumps(value or [])
