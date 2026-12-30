from __future__ import annotations

import logging
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(
            str(Path(__file__).resolve().parent.parent.parent / ".env"),
            ".env",
        ),
        extra="ignore",
    )

    dataforseo_login: str = ""
    dataforseo_password: str = ""
    aeo_api_key: str = ""
    aeo_admin_key: str = ""
    # Dashboard user auth (email/password). Bootstrap only when app_users is empty.
    aeo_bootstrap_admin_email: str = ""
    aeo_bootstrap_admin_password: str = ""
    # Optional break-glass recovery code for beta (no email). Accepted by /api/auth/recovery.
    aeo_recovery_code: str = ""
    # Brand identity (owned domain, mention needle, base market).
    brand_id: str = "acme"
    brand_name: str = "Acme"
    brand_domain: str = "acme.example"
    base_market_id: str = "es"
    auth_allowed_domains: str = "example.com"
    auth_session_days: int = 14
    auth_cookie_secure: bool = False
    aeo_require_user_session: bool = True
    aeo_allow_anonymous: bool = False
    aeo_trusted_proxies: str = ""
    aeo_install_token: str = ""
    aeo_demo_mode: bool = False
    aeo_env: str = ""
    cors_origins: str = ""
    database_url: str = ""
    db_path: str = "/data/aeo.db"
    weekly_budget_eur: float = 25.0
    daily_budget_eur: float = 5.0
    monthly_budget_usd: float = 100.0
    run_cron: str = "0 6 * * 1"
    run_cron_weekly: str = "0 6 * * 1"
    run_cron_monthly_primary: str = "0 6 28-31 * *"
    run_cron_monthly_fallback: str = "0 6 1 * *"
    run_cron_weekly_report: str = "0 9 * * 1"
    # Legacy (daily SERP / weekly LLM) — kept for env compat; not used by crontab.
    run_cron_serp: str = "0 6 * * *"
    run_cron_llm: str = "0 6 * * 1"
    serp_method: str = "live"
    position_decay: str = "linear"
    llm_reformulate_model: str = "gpt-4o"
    # DataForSEO ChatGPT / Gemini llm_responses model_name (account-specific availability).
    llm_chatgpt_model: str = "gpt-4.1"
    llm_gemini_model: str = "gemini-2.5-flash"
    # OpenRouter — research LLM (reformulate / reverse prompts). Not used for run ingestion.
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model_cheap: str = "openai/gpt-4o-mini"
    openrouter_model_default: str = "openai/gpt-4o-mini"
    # Opportunity classify/enrich primary model (eco). Fallback: openrouter_model_default → DFS Gemini.
    openrouter_model_opp: str = "qwen/qwen-2.5-7b-instruct"
    aeo_public_base_url: str = ""
    # Standard SERP queue poll budget (interval × attempts ≈ max wait per keyword).
    serp_poll_interval_s: float = 3.0
    serp_poll_max_attempts: int = 400  # up to ~20 min per keyword (+ one same-id extension)
    # Orphan running→partial only after this many minutes without progress heartbeat.
    run_stale_minutes: int = 30
    # In-run parallelism (single active run still enforced). Keep low for Standard queue.
    serp_concurrency: int = 2
    llm_concurrency: int = 2
    # Cap concurrent Gemini calls separately (third-party 50301 rate limits).
    llm_gemini_concurrency: int = 1
    # After first SERP/LLM pass, retry still-missing prompts up to this many extra rounds.
    run_auto_retry_max: int = 3
    run_auto_retry_pause_s: float = 5.0
    # Alerts (Slack webhook and/or SMTP). Also overridable via system_config / Sistema UI.
    slack_webhook_url: str = ""
    alert_email_to: str = ""
    alert_email_from: str = ""
    alert_sov_drop_pp: float = 5
    alert_rival_rise_pp: float = 5
    alert_coverage_min: float = 0.9
    alert_dfs_errors: int = 1
    alert_budget_pct: float = 80
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    # Post-run opportunity generation: enrich titles/actions via DFS LLM (1 call/run).
    opp_llm_enrich: bool = True
    opp_generate_limit: int = 20
    config_dir: Path = Path("/app/config")

    @field_validator(
        "dataforseo_login",
        "dataforseo_password",
        "aeo_api_key",
        "aeo_admin_key",
        "aeo_bootstrap_admin_email",
        "aeo_bootstrap_admin_password",
        "aeo_recovery_code",
        "aeo_install_token",
        "openrouter_api_key",
        mode="before",
    )
    @classmethod
    def strip_credentials(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    def model_post_init(self, __context: object) -> None:
        if not self.config_dir.exists():
            local = Path(__file__).resolve().parent.parent / "config"
            if local.exists():
                object.__setattr__(self, "config_dir", local)

    # Cost estimates (USD)
    serp_standard_aio_unit: float = 0.0012
    serp_live_aio_unit: float = 0.004
    llm_response_unit: float = 0.035
    # Detail rows kept from LLM Mentions search_mentions each weekly snapshot.
    # The API bills $0.001 per returned row on top of $0.10 per task.
    brand_citations_max_rows: int = 1000
    eur_usd_rate: float = 1.08

    @property
    def serp_unit_cost(self) -> float:
        return self.serp_live_aio_unit if self.serp_method == "live" else self.serp_standard_aio_unit

    @property
    def weekly_budget_usd(self) -> float:
        return self.weekly_budget_eur * self.eur_usd_rate

    @property
    def daily_budget_usd(self) -> float:
        return self.daily_budget_eur * self.eur_usd_rate

    @property
    def monthly_budget_usd_effective(self) -> float:
        return self.monthly_budget_usd


# Guard de re-entrada: load_all_config() -> db_session -> get_connection()
# vuelve a llamar get_settings() durante la PRIMERA resolución (lru_cache aún
# vacía). Sin la guarda el ciclo revienta en RecursionError; como salta con el
# stack profundo de uvicorn, el except lo traga en el nivel exterior y cachea
# para siempre una instancia SIN overrides de system_config (bug 26-oct-26:
# budget mensual congelado al valor de env pese a PATCH admin correcto).
_overrides_in_progress = False


def _apply_db_overrides(settings: Settings) -> None:
    global _overrides_in_progress
    if _overrides_in_progress:
        # Ciclo bootstrap: la llamada interior se resuelve solo con env;
        # la exterior (la original) completará y pisará la cache con overrides.
        return
    _overrides_in_progress = True
    try:
        from aeo.system_config import load_all_config

        for key, value in load_all_config().items():
            if hasattr(settings, key):
                object.__setattr__(settings, key, value)
    except Exception:  # noqa: BLE001 — nunca romper el arranque por config
        logger.warning("system_config overrides no aplicados", exc_info=True)
    finally:
        _overrides_in_progress = False


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    _apply_db_overrides(settings)
    return settings


def clear_settings_cache() -> None:
    get_settings.cache_clear()


def load_yaml(name: str) -> dict[str, Any]:
    path = get_settings().config_dir / name
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_prompts_config() -> dict[str, Any]:
    return load_yaml("prompts.yaml")


def load_denylist() -> set[str]:
    data = load_yaml("denylist.yaml")
    domains = data.get("domains") or []
    return {normalize_domain_config(d) for d in domains}


def load_gap_excluded_domains(conn: Any | None = None) -> set[str]:
    """Domains excluded from gap rival / opportunity rival selection.

    Union of file denylist + runtime `gap_excluded_domains` config.
    """
    from aeo.system_config import get_config_value

    excluded = set(load_denylist())
    extra = get_config_value("gap_excluded_domains", conn=conn)
    if isinstance(extra, list):
        for d in extra:
            if d:
                excluded.add(normalize_domain_config(str(d)))
    elif isinstance(extra, str) and extra.strip():
        for part in re.split(r"[\n,;]+", extra):
            if part.strip():
                excluded.add(normalize_domain_config(part.strip()))
    return excluded


def normalize_domain_config(domain: str) -> str:
    d = domain.lower().strip()
    if d.startswith("www."):
        d = d[4:]
    return d


def brand_anchors() -> list[str]:
    cfg = load_prompts_config()
    defaults = cfg.get("defaults") or {}
    return list(defaults.get("brand_anchors") or [])


def cluster_terms(cluster_id: str, conn: Any | None = None) -> list[str]:
    """Return seed terms from SQLite cluster catalog (falls back to YAML)."""
    if conn is not None and cluster_id:
        from aeo.clusters import get_cluster

        row = get_cluster(conn, cluster_id)
        if row and row.get("terms"):
            return list(row["terms"])

    cfg = load_prompts_config()
    for cluster in cfg.get("clusters") or []:
        if cluster.get("id") == cluster_id:
            return list(cluster.get("terms") or [])
    return []
