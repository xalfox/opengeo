from __future__ import annotations

import json
import re
from typing import Any

from aeo.db import db_session, execute, fetch_all, fetch_one, utc_now

# Keys editable at runtime via the admin UI (stored in DB, override env).
RUNTIME_KEYS = frozenset(
    {
        "dataforseo_login",
        "dataforseo_password",
        "weekly_budget_eur",
        "daily_budget_eur",
        "monthly_budget_usd",
        "run_cron_weekly",
        "run_cron_monthly_primary",
        "run_cron_monthly_fallback",
        "run_cron_weekly_report",
        # Legacy keys kept so old admin payloads / DB rows still validate.
        "run_cron_serp",
        "run_cron_llm",
        "serp_method",
        "llm_reformulate_model",
        "slack_webhook_url",
        "alert_email_to",
        "alert_email_from",
        "alert_sov_drop_pp",
        "alert_rival_rise_pp",
        "alert_coverage_min",
        "alert_dfs_errors",
        "alert_budget_pct",
        "smtp_host",
        "smtp_port",
        "smtp_user",
        "smtp_password",
        "gap_excluded_domains",
        "opportunity_owner_defaults",
        "vp_sov_target",
        "vp_sov_extra_mile",
        "vp_window_weeks",
        "vp_brand_visibility_target",
        "auth_allowed_domains",
        "auth_session_days",
        "aeo_api_key",
        "google_ai_mode_enabled",
    }
)

SECRET_KEYS = frozenset(
    {"dataforseo_password", "smtp_password", "slack_webhook_url", "aeo_api_key"}
)
MASKED_KEYS = frozenset(
    {
        "dataforseo_login",
        "dataforseo_password",
        "smtp_password",
        "slack_webhook_url",
        "aeo_api_key",
    }
)

CRON_RE = re.compile(r"^(\S+\s+){4}\S+$")

FLOAT_KEYS = frozenset(
    {
        "weekly_budget_eur",
        "daily_budget_eur",
        "monthly_budget_usd",
        "vp_sov_target",
        "vp_sov_extra_mile",
        "vp_brand_visibility_target",
    }
)
INT_KEYS = frozenset({"smtp_port", "vp_window_weeks", "auth_session_days"})
LIST_KEYS = frozenset({"gap_excluded_domains", "auth_allowed_domains"})


