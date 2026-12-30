"""Read-only audit: weekly run_id vs aggregation week labels (convention A).

Does NOT rewrite data. Prints a mapping for every canonical weekly run and a
proposed backfill plan.

Usage:
  python -m aeo.week_label_audit
  python -m aeo.week_label_audit --json
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import date, datetime
from typing import Any

from aeo.db import db_session, fetch_all, fetch_one, init_db, migrate_db
from aeo.schedule import closed_iso_week_label, monday_of_iso_week, week_label_from_run_id
from aeo.sql_dialect import week_expr

_WEEKLY_ID = re.compile(r"^(?:llm-)?(\d{4}-W\d{2})(?:-smoke)?$")


def _parse_started_date(raw: Any) -> date | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if len(text) < 10:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _dominant_snapshot_week(conn: Any, run_id: str) -> str | None:
    """Most common aeo_week(snapshot_date) among fact rows for this run."""
    expr = week_expr("snapshot_date")
    row = fetch_one(
        conn,
        f"""
        SELECT week, SUM(n) AS n FROM (
          SELECT {expr} AS week, COUNT(*) AS n FROM serp_aio WHERE run_id = ? GROUP BY 1
          UNION ALL
          SELECT {expr} AS week, COUNT(*) AS n FROM llm_responses WHERE run_id = ? GROUP BY 1
          UNION ALL
          SELECT {expr} AS week, COUNT(*) AS n FROM serp_organic WHERE run_id = ? GROUP BY 1
        ) t
        WHERE week IS NOT NULL
        GROUP BY week
        ORDER BY n DESC
        LIMIT 1
        """,
        (run_id, run_id, run_id),
    )
    if not row or not row.get("week"):
        return None
    return str(row["week"])


def _fact_counts(conn: Any, run_id: str) -> dict[str, int]:
    serp = fetch_one(conn, "SELECT COUNT(*) AS n FROM serp_aio WHERE run_id = ?", (run_id,))
    llm = fetch_one(conn, "SELECT COUNT(*) AS n FROM llm_responses WHERE run_id = ?", (run_id,))
    organic = fetch_one(conn, "SELECT COUNT(*) AS n FROM serp_organic WHERE run_id = ?", (run_id,))
    return {
        "serp": int((serp or {}).get("n") or 0),
        "llm": int((llm or {}).get("n") or 0),
        "organic": int((organic or {}).get("n") or 0),
    }


def audit_weekly_runs(conn: Any) -> list[dict[str, Any]]:
    all_runs = fetch_all(
        conn,
        """
        SELECT run_id, started_at, finished_at, status, mode
        FROM runs
        ORDER BY started_at ASC, run_id
        """,
    )
    rows = [r for r in all_runs if _WEEKLY_ID.match(str(r["run_id"]))]

    out: list[dict[str, Any]] = []
    for row in rows:
        run_id = str(row["run_id"])
        label = week_label_from_run_id(run_id)
        if not label:
            continue
        started = _parse_started_date(row.get("started_at"))
        week_corrected = closed_iso_week_label(started) if started else label
        week_actual = _dominant_snapshot_week(conn, run_id)
        counts = _fact_counts(conn, run_id)
        run_id_action = "keep" if label == week_corrected else "rename"
        if run_id_action == "rename":
            proposed_run_id = (
                f"llm-{week_corrected}" if run_id.startswith("llm-") else week_corrected
            )
            if run_id.endswith("-smoke"):
                proposed_run_id = f"{proposed_run_id}-smoke"
        else:
            proposed_run_id = run_id
        snap_target = monday_of_iso_week(week_corrected).isoformat()
        needs_snapshot_backfill = week_actual is not None and week_actual != week_corrected
        out.append(
            {
                "run_id": run_id,
                "started_at": row.get("started_at"),
                "execution_date": started.isoformat() if started else None,
                "status": row.get("status"),
                "mode": row.get("mode"),
                "week_actual": week_actual,
                "week_corregida": week_corrected,
                "run_id_action": run_id_action,
                "proposed_run_id": proposed_run_id,
                "proposed_snapshot_date": snap_target,
                "needs_snapshot_backfill": needs_snapshot_backfill,
                "counts": counts,
            }
        )
    return out


def migration_proposal(rows: list[dict[str, Any]]) -> dict[str, Any]:
    backfill = [r for r in rows if r["needs_snapshot_backfill"]]
    renames = [r for r in rows if r["run_id_action"] == "rename"]
    return {
        "convention": (
            "A: Monday weekly cron measures the closed ISO week; "
            "run_id and aggregation week must both equal that label."
        ),
        "steps": [
            "1. Deploy code (ISO aeo_week, closed_iso weekly_run_id_for, resolve_snapshot_date).",
            "2. WITHOUT backfill, existing Monday snapshot_dates would shift labels — do not query week KPIs until step 3.",
            "3. For each needs_snapshot_backfill row: UPDATE serp_aio / llm_responses / serp_organic "
            "SET snapshot_date = proposed_snapshot_date WHERE run_id = …",
            "4. For each rename: update runs.run_id (and FK fact run_id columns) to proposed_run_id.",
            "5. Review opportunities.source_gap_week; Drive paths aeo/weekly/{YYYY-Www}/ are not auto-rewritten.",
            "6. Re-run this audit until week_actual == week_corregida (== run_id after renames).",
            "7. Smoke WoW: previous_period for latest week should be the prior closed ISO week with data.",
        ],
        "tables_touched_by_backfill": [
            "serp_aio.snapshot_date",
            "llm_responses.snapshot_date",
            "serp_organic.snapshot_date",
            "runs.run_id (only if rename)",
            "opportunities.source_gap_week (manual review)",
        ],
        "views_recomputed": [
            "sov_weekly",
            "competitor_sov_weekly",
            "serp_sov_weekly",
            "aio_organic_overlap",
        ],
        "backfill_count": len(backfill),
        "rename_count": len(renames),
        "ok_count": sum(
            1
            for r in rows
            if not r["needs_snapshot_backfill"] and r["run_id_action"] == "keep"
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args()

    init_db()
    migrate_db()
    with db_session() as conn:
        rows = audit_weekly_runs(conn)
    proposal = migration_proposal(rows)
    payload = {
        "generated_at": datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        "runs": rows,
        "migration_proposal": proposal,
    }
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return

    print("Week label audit (convention A) — READ ONLY\n")
    print(
        f"{'run_id':<22} {'exec':<12} {'week_actual':<12} "
        f"{'week_corr':<12} {'action':<8} snap_bf serp/llm"
    )
    print("-" * 90)
    for r in rows:
        counts = r["counts"]
        print(
            f"{r['run_id']:<22} {(r['execution_date'] or '—'):<12} "
            f"{(r['week_actual'] or '—'):<12} {r['week_corregida']:<12} "
            f"{r['run_id_action']:<8} "
            f"{'YES' if r['needs_snapshot_backfill'] else 'no':<7} "
            f"{counts['serp']}/{counts['llm']}"
        )
    print()
    print("Migration proposal (do NOT apply until reviewed):")
    for step in proposal["steps"]:
        print(f"  {step}")
    print(
        f"\nSummary: ok={proposal['ok_count']} "
        f"snapshot_backfill={proposal['backfill_count']} "
        f"rename={proposal['rename_count']}"
    )


if __name__ == "__main__":
    main()
