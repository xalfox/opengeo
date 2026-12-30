from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from aeo.clusters import normalize_cluster_id
from aeo.competitors import upsert_discovered_domains
from aeo.db import (
    count_llm_rows_for_run,
    count_serp_rows_for_run,
    db_session,
    fetch_all,
    finish_run,
    get_active_prompts,
    get_run,
    get_running_run,
    insert_run,
    insert_run_prompt_error,
    is_run_cancel_requested,
    monthly_spend_usd,
    refresh_root_run_coverage,
    release_stale_running_runs,
    resolve_root_run_id,
    resolve_snapshot_date,
    run_exists,
    touch_run_heartbeat,
    update_run_progress,
    upsert_llm_response,
    upsert_serp_aio,
    upsert_serp_organic,
)
from aeo.disambiguation import brand_mentioned, is_owned_domain
from aeo.dfs_client import (
    BudgetExceededError,
    DataForSEOApiError,
    DataForSEOClient,
    DataForSEOAuthError,
    InsufficientFundsError,
    check_budget,
    check_daily_budget,
    estimate_serp_cost_usd,
    estimate_weekly_cost_usd,
    error_type_for_status,
)
from aeo.llm_responses import (
    build_llm_task,
    normalize_llm_engine,
    parse_llm_response,
    resolve_llm_model,
)
from aeo.serp_aio import build_serp_task, parse_serp_response
from aeo.schedule import (
    ScheduleKind,
    anchor_week_to_force,
    monthly_fallback_skip_reason,
    schedule_period_for,
    schedule_run_id,
    should_run_schedule,
    weekly_run_id_for,
)
from aeo.settings import get_settings

logger = logging.getLogger(__name__)

LLM_ENGINES = ["chat_gpt", "perplexity", "gemini"]
RunMode = str  # serp | llm | all


def _ai_mode_enabled() -> bool:
    try:
        from aeo.system_config import get_config_value

        return str(get_config_value("google_ai_mode_enabled") or "").lower() in {"1", "true", "yes"}
    except Exception:
        return False


async def _fetch_ai_mode_row(
    client: DataForSEOClient,
    prompt: dict[str, Any],
    *,
    run_id: str,
    snapshot_date: str,
    cohort: Any,
    country: Any,
) -> dict[str, Any] | None:
    keyword = str(prompt.get("text") or "").strip()
    if not keyword:
        return None
    try:
        from aeo.markets import locale_for_prompt
        from aeo.settings import load_prompts_config

        with db_session() as conn:
            locale = locale_for_prompt(conn, prompt, (load_prompts_config().get("locale") or {}))
        result = await client.google_ai_mode_live(
            keyword,
            location_code=int(locale.get("location_code") or 2724),
            language_code=str(locale.get("language_code") or "es"),
        )
    except Exception:
        logger.exception("Google AI Mode failed for %s", prompt.get("prompt_id"))
        return None
    if not result:
        return None
    text_parts: list[str] = []
    sources: list[dict[str, str]] = []
    for item in result.get("items") or []:
        if not isinstance(item, dict):
            continue
        for key in ("markdown", "text", "description"):
            if item.get(key):
                text_parts.append(str(item[key]))
                break
        for ref in item.get("references") or item.get("items") or []:
            if isinstance(ref, dict) and (ref.get("url") or ref.get("domain")):
                sources.append(
                    {
                        "url": str(ref.get("url") or ""),
                        "domain": str(ref.get("domain") or ""),
                    }
                )
    blob = "\n".join(text_parts)[:4000]
    cited = any(is_owned_domain(s.get("domain") or s.get("url") or "") for s in sources)
    mentioned = brand_mentioned(blob)
    return {
        "run_id": run_id,
        "prompt_id": prompt["prompt_id"],
        "cluster": prompt.get("cluster"),
        "engine": "google_ai_mode",
        "model": "google-ai-mode",
        "prompt": keyword,
        "snapshot_date": snapshot_date,
        "response_text": blob,
        "sources": sources,
        "brand_mentioned": 1 if mentioned else 0,
        "brand_cited": 1 if cited else 0,
        "mention_signal": "citation" if cited else ("mention" if mentioned else "none"),
        "competitors": [],
        "cohort": cohort,
        "country": country,
        "geo_applied": 0,
    }


class RunCancelledError(Exception):
    """Operator requested abort (cooperative cancel or asyncio.Task.cancel)."""


_ENGINE_MODEL_ENV = {
    "chat_gpt": "LLM_CHATGPT_MODEL",
    "perplexity": "LLM_PERPLEXITY_MODEL",
    "gemini": "LLM_GEMINI_MODEL",
}


async def _ensure_llm_models_available(client: DataForSEOClient, engines: list[str] | None = None) -> None:
    """Fail early if any configured LLM model slug is missing on this DataForSEO account."""
    for engine in engines or LLM_ENGINES:
        model = resolve_llm_model(engine)
        try:
            available = await client.get_llm_models(engine)
        except Exception as exc:
            logger.warning("Could not list %s models before LLM phase: %s", engine, exc)
            continue
        if not available:
            logger.warning("%s models list empty; proceeding with %s", engine, model)
            continue
        if model not in available:
            env_hint = _ENGINE_MODEL_ENV.get(engine, "LLM_*_MODEL")
            raise DataForSEOApiError(
                40501,
                f"{engine} model {model!r} is not available on this DataForSEO account. "
                f"Available: {', '.join(available)}. Set {env_hint} to a valid slug.",
            )


