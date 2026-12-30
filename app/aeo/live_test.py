"""Live prompt test — ad-hoc or existing prompt, real-time DataForSEO ingestion."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from aeo.clusters import normalize_cluster_id
from aeo.db import DbConnection, fetch_one, upsert_prompt
from aeo.run import RunMode, plan_run, plan_run_for_prompts, plan_to_dict

logger = logging.getLogger(__name__)


def _live_prompt_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"live_{stamp}_{uuid.uuid4().hex[:6]}"


def _mode_for_type(ptype: str, override: RunMode | None = None) -> RunMode:
    if override:
        return override
    ptype = (ptype or "").strip()
    if ptype == "serp":
        return "serp"
    if ptype == "chat":
        return "llm"
    return "all"


def estimate_live_test(
    conn: DbConnection,
    *,
    prompt_id: str | None = None,
    text: str | None = None,
    ptype: str = "both",
    cluster: str | None = None,
    mode: RunMode | None = None,
) -> dict[str, Any]:
    """Cost preview without creating ad-hoc prompts."""
    if prompt_id:
        row = fetch_one(
            conn,
            "SELECT prompt_id, type, cluster, status FROM prompts WHERE prompt_id = ?",
            (prompt_id,),
        )
        if not row:
            raise ValueError(f"Unknown prompt_id: {prompt_id}")
        if row.get("status") != "active":
            raise ValueError(f"Prompt {prompt_id} is not active (status={row.get('status')})")
        resolved_mode = _mode_for_type(row.get("type") or ptype, mode)
        plan = plan_run(resolved_mode, scope="prompts", prompt_ids=[prompt_id], manual=True)
        return {
            "prompt_id": prompt_id,
            "created": False,
            "mode": resolved_mode,
            "estimate": plan_to_dict(plan),
        }

    if not text or len(text.strip()) < 3:
        raise ValueError("Provide prompt_id or text (min 3 chars)")
    resolved_mode = _mode_for_type(ptype, mode)
    fake = {
        "prompt_id": "live_estimate",
        "type": ptype,
        "cluster": normalize_cluster_id(cluster),
        "text": text.strip(),
    }
    plan = plan_run_for_prompts([fake], resolved_mode, manual=True)
    preview_id = _live_prompt_id()
    return {
        "prompt_id": preview_id,
        "created": True,
        "mode": resolved_mode,
        "estimate": plan_to_dict(plan),
    }


def prepare_live_test(
    conn: DbConnection,
    *,
    prompt_id: str | None = None,
    text: str | None = None,
    ptype: str = "both",
    cluster: str | None = None,
    mode: RunMode | None = None,
    save_as: str = "candidate",
) -> dict[str, Any]:
    """
    Resolve or create prompt for a live test and return plan metadata.

    save_as: candidate | active | discard. Only "active" enters scheduled weekly
    runs; "candidate" and "discard" create the ad-hoc prompt as candidate so a
    discarded test never accrues recurring cost.
    """
    created = False
    if prompt_id:
        row = fetch_one(
            conn,
            "SELECT prompt_id, type, cluster, status FROM prompts WHERE prompt_id = ?",
            (prompt_id,),
        )
        if not row:
            raise ValueError(f"Unknown prompt_id: {prompt_id}")
        if row.get("status") != "active":
            raise ValueError(f"Prompt {prompt_id} is not active (status={row.get('status')})")
        resolved_id = row["prompt_id"]
        resolved_type = row.get("type") or ptype
    else:
        if not text or len(text.strip()) < 3:
            raise ValueError("Provide prompt_id or text (min 3 chars)")
        resolved_id = _live_prompt_id()
        resolved_type = ptype
        status = "active" if save_as == "active" else "candidate"
        upsert_prompt(
            conn,
            prompt_id=resolved_id,
            cluster=normalize_cluster_id(cluster),
            text=text.strip(),
            ptype=resolved_type,
            status=status,
            source="live_test",
        )
        created = True

    resolved_mode = _mode_for_type(resolved_type, mode)
    row = fetch_one(conn, "SELECT * FROM prompts WHERE prompt_id = ?", (resolved_id,))
    if not row:
        raise ValueError(f"Prompt not found after upsert: {resolved_id}")
    plan = plan_run_for_prompts([row], resolved_mode, manual=True)
    return {
        "prompt_id": resolved_id,
        "created": created,
        "mode": resolved_mode,
        "save_as": save_as,
        "plan": plan,
        "estimate": plan_to_dict(plan),
    }


def live_test_status(
    conn: DbConnection,
    run_id: str,
    *,
    prompt_id: str | None = None,
    get_detail,
) -> dict[str, Any]:
    from aeo.db import get_run
    from aeo.run_controller import run_status_payload

    row = get_run(conn, run_id)
    if not row:
        raise ValueError(f"Unknown run_id: {run_id}")
    run = run_status_payload(row)
    out: dict[str, Any] = {
        "run_id": run_id,
        "prompt_id": prompt_id,
        "in_progress": run.get("in_progress", False),
        "status": run.get("status"),
        "run": run,
        "result": None,
        "analysis": None,
    }
    if prompt_id and run.get("status") in ("ok", "partial", "error", "failed"):
        out["result"] = get_detail(conn, prompt_id, run_id=run_id)
    return out


async def live_test_status_with_analysis(
    conn: DbConnection,
    run_id: str,
    *,
    prompt_id: str | None = None,
    get_detail,
) -> dict[str, Any]:
    """Poll payload plus lazy idempotent AEO analysis when the run finished."""
    out = live_test_status(conn, run_id, prompt_id=prompt_id, get_detail=get_detail)
    status = out.get("status")
    if prompt_id and status in ("ok", "partial") and out.get("result"):
        try:
            from aeo.live_recommendations import ensure_live_analysis

            analysis = await ensure_live_analysis(conn, run_id=run_id, prompt_id=prompt_id)
            out["analysis"] = {
                "presence": analysis.get("presence"),
                "diagnosis": analysis.get("diagnosis") or [],
                "opportunities": analysis.get("opportunities") or [],
                "cached": bool(analysis.get("cached")),
            }
        except Exception:
            logger.exception(
                "Live AEO analysis failed for run=%s prompt=%s", run_id, prompt_id
            )
            out["analysis"] = {
                "presence": "absent",
                "diagnosis": ["No se pudo generar el diagnóstico AEO para este test."],
                "opportunities": [],
                "cached": False,
                "error": True,
            }
    return out