def mask_secret(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if "@" in value:
        local, _, domain = value.partition("@")
        if len(local) <= 1:
            masked_local = "*"
        else:
            masked_local = f"{local[0]}***"
        return f"{masked_local}@{domain}"
    if len(value) <= 4:
        return "***"
    return f"{value[:2]}***{value[-2:]}"


def validate_config_key(key: str, value: Any) -> Any:
    if key not in RUNTIME_KEYS:
        raise ValueError(f"Unknown config key '{key}'")
    if key == "gap_excluded_domains":
        from aeo.settings import normalize_domain_config

        if isinstance(value, str):
            parts = re.split(r"[\n,;]+", value)
            domains = [p.strip() for p in parts if p.strip()]
        elif isinstance(value, list):
            domains = [str(p).strip() for p in value if str(p).strip()]
        else:
            raise ValueError("gap_excluded_domains must be a list or comma/newline-separated string")
        return sorted({normalize_domain_config(d) for d in domains})
    if key == "opportunity_owner_defaults":
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return {"by_type": {}, "by_cluster": {}}
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError("opportunity_owner_defaults must be valid JSON") from exc
        elif isinstance(value, dict):
            data = value
        else:
            raise ValueError("opportunity_owner_defaults must be a JSON object")
        if not isinstance(data, dict):
            raise ValueError("opportunity_owner_defaults must be a JSON object")
        by_type = data.get("by_type") or {}
        by_cluster = data.get("by_cluster") or {}
        if not isinstance(by_type, dict) or not isinstance(by_cluster, dict):
            raise ValueError("opportunity_owner_defaults needs by_type and by_cluster objects")
        return {
            "by_type": {str(k): str(v).strip() for k, v in by_type.items() if str(v).strip()},
            "by_cluster": {
                str(k): str(v).strip() for k, v in by_cluster.items() if str(v).strip()
            },
        }
    if key in (
        "run_cron_weekly",
        "run_cron_monthly_primary",
        "run_cron_monthly_fallback",
        "run_cron_weekly_report",
        "run_cron_serp",
        "run_cron_llm",
    ):
        text = str(value).strip()
        if not CRON_RE.match(text):
            raise ValueError(f"Invalid cron expression: {text!r}")
        return text
    if key in ("vp_sov_target", "vp_sov_extra_mile", "vp_brand_visibility_target"):
        num = float(value)
        if not 0 < num <= 1:
            raise ValueError(f"{key} must be a fraction in (0, 1]")
        return num
    if key == "vp_window_weeks":
        num = int(value)
        if num < 4 or num > 24:
            raise ValueError("vp_window_weeks must be between 4 and 24")
        return num
    if key == "auth_session_days":
        num = int(value)
        if num < 1 or num > 90:
            raise ValueError("auth_session_days must be between 1 and 90")
        return num
    if key == "auth_allowed_domains":
        if isinstance(value, str):
            parts = re.split(r"[\n,;]+", value)
            domains = [p.strip().lower().lstrip("@") for p in parts if p.strip()]
        elif isinstance(value, list):
            domains = [str(p).strip().lower().lstrip("@") for p in value if str(p).strip()]
        else:
            raise ValueError("auth_allowed_domains must be a list or comma/newline-separated string")
        if not domains:
            raise ValueError("auth_allowed_domains cannot be empty")
        return sorted(set(domains))
    if key == "serp_method":
        text = str(value).strip().lower()
        if text not in ("live", "standard"):
            raise ValueError("serp_method must be 'live' or 'standard'")
        return text
    if key in FLOAT_KEYS:
        num = float(value)
        if num <= 0:
            raise ValueError(f"{key} must be positive")
        return num
    if key in INT_KEYS:
        num = int(value)
        if num <= 0:
            raise ValueError(f"{key} must be positive")
        return num
    text = str(value).strip()
    if key == "dataforseo_login" and not text:
        raise ValueError("dataforseo_login cannot be empty")
    if key == "dataforseo_password" and not text:
        raise ValueError("dataforseo_password cannot be empty")
    if key == "aeo_api_key":
        if not text:
            raise ValueError("aeo_api_key cannot be empty")
        if len(text) < 16:
            raise ValueError("aeo_api_key must be at least 16 characters")
        return text
    if key == "llm_reformulate_model" and not text:
        raise ValueError("llm_reformulate_model cannot be empty")
    if key == "slack_webhook_url" and text and not text.startswith("https://"):
        raise ValueError("slack_webhook_url must be an https URL")
    return text


def ensure_system_config(conn: Any) -> None:
    """Idempotent table creation — sqlite test DBs / fresh installs can lag
    behind schema.postgres.sql."""
    execute(
        conn,
        "CREATE TABLE IF NOT EXISTS system_config ("
        "key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)",
    )


def load_all_config(conn: Any | None = None) -> dict[str, Any]:
    if conn is not None:
        ensure_system_config(conn)
        rows = fetch_all(conn, "SELECT key, value FROM system_config")
        return {row["key"]: _decode_value(row["key"], row["value"]) for row in rows}

    with db_session() as session:
        try:
            rows = fetch_all(session, "SELECT key, value FROM system_config")
        except Exception:
            return {}
        return {row["key"]: _decode_value(row["key"], row["value"]) for row in rows}


def get_config_value(key: str, conn: Any | None = None) -> Any | None:
    if conn is not None:
        ensure_system_config(conn)
        row = fetch_one(conn, "SELECT value FROM system_config WHERE key = ?", (key,))
        if not row:
            return None
        return _decode_value(key, row["value"])

    with db_session() as session:
        try:
            row = fetch_one(session, "SELECT value FROM system_config WHERE key = ?", (key,))
        except Exception:
            return None
        if not row:
            return None
        return _decode_value(key, row["value"])


def set_config_value(key: str, value: Any, conn: Any | None = None) -> None:
    normalized = validate_config_key(key, value)
    encoded = json.dumps(normalized)
    if key in SECRET_KEYS and isinstance(normalized, str) and normalized:
        from aeo.crypto_box import wrap_secret

        encoded = json.dumps(wrap_secret(normalized))
    now = utc_now()

    def _write(session: Any) -> None:
        ensure_system_config(session)
        execute(
            session,
            """
            INSERT INTO system_config (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, encoded, now),
        )

    if conn is not None:
        _write(conn)
        return
    with db_session() as session:
        _write(session)


def set_config_values(values: dict[str, Any], conn: Any | None = None) -> None:
    if conn is not None:
        for key, value in values.items():
            set_config_value(key, value, conn=conn)
        return
    with db_session() as session:
        for key, value in values.items():
            set_config_value(key, value, conn=session)


def public_config_snapshot(settings: Any) -> dict[str, Any]:
    overrides = load_all_config()
    out: dict[str, Any] = {}
    for key in sorted(RUNTIME_KEYS):
        env_val = getattr(settings, key, None)
        effective = overrides.get(key, env_val)
        if key in SECRET_KEYS:
            configured = bool(str(effective or "").strip())
            out[key] = {"configured": configured, "source": "db" if key in overrides else "env"}
            continue
        if key in MASKED_KEYS and key != "dataforseo_password":
            out[key] = {
                "value": mask_secret(str(effective or "")),
                "configured": bool(str(effective or "").strip()),
                "source": "db" if key in overrides else "env",
            }
            continue
        out[key] = {
            "value": effective,
            "source": "db" if key in overrides else "env",
        }
    return out


def _decode_value(key: str, raw: str) -> Any:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        value = raw
    if key in FLOAT_KEYS:
        return float(value)
    if key in INT_KEYS:
        return int(value)
    if key in LIST_KEYS:
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            return [p.strip() for p in re.split(r"[\n,;]+", value) if p.strip()]
        return []
    if key in SECRET_KEYS and isinstance(value, str):
        from aeo.crypto_box import unwrap_secret

        try:
            return unwrap_secret(value)
        except Exception:
            return value
    return value
