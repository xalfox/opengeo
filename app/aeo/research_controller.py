from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from aeo.db import (
    db_session,
    finish_research_session,
    get_research_session,
    insert_research_job,
    mark_research_job_running,
    request_research_cancel,
)
from aeo.dfs_client import BudgetExceededError
from aeo.research import (
    ResearchCancelledError,
    discover_keywords,
    generate_from_session,
)
from aeo.settings import load_prompts_config

logger = logging.getLogger(__name__)

# session_id -> in-process task (multiple research jobs allowed)
_tasks: dict[str, asyncio.Task[Any]] = {}
_lock = asyncio.Lock()

DISCOVER_PHASES = 6  # labs, mentions, serp, enrich, reverse, save


def active_research_session_ids() -> list[str]:
    return [sid for sid, task in _tasks.items() if not task.done()]


def owns_research_task(session_id: str) -> bool:
    task = _tasks.get(session_id)
    return task is not None and not task.done()


async def start_discover(
    *,
    seed: str,
    cluster_id: str,
    limit: int = 50,
    strategy: str = "focused",
    deep_serp: bool = False,
) -> str:
    """Insert running session and launch discover worker. Returns session_id."""
    seed = seed.strip()
    if len(seed) < 3:
        raise ValueError("Seed keyword must be at least 3 characters")

    session_id = str(uuid.uuid4())
    cfg = load_prompts_config()
    locale = cfg.get("locale") or {}
    request = {
        "seed": seed,
        "cluster": cluster_id,
        "limit": limit,
        "strategy": strategy,
        "deep_serp": deep_serp,
    }
    with db_session() as conn:
        insert_research_job(
            conn,
            session_id=session_id,
            seed_keyword=seed,
            cluster=cluster_id,
            strategy=strategy,
            job_kind="discover",
            n_planned=DISCOVER_PHASES + (1 if deep_serp else 0),
            request=request,
            location_code=int(locale.get("location_code") or 2724),
            language_code=str(locale.get("language_code") or "es"),
        )

    async with _lock:
        task = asyncio.create_task(
            _run_discover(
                session_id,
                seed=seed,
                cluster_id=cluster_id,
                limit=limit,
                strategy=strategy,
                deep_serp=deep_serp,
            ),
            name=f"aeo-research-discover-{session_id[:8]}",
        )
        _tasks[session_id] = task
        task.add_done_callback(lambda _t, sid=session_id: _tasks.pop(sid, None))
    return session_id


async def start_generate(
    *,
    session_id: str,
    cluster_id: str,
    keywords: list[str],
    proposals: list[dict[str, Any]] | None = None,
) -> str:
    """Mark session as generating and launch generate worker. Returns session_id."""
    proposals = proposals or []
    if not keywords and not proposals:
        raise ValueError("Select at least one keyword or prompt proposal")

    with db_session() as conn:
        session = get_research_session(conn, session_id)
        if not session:
            raise KeyError(session_id)
        if session.get("cluster") != cluster_id:
            raise ValueError("Cluster does not match research session")
        status = session.get("status") or "ok"
        if status == "running":
            raise RuntimeError("Research session already has a running job")
        if status not in ("ok", "error", "aborted"):
            raise RuntimeError(f"Cannot generate from session status={status}")

        n_units = max(len(keywords) + len(proposals), 1)
        mark_research_job_running(
            conn,
            session_id,
            job_kind="generate",
            n_planned=n_units,
            request={
                "keywords": keywords,
                "proposals": proposals,
                "cluster": cluster_id,
            },
        )

    async with _lock:
        if owns_research_task(session_id):
            raise RuntimeError("Research session already has an in-process worker")
        task = asyncio.create_task(
            _run_generate(
                session_id,
                cluster_id=cluster_id,
                keywords=keywords,
                proposals=proposals,
            ),
            name=f"aeo-research-generate-{session_id[:8]}",
        )
        _tasks[session_id] = task
        task.add_done_callback(lambda _t, sid=session_id: _tasks.pop(sid, None))
    return session_id


