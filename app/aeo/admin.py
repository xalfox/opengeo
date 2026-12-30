from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

from aeo.db import (
    db_session,
    fetch_all,
    fetch_one,
    get_running_run,
    list_runs,
    monthly_spend_usd,
)
from aeo.dfs_client import DataForSEOClient, DataForSEOAuthError
from aeo.settings import clear_settings_cache, get_settings
from aeo.system_config import (
    MASKED_KEYS,
    RUNTIME_KEYS,
    load_all_config,
    mask_secret,
    public_config_snapshot,
    set_config_values,
    validate_config_key,
)
from aeo.sql_dialect import is_postgres, month_start_filter


def admin_key_required() -> str:
    settings = get_settings()
    return settings.aeo_admin_key or settings.aeo_api_key


def verify_admin_key(request: Request) -> None:
    """Require human session admin, or X-Admin-Key / X-API-Key matching admin key.

    Service identity from API key alone does **not** skip the admin key check
    (so rotating/exporting AEO_API_KEY still needs AEO_ADMIN_KEY or a logged-in admin).
    """
    user = getattr(request.state, "user", None)
    if user and user.get("role") == "admin" and not user.get("service"):
        return
    required = admin_key_required()
    if not required:
        return
    provided = (
        request.headers.get("x-admin-key")
        or request.headers.get("x-api-key")
        or ""
    )
    if not provided or len(provided) != len(required) or not secrets.compare_digest(provided, required):
        raise HTTPException(status_code=403, detail="Admin key required")


def admin_key_mode() -> str:
    settings = get_settings()
    if settings.aeo_admin_key:
        return "separate"
    if settings.aeo_api_key:
        return "shared"
    return "open"


async def test_dfs_credentials(login: str | None = None, password: str | None = None) -> dict[str, Any]:
    settings = get_settings()
    test_login = (login or settings.dataforseo_login).strip()
    test_password = (password or settings.dataforseo_password).strip()
    if not test_login or not test_password:
        return {"ok": False, "error": "Credenciales no configuradas"}

    client = DataForSEOClient(login=test_login, password=test_password)
    try:
        await client.ping()
        balance = await client.get_balance_usd()
    except DataForSEOAuthError as exc:
        return {"ok": False, "error": str(exc), "login_masked": mask_secret(test_login)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc), "login_masked": mask_secret(test_login)}
    finally:
        try:
            await client.aclose()
        except Exception:  # noqa: BLE001
            pass

    return {
        "ok": True,
        "login_masked": mask_secret(test_login),
        "balance_usd": balance,
    }




def _pending_queues(conn) -> dict:
    """Single source for Sistema + Prompts pending counts."""
    from aeo.db import fetch_one
    try:
        from aeo.llm_coverage import preview_llm_expansion
        prev = preview_llm_expansion(conn)
        llm_to_add = int(prev.get("to_add") or 0)
        llm_eligible = int(prev.get("eligible_now") or prev.get("eligible") or 0)
    except Exception:
        llm_to_add = 0
        llm_eligible = 0
    llm_measured = 0
    llm_catalog = 0
    llm_eligible_canon = llm_eligible
    llm_measured_week = None
    llm_measured_run_id = None
    llm_denom_note = None
    try:
        from aeo.llm_coverage import llm_denominator_snapshot

        snap = llm_denominator_snapshot(conn)
        llm_measured = int(snap.get("measured") or 0)
        llm_eligible_canon = int(snap.get("eligible") or 0)
        llm_catalog = int(snap.get("catalog") or 0)  # diagnostic (incl. serp)
        llm_measured_week = snap.get("week")
        llm_measured_run_id = snap.get("run_id")
        llm_denom_note = snap.get("note")
        # Prefer canonical eligible over expansion-pool eligible_now.
        llm_eligible = llm_eligible_canon or llm_eligible
    except Exception:
        llm_measured = 0
        llm_catalog = 0
    try:
        aio = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM serp_aio WHERE aio_content_status = 'async_pending'",
        )
        aio_n = int((aio or {}).get("n") or 0)
    except Exception:
        aio_n = 0
    return {
        "llm_expansion_to_add": llm_to_add,
        "llm_eligible": llm_eligible,
        "llm_catalog": llm_catalog,
        "llm_measured": llm_measured,
        "llm_measured_week": llm_measured_week,
        "llm_measured_run_id": llm_measured_run_id,
        "llm_coverage_ok": bool(llm_eligible and llm_measured >= llm_eligible),
        "llm_ratio_label": f"{llm_measured}/{llm_eligible}" if llm_eligible else None,
        "llm_denominator_note": llm_denom_note,
        "aio_async_pending": aio_n,
        "total": llm_to_add + aio_n,
    }

