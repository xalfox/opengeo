"""Marca y mercados país+idioma.

Decisiones cerradas:
- Marca (proyecto) y, debajo, mercados. El corpus actual es el mercado base (`BASE_MARKET_ID`, por defecto `es`).
- Un mercado nuevo no copia el catálogo entero. El alta elige traducir un subconjunto
  (emparejado con origin_prompt_id), investigar desde cero, o las dos cosas.
  La investigación local no se lanza sola: es el flujo de Prompts, con el locale del mercado.
- q4_geo sigue siendo la pista histórica del mercado base. Un mercado nuevo no la usa.
- La cuenta DataForSEO y el tope mensual son únicos. El cron del mercado nuevo
  nace apagado; la primera medición es manual, con el mercado ya activo.
- Gemini y AI Mode se lanzan. Gemini no lleva país (geo_applied falso).
  AI Mode usa el locale del mercado y se guarda con geo_applied falso.
  El comparativo emparejado no los incluye.
- La UI sigue en español. El selector muestra el nombre del mercado.
- Los clusters se clonan por mercado (id `it__genericos`) para que Topics no sume idiomas.
- El informe global no suma SoV entre idiomas. Compara solo prompts emparejados
  en ChatGPT y Perplexity.
"""

from __future__ import annotations

import json
import re
from contextvars import ContextVar
from typing import Any

from aeo.db import DbConnection, execute, fetch_all, fetch_one, utc_now
from aeo.sql_dialect import is_postgres, json_db_value, month_expr, week_expr


def _brand_env() -> tuple[str, str, str, str]:
    """Brand identity from env/.env (no DB overrides: markets loads before the DB is ready)."""
    from aeo.settings import Settings

    cfg = Settings()
    return (
        (cfg.brand_id or "acme").strip().lower(),
        (cfg.brand_name or "Acme").strip(),
        (cfg.brand_domain or "acme.example").strip().lower(),
        (cfg.base_market_id or "es").strip().lower(),
    )


BRAND_ID, BRAND_NAME, BRAND_DOMAIN, BASE_MARKET_ID = _brand_env()
GLOBAL_MARKET = "global"
MARKET_ID_RE = re.compile(r"^[a-z]{2}$")
ONBOARDING_MODES = frozenset({"translate", "research", "translate_and_research"})
PAIRED_ENGINES = frozenset({"chat_gpt", "chatgpt", "perplexity"})
EXCLUDED_PAIRED_ENGINES = ("gemini", "google_ai_mode")

# DataForSEO location_code por país ISO. La UI elige país y rellena el código.
LOCATION_CODES: dict[str, int] = {
    "ES": 2724,
    "MX": 2484,
    "AR": 2032,
    "CO": 2170,
    "CL": 2152,
    "PE": 2604,
    "IT": 2380,
    "FR": 2250,
    "PT": 2620,
    "BR": 2076,
    "DE": 2276,
    "GB": 2826,
    "UK": 2826,
    "US": 2840,
    "NL": 2528,
    "BE": 2056,
    "CH": 2756,
    "AT": 2040,
    "IE": 2372,
    "PL": 2616,
    "SE": 2752,
}

_market_ctx: ContextVar[str] = ContextVar("aeo_market", default=BASE_MARKET_ID)


def current_market() -> str:
    raw = (_market_ctx.get() or BASE_MARKET_ID).strip().lower()
    if raw == GLOBAL_MARKET or not MARKET_ID_RE.match(raw):
        return BASE_MARKET_ID
    return raw


def reads_base_cache() -> bool:
    """Spain keeps its cache keys. Any other market builds its own payload."""
    return current_market() == BASE_MARKET_ID


def bind_market(value: str | None) -> Any:
    """Set the request market. `global` leaves the context on the base market."""
    raw = (value or "").strip().lower()
    if raw == GLOBAL_MARKET:
        return _market_ctx.set(BASE_MARKET_ID)
    if not raw or not MARKET_ID_RE.match(raw):
        return _market_ctx.set(BASE_MARKET_ID)
    return _market_ctx.set(raw)


def reset_market(token: Any) -> None:
    _market_ctx.reset(token)


