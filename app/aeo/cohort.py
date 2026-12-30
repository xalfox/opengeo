"""Cohort helpers: d2_base (frozen) vs q4_geo (parallel geolocalized).

ADR-62 / TSK-401 freeze: d2_base is the pre-2026-09-11 catalog.
Metrics and barridas must never sum cohorts.
"""
from __future__ import annotations

from typing import Any

COHORT_D2_BASE = "d2_base"
COHORT_Q4_GEO = "q4_geo"
COHORTS = frozenset({COHORT_D2_BASE, COHORT_Q4_GEO})
DEFAULT_COHORT = COHORT_D2_BASE

# Prompts created after this date (UTC date prefix) broke the D2 freeze (veredicto B).
D2_FREEZE_CREATED_AT_CUTOFF = "2026-09-11"

# ISO-3166 alpha-2 → DataForSEO SERP location_name (country-level).
# Only listed countries get geo_applied=true on SERP; others fall back to config locale.
COUNTRY_LOCATION_NAMES: dict[str, str] = {
    "ES": "Spain",
    "MX": "Mexico",
    "AR": "Argentina",
    "CO": "Colombia",
    "CL": "Chile",
    "PE": "Peru",
    "US": "United States",
    "GB": "United Kingdom",
    "UK": "United Kingdom",
    "DE": "Germany",
    "FR": "France",
    "IT": "Italy",
    "PT": "Portugal",
    "BR": "Brazil",
    "CA": "Canada",
    "AU": "Australia",
    "NL": "Netherlands",
    "BE": "Belgium",
    "CH": "Switzerland",
    "AT": "Austria",
    "IE": "Ireland",
    "PL": "Poland",
    "SE": "Sweden",
    "NO": "Norway",
    "DK": "Denmark",
    "FI": "Finland",
    "EC": "Ecuador",
    "UY": "Uruguay",
    "PY": "Paraguay",
    "BO": "Bolivia",
    "CR": "Costa Rica",
    "PA": "Panama",
    "GT": "Guatemala",
    "DO": "Dominican Republic",
}

# Engines where DataForSEO documents a country ISO geo param on llm_responses/live.
# Gemini: no country/location param on llm_responses/live → never geo_applied.
LLM_GEO_ISO_ENGINES = frozenset({"chat_gpt", "chatgpt", "perplexity"})


def normalize_cohort(value: str | None) -> str:
    raw = (value or DEFAULT_COHORT).strip().lower()
    if raw.startswith("gsc_discovery_"):
        return raw
    if raw not in COHORTS:
        raise ValueError(f"Invalid cohort {value!r}; expected one of {sorted(COHORTS)} or gsc_discovery_*")
    return raw


def normalize_country(value: str | None) -> str | None:
    if value is None:
        return None
    raw = str(value).strip().upper()
    if not raw:
        return None
    if raw == "UK":
        raw = "GB"
    if len(raw) != 2 or not raw.isalpha():
        raise ValueError(f"Invalid country ISO-3166 alpha-2: {value!r}")
    return raw


def location_name_for_country(country: str | None) -> str | None:
    code = normalize_country(country) if country else None
    if not code:
        return None
    return COUNTRY_LOCATION_NAMES.get(code)


def cohort_sql_predicate(column: str = "cohort", *, table_alias: str | None = None) -> str:
    """SQL fragment: COALESCE(alias.cohort, 'd2_base') = ?"""
    col = f"{table_alias}.{column}" if table_alias else column
    return f"COALESCE({col}, '{COHORT_D2_BASE}') = ?"


def attach_cohort_fields(prompt: dict[str, Any]) -> dict[str, Any]:
    """Ensure cohort/country keys exist on a prompt dict (defaults for legacy rows)."""
    out = dict(prompt)
    out["cohort"] = normalize_cohort(out.get("cohort") or DEFAULT_COHORT)
    country = out.get("country")
    out["country"] = normalize_country(country) if country else None
    return out


def apply_serp_geo(task: dict[str, Any], prompt: dict[str, Any]) -> bool:
    """Mutate SERP task with per-prompt location when country maps to a DFS location_name.

    Returns geo_applied.
    """
    loc = location_name_for_country(prompt.get("country"))
    if not loc:
        return False
    task["location_name"] = loc
    return True


def apply_llm_geo(task: dict[str, Any], prompt: dict[str, Any], engine: str) -> bool:
    """Mutate LLM task with documented DFS geo params only.

    - chat_gpt: web_search_country_iso_code (requires web_search)
    - perplexity: web_search_country_iso_code (Sonar)
    - gemini: no documented country param → False
    """
    country = normalize_country(prompt.get("country")) if prompt.get("country") else None
    if not country:
        return False
    eng = (engine or "").strip().lower()
    if eng not in LLM_GEO_ISO_ENGINES:
        return False
    if eng in ("chat_gpt", "chatgpt"):
        task["web_search"] = True
        task["web_search_country_iso_code"] = country
        return True
    if eng == "perplexity":
        task["web_search_country_iso_code"] = country
        return True
    return False


def estimate_q4_run_cost_usd(
    *,
    n_serp: int,
    n_llm_prompts: int,
    n_engines: int = 3,
    serp_unit: float,
    llm_unit: float,
) -> dict[str, float | int]:
    """Cost for a q4_geo run: one SERP call per serp-eligible row, LLM × engines."""
    n_llm_calls = n_llm_prompts * n_engines
    serp_cost = n_serp * serp_unit
    llm_cost = n_llm_calls * llm_unit
    return {
        "n_serp": n_serp,
        "n_llm_prompts": n_llm_prompts,
        "n_llm_calls": n_llm_calls,
        "n_engines": n_engines,
        "serp_unit_usd": serp_unit,
        "llm_unit_usd": llm_unit,
        "cost_estimated_usd": round(serp_cost + llm_cost, 4),
    }