def build_admin_status() -> dict[str, Any]:
    settings = get_settings()
    with db_session() as conn:
        from aeo.markets import BASE_MARKET_ID, current_market

        market_id = current_market()
        prompt_rows = fetch_all(
            conn,
            """
            SELECT status, COUNT(*) AS n FROM prompts
            WHERE COALESCE(market_id, ?) = ?
            GROUP BY status
            """,
            (BASE_MARKET_ID, market_id),
        )
        prompt_counts = {row["status"]: int(row["n"]) for row in prompt_rows}
        cluster_row = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM clusters WHERE COALESCE(market_id, ?) = ?",
            (BASE_MARKET_ID, market_id),
        )
        last_run = fetch_one(
            conn,
            """
            SELECT * FROM runs
            WHERE COALESCE(market_id, ?) = ?
            ORDER BY started_at DESC LIMIT 1
            """,
            (BASE_MARKET_ID, market_id),
        )
        from aeo.markets import BASE_MARKET_ID, current_market

        running = get_running_run(conn)
        if running and str(running.get("market_id") or BASE_MARKET_ID) != current_market():
            running = None
        recent_runs = list_runs(conn, limit=5)
        spent = monthly_spend_usd(conn)
        month_runs = fetch_one(
            conn,
            f"""
            SELECT
              COALESCE(SUM(CASE
                WHEN source_run_id IS NULL OR source_run_id = '' THEN cost_estimated_usd
                ELSE 0
              END), 0) AS estimated,
              COALESCE(SUM(cost_actual_usd), 0) AS actual,
              SUM(CASE
                WHEN source_run_id IS NULL OR source_run_id = '' THEN 1
                ELSE 0
              END) AS n
            FROM runs
            WHERE {month_start_filter()}
              AND status IN ('ok', 'partial', 'running')
            """,
        )
        from aeo.canonical import derive_run_status, latest_complete_week

        complete_week = latest_complete_week(conn)
        week_health = derive_run_status(conn, complete_week) if complete_week else None
        research_row = fetch_one(
            conn,
            f"""
            SELECT COALESCE(SUM(cost_usd), 0) AS spent, COUNT(*) AS n
            FROM research_sessions
            WHERE {month_start_filter('created_at')}
            """,
        )

    with db_session() as conn:
        pending_queues = _pending_queues(conn)
    overrides = load_all_config()
    dfs_configured = bool(
        (overrides.get("dataforseo_login") or settings.dataforseo_login).strip()
        and (overrides.get("dataforseo_password") or settings.dataforseo_password).strip()
    )

    return {
        "system": {
            "api_version": "1.0.0",
            "db_backend": "postgresql" if is_postgres() else "sqlite",
            "db_status": "connected",
            "admin_key_mode": admin_key_mode(),
            "api_key_set": bool(settings.aeo_api_key),
            "admin_key_set": bool(admin_key_required()),
            "api_key": get_api_key_status(),
        },
        "prompts": {
            "active": prompt_counts.get("active", 0),
            "candidate": prompt_counts.get("candidate", 0),
            "archived": prompt_counts.get("archived", 0),
            "clusters": int((cluster_row or {}).get("n") or 0),
        },
        "executions": {
            "running": dict(running) if running else None,
            "last_run": dict(last_run) if last_run else None,
            "recent": [dict(r) for r in recent_runs],
        },
        "costs": {
            "monthly_spent_usd": round(spent, 4),
            "monthly_budget_usd": settings.monthly_budget_usd,
            "monthly_remaining_usd": round(max(settings.monthly_budget_usd - spent, 0), 4),
            "daily_budget_eur": settings.daily_budget_eur,
            "weekly_budget_eur": settings.weekly_budget_eur,
            "runs_this_month": {
                "count": int((month_runs or {}).get("n") or 0),
                "estimated_usd": round(float((month_runs or {}).get("estimated") or 0), 4),
                "actual_usd": round(float((month_runs or {}).get("actual") or 0), 4),
            },
            "research_this_month": {
                "count": int((research_row or {}).get("n") or 0),
                "spent_usd": round(float((research_row or {}).get("spent") or 0), 4),
            },
            "unit_costs": {
                "serp_usd": settings.serp_unit_cost,
                "llm_usd": settings.llm_response_unit,
                "serp_method": settings.serp_method,
            },
        },
        "dataforseo": {
            "configured": dfs_configured,
            "login_masked": mask_secret(
                str(overrides.get("dataforseo_login") or settings.dataforseo_login or "")
            ),
            "source": "db"
            if "dataforseo_login" in overrides or "dataforseo_password" in overrides
            else "env",
        },
        "cron": {
            "weekly": settings.run_cron_weekly,
            "monthly_primary": settings.run_cron_monthly_primary,
            "monthly_fallback": settings.run_cron_monthly_fallback,
            # Legacy aliases for older clients
            "serp": settings.run_cron_serp,
            "llm": settings.run_cron_llm,
            "requires_restart": False,
            "hot_reload": True,
        },
        "backup": read_backup_status(),
        "alerts": alert_channel_status(),
        "pending_queues": pending_queues,
        "monitoring": {
            "latest_complete_week": complete_week,
            "coverage": (week_health or {}).get("coverage"),
            "huecos": (week_health or {}).get("errors"),
            "error_events": (week_health or {}).get("error_events"),
            "threshold": (week_health or {}).get("threshold"),
            "status": (week_health or {}).get("derived"),
            "reason": (week_health or {}).get("reason"),
        },
    }