def add_column(conn: DbConnection, table: str, name: str, ddl: str) -> None:
    cols = _table_columns(conn, table)
    if not cols:
        # Table does not exist yet (fresh DB before init_db).
        return
    if name in cols:
        return
    if is_postgres():
        execute(conn, f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {ddl}")
        return
    execute(conn, f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


def storage_run_id(market_id: str, visible_run_id: str) -> str:
    """Spain keeps 2026-W41. Other markets prefix so the run primary key does not collide."""
    visible = (visible_run_id or "").strip()
    prefix = f"{market_id}:"
    if visible.startswith(prefix):
        return visible
    if market_id == BASE_MARKET_ID:
        return visible
    return f"{prefix}{visible}"


def visible_run_id(run_id: str, market_id: str | None = None) -> str:
    rid = run_id or ""
    if market_id and rid.startswith(f"{market_id}:"):
        return rid[len(market_id) + 1 :]
    if ":" in rid:
        head, tail = rid.split(":", 1)
        if MARKET_ID_RE.match(head) and head != BASE_MARKET_ID:
            return tail
    return rid


_MARKET_SCHEMA_READY: set[str] = set()


def schema_db_key(conn: DbConnection) -> str | None:
    """Stable id for this database. None for anonymous sqlite (:memory:)."""
    if is_postgres():
        row = fetch_one(conn, "SELECT current_database() AS name")
        return "pg:" + str((row or {}).get("name") or "aeo")
    listed = conn.execute("PRAGMA database_list").fetchall()
    if not listed:
        return None
    item = listed[0]
    file = item[2] if not isinstance(item, dict) else (item.get("file") or "")
    if not file:
        return None
    return "sqlite:" + str(file)


def ensure_market_schema(conn: DbConnection) -> None:
    """Tables plus additive columns. Runs the DDL once per database per process.

    Repeating ALTER / DROP INDEX on every request takes an exclusive lock and
    deadlocks with the reads the dashboard fires in parallel.
    """
    key = schema_db_key(conn)
    if key and key in _MARKET_SCHEMA_READY:
        return
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS brands (
          brand_id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          domain TEXT NOT NULL,
          created_at TEXT NOT NULL
        )
        """,
    )
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS markets (
          market_id TEXT PRIMARY KEY,
          brand_id TEXT NOT NULL,
          label TEXT NOT NULL,
          country_iso TEXT NOT NULL,
          language_code TEXT NOT NULL,
          language_name TEXT NOT NULL,
          location_name TEXT NOT NULL,
          location_code INTEGER NOT NULL,
          gsc_country TEXT,
          is_base INTEGER NOT NULL DEFAULT 0,
          status TEXT NOT NULL DEFAULT 'review',
          cron_enabled INTEGER NOT NULL DEFAULT 0,
          onboarding_mode TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        )
        """,
    )
    execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS market_config (
          market_id TEXT NOT NULL,
          key TEXT NOT NULL,
          value TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          PRIMARY KEY (market_id, key)
        )
        """,
    )
    for table in ("prompts", "runs", "serp_aio", "serp_organic", "llm_responses", "clusters"):
        add_column(conn, table, "market_id", "TEXT NOT NULL DEFAULT 'es'")
    add_column(conn, "prompts", "origin_prompt_id", "TEXT")
    add_column(conn, "chart_annotations", "market_id", "TEXT NOT NULL DEFAULT 'es'")
    add_column(conn, "saved_views", "market_id", "TEXT NOT NULL DEFAULT 'es'")
    add_column(conn, "research_sessions", "market_id", "TEXT NOT NULL DEFAULT 'es'")
    # Indexes only when the base tables exist (init_db may not have run yet).
    prompt_cols = _table_columns(conn, "prompts")
    run_cols = _table_columns(conn, "runs")
    if prompt_cols:
        execute(
            conn,
            "CREATE INDEX IF NOT EXISTS idx_prompts_market_status ON prompts(market_id, status)",
        )
    if run_cols:
        execute(
            conn,
            "CREATE INDEX IF NOT EXISTS idx_runs_market_started ON runs(market_id, started_at)",
        )
    _ensure_competitors_market_key(conn)
    add_column(conn, "brands", "setup_confirmed_at", "TEXT")
    add_column(conn, "markets", "setup_confirmed_at", "TEXT")
    _seed_brand_and_base(conn)
    _backfill_setup_confirmed(conn)
    drop_unused_cloned_clusters(conn)
    reassign_market_prefixed_sessions(conn)
    if key:
        _MARKET_SCHEMA_READY.add(key)


def _backfill_setup_confirmed(conn: DbConnection) -> None:
    """Mark brand/base market confirmed for existing non-placeholder installs."""
    from aeo.disambiguation import normalize_domain

    placeholder_domains = frozenset({"", "acme.example", "example.com"})
    brand = fetch_one(conn, "SELECT * FROM brands ORDER BY created_at ASC LIMIT 1")
    if brand and not brand.get("setup_confirmed_at"):
        domain = normalize_domain(str(brand.get("domain") or ""))
        if domain and domain not in placeholder_domains:
            stamp = brand.get("created_at") or utc_now()
            execute(
                conn,
                "UPDATE brands SET setup_confirmed_at = ? WHERE brand_id = ?",
                (stamp, brand["brand_id"]),
            )
            brand = fetch_one(conn, "SELECT * FROM brands WHERE brand_id = ?", (brand["brand_id"],))
    market = fetch_one(conn, "SELECT * FROM markets WHERE market_id = ?", (BASE_MARKET_ID,))
    if market and not market.get("setup_confirmed_at"):
        brand_ok = bool(brand and brand.get("setup_confirmed_at"))
        usage = fetch_one(
            conn,
            """
            SELECT
              (SELECT COUNT(*) FROM prompts WHERE market_id = ?) +
              (SELECT COUNT(*) FROM runs WHERE market_id = ?) AS n
            """,
            (BASE_MARKET_ID, BASE_MARKET_ID),
        )
        has_usage = bool(usage and int(usage.get("n") or 0) > 0)
        if brand_ok or has_usage:
            stamp = market.get("created_at") or utc_now()
            execute(
                conn,
                "UPDATE markets SET setup_confirmed_at = ? WHERE market_id = ?",
                (stamp, BASE_MARKET_ID),
            )


def _seed_brand_and_base(conn: DbConnection) -> None:
    now = utc_now()
    existing_brand = fetch_one(conn, "SELECT brand_id FROM brands ORDER BY created_at ASC LIMIT 1")
    if not existing_brand:
        execute(
            conn,
            """
            INSERT INTO brands (brand_id, name, domain, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(brand_id) DO NOTHING
            """,
            (BRAND_ID, BRAND_NAME, BRAND_DOMAIN, now),
        )
        existing_brand = fetch_one(conn, "SELECT brand_id FROM brands WHERE brand_id = ?", (BRAND_ID,))
    brand_id = str((existing_brand or {}).get("brand_id") or BRAND_ID)
    existing = fetch_one(conn, "SELECT market_id FROM markets WHERE market_id = ?", (BASE_MARKET_ID,))
    if existing:
        return
    execute(
        conn,
        """
        INSERT INTO markets (
          market_id, brand_id, label, country_iso, language_code, language_name,
          location_name, location_code, gsc_country, is_base, status, cron_enabled,
          onboarding_mode, created_at, updated_at
        ) VALUES (?, ?, 'España', 'ES', 'es', 'Spanish', 'Spain', 2724, 'esp', 1, 'active', 1,
                  'base', ?, ?)
        """,
        (BASE_MARKET_ID, brand_id, now, now),
    )


def _table_columns(conn: DbConnection, table: str) -> set[str]:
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
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _pk_columns(conn: DbConnection, table: str) -> list[str]:
    if is_postgres():
        rows = fetch_all(
            conn,
            """
            SELECT a.attname AS name
            FROM pg_index i
            JOIN pg_attribute a
              ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)
            WHERE i.indrelid = ?::regclass AND i.indisprimary
            ORDER BY a.attnum
            """,
            (table,),
        )
        return [str(row["name"]) for row in rows]
    cols = []
    for row in conn.execute(f"PRAGMA table_info({table})").fetchall():
        if row[5]:
            cols.append((int(row[5]), row[1]))
    cols.sort()
    return [name for _, name in cols]


def _ensure_competitors_market_key(conn: DbConnection) -> None:
    cols = _table_columns(conn, "competitors")
    if not cols:
        return
    if "market_id" not in cols:
        add_column(conn, "competitors", "market_id", "TEXT NOT NULL DEFAULT 'es'")
    pk = _pk_columns(conn, "competitors")
    if "market_id" in pk and "domain" in pk:
        return
    if is_postgres():
        execute(conn, "ALTER TABLE competitors DROP CONSTRAINT IF EXISTS competitors_pkey")
        execute(conn, "ALTER TABLE competitors ADD PRIMARY KEY (market_id, domain)")
        return
    col_defs = {
        "market_id": "TEXT NOT NULL DEFAULT 'es'",
        "domain": "TEXT NOT NULL",
        "name": "TEXT",
        "status": "TEXT DEFAULT 'discovered'",
        "competitor_type": "TEXT",
        "first_seen": "TEXT",
        "last_seen": "TEXT",
        "clusters_json": "TEXT",
    }
    present = [name for name in col_defs if name in cols or name == "market_id"]
    execute(conn, "ALTER TABLE competitors RENAME TO competitors_legacy")
    execute(
        conn,
        f"""
        CREATE TABLE competitors (
          {", ".join(f"{name} {col_defs[name]}" for name in present)},
          PRIMARY KEY (market_id, domain)
        )
        """,
    )
    shared = [name for name in present if name != "market_id" and name in cols]
    select_market = "'es'" if "market_id" not in cols else "market_id"
    execute(
        conn,
        f"""
        INSERT INTO competitors (market_id, {", ".join(shared)})
        SELECT {select_market}, {", ".join(shared)} FROM competitors_legacy
        """,
    )
    execute(conn, "DROP TABLE competitors_legacy")


def list_markets(conn: DbConnection) -> list[dict[str, Any]]:
    ensure_market_schema(conn)
    return fetch_all(
        conn,
        """
        SELECT * FROM markets
        ORDER BY is_base DESC, label
        """,
    )


def get_market(conn: DbConnection, market_id: str) -> dict[str, Any] | None:
    ensure_market_schema(conn)
    return fetch_one(conn, "SELECT * FROM markets WHERE market_id = ?", (market_id,))


def require_market(conn: DbConnection, market_id: str | None = None) -> dict[str, Any]:
    mid = (market_id or current_market()).strip().lower()
    row = get_market(conn, mid)
    if not row:
        raise ValueError(f"Mercado desconocido: {mid}")
    return row


def assert_run_allowed(conn: DbConnection, market_id: str, *, scheduled: bool) -> dict[str, Any]:
    market = require_market(conn, market_id)
    if market_id != BASE_MARKET_ID and scheduled is False:
        pass
    if str(market.get("status") or "") != "active":
        raise ValueError(
            "El mercado está en revisión. Actívalo cuando los prompts estén listos; el cron sigue apagado."
        )
    if scheduled and not int(market.get("cron_enabled") or 0):
        raise ValueError(
            "El cron de este mercado está apagado hasta revisar el presupuesto. Lanza una corrida manual."
        )
    return market


def locale_for(conn: DbConnection, market_id: str, fallback: dict[str, Any] | None = None) -> dict[str, Any]:
    """Spain keeps the YAML locale. Other markets override location and language."""
    base = dict(fallback or {})
    if market_id == BASE_MARKET_ID:
        base.setdefault("location_name", "Spain")
        base.setdefault("language_code", "es")
        base["market_id"] = BASE_MARKET_ID
        return base
    market = require_market(conn, market_id)
    return {
        "market_id": market["market_id"],
        "location_name": market["location_name"],
        "language_code": market["language_code"],
        "language_name": market["language_name"],
        "location_code": int(market["location_code"]),
        "country_iso": market["country_iso"],
    }


def locale_for_prompt(conn: DbConnection, prompt: dict[str, Any], fallback: dict[str, Any] | None = None) -> dict[str, Any]:
    mid = str(prompt.get("market_id") or BASE_MARKET_ID).strip().lower() or BASE_MARKET_ID
    if mid == BASE_MARKET_ID:
        return locale_for(conn, BASE_MARKET_ID, fallback)
    try:
        return locale_for(conn, mid, fallback)
    except ValueError:
        return locale_for(conn, BASE_MARKET_ID, fallback)


def research_language_phrase(conn: DbConnection, market_id: str | None = None) -> str:
    """Spain keeps the historical instruction. Other markets name their language."""
    mid = market_id or current_market()
    if mid == BASE_MARKET_ID:
        return "en español de España"
    market = require_market(conn, mid)
    return f"en {market['language_name']} ({market['location_name']})"


def cluster_id_for_market(market_id: str, cluster_id: str) -> str:
    if market_id == BASE_MARKET_ID or not cluster_id:
        return cluster_id
    prefix = f"{market_id}__"
    if cluster_id.startswith(prefix):
        return cluster_id
    return f"{prefix}{cluster_id}"


def reassign_market_prefixed_sessions(conn: DbConnection) -> None:
    """Sessions opened on a cloned group before market_id existed landed in Spain.

    A cluster id ``it__brand`` belongs to Italy. Move those rows off the base market.
    """
    prefix = (
        "split_part(cluster, '__', 1)"
        if is_postgres()
        else "substr(cluster, 1, instr(cluster, '__') - 1)"
    )
    execute(
        conn,
        f"""
        UPDATE research_sessions
        SET market_id = {prefix}
        WHERE cluster LIKE '%__%'
          AND COALESCE(market_id, 'es') = 'es'
          AND {prefix} <> 'es'
          AND length({prefix}) = 2
        """,
    )


def drop_unused_cloned_clusters(conn: DbConnection) -> None:
    """Remove non-base groups that no prompt of that market uses.

    A from-zero market used to receive a full copy of Spain's catalog.
    Those empty copies go away on the next schema check.
    """
    execute(
        conn,
        """
        DELETE FROM clusters
        WHERE COALESCE(market_id, 'es') <> 'es'
          AND NOT EXISTS (
            SELECT 1 FROM prompts p
            WHERE p.cluster = clusters.cluster_id
              AND COALESCE(p.market_id, 'es') = COALESCE(clusters.market_id, 'es')
          )
        """,
    )


def clone_clusters(
    conn: DbConnection,
    market_id: str,
    only_ids: set[str] | None = None,
) -> int:
    """Copy base groups into a market. only_ids limits the copy to those source ids."""
    if market_id == BASE_MARKET_ID:
        return 0
    rows = fetch_all(
        conn,
        """
        SELECT cluster_id, label, terms_json, sort_order
        FROM clusters
        WHERE COALESCE(market_id, 'es') = ?
        """,
        (BASE_MARKET_ID,),
    )
    now = utc_now()
    copied = 0
    for row in rows:
        source = str(row["cluster_id"] or "")
        if only_ids is not None and source not in only_ids:
            continue
        target = cluster_id_for_market(market_id, source)
        if not target:
            continue
        exists = fetch_one(conn, "SELECT 1 AS ok FROM clusters WHERE cluster_id = ?", (target,))
        if exists:
            continue
        execute(
            conn,
            """
            INSERT INTO clusters (cluster_id, label, terms_json, sort_order, market_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                target,
                row["label"],
                json_db_value(row.get("terms_json") if row.get("terms_json") is not None else []),
                int(row.get("sort_order") or 0),
                market_id,
                now,
                now,
            ),
        )
        copied += 1
    return copied


