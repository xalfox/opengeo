"""Scheduled weekly executive report delivery (Slack / email)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from typing import Any

log = logging.getLogger(__name__)


def build_weekly_report_message(
    conn: Any, *, week: str | None = None, cohort: str | None = None
) -> dict[str, Any]:
    from aeo.reports import build_executive_report
    from aeo.sov import _latest_week

    report = build_executive_report(conn, grain="week", period=week, cohort=cohort)
    period = str(report.get("period") or week or _latest_week(conn) or "latest")
    md = report.get("markdown") or ""
    # Slack hard-caps; keep a readable digest.
    body = md if len(md) <= 3500 else md[:3400] + "\n\n…(truncado)"
    return {
        "period": period,
        "cohort": report.get("cohort") or cohort or "d2_base",
        "subject": f"[OpenGEO] Resumen semanal {period}",
        "body": body,
        "markdown": md,
        "targets": report.get("targets"),
        "forecast": report.get("forecast"),
    }


async def send_weekly_report(*, week: str | None = None, force: bool = False) -> dict[str, Any]:
    from aeo.alerts import _alert_config, _send_email, _send_slack
    from aeo.db import db_session

    if not force and os.environ.get("AEO_WEEKLY_REPORT_SEND", "").strip().lower() not in (
        "1",
        "true",
        "yes",
    ):
        # Still allow explicit CLI --send when env gate is off only with --force.
        # Cron always passes --send; gate with env so prod can opt-in.
        log.info("AEO_WEEKLY_REPORT_SEND disabled; skipping weekly report send")
        return {"status": "skipped", "reason": "disabled"}

    with db_session() as conn:
        msg = build_weekly_report_message(conn, week=week)

    cfg = _alert_config()
    sent: list[str] = []
    if cfg["slack_webhook_url"]:
        await _send_slack(cfg["slack_webhook_url"], msg["subject"], msg["body"])
        sent.append("slack")
    if cfg["alert_email_to"] and cfg["smtp_host"]:
        _send_email(cfg, msg["subject"], msg["body"])
        sent.append("email")

    if not sent:
        log.warning("Weekly report built for %s but no Slack/email channels configured", msg["period"])
        return {"status": "no_channel", "period": msg["period"]}

    log.info("Weekly report sent via %s for %s", ",".join(sent), msg["period"])
    return {"status": "ok", "period": msg["period"], "channels": sent}


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="aeo.weekly_report")
    parser.add_argument("--week", metavar="YYYY-Www")
    parser.add_argument("--send", action="store_true", help="Send via Slack/email")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Send even if AEO_WEEKLY_REPORT_SEND is not enabled",
    )
    args = parser.parse_args(argv)

    if not args.send:
        from aeo.db import db_session
        import json

        with db_session() as conn:
            msg = build_weekly_report_message(conn, week=args.week)
        print(json.dumps({"period": msg["period"], "subject": msg["subject"]}, indent=2))
        return

    # Cron uses --send; honor env gate unless --force.
    if args.force:
        os.environ["AEO_WEEKLY_REPORT_SEND"] = "true"
    result = asyncio.run(send_weekly_report(week=args.week, force=args.force))
    if result.get("status") not in ("ok", "skipped", "no_channel"):
        sys.exit(1)
    print(result)


if __name__ == "__main__":
    main()
