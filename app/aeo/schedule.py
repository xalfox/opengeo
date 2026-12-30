"""Scheduled run IDs, MoM canonical resolution, and schedule gap detection."""

from __future__ import annotations

import calendar
import os
import re
from datetime import date, timedelta
from typing import Any, Literal

from aeo.db import fetch_all, fetch_one, get_run

ScheduleKind = Literal["weekly", "monthly-primary", "monthly-fallback"]

CRON_KEYS = (
    "run_cron_weekly",
    "run_cron_monthly_primary",
    "run_cron_monthly_fallback",
    "run_cron_weekly_report",
)

DEFAULT_CRONS: dict[str, str] = {
    "run_cron_weekly": "0 6 * * 1",
    "run_cron_monthly_primary": "0 6 28-31 * *",
    "run_cron_monthly_fallback": "0 6 1 * *",
    "run_cron_weekly_report": "0 9 * * 1",
}

USABLE_STATUSES = frozenset({"ok", "partial"})


def is_last_day_of_month(d: date | None = None) -> bool:
    d = d or date.today()
    last = calendar.monthrange(d.year, d.month)[1]
    return d.day == last


def previous_month(d: date | None = None) -> date:
    """First day of the previous calendar month (for period labeling)."""
    d = d or date.today()
    if d.month == 1:
        return date(d.year - 1, 12, 1)
    return date(d.year, d.month - 1, 1)