async def abort_research(session_id: str) -> dict[str, Any]:
    with db_session() as conn:
        session = get_research_session(conn, session_id)
        if not session:
            raise KeyError(session_id)
        if session.get("status") != "running":
            return {
                "status": "ok",
                "session_id": session_id,
                "action": "noop",
                "session_status": session.get("status"),
            }
        request_research_cancel(conn, session_id)

    task = _tasks.get(session_id)
    owns = task is not None and not task.done()
    if owns and task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("Research session %s raised after cancel", session_id)
        return {"status": "ok", "session_id": session_id, "action": "cancelled_task"}

    with db_session() as conn:
        current = get_research_session(conn, session_id)
        if current and current.get("status") == "running":
            finish_research_session(
                conn,
                session_id,
                status="aborted",
                error_summary="Aborted by operator (no in-process worker; marked finished)",
                phase="aborted",
            )
            return {"status": "ok", "session_id": session_id, "action": "force_finished"}
    return {"status": "ok", "session_id": session_id, "action": "cancel_requested"}


async def _run_discover(
    session_id: str,
    *,
    seed: str,
    cluster_id: str,
    limit: int,
    strategy: str,
    deep_serp: bool,
) -> None:
    try:
        await discover_keywords(
            seed,
            cluster_id,
            limit=limit,
            strategy=strategy,
            deep_serp=deep_serp,
            session_id=session_id,
        )
    except asyncio.CancelledError:
        with db_session() as conn:
            finish_research_session(
                conn,
                session_id,
                status="aborted",
                error_summary="Cancelled",
                phase="aborted",
            )
        raise
    except ResearchCancelledError:
        with db_session() as conn:
            finish_research_session(
                conn,
                session_id,
                status="aborted",
                error_summary="Cancelled",
                phase="aborted",
            )
    except BudgetExceededError as exc:
        with db_session() as conn:
            finish_research_session(
                conn,
                session_id,
                status="error",
                error_summary=str(exc),
                phase="error",
            )
    except Exception as exc:
        logger.exception("Discover failed for session %s", session_id)
        with db_session() as conn:
            finish_research_session(
                conn,
                session_id,
                status="error",
                error_summary=str(exc),
                phase="error",
            )


async def _run_generate(
    session_id: str,
    *,
    cluster_id: str,
    keywords: list[str],
    proposals: list[dict[str, Any]],
) -> None:
    try:
        await generate_from_session(
            session_id,
            keywords,
            cluster_id,
            proposals=proposals,
            as_job=True,
        )
    except asyncio.CancelledError:
        with db_session() as conn:
            # Restore ok so preview remains usable; generate did not wipe payload.
            finish_research_session(
                conn,
                session_id,
                status="aborted",
                error_summary="Generate cancelled",
                phase="aborted",
            )
            # After abort of generate, mark session usable again as ok with empty error if preview exists
            sess = get_research_session(conn, session_id)
            if sess and (sess.get("candidates") or sess.get("prompt_suggestions")):
                finish_research_session(
                    conn,
                    session_id,
                    status="ok",
                    error_summary="Generate cancelled",
                    phase="preview",
                )
        raise
    except ResearchCancelledError:
        with db_session() as conn:
            finish_research_session(
                conn,
                session_id,
                status="ok",
                error_summary="Generate cancelled",
                phase="preview",
            )
    except BudgetExceededError as exc:
        with db_session() as conn:
            finish_research_session(
                conn,
                session_id,
                status="ok",
                error_summary=str(exc),
                phase="preview",
            )
    except Exception as exc:
        logger.exception("Generate failed for session %s", session_id)
        with db_session() as conn:
            finish_research_session(
                conn,
                session_id,
                status="ok",
                error_summary=f"Generate failed: {exc}",
                phase="preview",
            )


def session_poll_payload(session_id: str) -> dict[str, Any] | None:
    with db_session() as conn:
        return get_research_session(conn, session_id)
