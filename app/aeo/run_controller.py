from __future__ import annotations

import asyncio
import logging
from typing import Any

from aeo.db import (
    db_session,
    finish_run,
    get_run,
    get_running_run,
    list_run_prompt_errors,
    release_stale_running_runs,
    request_run_cancel,
)
from aeo.run import RunPlan, run_pipeline
from aeo.sql_dialect import parse_json_field

logger = logging.getLogger(__name__)

_active_task: asyncio.Task[str] | None = None
_active_run_id: str | None = None
_lock = asyncio.Lock()


def is_run_in_progress() -> bool:
    with db_session() as conn:
        # An orphaned 'running' row (crash mid-run + fast restart) must not
        # block runs forever: release stales before checking.
        release_stale_running_runs(conn)
        if get_running_run(conn):
            return True
    return _active_task is not None and not _active_task.done()


def active_background_run_id() -> str | None:
    if _active_task is not None and not _active_task.done():
        return _active_run_id
    return None


async def start_background_run(
    plan: RunPlan,
    *,
    force: bool = True,
    actor: str | None = None,
    origin: str | None = None,
) -> str:
    """Launch run_pipeline in the background. Returns run_id."""
    global _active_task, _active_run_id

    async with _lock:
        if is_run_in_progress():
            raise RuntimeError("Another run is already in progress")

        run_id = plan.run_id

        async def _runner() -> str:
            try:
                return await run_pipeline(
                    mode=plan.mode,
                    force=force,
                    prompt_ids=plan.prompt_ids or None,
                    cluster=plan.cluster,
                    manual=True,
                    run_id=plan.run_id,
                    n_serp_planned=plan.n_serp,
                    n_llm_planned=plan.n_llm,
                    scope=plan.scope,
                    source_run_id=plan.source_run_id,
                    actor=actor,
                    origin=origin or "api",
                )
            finally:
                global _active_task, _active_run_id
                _active_task = None
                _active_run_id = None

        _active_run_id = run_id
        _active_task = asyncio.create_task(_runner(), name=f"aeo-run-{run_id}")
        return run_id


async def abort_run(run_id: str) -> dict[str, Any]:
    """
    Abort a running run.

    - Always sets cancel_requested_at for cooperative stop (cron/CLI/API).
    - Cancels in-process asyncio task when this API owns the run.
    - If no in-process worker (orphan after deploy), finishes immediately as aborted.
    """
    with db_session() as conn:
        row = get_run(conn, run_id)
        if not row:
            raise KeyError(run_id)
        if row.get("status") != "running":
            return {
                "status": "ok",
                "run_id": run_id,
                "action": "noop",
                "run_status": row.get("status"),
            }
        request_run_cancel(conn, run_id)
        # Refresh counters for possible immediate finish.
        row = get_run(conn, run_id) or row

    task = _active_task
    owns = (
        task is not None
        and not task.done()
        and _active_run_id == run_id
    )
    if owns and task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("Background run %s raised after cancel", run_id)
        return {"status": "ok", "run_id": run_id, "action": "cancelled_task"}

    # Orphan / cron worker not in this process: finish immediately.
    with db_session() as conn:
        current = get_run(conn, run_id)
        if current and current.get("status") == "running":
            finish_run(
                conn,
                run_id,
                status="aborted",
                n_serp_calls=int(current.get("n_serp_calls") or 0),
                n_llm_calls=int(current.get("n_llm_calls") or 0),
                cost_estimated_usd=float(current.get("cost_estimated_usd") or 0),
                api_error_count=int(current.get("api_error_count") or 0),
                error_summary="Aborted by operator (no in-process worker; marked finished)",
            )
            return {"status": "ok", "run_id": run_id, "action": "force_finished"}
    return {"status": "ok", "run_id": run_id, "action": "cancel_requested"}


def run_status_payload(row: dict[str, Any], *, include_errors: bool = True) -> dict[str, Any]:
    serp_planned = int(row.get("n_serp_planned") or 0)
    llm_planned = int(row.get("n_llm_planned") or 0)
    serp_done = int(row.get("n_serp_calls") or 0)
    llm_done = int(row.get("n_llm_calls") or 0)
    total_planned = serp_planned + llm_planned
    total_done = serp_done + llm_done
    progress = (total_done / total_planned) if total_planned else 0.0
    # Counters can overshoot planned when retries re-ingest into a root run.
    progress = min(progress, 1.0)
    status = row.get("status")
    payload: dict[str, Any] = {
        **row,
        "progress": round(progress, 4),
        "serp_progress": min(serp_done / serp_planned, 1.0) if serp_planned else None,
        "llm_progress": min(llm_done / llm_planned, 1.0) if llm_planned else None,
    }
    payload["coverage_rate"] = round(progress, 4)
    payload["is_partial"] = status == "partial"
    payload["in_progress"] = status == "running"
    payload["api_error_count"] = int(row.get("api_error_count") or 0)
    payload["error_summary"] = row.get("error_summary")
    if "planned_prompt_ids" in row:
        planned_ids = parse_json_field(row.get("planned_prompt_ids"))
        payload["planned_prompt_ids"] = planned_ids if isinstance(planned_ids, list) else []
    payload["source_run_id"] = row.get("source_run_id")
    payload["last_progress_at"] = row.get("last_progress_at")
    payload["cancel_requested_at"] = row.get("cancel_requested_at")
    if include_errors and (payload["api_error_count"] or status in ("partial", "error", "aborted")):
        with db_session() as conn:
            payload["errors"] = list_run_prompt_errors(conn, str(row["run_id"]), limit=25)
    else:
        payload["errors"] = []
    return payload