def _copy_runtime_config(conn: DbConnection, market_id: str) -> None:
    """Per-market thresholds. Spain keeps reading system_config, not these rows."""
    from aeo.system_config import get_config_value

    keys = (
        "alert_sov_drop_pp",
        "alert_rival_rise_pp",
        "alert_coverage_min",
        "alert_dfs_errors",
        "alert_budget_pct",
        "gap_excluded_domains",
        "vp_sov_target",
        "vp_sov_extra_mile",
        "vp_window_weeks",
    )
    now = utc_now()
    for key in keys:
        value = get_config_value(key, conn)
        if value is None:
            continue
        execute(
            conn,
            """
            INSERT INTO market_config (market_id, key, value, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(market_id, key) DO NOTHING
            """,
            (market_id, key, json.dumps(value), now),
        )


def market_config_value(conn: DbConnection, market_id: str, key: str) -> Any | None:
    if market_id == BASE_MARKET_ID:
        return None
    row = fetch_one(
        conn,
        "SELECT value FROM market_config WHERE market_id = ? AND key = ?",
        (market_id, key),
    )
    if not row:
        return None
    raw = row.get("value")
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw
    return raw


async def _translate_text(text: str, market: dict[str, Any]) -> tuple[str, bool]:
    from aeo.openrouter_client import OpenRouterClient

    client = OpenRouterClient()
    if not getattr(client, "configured", False):
        return text, False
    raw = await client.chat_completion(
        [
            {
                "role": "system",
                "content": (
                    f"Traduce al {market['language_name']} de {market['location_name']} "
                    "un prompt de monitorización. Devuelve solo el texto traducido, sin comillas."
                ),
            },
            {"role": "user", "content": text},
        ],
        prefer_cheap=True,
        max_tokens=400,
    )
    translated = (raw or "").strip().strip('"')
    if not translated:
        return text, False
    return translated, True


