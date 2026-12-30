"""Outbound alerts for run failures / budget aborts (Slack webhook + optional email)."""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from typing import Any

import httpx

logger = logging.getLogger(__name__)

ALERT_STATUSES = frozenset({"error", "aborted_budget", "partial"})


def _alert_config() -> dict[str, Any]:
    from aeo.settings import get_settings
    from aeo.system_config import get_config_value

    settings = get_settings()
    def _cfg(key: str, default: str = "") -> str:
        db_val = get_config_value(key)
        if db_val is not None and str(db_val).strip():
            return str(db_val).strip()
        return str(getattr(settings, key, default) or default).strip()

    email_from = _cfg("alert_email_from", "")
    smtp_user = _cfg("smtp_user")
    if not email_from or email_from.endswith("@localhost"):
        email_from = smtp_user if "@" in smtp_user else email_from or "opengeo@localhost"
    return {
        "slack_webhook_url": _cfg("slack_webhook_url"),
        "alert_email_to": _cfg("alert_email_to"),
        "alert_email_from": email_from,
        "smtp_host": _cfg("smtp_host"),
        "smtp_port": int(_cfg("smtp_port", "587") or "587"),
        "smtp_user": smtp_user,
        "smtp_password": _cfg("smtp_password"),
        "alert_sov_drop_pp": float(_cfg("alert_sov_drop_pp", "5") or "5"),
        "alert_rival_rise_pp": float(_cfg("alert_rival_rise_pp", "5") or "5"),
        "alert_coverage_min": float(_cfg("alert_coverage_min", "0.9") or "0.9"),
        "alert_dfs_errors": int(float(_cfg("alert_dfs_errors", "1") or "1")),
        "alert_budget_pct": float(_cfg("alert_budget_pct", "80") or "80"),
    }


def should_alert(status: str) -> bool:
    return status in ALERT_STATUSES


async def notify_high_error_events(
    *,
    run_id: str,
    api_error_count: int,
    threshold: int,
    mode: str | None = None,
) -> None:
    """A week can be ok on coverage and still have crossed the D2-A error-event threshold."""
    subject = f"[OpenGEO] Eventos de error sobre umbral: {run_id}"
    body = "\n".join(
        [
            f"Run: {run_id}",
            f"Mode: {mode or '—'}",
            f"Eventos de error: {api_error_count}",
            f"Umbral D2-A: {threshold}",
            "La cobertura cerró en ok; los eventos son reintentos, no huecos.",
        ]
    )
    await _dispatch_alert(run_id, subject, body)


async def send_test_alert() -> dict[str, Any]:
    """Send a real probe. Returns which channels accepted it."""
    cfg = _alert_config()
    slack = bool(cfg.get("slack_webhook_url"))
    email = bool(cfg.get("alert_email_to") and cfg.get("smtp_host"))
    if not slack and not email:
        return {
            "ok": False,
            "slack": False,
            "email": False,
            "error": "Ningún canal configurado (Slack o SMTP)",
        }
    subject = "[OpenGEO] Alerta de prueba"
    body = "Mensaje de prueba desde Sistema. Si lo recibes, el canal de alertas está operativo."
    errors: list[str] = []
    slack_ok = False
    email_ok = False
    if slack:
        try:
            await _send_slack(cfg["slack_webhook_url"], subject, body)
            slack_ok = True
        except Exception as exc:
            logger.exception("Test Slack alert failed")
            errors.append(f"slack: {exc}")
    if email:
        try:
            _send_email(cfg, subject, body)
            email_ok = True
        except Exception as exc:
            logger.exception("Test email alert failed")
            errors.append(f"email: {exc}")
    return {
        "ok": slack_ok or email_ok,
        "slack": slack_ok,
        "email": email_ok,
        "error": "; ".join(errors) or None,
    }


async def _dispatch_alert(run_id: str, subject: str, body: str) -> None:
    cfg = _alert_config()
    if cfg["slack_webhook_url"]:
        try:
            await _send_slack(cfg["slack_webhook_url"], subject, body)
        except Exception:
            logger.exception("Slack alert failed for %s", run_id)
    if cfg["alert_email_to"] and cfg["smtp_host"]:
        try:
            _send_email(cfg, subject, body)
        except Exception:
            logger.exception("Email alert failed for %s", run_id)


async def notify_run_finished(
    *,
    run_id: str,
    status: str,
    mode: str | None = None,
    error_summary: str | None = None,
    cost_estimated_usd: float | None = None,
    cost_actual_usd: float | None = None,
    n_serp_calls: int = 0,
    n_llm_calls: int = 0,
) -> None:
    """Fire-and-forget friendly: logs failures, never raises to the runner."""
    if not should_alert(status):
        return
    subject = f"[OpenGEO] Corrida {status}: {run_id}"
    lines = [
        f"Run: {run_id}",
        f"Status: {status}",
        f"Mode: {mode or '—'}",
        f"SERP calls: {n_serp_calls} · LLM calls: {n_llm_calls}",
    ]
    if cost_estimated_usd is not None:
        lines.append(f"Cost estimated: ${cost_estimated_usd:.4f}")
    if cost_actual_usd is not None:
        lines.append(f"Cost actual (spend): ${cost_actual_usd:.4f}")
    if error_summary:
        lines.append(f"Summary: {error_summary}")
    body = "\n".join(lines)
    await _dispatch_alert(run_id, subject, body)