@dataclass
class RunPlan:
    mode: RunMode
    scope: str
    cluster: str | None
    prompt_ids: list[str]
    prompts: list[dict[str, Any]]
    serp_prompts: list[dict[str, Any]]
    llm_prompts: list[dict[str, Any]]
    n_serp: int
    n_llm: int
    cost_estimated_usd: float
    run_id: str
    within_daily_budget: bool
    within_weekly_budget: bool
    within_monthly_budget: bool
    monthly_spent_usd: float
    monthly_budget_usd: float
    daily_budget_usd: float
    weekly_budget_usd: float
    source_run_id: str | None = None
    market_id: str = "es"


def weekly_run_id() -> str:
    return weekly_run_id_for(date.today())


def run_id_for_mode(
    mode: RunMode,
    *,
    smoke: bool = False,
    manual: bool = False,
    schedule: ScheduleKind | None = None,
    target_period: str | None = None,
) -> str:
    if schedule:
        return schedule_run_id(schedule, period=target_period)
    if manual:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        return f"{mode}-manual-{stamp}-{uuid.uuid4().hex[:6]}"
    if mode == "serp":
        rid = f"serp-{date.today().isoformat()}"
    elif mode == "llm":
        rid = f"llm-{weekly_run_id()}"
    else:
        rid = weekly_run_id()
    if smoke:
        rid = f"{rid}-smoke"
    return rid


def _schedule_cadence(schedule: ScheduleKind | None) -> str | None:
    """Cadencia explícita para runs programados; None → derivar del run_id."""
    if schedule == "weekly":
        return "weekly"
    if schedule in ("monthly-primary", "monthly-fallback"):
        return "monthly"
    return None


def resolve_prompts(
    *,
    cluster: str | None = None,
    prompt_ids: list[str] | None = None,
    cohort: str | None = None,
    market_id: str | None = None,
) -> list[dict[str, Any]]:
    from aeo.markets import BASE_MARKET_ID, current_market

    mid = market_id or current_market()
    with db_session() as conn:
        if prompt_ids:
            wanted = {pid.strip() for pid in prompt_ids if pid.strip()}
            placeholders = ",".join("?" * len(wanted))
            rows = fetch_all(
                conn,
                f"""
                SELECT * FROM prompts
                WHERE prompt_id IN ({placeholders})
                  AND status IN ('active', 'candidate')
                  AND COALESCE(market_id, ?) = ?
                """,
                (*tuple(sorted(wanted)), BASE_MARKET_ID, mid),
            )
            found = {r["prompt_id"] for r in rows}
            missing = wanted - found
            if missing:
                raise ValueError(f"Unknown or inactive prompt_ids: {sorted(missing)}")
            return rows
        prompts = get_active_prompts(conn, cohort=cohort, market_id=mid)

    if cluster:
        cluster_id = normalize_cluster_id(cluster)
        prompts = [p for p in prompts if normalize_cluster_id(p.get("cluster")) == cluster_id]
        if not prompts:
            raise ValueError(f"No active prompts in cluster '{cluster_id}'")

    return prompts


def plan_run_for_prompts(
    prompts: list[dict[str, Any]],
    mode: RunMode = "all",
    *,
    scope: str = "prompts",
    cluster: str | None = None,
    manual: bool = False,
    schedule: ScheduleKind | None = None,
    target_period: str | None = None,
    run_id: str | None = None,
) -> RunPlan:
    if not prompts:
        raise ValueError("No prompts provided")

    do_serp = mode in ("serp", "all")
    do_llm = mode in ("llm", "all")
    serp_prompts = [p for p in prompts if p["type"] in ("serp", "both")] if do_serp else []
    llm_prompts = [p for p in prompts if p["type"] in ("chat", "both")] if do_llm else []
    n_serp = len(serp_prompts)
    n_llm = len(llm_prompts) * len(LLM_ENGINES)

    if get_settings().aeo_demo_mode:
        cost_est = 0.0
    elif mode == "serp":
        cost_est = estimate_serp_cost_usd(n_serp)
    else:
        cost_est = estimate_weekly_cost_usd(n_serp, n_llm)

    settings = get_settings()
    with db_session() as conn:
        spent = monthly_spend_usd(conn)

    if mode == "serp":
        within_daily = estimate_serp_cost_usd(n_serp) <= settings.daily_budget_usd
    elif mode == "all":
        within_daily = estimate_serp_cost_usd(n_serp) <= settings.daily_budget_usd
    else:
        within_daily = True

    within_weekly = cost_est <= settings.weekly_budget_usd
    within_monthly = (spent + cost_est) <= settings.monthly_budget_usd_effective

    prompt_ids = [p["prompt_id"] for p in prompts]
    resolved_id = run_id or run_id_for_mode(
        mode,
        smoke=(scope == "prompts" and not schedule and not run_id),
        manual=manual and not schedule and not run_id,
        schedule=schedule,
        target_period=target_period,
    )

    return RunPlan(
        mode=mode,
        scope=scope,
        cluster=cluster,
        prompt_ids=prompt_ids,
        prompts=prompts,
        serp_prompts=serp_prompts,
        llm_prompts=llm_prompts,
        n_serp=n_serp,
        n_llm=n_llm,
        cost_estimated_usd=round(cost_est, 4),
        run_id=resolved_id,
        within_daily_budget=within_daily,
        within_weekly_budget=within_weekly,
        within_monthly_budget=within_monthly,
        monthly_spent_usd=round(spent, 4),
        monthly_budget_usd=settings.monthly_budget_usd_effective,
        daily_budget_usd=settings.daily_budget_usd,
        weekly_budget_usd=settings.weekly_budget_usd,
    )