def _validate_seed_ids(conn: DbConnection, seed_ids: list[str]) -> list[dict[str, Any]]:
    if not seed_ids:
        raise ValueError("Elige al menos un prompt del mercado base, o empieza de cero.")
    unique = list(dict.fromkeys(item.strip() for item in seed_ids if item and item.strip()))
    marks = ", ".join("?" for _ in unique)
    rows = fetch_all(
        conn,
        f"""
        SELECT * FROM prompts
        WHERE prompt_id IN ({marks})
          AND status = 'active'
          AND COALESCE(market_id, 'es') = ?
        """,
        (*unique, BASE_MARKET_ID),
    )
    found = {row["prompt_id"] for row in rows}
    missing = [item for item in unique if item not in found]
    if missing:
        raise ValueError(f"Prompts que no están en el mercado base: {missing}")
    return rows


async def create_market(
    conn: DbConnection,
    *,
    market_id: str,
    label: str,
    country_iso: str,
    language_code: str,
    language_name: str,
    location_name: str,
    location_code: int | None = None,
    gsc_country: str | None = None,
    onboarding: str = "research",
    seed_prompt_ids: list[str] | None = None,
) -> dict[str, Any]:
    ensure_market_schema(conn)
    mid = market_id.strip().lower()
    if not MARKET_ID_RE.match(mid):
        raise ValueError("El id de mercado son dos letras, por ejemplo it.")
    if mid == BASE_MARKET_ID or get_market(conn, mid):
        raise ValueError(f"El mercado {mid} ya existe.")
    mode = (onboarding or "research").strip().lower()
    if mode not in ONBOARDING_MODES:
        raise ValueError("onboarding debe ser translate, research o translate_and_research.")
    country = country_iso.strip().upper()
    if country == "UK":
        country = "GB"
    if len(country) != 2:
        raise ValueError("country_iso debe ser ISO-3166 alpha-2.")
    code = int(location_code if location_code is not None else LOCATION_CODES.get(country) or 0)
    if code <= 0:
        raise ValueError("Falta location_code de DataForSEO.")
    seeds = _validate_seed_ids(conn, seed_prompt_ids or []) if mode != "research" else []
    now = utc_now()
    execute(
        conn,
        """
        INSERT INTO markets (
          market_id, brand_id, label, country_iso, language_code, language_name,
          location_name, location_code, gsc_country, is_base, status, cron_enabled,
          onboarding_mode, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'review', 0, ?, ?, ?)
        """,
        (
            mid,
            BRAND_ID,
            label.strip(),
            country,
            language_code.strip().lower(),
            language_name.strip(),
            location_name.strip(),
            code,
            (gsc_country or "").strip().lower() or None,
            mode,
            now,
            now,
        ),
    )
    market = require_market(conn, mid)
    if mode != "research":
        wanted = {str(source.get("cluster") or "") for source in seeds if source.get("cluster")}
        clone_clusters(conn, mid, only_ids=wanted)
    _copy_runtime_config(conn, mid)
    translated: list[dict[str, Any]] = []
    for source in seeds:
        text, done = await _translate_text(str(source.get("text") or ""), market)
        child_id = f"{mid}_{source['prompt_id']}"
        cluster = cluster_id_for_market(mid, str(source.get("cluster") or ""))
        execute(
            conn,
            """
            INSERT INTO prompts (
              prompt_id, cluster, text, type, status, source,
              cohort, country, market_id, origin_prompt_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'candidate', ?, 'd2_base', ?, ?, ?, ?, ?)
            """,
            (
                child_id,
                cluster,
                text,
                source.get("type") or "both",
                "translated" if done else "seed_untranslated",
                country,
                mid,
                source["prompt_id"],
                now,
                now,
            ),
        )
        translated.append(
            {
                "prompt_id": child_id,
                "origin_prompt_id": source["prompt_id"],
                "translated": done,
                "text": text,
            }
        )
    return {
        "market": get_market(conn, mid),
        "onboarding": mode,
        "seeded": translated,
        "research_next": mode in {"research", "translate_and_research"},
        "cron_enabled": False,
        "status": "review",
    }