def read_backup_status() -> dict[str, Any]:
    """Status written by the backup container. No secrets."""
    path = Path(os.environ.get("BACKUP_STATUS_FILE", "/var/lib/aeo-backup/status.json"))
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            data = {"last_error": "status file unreadable"}
    configured = bool(data.get("configured")) or bool(
        os.environ.get("S3_BUCKET") and os.environ.get("S3_ACCESS_KEY")
    )
    return {
        "configured": configured,
        "cron": os.environ.get("BACKUP_CRON", "0 3 * * *"),
        "last_success": data.get("last_success"),
        "last_error": data.get("last_error"),
        "last_target": data.get("last_target"),
        "last_restore_ok": data.get("last_restore_ok"),
        "last_restore_rows": data.get("last_restore_rows"),
        "last_restore_error": data.get("last_restore_error"),
    }


def alert_channel_status() -> dict[str, Any]:
    from aeo.alerts import _alert_config

    cfg = _alert_config()
    slack = bool(cfg.get("slack_webhook_url"))
    email = bool(cfg.get("alert_email_to") and cfg.get("smtp_host"))
    return {"slack": slack, "email": email, "configured": slack or email}


def get_admin_config() -> dict[str, Any]:
    settings = get_settings()
    return {
        "config": public_config_snapshot(settings),
        "admin_key_mode": admin_key_mode(),
        "cron_requires_restart": False,
        "cron_hot_reload": True,
    }


def patch_admin_config(body: dict[str, Any], *, actor: str | None = None) -> dict[str, Any]:
    if not body:
        raise HTTPException(status_code=422, detail="No fields to update")

    unknown = set(body) - RUNTIME_KEYS
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown keys: {', '.join(sorted(unknown))}")

    if "dataforseo_password" in body and "dataforseo_login" not in body:
        raise HTTPException(
            status_code=422,
            detail="Updating dataforseo_password requires dataforseo_login in the same request",
        )

    validated: dict[str, Any] = {}
    for key, value in body.items():
        try:
            validated[key] = validate_config_key(key, value)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    with db_session() as conn:
        set_config_values(validated, conn=conn)
        from aeo.db import insert_audit_log

        insert_audit_log(
            conn,
            action="config.patch",
            actor=actor,
            detail={"keys": sorted(validated)},
        )

    clear_settings_cache()

    cron_keys = {
        "run_cron_weekly",
        "run_cron_monthly_primary",
        "run_cron_monthly_fallback",
        "run_cron_weekly_report",
        "run_cron_serp",
        "run_cron_llm",
    }
    cron_changed = bool(cron_keys & set(validated))
    schedule_reloaded = False
    schedule_error: str | None = None
    if cron_changed:
        try:
            from aeo.schedule import reload_supercronic

            reload_supercronic()
            schedule_reloaded = True
        except Exception as exc:  # noqa: BLE001
            schedule_error = str(exc)

    return {
        "status": "ok",
        "updated": sorted(validated.keys()),
        "requires_restart": cron_changed and not schedule_reloaded,
        "schedule_reloaded": schedule_reloaded,
        "schedule_error": schedule_error,
        "config": public_config_snapshot(get_settings()),
    }