def plan_run(
    mode: RunMode = "all",
    *,
    scope: str = "all",
    cluster: str | None = None,
    prompt_ids: list[str] | None = None,
    manual: bool = False,
    schedule: ScheduleKind | None = None,
    target_period: str | None = None,
    run_id: str | None = None,
    cohort: str | None = None,
    market_id: str | None = None,
) -> RunPlan:
    if scope == "cluster" and not cluster:
        raise ValueError("scope=cluster requires cluster")
    if scope == "prompts" and not prompt_ids:
        raise ValueError("scope=prompts requires prompt_ids")

    cluster_filter = cluster if scope == "cluster" else None
    ids_filter = prompt_ids if scope == "prompts" else None
    if scope == "all":
        cluster_filter = None
        ids_filter = None

    from aeo.markets import (
        BASE_MARKET_ID,
        assert_run_allowed,
        current_market,
        storage_run_id,
    )

    mid = (market_id or current_market() or BASE_MARKET_ID).strip().lower()
    if mid != BASE_MARKET_ID and (cohort or "d2_base") == "q4_geo":
        raise ValueError("q4_geo queda en el mercado España y no se mide en otro idioma.")
    with db_session() as conn:
        assert_run_allowed(conn, mid, scheduled=bool(schedule))
    prompts = resolve_prompts(
        cluster=cluster_filter, prompt_ids=ids_filter, cohort=cohort, market_id=mid
    )
    if not prompts:
        raise ValueError("No prompts matched the selected scope")

    plan = plan_run_for_prompts(
        prompts,
        mode,
        scope=scope,
        cluster=cluster_filter,
        manual=manual,
        schedule=schedule,
        target_period=target_period,
        run_id=run_id,
    )
    plan.market_id = mid
    plan.run_id = storage_run_id(mid, plan.run_id)
    return plan


def plan_to_dict(plan: RunPlan) -> dict[str, Any]:
    return {
        "mode": plan.mode,
        "scope": plan.scope,
        "cluster": plan.cluster,
        "prompt_ids": plan.prompt_ids,
        "n_prompts": len(plan.prompts),
        "n_serp_calls": plan.n_serp,
        "n_llm_calls": plan.n_llm,
        "cost_estimated_usd": plan.cost_estimated_usd,
        "run_id_preview": plan.run_id,
        "within_daily_budget": plan.within_daily_budget,
        "within_weekly_budget": plan.within_weekly_budget,
        "within_monthly_budget": plan.within_monthly_budget,
        "monthly_spent_usd": plan.monthly_spent_usd,
        "monthly_budget_usd": plan.monthly_budget_usd,
        "monthly_remaining_usd": round(plan.monthly_budget_usd - plan.monthly_spent_usd, 4),
        "daily_budget_usd": plan.daily_budget_usd,
        "weekly_budget_usd": plan.weekly_budget_usd,
        "can_start": plan.within_monthly_budget,
    }


def _enforce_budget(plan: RunPlan) -> None:
    settings = get_settings()
    if not plan.within_monthly_budget:
        raise BudgetExceededError(
            f"Estimated cost ${plan.cost_estimated_usd:.2f} would exceed monthly budget "
            f"${settings.monthly_budget_usd_effective:.2f} "
            f"(spent ${plan.monthly_spent_usd:.2f} this month)"
        )
    if plan.mode == "serp":
        check_daily_budget(plan.n_serp)
    elif plan.mode == "llm":
        check_budget(0, plan.n_llm)
    else:
        check_budget(plan.n_serp, plan.n_llm)


async def launch_anchor_week(
    period: str,
    *,
    actor: str | None = None,
    origin: str | None = None,
) -> str | None:
    """Run the month's anchor week when day 1 has arrived and it is not ok.

    Returns the week label when a run was launched, else None. An ok week is
    not relaunched.
    """
    with db_session() as conn:
        pending = anchor_week_to_force(conn, period)
    if not pending:
        return None
    logger.info(
        "Forcing anchor week %s so month %s can close on day 1",
        pending,
        period,
    )
    await run_pipeline(
        mode="all",
        force=False,
        schedule="weekly",
        target_period=pending,
        actor=actor,
        origin=origin,
    )
    return pending