def activate_market(conn: DbConnection, market_id: str, *, promote_candidates: bool = True) -> dict[str, Any]:
    market = require_market(conn, market_id)
    if market_id == BASE_MARKET_ID:
        return market
    now = utc_now()
    if promote_candidates:
        execute(
            conn,
            """
            UPDATE prompts
            SET status = 'active', updated_at = ?
            WHERE market_id = ? AND status = 'candidate'
            """,
            (now, market_id),
        )
    execute(
        conn,
        """
        UPDATE markets
        SET status = 'active', cron_enabled = 0, updated_at = ?
        WHERE market_id = ?
        """,
        (now, market_id),
    )
    return require_market(conn, market_id)


def set_market_cron(conn: DbConnection, market_id: str, enabled: bool) -> dict[str, Any]:
    market = require_market(conn, market_id)
    if market_id == BASE_MARKET_ID and not enabled:
        raise ValueError("El mercado base mantiene el cron.")
    if enabled and str(market.get("status")) != "active":
        raise ValueError("Activa el mercado antes de encender el cron.")
    execute(
        conn,
        "UPDATE markets SET cron_enabled = ?, updated_at = ? WHERE market_id = ?",
        (1 if enabled else 0, utc_now(), market_id),
    )
    return require_market(conn, market_id)