async def update_dfs_credentials(login: str, password: str) -> dict[str, Any]:
    login = login.strip()
    password = password.strip()
    if not login or not password:
        raise HTTPException(status_code=422, detail="login and password are required")

    probe = await test_dfs_credentials(login, password)
    if not probe.get("ok"):
        raise HTTPException(status_code=422, detail=probe.get("error") or "Invalid credentials")

    with db_session() as conn:
        set_config_values(
            {"dataforseo_login": login, "dataforseo_password": password},
            conn=conn,
        )
        from aeo.db import insert_audit_log

        insert_audit_log(
            conn,
            action="config.dataforseo",
            detail={"login_masked": mask_secret(login)},
        )
    clear_settings_cache()

    return {
        "status": "ok",
        "login_masked": mask_secret(login),
        "balance_usd": probe.get("balance_usd"),
    }


def get_api_key_status() -> dict[str, Any]:
    overrides = load_all_config()
    env_key = (os.environ.get("AEO_API_KEY") or "").strip()
    if "aeo_api_key" in overrides and str(overrides.get("aeo_api_key") or "").strip():
        key = str(overrides["aeo_api_key"]).strip()
        source = "db"
    else:
        key = env_key
        source = "env" if key else "none"
    return {
        "configured": bool(key),
        "masked": mask_secret(key),
        "source": source,
        "length": len(key) if key else 0,
        "env_still_active": bool(env_key) and (source == "db") and env_key != key,
    }


def _sync_api_key_env_file(api_key: str) -> dict[str, Any]:
    """Best-effort update of host .env so web nginx can pick it up on recreate."""
    from pathlib import Path

    candidates: list[Path] = []
    custom = (os.environ.get("AEO_ENV_FILE") or "").strip()
    if custom:
        candidates.append(Path(custom))
    candidates.extend(
        [
            Path("/app/.env.host"),
            Path(__file__).resolve().parents[2] / ".env",
        ]
    )
    for path in candidates:
        try:
            if not path.is_file() or not os.access(path, os.W_OK):
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
            found = False
            out: list[str] = []
            for line in lines:
                if line.startswith("AEO_API_KEY="):
                    out.append(f"AEO_API_KEY={api_key}")
                    found = True
                else:
                    out.append(line)
            if not found:
                out.append(f"AEO_API_KEY={api_key}")
            path.write_text("\n".join(out) + "\n", encoding="utf-8")
            return {"synced": True, "path": str(path)}
        except OSError:
            continue
    return {"synced": False, "path": None}


def set_api_key(*, api_key: str | None = None, generate: bool = False) -> dict[str, Any]:
    generated = False
    if generate or not (api_key or "").strip():
        api_key = secrets.token_urlsafe(32)
        generated = True
    else:
        api_key = api_key.strip()
    if len(api_key) < 16:
        raise HTTPException(status_code=422, detail="API key must be at least 16 characters")

    with db_session() as conn:
        set_config_values({"aeo_api_key": api_key}, conn=conn)
        from aeo.db import insert_audit_log

        insert_audit_log(
            conn,
            action="config.api_key",
            detail={"generated": generated, "length": len(api_key)},
        )
    clear_settings_cache()
    env_sync = _sync_api_key_env_file(api_key)
    status = get_api_key_status()
    return {
        "status": "ok",
        "generated": generated,
        "api_key": api_key,  # returned once for copy/export in UI
        "masked": status["masked"],
        "source": status["source"],
        "env_file_synced": bool(env_sync.get("synced")),
        "env_file_path": env_sync.get("path"),
        "needs_web_restart": False,
    }


def export_api_key() -> dict[str, Any]:
    """Return the live AEO_API_KEY for MCP/scripts. Never logs the secret."""
    status = get_api_key_status()
    if not status["configured"]:
        raise HTTPException(status_code=404, detail="API key is not configured")
    overrides = load_all_config()
    if "aeo_api_key" in overrides and str(overrides.get("aeo_api_key") or "").strip():
        key = str(overrides["aeo_api_key"]).strip()
        source = "db"
    else:
        key = (os.environ.get("AEO_API_KEY") or "").strip()
        source = "env"
    with db_session() as conn:
        from aeo.db import insert_audit_log

        insert_audit_log(
            conn,
            action="config.api_key_export",
            detail={"source": source, "length": len(key)},
        )
    return {
        "api_key": key,
        "source": source,
        "masked": mask_secret(key),
        "length": len(key),
    }