async def run_pipeline(
    mode: RunMode = "all",
    force: bool = False,
    prompt_ids: list[str] | None = None,
    *,
    cluster: str | None = None,
    manual: bool = False,
    run_id: str | None = None,
    n_serp_planned: int | None = None,
    n_llm_planned: int | None = None,
    scope: str | None = None,
    skip_budget: bool = False,
    source_run_id: str | None = None,
    schedule: ScheduleKind | None = None,
    target_period: str | None = None,
    actor: str | None = None,
    origin: str | None = None,
) -> str:
    if origin is None:
        origin = "cron" if schedule else "cli"
    if actor is None:
        actor = origin
    if schedule and not should_run_schedule(schedule):
        logger.info(
            "Skipping scheduled %s run: today is not a valid day for this schedule",
            schedule,
        )
        return ""

    # Guard del programador (incidente 01-oct-2026): no lanzar el fallback
    # mensual si el primario del periodo ya está ok por D2-A — el fallback
    # duplicaría un mes ya completo (424 prompts, $7,48).
    # Antes, el día 1 fuerza la semana ancla del mes si aún no está ok.
    if schedule == "monthly-fallback" and not force and not manual:
        guard_period = target_period or schedule_period_for("monthly-fallback")
        await launch_anchor_week(guard_period, actor=actor, origin=origin)
        with db_session() as conn:
            skip_reason = monthly_fallback_skip_reason(conn, guard_period)
        if skip_reason:
            logger.info(
                "Skipping scheduled monthly-fallback for %s: %s",
                guard_period,
                skip_reason,
            )
            return schedule_run_id("monthly-fallback", period=guard_period)

    plan = plan_run(
        mode,
        scope="prompts" if prompt_ids else ("cluster" if cluster else "all"),
        cluster=cluster,
        prompt_ids=prompt_ids,
        manual=manual,
        schedule=schedule,
        target_period=target_period,
        run_id=run_id,
    )
    if run_id:
        plan.run_id = run_id
    if source_run_id:
        plan.source_run_id = source_run_id

    do_serp = mode in ("serp", "all")
    do_llm = mode in ("llm", "all")
    prompts = plan.prompts
    serp_prompts = plan.serp_prompts
    llm_prompts = plan.llm_prompts
    n_serp = n_serp_planned if n_serp_planned is not None else plan.n_serp
    n_llm = n_llm_planned if n_llm_planned is not None else plan.n_llm
    run_id = plan.run_id

    with db_session() as conn:
        if not force and not manual and run_exists(conn, run_id, "ok"):
            logger.info("Run %s already completed, skipping", run_id)
            return run_id
        # Weekly must measure the full catalog — never silently run a subset (e.g. 52 of 158).
        if schedule == "weekly" and do_llm and not manual and not prompt_ids:
            from aeo.llm_coverage import catalog_llm_prompt_count

            expected = catalog_llm_prompt_count(conn, market_id=plan.market_id)
            got = len(llm_prompts)
            if expected > 0 and got < expected:
                msg = (
                    f"Cobertura LLM incompleta: planificados {got} prompts, "
                    f"elegibles en catálogo {expected}. Abortado para no medir un subconjunto "
                    "en silencio. Revisa prompts activos chat|both (d2_base)."
                )
                logger.error(msg)
                raise RuntimeError(msg)
        # Cross-process guard: cron and API run in separate processes, the
        # in-process lock in run_controller does not cover this path.
        release_stale_running_runs(conn)
        active = get_running_run(conn)
        if active and active.get("run_id") != run_id:
            raise RuntimeError(
                f"Another run is already in progress: {active['run_id']}"
            )

    if get_settings().aeo_demo_mode:
        skip_budget = True

    if not skip_budget:
        try:
            _enforce_budget(plan)
        except BudgetExceededError as exc:
            logger.error("Budget guard triggered: %s", exc)
            with db_session() as conn:
                insert_run(
                    conn,
                    run_id,
                    len(prompts),
                    mode=mode,
                    n_serp_planned=n_serp,
                    n_llm_planned=n_llm,
                    scope=scope or plan.scope,
                    scope_cluster=plan.cluster,
                    planned_prompt_ids=plan.prompt_ids,
                    source_run_id=plan.source_run_id,
                    cadence=_schedule_cadence(schedule),
                    actor=actor,
                    origin=origin,
                    market_id=plan.market_id,
                )
                finish_run(conn, run_id, status="aborted_budget", cost_estimated_usd=plan.cost_estimated_usd)
            try:
                from aeo.alerts import notify_run_finished

                await notify_run_finished(
                    run_id=run_id,
                    status="aborted_budget",
                    mode=mode,
                    error_summary=str(exc),
                    cost_estimated_usd=plan.cost_estimated_usd,
                )
            except Exception:
                logger.exception("Alert notify failed for budget abort %s", run_id)
            return run_id

    with db_session() as conn:
        insert_run(
            conn,
            run_id,
            len(prompts),
            mode=mode,
            n_serp_planned=n_serp,
            n_llm_planned=n_llm,
            scope=scope or plan.scope,
            scope_cluster=plan.cluster,
            cost_estimated_usd=plan.cost_estimated_usd,
            planned_prompt_ids=plan.prompt_ids,
            source_run_id=plan.source_run_id,
            cadence=_schedule_cadence(schedule),
            actor=actor,
            origin=origin,
            market_id=plan.market_id,
        )
        # Child retries ingest into the root/original run so daily coverage stays unified.
        if plan.source_run_id:
            ingest_run_id = resolve_root_run_id(conn, plan.source_run_id)
        else:
            ingest_run_id = run_id
        snapshot_date = resolve_snapshot_date(conn, ingest_run_id)

    if get_settings().aeo_demo_mode:
        from aeo.demo_run import ingest_demo_run

        serp_done, llm_done = await ingest_demo_run(
            run_id=ingest_run_id,
            prompts=prompts,
            serp_prompts=serp_prompts,
            llm_prompts=llm_prompts,
            snapshot_date=snapshot_date,
            market_id=plan.market_id,
            do_serp=do_serp,
            do_llm=do_llm,
        )
        with db_session() as conn:
            finish_run(
                conn,
                run_id,
                status="ok",
                n_serp_calls=serp_done,
                n_llm_calls=llm_done,
                cost_estimated_usd=0.0,
                cost_actual_usd=0.0,
                api_error_count=0,
            )
        try:
            import threading

            from aeo.report_cache import refresh_derived_reports

            threading.Thread(
                target=refresh_derived_reports, name=f"refresh-{run_id}", daemon=True
            ).start()
        except Exception:
            logger.exception("Could not refresh derived reports after demo %s", run_id)
        logger.info("Demo mock run completed without paid calls: %s", run_id)
        return run_id

    client = DataForSEOClient()
    serp_done = 0
    llm_done = 0
    api_errors = 0
    cost_est = plan.cost_estimated_usd
    balance_start: float | None = None
    # Planned ids for this pipeline session (auto-retry only re-runs still-missing among these).
    session_serp_ids = {str(p["prompt_id"]) for p in serp_prompts}
    session_llm_ids = {str(p["prompt_id"]) for p in llm_prompts}
    prompts_by_id = {str(p["prompt_id"]): p for p in prompts}

    # prompt_id|engine → last permanent/non-retryable error (skip on auto-retry)
    permanent_llm_failures: set[str] = set()

    def _error_key(prompt_id: str, engine: str | None) -> str:
        return f"{prompt_id}|{engine or ''}"

    def _record_prompt_error(
        *,
        prompt_id: str,
        phase: str,
        exc: BaseException,
        engine: str | None = None,
        error_type: str = "error",
    ) -> None:
        nonlocal api_errors
        api_errors += 1
        dfs_status_code: int | None = None
        resolved_type = error_type
        if isinstance(exc, DataForSEOApiError):
            dfs_status_code = int(exc.status_code or 0) or None
            resolved_type = exc.error_type or error_type_for_status(exc.status_code) or error_type
            # Only skip auto-retry for permanent codes (e.g. 40501 invalid model).
            if phase == "llm" and exc.is_permanent:
                permanent_llm_failures.add(_error_key(prompt_id, engine))
        elif isinstance(exc, TimeoutError):
            resolved_type = "timeout"
        with db_session() as conn:
            insert_run_prompt_error(
                conn,
                run_id=run_id,
                prompt_id=prompt_id,
                phase=phase,
                engine=engine,
                error_type=resolved_type,
                message=str(exc),
                dfs_status_code=dfs_status_code,
            )

    async def _spend_delta() -> float | None:
        """Account balance drop during the run (USD spent)."""
        try:
            balance_end = await client.get_balance_usd()
        except Exception:
            logger.exception("Could not read end balance for %s", run_id)
            return None
        if balance_start is None or balance_end is None:
            return None
        spend = max(0.0, float(balance_start) - float(balance_end))
        return spend

    async def _finish_and_alert(
        *,
        status: str,
        error_summary: str | None = None,
        cost_actual_usd: float | None = None,
    ) -> str:
        persisted = status
        with db_session() as conn:
            finish_run(
                conn,
                run_id,
                status=status,
                n_serp_calls=serp_done,
                n_llm_calls=llm_done,
                cost_estimated_usd=cost_est,
                cost_actual_usd=cost_actual_usd,
                api_error_count=api_errors,
                error_summary=error_summary,
            )
            saved = get_run(conn, run_id)
            persisted = str((saved or {}).get("status") or status)
            if ingest_run_id != run_id:
                try:
                    refresh_root_run_coverage(conn, ingest_run_id)
                except Exception:
                    logger.exception("Failed to refresh root coverage for %s", ingest_run_id)
        try:
            from aeo.alerts import notify_high_error_events, notify_run_finished
            from aeo.canonical import error_threshold

            await notify_run_finished(
                run_id=run_id,
                status=persisted,
                mode=mode,
                error_summary=error_summary,
                cost_estimated_usd=cost_est,
                cost_actual_usd=cost_actual_usd,
                n_serp_calls=serp_done,
                n_llm_calls=llm_done,
            )
            planned_calls = int(n_serp or 0) + int(n_llm or 0)
            if persisted == "ok" and api_errors > error_threshold(planned_calls):
                await notify_high_error_events(
                    run_id=run_id,
                    api_error_count=api_errors,
                    threshold=error_threshold(planned_calls),
                    mode=mode,
                )
            from aeo.alerts import notify_signal_rules

            with db_session() as alert_conn:
                await notify_signal_rules(alert_conn, run_id=run_id)
        except Exception:
            logger.exception("Alert notify failed for %s", run_id)

        if persisted in ("ok", "partial"):
            try:
                from aeo.opportunity_engine import generate_opportunities_after_run

                await generate_opportunities_after_run(ingest_run_id)
            except Exception:
                logger.exception("Opportunity generation failed for %s", ingest_run_id)

            if persisted == "ok":
                try:
                    from aeo.db import db_session as _opp_session
                    from aeo.opportunities import remeasure_open_opportunities

                    with _opp_session() as opp_conn:
                        remeasure_open_opportunities(opp_conn, run_id=ingest_run_id)
                except Exception:
                    logger.exception("Opportunity remeasure failed for %s", ingest_run_id)

            try:
                from aeo.db import db_session as _sent_session
                from aeo.sentiment import classify_run_mentions

                with _sent_session() as sent_conn:
                    await classify_run_mentions(sent_conn, ingest_run_id)
            except Exception:
                logger.exception("Sentiment classification failed for %s", ingest_run_id)

            if mode in ("serp", "all"):
                try:
                    from aeo.db import db_session as _db_session
                    from aeo.insights import generate_and_store_run_insights

                    with _db_session() as conn:
                        generate_and_store_run_insights(conn, ingest_run_id)
                except Exception:
                    logger.exception("Run insights generation failed for %s", ingest_run_id)
        return persisted

    try:
        await client.ping()
        logger.info(
            "DataForSEO auth OK (mode=%s run_id=%s ingest_run_id=%s snapshot=%s)",
            mode,
            run_id,
            ingest_run_id,
            snapshot_date,
        )
        try:
            balance_start = await client.get_balance_usd()
        except Exception:
            logger.exception("Could not read start balance for %s", run_id)
            balance_start = None

        progress_lock = asyncio.Lock()
        settings = get_settings()
        serp_concurrency = max(1, int(settings.serp_concurrency or 1))
        llm_concurrency = max(1, int(settings.llm_concurrency or 1))
        auto_retry_max = max(0, int(settings.run_auto_retry_max or 0))
        auto_retry_pause_s = float(settings.run_auto_retry_pause_s or 0)

        def _raise_if_cancelled() -> None:
            with db_session() as conn:
                if is_run_cancel_requested(conn, run_id):
                    raise RunCancelledError(run_id)

        async def _heartbeat() -> None:
            with db_session() as conn:
                touch_run_heartbeat(conn, run_id)

        def _sync_progress(conn) -> None:
            update_run_progress(conn, run_id, n_serp_calls=serp_done, n_llm_calls=llm_done)
            if ingest_run_id != run_id:
                update_run_progress(
                    conn,
                    ingest_run_id,
                    n_serp_calls=count_serp_rows_for_run(conn, ingest_run_id),
                    n_llm_calls=count_llm_rows_for_run(conn, ingest_run_id),
                )

        async def _ingest_serp(prompt: dict[str, Any]) -> None:
            nonlocal serp_done, api_errors
            _raise_if_cancelled()
            try:
                task, geo_applied = build_serp_task(prompt)
                resp = await client.serp_organic_advanced([task], on_heartbeat=_heartbeat)
                row = parse_serp_response(
                    resp,
                    run_id=ingest_run_id,
                    prompt=prompt,
                    snapshot_date=snapshot_date,
                    geo_applied=geo_applied,
                )
                organic = row.pop("organic_rows", [])
                for org in organic:
                    org["cohort"] = row.get("cohort")
                    org["country"] = row.get("country")
                    org["geo_applied"] = geo_applied
                ai_row = None
                if _ai_mode_enabled():
                    ai_row = await _fetch_ai_mode_row(
                        client,
                        prompt,
                        run_id=ingest_run_id,
                        snapshot_date=snapshot_date,
                        cohort=row.get("cohort"),
                        country=row.get("country"),
                    )
                async with progress_lock:
                    with db_session() as conn:
                        if is_run_cancel_requested(conn, run_id):
                            raise RunCancelledError(run_id)
                        upsert_serp_aio(conn, row)
                        if organic:
                            upsert_serp_organic(conn, organic)
                        if ai_row:
                            upsert_llm_response(conn, ai_row)
                        domains = row.get("competitors") or []
                        upsert_discovered_domains(conn, domains, prompt["cluster"], snapshot_date)
                        serp_done += 1
                        _sync_progress(conn)
            except RunCancelledError:
                raise
            except (DataForSEOAuthError, InsufficientFundsError):
                raise
            except DataForSEOApiError as exc:
                logger.error("SERP API error for %s: %s", prompt["prompt_id"], exc)
                async with progress_lock:
                    _record_prompt_error(
                        prompt_id=prompt["prompt_id"],
                        phase="serp",
                        exc=exc,
                    )
            except Exception as exc:
                logger.error("SERP failed for %s: %s", prompt["prompt_id"], exc)
                async with progress_lock:
                    _record_prompt_error(
                        prompt_id=prompt["prompt_id"],
                        phase="serp",
                        exc=exc,
                        error_type=type(exc).__name__,
                    )

        async def _run_serp_batch(batch: list[dict[str, Any]]) -> None:
            if not batch:
                return
            serp_sem = asyncio.Semaphore(serp_concurrency)

            async def _serp_worker(prompt: dict[str, Any]) -> None:
                async with serp_sem:
                    await _ingest_serp(prompt)

            serp_results = await asyncio.gather(
                *(_serp_worker(p) for p in batch),
                return_exceptions=True,
            )
            for result in serp_results:
                if isinstance(result, RunCancelledError):
                    raise result
                if isinstance(result, (DataForSEOAuthError, InsufficientFundsError)):
                    raise result
                if isinstance(result, asyncio.CancelledError):
                    raise RunCancelledError(run_id)
                if isinstance(result, BaseException):
                    logger.error("Unexpected SERP worker result: %s", result)

        async def _ingest_llm(engine: str, prompt: dict[str, Any]) -> None:
            nonlocal llm_done, api_errors
            _raise_if_cancelled()
            try:
                task, geo_applied = build_llm_task(prompt, engine)
                resp = await client.llm_response(engine, [task])
                row = parse_llm_response(
                    resp,
                    run_id=ingest_run_id,
                    prompt=prompt,
                    engine=engine,
                    snapshot_date=snapshot_date,
                    geo_applied=geo_applied,
                )
                async with progress_lock:
                    with db_session() as conn:
                        if is_run_cancel_requested(conn, run_id):
                            raise RunCancelledError(run_id)
                        upsert_llm_response(conn, row)
                        domains = row.get("competitors") or []
                        upsert_discovered_domains(conn, domains, prompt["cluster"], snapshot_date)
                        llm_done += 1
                        _sync_progress(conn)
            except RunCancelledError:
                raise
            except (DataForSEOAuthError, InsufficientFundsError):
                raise
            except DataForSEOApiError as exc:
                logger.error("LLM API error for %s/%s: %s", prompt["prompt_id"], engine, exc)
                async with progress_lock:
                    _record_prompt_error(
                        prompt_id=prompt["prompt_id"],
                        phase="llm",
                        engine=engine,
                        exc=exc,
                    )
            except Exception as exc:
                logger.error("LLM failed for %s/%s: %s", prompt["prompt_id"], engine, exc)
                async with progress_lock:
                    _record_prompt_error(
                        prompt_id=prompt["prompt_id"],
                        phase="llm",
                        engine=engine,
                        exc=exc,
                        error_type=type(exc).__name__,
                    )

        async def _run_llm_jobs(jobs: list[tuple[str, dict[str, Any]]]) -> None:
            """Run specific (engine, prompt) jobs only — never re-fire engines already done."""
            if not jobs:
                return
            await _ensure_llm_models_available(
                client, engines=sorted({engine for engine, _ in jobs})
            )
            llm_sem = asyncio.Semaphore(llm_concurrency)
            gemini_sem = asyncio.Semaphore(gemini_concurrency)

            async def _llm_worker(engine: str, prompt: dict[str, Any]) -> None:
                if engine == "gemini":
                    async with gemini_sem:
                        async with llm_sem:
                            await _ingest_llm(engine, prompt)
                else:
                    async with llm_sem:
                        await _ingest_llm(engine, prompt)

            llm_results = await asyncio.gather(
                *(_llm_worker(engine, prompt) for engine, prompt in jobs),
                return_exceptions=True,
            )
            for result in llm_results:
                if isinstance(result, RunCancelledError):
                    raise result
                if isinstance(result, (DataForSEOAuthError, InsufficientFundsError)):
                    raise result
                if isinstance(result, asyncio.CancelledError):
                    raise RunCancelledError(run_id)
                if isinstance(result, BaseException):
                    logger.error("Unexpected LLM worker result: %s", result)

        def _session_missing(
            *,
            skip_permanent_llm: bool = False,
        ) -> tuple[list[dict[str, Any]], list[tuple[str, dict[str, Any]]]]:
            with db_session() as conn:
                done_serp = {
                    str(r["prompt_id"])
                    for r in fetch_all(
                        conn,
                        "SELECT DISTINCT prompt_id FROM serp_aio WHERE run_id = ?",
                        (ingest_run_id,),
                    )
                    if r.get("prompt_id")
                }
                done_llm_pairs = {
                    (str(r["prompt_id"]), normalize_llm_engine(str(r["engine"])))
                    for r in fetch_all(
                        conn,
                        "SELECT prompt_id, engine FROM llm_responses WHERE run_id = ?",
                        (ingest_run_id,),
                    )
                    if r.get("prompt_id") and r.get("engine")
                }
            miss_serp = [
                prompts_by_id[pid]
                for pid in sorted(session_serp_ids - done_serp)
                if pid in prompts_by_id
            ]
            miss_llm_jobs: list[tuple[str, dict[str, Any]]] = []
            for pid in sorted(session_llm_ids):
                prompt = prompts_by_id.get(pid)
                if not prompt:
                    continue
                for eng in LLM_ENGINES:
                    stored = normalize_llm_engine(eng)
                    if (pid, stored) in done_llm_pairs:
                        continue
                    if skip_permanent_llm and _error_key(pid, eng) in permanent_llm_failures:
                        continue
                    miss_llm_jobs.append((eng, prompt))
            return miss_serp, miss_llm_jobs

        gemini_concurrency = max(1, int(settings.llm_gemini_concurrency or 1))

        # Initial pass — only work still missing on ingest_run_id (retry-missing
        # must not re-bill SERP/engines already present on the root run).
        initial_serp, initial_llm_jobs = _session_missing(skip_permanent_llm=False)
        await _run_serp_batch(initial_serp)
        await _run_llm_jobs(initial_llm_jobs)

        # Auto-retry still-missing pairs only (skip permanent DFS failures like 40501).
        for attempt in range(1, auto_retry_max + 1):
            miss_serp, miss_llm_jobs = _session_missing(skip_permanent_llm=True)
            if not miss_serp and not miss_llm_jobs:
                break
            logger.info(
                "Auto-retry %d/%d for %s (ingest=%s): %d serp, %d llm pairs still missing",
                attempt,
                auto_retry_max,
                run_id,
                ingest_run_id,
                len(miss_serp),
                len(miss_llm_jobs),
            )
            if auto_retry_pause_s > 0:
                await asyncio.sleep(auto_retry_pause_s)
            await _run_serp_batch(miss_serp)
            await _run_llm_jobs(miss_llm_jobs)

        miss_serp, miss_llm_jobs = _session_missing(skip_permanent_llm=False)
        still_missing = len(miss_serp) + len(miss_llm_jobs)
        spend = await _spend_delta()
        if still_missing == 0:
            final_status = "ok"
            error_summary = None
        elif (serp_done + llm_done) == 0:
            final_status = "error"
            error_summary = (
                f"{api_errors} prompt-level error(s) during run"
                if api_errors
                else f"{still_missing} prompt(s) still missing"
            )
        else:
            final_status = "partial"
            error_summary = (
                f"{api_errors} prompt-level error(s) during run; {still_missing} still missing"
                if api_errors
                else f"{still_missing} prompt(s) still missing"
            )

        persisted = await _finish_and_alert(
            status=final_status,
            error_summary=error_summary,
            cost_actual_usd=spend,
        )
        logger.info(
            "run_event run_id=%s source_run_id=%s event=run_finished status=%s caller_status=%s serp=%d llm=%d errors=%d missing=%d ingest=%s spend=%s",
            run_id,
            plan.source_run_id or "",
            persisted,
            final_status,
            serp_done,
            llm_done,
            api_errors,
            still_missing,
            ingest_run_id,
            spend,
        )
        # Brand-index photos run on their own cron (15th and month end),
        # not at the end of the weekly prompt run.

    except RunCancelledError:
        logger.warning("Run %s aborted by operator", run_id)
        spend = await _spend_delta()
        await _finish_and_alert(
            status="aborted",
            error_summary="Aborted by operator",
            cost_actual_usd=spend,
        )
    except asyncio.CancelledError:
        logger.warning("Run %s cancelled (asyncio)", run_id)
        spend = await _spend_delta()
        await _finish_and_alert(
            status="aborted",
            error_summary="Aborted by operator",
            cost_actual_usd=spend,
        )
        raise
    except DataForSEOAuthError as exc:
        logger.error("Auth failed: %s", exc)
        spend = await _spend_delta()
        await _finish_and_alert(
            status="error",
            error_summary=f"Auth failed: {exc}",
            cost_actual_usd=spend,
        )
    except InsufficientFundsError as exc:
        logger.error("Insufficient funds: %s", exc)
        spend = await _spend_delta()
        await _finish_and_alert(
            status="error",
            error_summary=f"Insufficient funds: {exc}",
            cost_actual_usd=spend,
        )
    except Exception as exc:
        logger.exception("Run failed: %s", exc)
        spend = await _spend_delta()
        await _finish_and_alert(
            status="partial" if serp_done or llm_done else "error",
            error_summary=f"Run failed: {exc}",
            cost_actual_usd=spend,
        )
    finally:
        try:
            await client.aclose()
        except Exception:
            logger.exception("Could not close DataForSEO HTTP client for %s", run_id)

    try:
        import threading

        from aeo.report_cache import refresh_derived_reports

        threading.Thread(
            target=refresh_derived_reports, name=f"refresh-{run_id}", daemon=True
        ).start()
    except Exception:
        logger.exception("Could not refresh derived reports after %s", run_id)
    return run_id