def market_fact_filter(alias: str = "") -> str:
    """Drop rows that belong to a non-base run. Base rows and legacy rows stay."""
    prefix = f"{alias}." if alias else ""
    return (
        "NOT EXISTS (SELECT 1 FROM runs r_mkt "
        f"WHERE r_mkt.run_id = {prefix}run_id "
        "AND COALESCE(r_mkt.market_id, 'es') <> 'es')"
    )


def market_kpi_payload(
    conn: DbConnection,
    market_id: str,
    *,
    grain: str = "week",
    period: str | None = None,
    cohort: str | None = None,
) -> dict[str, Any]:
    """KPIs of one non-base market. Does not read the Spain SoV views."""
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    market = require_market(conn, market_id)
    cohort_key = normalize_cohort(cohort or DEFAULT_COHORT)
    if market_id != BASE_MARKET_ID and cohort_key == "q4_geo":
        raise ValueError("q4_geo pertenece al mercado España.")
    period_sql = week_expr("snapshot_date") if grain == "week" else month_expr("snapshot_date")
    params: list[Any] = [market_id, cohort_key]
    period_clause = ""
    if period:
        period_clause = f" AND {period_sql} = ?"
        params.append(period)
    engines = fetch_all(
        conn,
        f"""
        SELECT engine,
               COUNT(*) AS responses,
               SUM(CASE WHEN brand_mentioned = 1 OR brand_cited = 1 THEN 1 ELSE 0 END) AS visible
        FROM llm_responses
        WHERE prompt_id IN (
          SELECT prompt_id FROM prompts WHERE market_id = ? AND COALESCE(cohort, 'd2_base') = ?
        )
        {period_clause}
        GROUP BY engine
        """,
        tuple(params),
    )
    serp = fetch_one(
        conn,
        f"""
        SELECT COUNT(*) AS prompts,
               SUM(CASE WHEN brand_cited = 1 THEN 1 ELSE 0 END) AS cited
        FROM serp_aio
        WHERE prompt_id IN (
          SELECT prompt_id FROM prompts WHERE market_id = ? AND COALESCE(cohort, 'd2_base') = ?
        )
        {period_clause}
        """,
        tuple(params),
    ) or {}
    engine_rows = []
    for row in engines:
        responses = int(row.get("responses") or 0)
        visible = int(row.get("visible") or 0)
        engine_rows.append(
            {
                "engine": row.get("engine"),
                "prompts": responses,
                "prompts_visible": visible,
                "presence_rate": (visible / responses) if responses else 0.0,
            }
        )
    prompts_n = int((serp or {}).get("prompts") or 0)
    cited = int((serp or {}).get("cited") or 0)
    return {
        "scope": "market",
        "market_id": market_id,
        "market_label": market.get("label"),
        "grain": grain,
        "period": period,
        "cohort": cohort_key,
        "totals": {
            "prompts": prompts_n,
            "brand_cited": cited,
            "presence_rate": (cited / prompts_n) if prompts_n else 0.0,
        },
        "engines": engine_rows,
    }