async def _send_slack(webhook_url: str, subject: str, body: str) -> None:
    payload = {"text": f"*{subject}*\n```{body}```"}
    from aeo.ssrf import fetch_public_url_async

    resp = await fetch_public_url_async(webhook_url, method="POST", json=payload, timeout=15.0)
    resp.raise_for_status()
    logger.info("Slack alert sent")


async def notify_signal_rules(conn: Any, *, run_id: str) -> list[str]:
    """Configurable thresholds: SoV drop, rival rise, coverage, DFS errors, budget."""
    from aeo.db import get_run
    from aeo.markets import BASE_MARKET_ID, market_config_value

    run_row = get_run(conn, run_id) or {}
    market_id = str(run_row.get("market_id") or BASE_MARKET_ID)
    cfg = _alert_config()
    if market_id != BASE_MARKET_ID:
        for key in (
            "alert_sov_drop_pp",
            "alert_rival_rise_pp",
            "alert_coverage_min",
            "alert_dfs_errors",
            "alert_budget_pct",
        ):
            override = market_config_value(conn, market_id, key)
            if override is not None:
                cfg[key] = override
    fired: list[str] = []
    from aeo.db import fetch_one

    cov = fetch_one(
        conn,
        """
        SELECT status, api_error_count, n_serp_calls, n_serp_planned, n_llm_calls, n_llm_planned
        FROM runs WHERE run_id = ?
        """,
        (run_id,),
    ) or {}
    errors = int(cov.get("api_error_count") or 0)
    if errors >= cfg["alert_dfs_errors"]:
        fired.append(f"Errores DataForSEO: {errors} (umbral {cfg['alert_dfs_errors']})")
    planned = int(cov.get("n_serp_planned") or 0) + int(cov.get("n_llm_planned") or 0)
    done = int(cov.get("n_serp_calls") or 0) + int(cov.get("n_llm_calls") or 0)
    if planned and (done / planned) < cfg["alert_coverage_min"]:
        fired.append(
            f"Cobertura {done}/{planned} por debajo de {cfg['alert_coverage_min']:.0%}"
        )
    try:
        from aeo.sov import get_global_kpis

        kpis = get_global_kpis(
            conn, latest_run=True, allow_partial=True, market_id=market_id
        )
        totals = (kpis or {}).get("totals") or {}
        gap = totals.get("gap_vs_rival_pp")
        # gap_vs_rival_pp is already in percentage points (Ronda 5 R3).
        if isinstance(gap, (int, float)) and gap <= -abs(cfg["alert_sov_drop_pp"]):
            fired.append(f"SoV / gap {gap:.1f} pp (umbral -{cfg['alert_sov_drop_pp']} pp)")
    except Exception:
        logger.exception("SoV alert check failed")
    try:
        from aeo.competitors import get_competitor_kpis

        comp = get_competitor_kpis(conn)
        delta = comp.get("brand_share_delta")
        rival_delta = None
        top = comp.get("top_rival") or {}
        if isinstance(top, dict):
            rival_delta = top.get("share_delta")
        rise = rival_delta if isinstance(rival_delta, (int, float)) else None
        if rise is None and isinstance(delta, (int, float)) and delta < 0:
            rise = -delta
        if isinstance(rise, (int, float)) and rise * 100 >= cfg["alert_rival_rise_pp"]:
            fired.append(f"Rival sube {rise * 100:.1f} pp (umbral {cfg['alert_rival_rise_pp']} pp)")
    except Exception:
        logger.exception("Rival alert check failed")
    try:
        from aeo.settings import get_settings
        from aeo.db import monthly_spend_usd

        settings = get_settings()
        budget = float(settings.monthly_budget_usd or 0)
        spent = float(monthly_spend_usd(conn) or 0)
        if budget and spent / budget * 100 >= cfg["alert_budget_pct"]:
            fired.append(f"Presupuesto al {spent / budget * 100:.0f}% (umbral {cfg['alert_budget_pct']:.0f}%)")
    except Exception:
        logger.exception("Budget alert check failed")
    if fired:
        await _dispatch_alert(run_id, f"[OpenGEO] Reglas: {run_id}", "\n".join(fired))
    return fired


def _send_email(cfg: dict[str, Any], subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["alert_email_from"]
    msg["To"] = cfg["alert_email_to"]
    msg.set_content(body)

    with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"], timeout=20) as smtp:
        smtp.ehlo()
        try:
            smtp.starttls()
            smtp.ehlo()
        except smtplib.SMTPException:
            pass
        if cfg["smtp_user"] and cfg["smtp_password"]:
            smtp.login(cfg["smtp_user"], cfg["smtp_password"])
        smtp.send_message(msg)
    logger.info("Email alert sent to %s", cfg["alert_email_to"])