async def run_weekly(force: bool = False, prompt_ids: list[str] | None = None) -> str:
    return await run_pipeline(mode="all", force=force, prompt_ids=prompt_ids)


SMOKE_PROMPT_IDS = ["be_001", "da_002", "gl_003", "fe_001", "cy_002"]


def main() -> None:
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="aeo.run")
    parser.add_argument("--force", action="store_true", help="Re-run even if run_id exists")
    parser.add_argument("--mode", choices=["serp", "llm", "all"], default="all", help="Ingestion mode")
    parser.add_argument("--prompt-ids", type=str, help="Comma-separated prompt IDs subset")
    parser.add_argument("--cluster", type=str, help="Run only prompts in this cluster")
    parser.add_argument("--smoke", action="store_true", help="Run 5-prompt smoke subset")
    parser.add_argument(
        "--schedule",
        choices=["weekly", "monthly-primary", "monthly-fallback"],
        default=None,
        help="Scheduled slot (sets stable run_id; monthly-primary no-ops unless last day of month)",
    )
    parser.add_argument(
        "--target-period",
        type=str,
        default=None,
        help="Override period for schedule backfill (YYYY-Www or YYYY-MM)",
    )
    args = parser.parse_args()

    prompt_ids = None
    if args.smoke:
        prompt_ids = SMOKE_PROMPT_IDS
    elif args.prompt_ids:
        prompt_ids = [p.strip() for p in args.prompt_ids.split(",") if p.strip()]

    asyncio.run(
        run_pipeline(
            mode=args.mode,
            force=args.force or bool(prompt_ids),
            prompt_ids=prompt_ids,
            cluster=args.cluster,
            schedule=args.schedule,
            target_period=args.target_period,
        )
    )


if __name__ == "__main__":
    main()