def paired_prompts(conn: DbConnection, *, period: str | None = None, grain: str = "week") -> list[dict[str, Any]]:
    """Same intent across markets. Gemini and AI Mode stay out of this block."""
    rows = fetch_all(
        conn,
        """
        SELECT c.prompt_id, c.text, c.market_id, c.origin_prompt_id, b.text AS base_text
        FROM prompts c
        JOIN prompts b ON b.prompt_id = c.origin_prompt_id
        WHERE c.origin_prompt_id IS NOT NULL
          AND c.market_id <> 'es'
        ORDER BY c.market_id, c.prompt_id
        """,
    )
    period_sql = week_expr("snapshot_date") if grain == "week" else month_expr("snapshot_date")
    out: list[dict[str, Any]] = []
    for row in rows:
        params: list[Any] = [row["prompt_id"], row["origin_prompt_id"]]
        period_clause = ""
        if period:
            period_clause = f" AND {period_sql} = ?"
            params.append(period)
        measures = fetch_all(
            conn,
            f"""
            SELECT prompt_id, engine, brand_mentioned, brand_cited, geo_applied
            FROM llm_responses
            WHERE prompt_id IN (?, ?)
              AND engine IN ('chat_gpt', 'chatgpt', 'perplexity')
              {period_clause}
            ORDER BY snapshot_date DESC
            """,
            tuple(params),
        )
        by_prompt: dict[str, dict[str, Any]] = {}
        for item in measures:
            key = f"{item['prompt_id']}|{item['engine']}"
            if key in by_prompt:
                continue
            by_prompt[key] = {
                "engine": item["engine"],
                "mentioned": int(item.get("brand_mentioned") or 0),
                "cited": int(item.get("brand_cited") or 0),
            }
        out.append(
            {
                "origin_prompt_id": row["origin_prompt_id"],
                "base_text": row["base_text"],
                "market_id": row["market_id"],
                "prompt_id": row["prompt_id"],
                "text": row["text"],
                "engines": list(by_prompt.values()),
            }
        )
    return out