def month_label(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def iso_week_label(d: date) -> str:
    """True ISO week label (YYYY-Www) for calendar day `d`."""
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def closed_iso_week_label(d: date) -> str:
    """ISO week already closed as of `d` (convention A for weekly cron).

    Monday 06:00 runs measure the previous ISO week (Mon–Sun that just ended).
    Example: 2026-09-14 (start of ISO W38) → 2026-W37.
    """
    monday = d - timedelta(days=d.isoweekday() - 1)
    closed_monday = monday - timedelta(days=7)
    return iso_week_label(closed_monday)


def monday_of_iso_week(label: str) -> date:
    """Monday (ISO weekday 1) for a YYYY-Www label."""
    year_s, week_s = label.split("-W", 1)
    year = int(year_s)
    week = int(week_s)
    # ISO: week 1 is the week with the year's first Thursday.
    return date.fromisocalendar(year, week, 1)


def first_day_of_next_month(period: str) -> date:
    """Calendar day 1 of the month after `period` (YYYY-MM)."""
    year_s, month_s = period.split("-", 1)
    year, month = int(year_s), int(month_s)
    if month == 12:
        return date(year + 1, 1, 1)
    return date(year, month + 1, 1)


def anchor_week_for_month(period: str) -> str:
    """Last ISO week whose Monday falls in calendar month `period` (YYYY-MM).

    That Monday is the snapshot_date convention A stores for the week, so this
    is the last weekly result attributed to the month. October 2026 → 2026-W44.
    November 2026 → 2026-W49 (the week still ends in December; day 1 forces it).
    """
    year_s, month_s = period.split("-", 1)
    year, month = int(year_s), int(month_s)
    last_day = date(year, month, calendar.monthrange(year, month)[1])
    last_monday = last_day - timedelta(days=last_day.weekday())
    return iso_week_label(last_monday)


def anchor_week_is_ok(conn: Any, week: str) -> bool:
    """True when `week` is an ok root run (not a child refill)."""
    row = get_run(conn, week)
    if not row or str(row.get("status") or "") != "ok":
        return False
    return not str(row.get("source_run_id") or "").strip()


def month_anchor_closed(conn: Any, period: str, *, today: date | None = None) -> bool:
    """Month `period` is closed by its anchor week as of `today`.

    Requires day 1 of the next month. An ok anchor week before that day does
    not close the month.
    """
    today = today or date.today()
    if today < first_day_of_next_month(period):
        return False
    return anchor_week_is_ok(conn, anchor_week_for_month(period))


def anchor_week_to_force(conn: Any, period: str, *, today: date | None = None) -> str | None:
    """Anchor week to launch on/after day 1 when it is not yet ok.

    Returns None before day 1, or when the root run is already ok.
    """
    today = today or date.today()
    if today < first_day_of_next_month(period):
        return None
    week = anchor_week_for_month(period)
    if anchor_week_is_ok(conn, week):
        return None
    return week


def closed_month_as_of(conn: Any, *, today: date | None = None) -> str | None:
    """Latest month closed as of `today`.

    On/after day 1 of M+1, month M is closed when its anchor week is an ok
    root run. A month that already has a later month in sov_monthly stays
    closed too, so history measured before this rule does not reopen. The
    anchor week alone does not close a month before that day 1.
    """
    today = today or date.today()
    rows = fetch_all(conn, "SELECT DISTINCT month AS month FROM sov_monthly")
    data_months = {str(row["month"]) for row in rows if row.get("month")}
    candidates = set(data_months)
    candidates.add(month_label(previous_month(today)))
    closed: list[str] = []
    for period in candidates:
        # Anchor week closes the month only on/after day 1. A later month in
        # sov_monthly keeps older months closed without that week (history).
        anchor_ok = month_anchor_closed(conn, period, today=today)
        later_month = any(other > period for other in data_months)
        if anchor_ok or later_month:
            closed.append(period)
    return max(closed) if closed else None


_WEEKLY_RUN_ID_RE = re.compile(r"^(?:[a-z]{2}:)?(?:llm-)?(\d{4}-W\d{2})(?:-smoke)?$")


def week_label_from_run_id(run_id: str) -> str | None:
    """Extract YYYY-Www from a canonical weekly run_id (optional llm-/ -smoke)."""
    match = _WEEKLY_RUN_ID_RE.match(run_id)
    return match.group(1) if match else None


def weekly_run_id_for(d: date | None = None) -> str:
    """Weekly run_id = closed ISO week (convention A)."""
    return closed_iso_week_label(d or date.today())


def monthly_primary_run_id(period: str) -> str:
    return f"monthly-{period}"


def monthly_fallback_run_id(period: str) -> str:
    return f"monthly-{period}-fallback"


def schedule_period_for(kind: ScheduleKind, on: date | None = None) -> str:
    """Logical period covered by a scheduled run on calendar day `on`.

    Weekly: closed ISO week (convention A) — Monday cron measures the week that just ended.
    """
    on = on or date.today()
    if kind == "weekly":
        return weekly_run_id_for(on)
    if kind == "monthly-primary":
        return month_label(on)
    # Fallback on day 1 of M covers month M-1
    return month_label(previous_month(on))


def schedule_run_id(kind: ScheduleKind, *, period: str | None = None, on: date | None = None) -> str:
    period = period or schedule_period_for(kind, on)
    if kind == "weekly":
        return period  # already YYYY-Www
    if kind == "monthly-primary":
        return monthly_primary_run_id(period)
    return monthly_fallback_run_id(period)


def should_run_schedule(kind: ScheduleKind, on: date | None = None) -> bool:
    on = on or date.today()
    if kind == "monthly-primary":
        return is_last_day_of_month(on)
    return True


def human_slot_label(kind: ScheduleKind, period: str) -> str:
    if kind == "weekly":
        return f"Semana {period}"
    if kind == "monthly-primary":
        return f"Mensual {period} (primario)"
    return f"Mensual {period} (fallback)"


def resolve_canonical_monthly_run(conn: Any, period: str) -> dict[str, Any]:
    """Prefer primary monthly run; fall back to *-fallback for MoM.

    Returns keys: period, run_id, role (primary|fallback|None), status, reason.
    """
    primary_id = monthly_primary_run_id(period)
    fallback_id = monthly_fallback_run_id(period)
    primary = get_run(conn, primary_id)
    fallback = get_run(conn, fallback_id)

    def _usable(row: dict[str, Any] | None) -> bool:
        return bool(row) and str(row.get("status") or "") in USABLE_STATUSES

    if _usable(primary):
        return {
            "period": period,
            "run_id": primary_id,
            "role": "primary",
            "status": primary.get("status"),
            "reason": "primary_ok",
        }
    if _usable(fallback):
        return {
            "period": period,
            "run_id": fallback_id,
            "role": "fallback",
            "status": fallback.get("status"),
            "reason": "primary_missing_or_bad_using_fallback",
        }
    # Prefer showing primary row if it exists even when bad
    if primary:
        return {
            "period": period,
            "run_id": primary_id,
            "role": "primary",
            "status": primary.get("status"),
            "reason": "primary_present_not_usable",
        }
    if fallback:
        return {
            "period": period,
            "run_id": fallback_id,
            "role": "fallback",
            "status": fallback.get("status"),
            "reason": "only_fallback_present_not_usable",
        }
    return {
        "period": period,
        "run_id": None,
        "role": None,
        "status": None,
        "reason": "missing",
    }


def monthly_fallback_skip_reason(conn: Any, period: str) -> str | None:
    """Guard del programador para monthly-fallback.

    Devuelve None si el fallback DEBE ejecutarse (no hay primario, o el
    primario no es ok: error/aborted/partial → el fallback es la red de
    seguridad). Devuelve un string con el motivo cuando el primario ya
    cubre el periodo (status ok y regla D2-A derivada ok, cobertura ≥95%)
    y por tanto el fallback sería un duplicado caro (incidente
    01-oct-2026: $7,48 y 424 prompts innecesarios).
    """
    from aeo.canonical import derive_run_status

    primary_id = monthly_primary_run_id(period)
    primary = get_run(conn, primary_id)
    if not primary:
        return None
    if str(primary.get("status") or "") != "ok":
        return None
    derived = derive_run_status(conn, primary_id)
    if derived.get("derived") == "ok":
        return f"primary {primary_id} already ok ({derived.get('reason')})"
    return None


def _monday_of_week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def expected_slots(
    *,
    weeks: int = 8,
    months: int = 3,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Expected schedule slots ending at `today` (inclusive for past/current)."""
    today = today or date.today()
    slots: list[dict[str, Any]] = []

    monday = _monday_of_week(today)
    for i in range(weeks):
        week_day = monday - timedelta(weeks=i)
        period = weekly_run_id_for(week_day)
        slots.append(
            {
                "kind": "weekly",
                "period": period,
                "run_id": schedule_run_id("weekly", period=period),
                "label": human_slot_label("weekly", period),
            }
        )

    # Current and previous months for primary; fallback only for completed months
    # (day-1 of month M is fallback for M-1).
    y, m = today.year, today.month
    for i in range(months):
        # Walk back i months from today
        mm = m - i
        yy = y
        while mm <= 0:
            mm += 12
            yy -= 1
        period = f"{yy:04d}-{mm:02d}"
        slots.append(
            {
                "kind": "monthly-primary",
                "period": period,
                "run_id": monthly_primary_run_id(period),
                "label": human_slot_label("monthly-primary", period),
            }
        )
        # Fallback for period is expected once we're past the 1st of next month
        next_m = mm + 1
        next_y = yy
        if next_m > 12:
            next_m = 1
            next_y += 1
        fallback_available_on = date(next_y, next_m, 1)
        if today >= fallback_available_on:
            slots.append(
                {
                    "kind": "monthly-fallback",
                    "period": period,
                    "run_id": monthly_fallback_run_id(period),
                    "label": human_slot_label("monthly-fallback", period),
                }
            )

    return slots


def classify_slot_status(row: dict[str, Any] | None) -> str:
    if not row:
        return "missing"
    status = str(row.get("status") or "")
    if status == "ok":
        return "ok"
    if status == "running":
        return "running"
    if status == "partial":
        return "partial"
    if status in ("error", "aborted", "aborted_budget"):
        return "error"
    return status or "missing"


def suggested_action(slot_status: str) -> str:
    if slot_status == "missing":
        return "start"
    if slot_status == "partial":
        return "retry-missing"
    if slot_status == "error":
        return "restart"
    if slot_status == "running":
        return "wait"
    return "none"


def compute_schedule_gaps(
    conn: Any,
    *,
    weeks: int = 8,
    months: int = 3,
    today: date | None = None,
    include_ok: bool = False,
) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []
    for slot in expected_slots(weeks=weeks, months=months, today=today):
        row = get_run(conn, slot["run_id"])
        status = classify_slot_status(row)
        if status == "ok" and not include_ok:
            continue
        action = suggested_action(status)
        gaps.append(
            {
                **slot,
                "status": status,
                "run_status": (row or {}).get("status"),
                "suggested_action": action,
                "error_summary": (row or {}).get("error_summary"),
                "api_error_count": int((row or {}).get("api_error_count") or 0),
            }
        )
    return gaps


def resolve_cron_expressions() -> dict[str, str]:
    """Effective cron expressions: DB overrides → settings/env → defaults."""
    from aeo.settings import get_settings
    from aeo.system_config import load_all_config

    settings = get_settings()
    overrides = load_all_config()
    out: dict[str, str] = {}
    for key in CRON_KEYS:
        if key in overrides and str(overrides[key]).strip():
            out[key] = str(overrides[key]).strip()
        else:
            env_name = key.upper()
            env_val = os.environ.get(env_name, "").strip()
            if env_val:
                out[key] = env_val
            else:
                out[key] = str(getattr(settings, key, None) or DEFAULT_CRONS[key]).strip()
    return out


def render_crontab(crons: dict[str, str] | None = None) -> str:
    crons = crons or resolve_cron_expressions()
    weekly = crons["run_cron_weekly"]
    primary = crons["run_cron_monthly_primary"]
    fallback = crons["run_cron_monthly_fallback"]
    weekly_report = crons.get("run_cron_weekly_report") or DEFAULT_CRONS["run_cron_weekly_report"]
    from aeo.features import cron_module_allowed

    lines = [
        f"{weekly} cd /app && python -m aeo.run --mode all --schedule weekly >> /proc/1/fd/1 2>&1",
        f"{primary} cd /app && python -m aeo.run --mode all --schedule monthly-primary >> /proc/1/fd/1 2>&1",
        f"{fallback} cd /app && python -m aeo.run --mode all --schedule monthly-fallback >> /proc/1/fd/1 2>&1",
        f"{weekly_report} cd /app && python -m aeo.weekly_report --send >> /proc/1/fd/1 2>&1",
    ]
    if cron_module_allowed("brand_citations"):
        # Brand-index photos: 15th and last day of the month. The module no-ops
        # on 28–30 when that is not the last day.
        lines.append("0 6 15 * * cd /app && python -m aeo.brand_citations >> /proc/1/fd/1 2>&1")
        lines.append("0 6 28-31 * * cd /app && python -m aeo.brand_citations >> /proc/1/fd/1 2>&1")
    # Weekly GEO audit: owned citations (cap 200).
    lines.append("15 5 * * 1 cd /app && python -m aeo.geo_audit --limit 200 >> /proc/1/fd/1 2>&1")
    lines.append("")
    return "\n".join(lines)


def write_crontab(path: str = "/tmp/crontab") -> str:
    content = render_crontab()
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return content


def reload_supercronic(*, crontab_path: str = "/tmp/crontab") -> dict[str, Any]:
    """Rewrite crontab and restart supercronic so schedule changes apply live."""
    import signal
    import subprocess
    import time

    content = write_crontab(crontab_path)
    killed = False
    try:
        result = subprocess.run(
            ["pgrep", "-f", "supercronic"],
            capture_output=True,
            text=True,
            check=False,
        )
        pids = [p.strip() for p in result.stdout.splitlines() if p.strip()]
        for pid in pids:
            try:
                os.kill(int(pid), signal.SIGTERM)
                killed = True
            except (ProcessLookupError, ValueError, PermissionError):
                pass
        if killed:
            time.sleep(0.4)
    except FileNotFoundError:
        pass

    proc = subprocess.Popen(  # noqa: S603
        ["supercronic", crontab_path],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return {
        "ok": True,
        "pid": proc.pid,
        "killed_previous": killed,
        "crontab": content,
    }


def run_exists_any(conn: Any, run_id: str) -> bool:
    row = fetch_one(conn, "SELECT run_id FROM runs WHERE run_id = ?", (run_id,))
    return row is not None