def build_global_report(
    conn: DbConnection,
    *,
    grain: str = "week",
    period: str | None = None,
    cohort: str | None = None,
) -> dict[str, Any]:
    """Side-by-side markets. Presence is not summed across languages."""
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort
    from aeo.sov import get_global_kpis

    cohort_key = normalize_cohort(cohort or DEFAULT_COHORT)
    markets = list_markets(conn)
    columns: list[dict[str, Any]] = []
    for market in markets:
        if str(market.get("status")) not in {"active", "review"}:
            continue
        mid = str(market["market_id"])
        if mid == BASE_MARKET_ID:
            kpis = get_global_kpis(
                conn,
                week=period if grain == "week" else None,
                month=period if grain == "month" else None,
                cohort=cohort_key,
                market_id=BASE_MARKET_ID,
            )
            columns.append(
                {
                    "market_id": mid,
                    "label": market.get("label"),
                    "is_base": True,
                    "kpis": kpis,
                }
            )
            continue
        columns.append(
            {
                "market_id": mid,
                "label": market.get("label"),
                "is_base": False,
                "kpis": market_kpi_payload(
                    conn, mid, grain=grain, period=period, cohort=cohort_key
                ),
            }
        )
    resolved = period
    if not resolved:
        for column in columns:
            kpis = column.get("kpis") or {}
            resolved = kpis.get("week") or kpis.get("period") or kpis.get("month")
            if resolved:
                break
    return {
        "kind": "global",
        "grain": grain,
        "period": resolved,
        "cohort": cohort_key,
        "composition": "by_market",
        "narrative": {
            "headline": "Informe global por mercado",
            "tldr": (
                "Cada columna es un mercado. No se suman prompts de idiomas distintos en un solo SoV. "
                "El bloque emparejado compara el mismo intent solo donde hubo traducción."
            ),
            "wins": [],
            "losses": [],
            "actions": [],
        },
        "markdown": _global_markdown(columns),
        "markets": columns,
        "paired": paired_prompts(conn, period=str(resolved) if resolved else None, grain=grain),
        "paired_engines": sorted(PAIRED_ENGINES),
        "paired_excluded_engines": list(EXCLUDED_PAIRED_ENGINES),
        "kpis": None,
    }


def _global_markdown(columns: list[dict[str, Any]]) -> str:
    lines = ["# Informe global", "", "Los mercados no se suman.", ""]
    for column in columns:
        label = column.get("label") or column.get("market_id")
        kpis = column.get("kpis") or {}
        totals = (kpis.get("totals") or {}) if isinstance(kpis, dict) else {}
        rate = totals.get("presence_rate")
        if rate is None:
            rate = totals.get("share_of_voice")
        shown = f"{float(rate):.1%}" if isinstance(rate, (int, float)) else "—"
        lines.append(f"- {label}: presencia {shown}")
    return "\n".join(lines)


def build_market_executive(
    conn: DbConnection,
    market_id: str,
    *,
    grain: str = "week",
    period: str | None = None,
    cohort: str | None = None,
    composition: str = "lfl",
) -> dict[str, Any]:
    market = require_market(conn, market_id)
    kpis = market_kpi_payload(conn, market_id, grain=grain, period=period, cohort=cohort)
    label = market.get("label") or market_id
    period_shown = kpis.get("period") or period or "—"
    try:
        from aeo.brand_citations import brand_citation_report

        brand_citations = brand_citation_report(
            conn,
            grain=grain,
            period=period_shown if isinstance(period_shown, str) and period_shown != "—" else period,
            market_id=market_id,
        )
    except Exception:
        brand_citations = {"available": False, "status": "error"}
    markdown = f"# {label}\n\nPeriodo {period_shown}. Corpus aislado.\n"
    if brand_citations.get("available"):
        from aeo.reports import _brand_index_markdown

        markdown += "\n".join(_brand_index_markdown(brand_citations)) + "\n"
    return {
        "kind": "market",
        "grain": grain,
        "period": period_shown,
        "cohort": kpis.get("cohort"),
        "composition": composition,
        "market": {"market_id": market_id, "label": label},
        "snapshot": "period",
        "narrative": {
            "headline": f"{label}",
            "tldr": f"Informe de {label}. No incluye datos de otros mercados.",
            "wins": [],
            "losses": [],
            "actions": [],
        },
        "markdown": markdown,
        "brand_citations": brand_citations,
        "kpis": kpis,
        "paired": paired_prompts(conn, period=period, grain=grain)
        if market_id != BASE_MARKET_ID
        else [],
    }
