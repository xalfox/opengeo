from __future__ import annotations

import json
import logging
import re
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.routing import Route

from aeo.admin import (
    build_admin_status,
    export_api_key,
    get_admin_config,
    get_api_key_status,
    patch_admin_config,
    set_api_key,
    test_dfs_credentials,
    update_dfs_credentials,
    verify_admin_key,
)
from aeo.competitors import (
    bulk_update_competitor_status,
    confirm_discovered_domains,
    create_competitor,
    get_competitor_kpis,
    get_competitor_mentions,
    get_competitor_series,
    get_competitors,
    get_new_competitors,
    update_competitor_status,
)
from aeo.competitor_discovery import (
    discover_competitors,
    estimate_discover_cost,
)
from aeo.dfs_client import BudgetExceededError
from aeo.clusters import (
    UNCLUSTERED_ID,
    UNCLUSTERED_LABEL,
    cluster_exists,
    create_cluster,
    delete_cluster,
    display_cluster_label,
    enrich_prompt_row,
    label_map,
    list_clusters,
    normalize_cluster_id,
    update_cluster,
)
from aeo.db import (
    db_session,
    execute,
    fetch_all,
    fetch_one,
    get_active_research_sessions,
    get_research_session,
    get_run,
    get_running_run,
    hide_run,
    init_db,
    list_research_sessions,
    list_run_events,
    list_runs,
    patch_research_preview,
    release_all_running_research,
    unhide_run,
    upsert_prompt,
    utc_now,
)
from aeo.generate import generate_candidates
from aeo.live_test import estimate_live_test, prepare_live_test
from aeo.research_controller import abort_research, start_discover, start_generate
from aeo.run import plan_run, plan_to_dict
from aeo.run_controller import (
    abort_run,
    is_run_in_progress,
    run_status_payload,
    start_background_run,
)
from aeo.sql_dialect import parse_json_field
from aeo import presentation
from aeo.sov import (
    get_aio_overlap,
    get_classic_sov_series,
    compare_kpis,
    get_gaps,
    get_gap_prompts,
    get_global_kpis,
    get_prompt_detail,
    get_prompt_movers,
    get_prompt_visibility,
    get_run_coverage,
    get_sov_series,
)
from aeo.asgi_auth import ApiKeyAuthMiddleware
from aeo.mcp_server import mcp as mcp_server
from aeo.settings import get_settings

_mcp_starlette = mcp_server.streamable_http_app()
_mcp_asgi = next(
    r.app for r in _mcp_starlette.routes if getattr(r, "path", "") == "/mcp"
)


@asynccontextmanager
async def lifespan(_app: FastAPI):  # type: ignore[no-untyped-def]
    from aeo.db import migrate_db, release_all_running_runs

    migrate_db()
    # Container recreate kills every worker; any leftover running row is an orphan.
    with db_session() as conn:
        released = release_all_running_runs(conn)
        released_research = release_all_running_research(conn)
    if released:
        logging.getLogger(__name__).warning(
            "Released orphan running runs on startup: %s", released
        )
    if released_research:
        logging.getLogger(__name__).warning(
            "Released orphan research sessions on startup: %s", released_research
        )
    import os
    import threading

    if os.environ.get("AEO_SKIP_STARTUP_WARM") != "1":
        threading.Thread(
            target=_warm_reports_on_startup, name="report-warm", daemon=True
        ).start()
    # StreamableHTTPSessionManager.run() is single-shot; reset so TestClient
    # (and rare process reloads) can re-enter lifespan safely.
    session_manager = mcp_server.session_manager
    session_manager._has_started = False  # noqa: SLF001 — SDK has no public reset
    async with session_manager.run():
        yield


def _warm_reports_on_startup() -> None:
    from aeo.report_cache import (
        cache_key,
        ensure_cache_version,
        load_cached_report,
        load_today_digest,
        payload_has_required_keys,
        refresh_derived_reports,
    )
    from aeo.db import db_session

    # Commit purge/version bump BEFORE warm — same open txn deadlocks on
    # DELETE executive_report_cache vs warm INSERTs.
    with db_session() as conn:
        purged = ensure_cache_version(conn)
    if purged:
        refresh_derived_reports()
        return
    with db_session() as conn:
        has_exec = payload_has_required_keys(
            "week",
            load_cached_report(
                conn,
                cache_key(
                    grain="week", period=None, cohort="d2_base", composition="lfl"
                ),
            ),
        )
        has_today = payload_has_required_keys("today", load_today_digest(conn))
        has_share = payload_has_required_keys(
            "week_share",
            load_cached_report(
                conn,
                cache_key(
                    grain="week_share", period=None, cohort="d2_base", composition="lfl"
                ),
            ),
        )
    if has_exec and has_today and has_share:
        return
    refresh_derived_reports()


_CITATION_JOIN_S = 2.0


def _still_calculating(detail: str) -> None:
    """Cold cache: the build keeps running; the client retries after Retry-After."""
    raise HTTPException(
        status_code=504,
        detail=detail,
        headers={"Retry-After": "3"},
    )


app = FastAPI(title="OpenGEO", version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def _bind_request_market(request: Request, call_next):
    from aeo.markets import bind_market, reset_market

    raw = request.query_params.get("market") or request.headers.get("x-aeo-market")
    token = bind_market(raw)
    try:
        return await call_next(request)
    finally:
        reset_market(token)

# Same-origin behind the web proxy needs no CORS; only enable it when origins
# are explicitly configured (comma-separated CORS_ORIGINS).
_cors_origins = [o.strip() for o in get_settings().cors_origins.split(",") if o.strip()]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# Pure ASGI auth (not BaseHTTPMiddleware) — required for MCP SSE/streamable HTTP.
app.add_middleware(ApiKeyAuthMiddleware)

# MCP Streamable HTTP endpoint (JSON-RPC 2.0).
app.router.routes.append(Route("/mcp", endpoint=_mcp_asgi))


class PromptCreate(BaseModel):
    prompt_id: str | None = None
    cluster: str | None = None
    text: str = Field(min_length=3)
    type: str = Field(pattern="^(serp|chat|both)$")
    status: str = Field(default="active", pattern="^(active|candidate|archived)$")


class PromptUpdate(BaseModel):
    """Partial update — omit fields to leave unchanged; set cluster null for unclustered."""

    text: str | None = None
    type: str | None = Field(default=None, pattern="^(serp|chat|both)$")
    cluster: str | None = None
    icp: str | None = None
    business_weight: float | None = None


class PromptBulkTypeUpdate(BaseModel):
    prompt_ids: list[str] = Field(min_length=1, max_length=200)
    type: str = Field(pattern="^(serp|chat|both)$")


class PromptBulkStatusUpdate(BaseModel):
    prompt_ids: list[str] = Field(min_length=1, max_length=200)
    status: str = Field(pattern="^(active|candidate|archived)$")


class MetricImpactRequest(BaseModel):
    prompt_ids: list[str] = Field(min_length=1, max_length=200)


class ClusterCreate(BaseModel):
    id: str | None = Field(default=None, min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=120)
    terms: list[str] = Field(default_factory=list)
    sort_order: int = 0


class ClusterUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=120)
    terms: list[str] | None = None
    sort_order: int | None = None


class GenerateRequest(BaseModel):
    cluster: str
    top: int = Field(default=15, ge=1, le=50)


class DiscoverRequest(BaseModel):
    seed: str = Field(min_length=3, max_length=250)
    cluster: str
    limit: int = Field(default=50, ge=5, le=100)
    strategy: str = Field(default="focused", pattern="^focused$")
    deep_serp: bool = False


class ResearchGenerateRequest(BaseModel):
    session_id: str
    cluster: str
    keywords: list[str] = Field(default_factory=list, max_length=50)
    proposals: list[dict[str, Any]] = Field(default_factory=list, max_length=50)


class ResearchPreviewPatch(BaseModel):
    candidates: list[dict[str, Any]] | None = None
    prompt_suggestions: list[dict[str, Any]] | None = None


class ResearchCompetitorsConfirm(BaseModel):
    session_id: str
    domains: list[str] = Field(min_length=1, max_length=40)
    status: str = Field(default="discovered", pattern="^(tracked|discovered)$")


class RunEstimateRequest(BaseModel):
    mode: str = Field(default="all", pattern="^(serp|llm|all)$")
    scope: str = Field(default="all", pattern="^(all|cluster|prompts)$")
    cluster: str | None = None
    prompt_ids: list[str] = Field(default_factory=list)
    schedule: str | None = Field(
        default=None,
        pattern="^(weekly|monthly-primary|monthly-fallback)$",
    )
    target_period: str | None = None
    cohort: str = Field(default="d2_base", pattern="^(d2_base|q4_geo)$")
    market_id: str | None = None


class RunStartRequest(RunEstimateRequest):
    force: bool = True
    confirm_cost: bool = False


class LiveTestRequest(BaseModel):
    prompt_id: str | None = None
    text: str | None = Field(default=None, min_length=3)
    type: str = Field(default="both", pattern="^(serp|chat|both)$")
    cluster: str | None = None
    mode: str | None = Field(default=None, pattern="^(serp|llm|all)$")
    save_as: str = Field(default="candidate", pattern="^(candidate|active|discard)$")
    force: bool = True


class CompetitorUpdate(BaseModel):
    status: str = Field(pattern="^(tracked|ignored|discovered)$")
    name: str | None = None


class CompetitorBulkStatus(BaseModel):
    domains: list[str] = Field(min_length=1, max_length=200)
    status: str = Field(pattern="^(tracked|ignored|discovered)$")


class CompetitorCreate(BaseModel):
    domain: str = Field(min_length=3)
    name: str | None = None
    status: str = Field(default="tracked", pattern="^(tracked|ignored|discovered)$")
    cluster: str | None = None


class CompetitorDiscoverRequest(BaseModel):
    cluster: str | None = None
    seed_keyword: str | None = None
    include_external: bool = False
    limit: int = Field(default=30, ge=1, le=100)


class CompetitorDiscoverConfirm(BaseModel):
    domains: list[str] = Field(min_length=1)
    status: str = Field(default="tracked", pattern="^(tracked|discovered)$")
    cluster: str | None = None


class OpportunityCreate(BaseModel):
    prompt_id: str
    engine: str
    cluster: str | None = None
    rival_domain: str | None = None
    impact_score: float | None = None
    cited_url: str | None = None
    owner: str | None = None
    status: str = Field(default="open", pattern="^(open|in_progress|done|dismissed)$")
    notes: str | None = None
    source_gap_week: str | None = None
    source_run_id: str | None = None
    opportunity_type: str | None = Field(
        default=None,
        pattern="^(mejorar_contenido|pr_lb_medios|replicar_estrategia|recuperar_caida|gap_visibilidad|format_signal|cubrir_gap_rival)$",
    )
    title: str | None = None
    action: str | None = None


class OpportunityUpdate(BaseModel):
    prompt_id: str | None = None
    engine: str | None = None
    cluster: str | None = None
    rival_domain: str | None = None
    impact_score: float | None = None
    cited_url: str | None = None
    owner: str | None = None
    status: str | None = Field(default=None, pattern="^(open|in_progress|done|dismissed)$")
    notes: str | None = None
    opportunity_type: str | None = Field(
        default=None,
        pattern="^(mejorar_contenido|pr_lb_medios|replicar_estrategia|recuperar_caida|gap_visibilidad|format_signal|cubrir_gap_rival)$",
    )
    title: str | None = None
    action: str | None = None


class OpportunityGenerateBody(BaseModel):
    run_id: str | None = None
    limit: int | None = Field(default=None, ge=1, le=100)
    enrich: bool | None = None


class AdminConfigPatch(BaseModel):
    dataforseo_login: str | None = None
    dataforseo_password: str | None = None
    weekly_budget_eur: float | None = Field(default=None, gt=0)
    daily_budget_eur: float | None = Field(default=None, gt=0)
    monthly_budget_usd: float | None = Field(default=None, gt=0)
    run_cron_weekly: str | None = None
    run_cron_monthly_primary: str | None = None
    run_cron_monthly_fallback: str | None = None
    run_cron_weekly_report: str | None = None
    run_cron_serp: str | None = None
    run_cron_llm: str | None = None
    serp_method: str | None = Field(default=None, pattern="^(live|standard)$")
    llm_reformulate_model: str | None = Field(default=None, min_length=1)
    slack_webhook_url: str | None = None
    alert_email_to: str | None = None
    alert_email_from: str | None = None
    smtp_host: str | None = None
    smtp_port: int | None = Field(default=None, gt=0)
    smtp_user: str | None = None
    smtp_password: str | None = None
    gap_excluded_domains: list[str] | str | None = None
    vp_sov_target: float | None = Field(default=None, gt=0, le=1)
    vp_sov_extra_mile: float | None = Field(default=None, gt=0, le=1)
    vp_window_weeks: int | None = Field(default=None, ge=4, le=24)
    vp_brand_visibility_target: float | None = Field(default=None, gt=0, le=1)
    auth_allowed_domains: list[str] | str | None = None
    auth_session_days: int | None = Field(default=None, ge=1, le=90)


class AuthLoginBody(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=1)


class AuthChangeCredentialsBody(BaseModel):
    current_password: str = Field(min_length=1)
    email: str = Field(min_length=3)
    password: str = Field(min_length=8)


class AuthRecoveryBody(BaseModel):
    recovery_code: str = Field(min_length=20)
    email: str = Field(min_length=3)
    password: str = Field(min_length=8)


class AuthSetupBody(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=10)
    install_token: str = Field(min_length=8)


class BrandUpdateBody(BaseModel):
    name: str = Field(min_length=2)
    domain: str = Field(min_length=3)
    brand_id: str | None = None


class BaseMarketConfirmBody(BaseModel):
    label: str = Field(min_length=1)
    country_iso: str = Field(min_length=2, max_length=2)
    language_code: str = Field(min_length=2)
    language_name: str = Field(min_length=1)
    location_name: str = Field(min_length=1)
    location_code: int | None = None


class UserCreateBody(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=8)
    role: str = Field(default="viewer", pattern="^(admin|viewer)$")
    active: bool = True


class UserUpdateBody(BaseModel):
    email: str | None = None
    password: str | None = Field(default=None, min_length=8)
    role: str | None = Field(default=None, pattern="^(admin|viewer)$")
    active: bool | None = None


class OpportunityBulkStatus(BaseModel):
    opportunity_ids: list[str] = Field(min_length=1)
    status: str = Field(pattern="^(open|in_progress|done|dismissed)$")


class GapExcludedDomainAdd(BaseModel):
    domain: str = Field(min_length=1)


class GapExcludedDomainsPut(BaseModel):
    domains: list[str] = Field(default_factory=list)


class DfsCredentialsUpdate(BaseModel):
    login: str = Field(min_length=1)
    password: str = Field(min_length=1)


class DfsTestRequest(BaseModel):
    login: str | None = None
    password: str | None = None


class ApiKeyUpdate(BaseModel):
    api_key: str | None = Field(default=None, min_length=16, max_length=256)
    generate: bool = False


def _next_manual_id(conn, cluster: str | None) -> str:
    slug = normalize_cluster_id(cluster) or "unassigned"
    prefix = f"man_{slug.replace('-', '_')}"
    rows = fetch_all(
        conn,
        "SELECT prompt_id FROM prompts WHERE prompt_id LIKE ? ORDER BY prompt_id DESC LIMIT 1",
        (f"{prefix}_%",),
    )
    if rows:
        last = rows[0]["prompt_id"].rsplit("_", 1)[-1]
        try:
            n = int(last) + 1
        except ValueError:
            n = 1
    else:
        n = 1
    return f"{prefix}_{n:03d}"


@app.get("/health")
@app.get("/api/health")
def health() -> dict[str, Any]:
    from aeo.cohort import DEFAULT_COHORT
    from aeo.sql_dialect import is_postgres

    with db_session() as conn:
        last_run = fetch_one(conn, "SELECT * FROM runs ORDER BY started_at DESC LIMIT 1")
        row = fetch_one(
            conn,
            """
            SELECT COUNT(*) AS n FROM prompts
            WHERE status='active' AND COALESCE(cohort, ?) = ?
            """,
            (DEFAULT_COHORT, DEFAULT_COHORT),
        )
        count = int((row or {}).get("n") or 0)
        q4 = fetch_one(
            conn,
            """
            SELECT COUNT(*) AS n FROM prompts
            WHERE status='active' AND COALESCE(cohort, ?) = 'q4_geo'
            """,
            (DEFAULT_COHORT,),
        )
        q4_count = int((q4 or {}).get("n") or 0)
    from aeo.features import enabled_feature_ids

    return {
        "status": "ok",
        "api_version": "1.0.0",
        "db_backend": "postgresql" if is_postgres() else "sqlite",
        "features": [
            "kpis",
            "visibility",
            "prompt_detail",
            "classic_sov",
            "aio_overlap",
            "cluster_crud",
            "research_discover",
            "research_generate",
            "runs_estimate",
            "runs_start",
            "live_test",
            "admin_status",
            "admin_config",
            "auth_users",
            "mcp",
            "cohort_q4_geo",
        ],
        "product_features": enabled_feature_ids(),
        "demo_mode": bool(get_settings().aeo_demo_mode),
        "db": "connected",
        "active_prompts": count,
        "active_prompts_q4": q4_count,
        "last_run": dict(last_run) if last_run else None,
    }


@app.get("/api/providers")
def api_providers() -> dict[str, Any]:
    from aeo.providers.registry import get_provider, list_providers

    active = get_provider()
    return {
        "active": active.info.id,
        "providers": [
            {
                "id": info.id,
                "name": info.name,
                "kind": info.kind,
                "paid": info.paid,
                "demo": info.demo,
                "notes": info.notes,
                "configured": get_provider(info.id).configured()
                if info.id != "mock"
                else True,
            }
            for info in list_providers()
        ],
    }


@app.get("/api/metrics/definitions")
def api_metric_definitions() -> dict[str, Any]:
    from aeo.metrics import METRIC_DEFINITIONS

    return {"metrics": METRIC_DEFINITIONS}


@app.get("/api/meta/integration")
def api_meta_integration(request: Request) -> dict[str, Any]:
    """Catalog of external REST + MCP surfaces for Sistema docs / agents."""
    from aeo.integration_catalog import build_integration_catalog

    # Prefer public host from reverse proxy; fall back to request base.
    forwarded = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[
        0
    ].strip()
    if forwarded:
        base = f"{proto}://{forwarded}"
    else:
        base = str(request.base_url).rstrip("/")
    return build_integration_catalog(public_base_url=base)


def _auth_rate_limit(request: Request, action: str) -> None:
    from aeo.rate_limit import client_ip, too_many

    headers = {k.lower(): v for k, v in request.headers.items()}
    peer = request.client.host if request.client else "unknown"
    ip = client_ip(headers, fallback=peer, peer_ip=peer)
    if too_many(f"{action}:{ip}"):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Espera unos minutos.")


@app.post("/api/auth/setup")
def api_auth_setup(body: AuthSetupBody, request: Request, response: Response) -> dict[str, Any]:
    from aeo.auth_users import (
        create_session,
        ensure_auth_tables,
        set_session_cookie,
        setup_first_admin,
    )

    _auth_rate_limit(request, "setup")
    with db_session() as conn:
        ensure_auth_tables(conn)
        try:
            created = setup_first_admin(
                conn,
                email=body.email,
                password=body.password,
                install_token=body.install_token,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        session_id, expires_at = create_session(conn, created["user_id"])
    set_session_cookie(response, session_id, expires_at)
    recovery_code = created.pop("recovery_code", None)
    return {"status": "ok", "user": created, "recovery_code": recovery_code}


@app.post("/api/auth/login")
def api_auth_login(body: AuthLoginBody, request: Request, response: Response) -> dict[str, Any]:
    from aeo.auth_users import (
        authenticate,
        create_session,
        ensure_auth_tables,
        set_session_cookie,
    )

    _auth_rate_limit(request, "login")
    with db_session() as conn:
        ensure_auth_tables(conn)
        try:
            user = authenticate(conn, body.email, body.password)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        session_id, expires_at = create_session(conn, user["user_id"])
    set_session_cookie(response, session_id, expires_at)
    return {"status": "ok", "user": user}


@app.get("/api/auth/login-hints")
def api_auth_login_hints() -> dict[str, Any]:
    from aeo.auth_users import login_hints

    return login_hints()


@app.post("/api/auth/change-credentials")
def api_auth_change_credentials(
    body: AuthChangeCredentialsBody, request: Request, response: Response
) -> dict[str, Any]:
    from aeo.auth_users import (
        change_credentials,
        create_session,
        ensure_auth_tables,
        require_user,
        set_session_cookie,
    )

    user = require_user(request)
    if user.get("service"):
        raise HTTPException(status_code=400, detail="Service accounts cannot change credentials")
    with db_session() as conn:
        ensure_auth_tables(conn)
        try:
            updated = change_credentials(
                conn,
                user_id=user["user_id"],
                current_password=body.current_password,
                email=body.email,
                password=body.password,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # Sessions were cleared on password change; mint a fresh cookie for the same user.
        session_id, expires_at = create_session(conn, updated["user_id"])
    set_session_cookie(response, session_id, expires_at)
    recovery_code = updated.pop("recovery_code", None)
    return {"status": "ok", "user": updated, "recovery_code": recovery_code}


@app.post("/api/auth/ack-recovery-code")
def api_auth_ack_recovery_code(request: Request) -> dict[str, Any]:
    from aeo.auth_users import acknowledge_recovery_code, ensure_auth_tables, require_user

    require_user(request)
    with db_session() as conn:
        ensure_auth_tables(conn)
        acknowledge_recovery_code(conn)
    return {"status": "ok"}


@app.post("/api/auth/recovery")
def api_auth_recovery(body: AuthRecoveryBody, request: Request, response: Response) -> dict[str, Any]:
    from aeo.auth_users import (
        create_session,
        ensure_auth_tables,
        recover_admin_access,
        set_session_cookie,
    )

    _auth_rate_limit(request, "recovery")
    with db_session() as conn:
        ensure_auth_tables(conn)
        try:
            updated = recover_admin_access(
                conn,
                recovery_code=body.recovery_code,
                email=body.email,
                password=body.password,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        session_id, expires_at = create_session(conn, updated["user_id"])
    set_session_cookie(response, session_id, expires_at)
    recovery_code = updated.pop("recovery_code", None)
    return {"status": "ok", "user": updated, "recovery_code": recovery_code}


@app.post("/api/auth/logout")
def api_auth_logout(request: Request, response: Response) -> dict[str, Any]:
    from aeo.auth_users import SESSION_COOKIE, clear_session_cookie, delete_session, ensure_auth_tables

    session_id = request.cookies.get(SESSION_COOKIE)
    if session_id:
        with db_session() as conn:
            ensure_auth_tables(conn)
            delete_session(conn, session_id)
    clear_session_cookie(response)
    return {"status": "ok"}


@app.get("/api/auth/me")
def api_auth_me(request: Request) -> dict[str, Any]:
    user = getattr(request.state, "user", None)
    if not user or user.get("service"):
        raise HTTPException(status_code=401, detail="Authentication required")
    return {"user": dict(user)}


@app.get("/api/admin/setup-status")
def api_admin_setup_status(request: Request) -> dict[str, Any]:
    from aeo.auth_users import get_request_user, require_user
    from aeo.setup import setup_status

    user = require_user(request)
    return setup_status(get_request_user(request) or user)


@app.patch("/api/admin/brand")
def api_admin_patch_brand(body: BrandUpdateBody, request: Request) -> dict[str, Any]:
    from aeo.auth_users import require_admin
    from aeo.setup import update_brand

    require_admin(request)
    with db_session() as conn:
        try:
            brand = update_brand(
                conn,
                name=body.name,
                domain=body.domain,
                brand_id=body.brand_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": "ok", "brand": brand}


@app.patch("/api/admin/markets/base")
def api_admin_confirm_base_market(body: BaseMarketConfirmBody, request: Request) -> dict[str, Any]:
    from aeo.auth_users import require_admin
    from aeo.setup import confirm_base_market

    require_admin(request)
    with db_session() as conn:
        try:
            market = confirm_base_market(
                conn,
                label=body.label,
                country_iso=body.country_iso,
                language_code=body.language_code,
                language_name=body.language_name,
                location_name=body.location_name,
                location_code=body.location_code,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": "ok", "market": market}


@app.get("/api/admin/users")
def api_admin_list_users(request: Request) -> dict[str, Any]:
    from aeo.auth_users import ensure_auth_tables, list_users, require_admin

    require_admin(request)
    with db_session() as conn:
        ensure_auth_tables(conn)
        users = list_users(conn)
    return {"users": users}


@app.post("/api/admin/users")
def api_admin_create_user(body: UserCreateBody, request: Request) -> dict[str, Any]:
    from aeo.auth_users import create_user, ensure_auth_tables, require_admin

    require_admin(request)
    with db_session() as conn:
        ensure_auth_tables(conn)
        try:
            user = create_user(
                conn,
                email=body.email,
                password=body.password,
                role=body.role,
                active=body.active,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok", "user": user}


@app.patch("/api/admin/users/{user_id}")
def api_admin_update_user(user_id: str, body: UserUpdateBody, request: Request) -> dict[str, Any]:
    from aeo.auth_users import ensure_auth_tables, require_admin, update_user

    require_admin(request)
    payload = body.model_dump(exclude_none=True)
    with db_session() as conn:
        ensure_auth_tables(conn)
        try:
            user = update_user(conn, user_id, **payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok", "user": user}


@app.delete("/api/admin/users/{user_id}")
def api_admin_delete_user(user_id: str, request: Request) -> dict[str, Any]:
    from aeo.auth_users import delete_user, ensure_auth_tables, require_admin

    require_admin(request)
    with db_session() as conn:
        ensure_auth_tables(conn)
        try:
            delete_user(conn, user_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok", "user_id": user_id}


@app.get("/api/clusters")
def api_clusters() -> list[dict[str, Any]]:
    from aeo.canonical import latest_complete_week
    from aeo.clusters import clusters_overview
    from aeo.report_cache import (
        cache_key,
        load_cached_report,
        spawn_cached_build,
        store_cached_report,
    )

    from aeo.markets import reads_base_cache

    if not reads_base_cache():
        with db_session() as conn:
            return clusters_overview(conn)

    with db_session() as conn:
        period = latest_complete_week(conn) or ""
    key = cache_key(
        grain="clusters",
        period=period or None,
        cohort="d2_base",
        composition="lfl",
    )
    with db_session() as conn:
        cached = load_cached_report(conn, key)
    if isinstance(cached, dict) and isinstance(cached.get("items"), list):
        return cached["items"]

    def _build() -> dict[str, Any]:
        with db_session() as conn:
            return {"items": clusters_overview(conn), "period": period}

    def _store(payload: dict[str, Any]) -> None:
        with db_session() as conn:
            store_cached_report(conn, key, payload)
            if period:
                store_cached_report(
                    conn,
                    cache_key(
                        grain="clusters",
                        period=None,
                        cohort="d2_base",
                        composition="lfl",
                    ),
                    payload,
                )

    ready = spawn_cached_build(
        key=key,
        build=_build,
        store=_store,
        holder_key="report",
        thread_name="clusters",
        join_s=10.0,
    )
    if ready is not None and isinstance(ready.get("items"), list):
        return ready["items"]
    raise HTTPException(
        status_code=504,
        detail="Los clusters siguen calculándose. Reintenta en unos segundos.",
    )


@app.get("/api/sov")
def api_sov(
    cluster: str | None = None,
    engine: str | None = None,
    weeks: int = 8,
    week: str | None = None,
) -> list[dict[str, Any]]:
    with db_session() as conn:
        return get_sov_series(
            conn, cluster=cluster, engine=engine, weeks=weeks, until_week=week
        )


@app.get("/api/serp-sov")
def api_serp_sov(cluster: str | None = None, weeks: int = 8) -> list[dict[str, Any]]:
    with db_session() as conn:
        return get_classic_sov_series(conn, cluster=cluster, weeks=weeks)


@app.get("/api/serp-sov/overlap")
def api_serp_sov_overlap(cluster: str | None = None, week: str | None = None) -> list[dict[str, Any]]:
    with db_session() as conn:
        return get_aio_overlap(conn, cluster=cluster, week=week)


@app.get("/api/presentation/overview")
def api_presentation_overview(
    week: str | None = None,
    period: str | None = None,
    cohort: str = "d2_base",
    prefix: str | None = None,
) -> dict[str, Any]:
    """``period`` is the UI/share alias for ``week`` (ISO ``YYYY-Www`` or month ``YYYY-MM``)."""
    with db_session() as conn:
        resolved = presentation.resolve_overview_period(conn, week=week, period=period, cohort=cohort)
        return presentation.get_overview(conn, week=resolved, cohort=cohort, prefix=prefix)


@app.get("/api/presentation/series")
def api_presentation_series(
    engine: str | None = None,
    cluster: str | None = None,
    cohort: str = "d2_base",
    prefix: str | None = None,
    weeks: int = 12,
    brand: bool = False,
    through_week: str | None = None,
) -> dict[str, Any]:
    with db_session() as conn:
        return presentation.get_series(
            conn,
            engine=engine,
            cluster=cluster,
            cohort=cohort,
            prefix=prefix,
            weeks=weeks,
            brand=brand,
            through_week=through_week,
        )


@app.get("/api/presentation/direction")
def api_presentation_direction(
    week: str | None = None,
    cohort: str = "d2_base",
) -> dict[str, Any]:
    with db_session() as conn:
        return presentation.get_direction(conn, week=week, cohort=cohort)


@app.get("/api/presentation/operational")
def api_presentation_operational(
    week: str | None = None,
    cohort: str = "d2_base",
    prefix: str | None = None,
    engine: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    with db_session() as conn:
        return presentation.get_operational(
            conn, week=week, cohort=cohort, prefix=prefix, engine=engine, limit_gaps=limit
        )


@app.get("/api/gaps")
def api_gaps(
    threshold: float = 0.3,
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
) -> list[dict[str, Any]]:
    with db_session() as conn:
        return get_gaps(
            conn,
            threshold=threshold,
            week=week,
            run_id=run_id,
            latest_run=latest_run,
            allow_partial=allow_partial,
        )


@app.get("/api/gaps/prompts")
def api_gaps_prompts(
    cluster: str,
    engine: str,
    run_id: str | None = None,
    week: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
    limit: int = 300,
) -> dict[str, Any]:
    with db_session() as conn:
        return get_gap_prompts(
            conn,
            cluster=cluster,
            engine=engine,
            run_id=run_id,
            week=week,
            latest_run=latest_run,
            allow_partial=allow_partial,
            limit=limit,
        )


@app.get("/api/gaps/excluded-domains")
def api_gaps_excluded_domains() -> dict[str, Any]:
    from aeo.settings import load_denylist, load_gap_excluded_domains, normalize_domain_config
    from aeo.system_config import get_config_value

    denylist = sorted(load_denylist())
    with db_session() as conn:
        extra_raw = get_config_value("gap_excluded_domains", conn=conn) or []
        if isinstance(extra_raw, str):
            extra = [normalize_domain_config(p) for p in extra_raw.replace(";", ",").split(",") if p.strip()]
        else:
            extra = [normalize_domain_config(str(d)) for d in extra_raw if str(d).strip()]
        effective = sorted(load_gap_excluded_domains(conn))
    return {"domains": effective, "from_denylist": denylist, "from_config": sorted(set(extra))}


@app.put("/api/gaps/excluded-domains")
def api_put_gaps_excluded_domains(body: GapExcludedDomainsPut) -> dict[str, Any]:
    from aeo.settings import load_gap_excluded_domains, normalize_domain_config
    from aeo.system_config import set_config_value

    domains = sorted({normalize_domain_config(d) for d in body.domains if str(d).strip()})
    with db_session() as conn:
        set_config_value("gap_excluded_domains", domains, conn=conn)
        effective = sorted(load_gap_excluded_domains(conn))
    return {"status": "ok", "from_config": domains, "domains": effective}


@app.post("/api/gaps/excluded-domains")
def api_add_gap_excluded_domain(body: GapExcludedDomainAdd) -> dict[str, Any]:
    from aeo.settings import load_gap_excluded_domains, normalize_domain_config
    from aeo.system_config import get_config_value, set_config_value

    domain = normalize_domain_config(body.domain)
    if not domain:
        raise HTTPException(status_code=422, detail="Invalid domain")
    with db_session() as conn:
        extra_raw = get_config_value("gap_excluded_domains", conn=conn) or []
        if isinstance(extra_raw, str):
            extra = [normalize_domain_config(p) for p in extra_raw.replace(";", ",").split(",") if p.strip()]
        else:
            extra = [normalize_domain_config(str(d)) for d in extra_raw if str(d).strip()]
        if domain not in extra:
            extra.append(domain)
        extra = sorted(set(extra))
        set_config_value("gap_excluded_domains", extra, conn=conn)
        effective = sorted(load_gap_excluded_domains(conn))
    return {"status": "ok", "domain": domain, "from_config": extra, "domains": effective}


@app.delete("/api/gaps/excluded-domains/{domain}")
def api_remove_gap_excluded_domain(domain: str) -> dict[str, Any]:
    from aeo.settings import load_gap_excluded_domains, normalize_domain_config
    from aeo.system_config import get_config_value, set_config_value

    target = normalize_domain_config(domain)
    with db_session() as conn:
        extra_raw = get_config_value("gap_excluded_domains", conn=conn) or []
        if isinstance(extra_raw, str):
            extra = [normalize_domain_config(p) for p in extra_raw.replace(";", ",").split(",") if p.strip()]
        else:
            extra = [normalize_domain_config(str(d)) for d in extra_raw if str(d).strip()]
        extra = sorted(d for d in extra if d != target)
        set_config_value("gap_excluded_domains", extra, conn=conn)
        effective = sorted(load_gap_excluded_domains(conn))
    return {"status": "ok", "domain": target, "from_config": extra, "domains": effective}


@app.get("/api/runs")
def api_runs(limit: int = 200, include_hidden: bool = False) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = list_runs(conn, limit=limit, include_hidden=include_hidden)
    return [run_status_payload(row, include_errors=False) for row in rows]


@app.post("/api/runs/{run_id}/hide")
def api_run_hide(run_id: str) -> dict[str, Any]:
    with db_session() as conn:
        row = get_run(conn, run_id)
        if not row:
            raise HTTPException(status_code=404, detail="Run not found")
        hide_run(conn, run_id)
    return {"status": "ok", "run_id": run_id}


@app.post("/api/runs/{run_id}/unhide")
def api_run_unhide(run_id: str) -> dict[str, Any]:
    with db_session() as conn:
        unhide_run(conn, run_id)
    return {"status": "ok", "run_id": run_id}


@app.get("/api/runs/active")
def api_runs_active() -> dict[str, Any]:
    from aeo.db import release_stale_running_runs

    from aeo.markets import BASE_MARKET_ID, current_market

    with db_session() as conn:
        release_stale_running_runs(conn)
        row = get_running_run(conn)
        if row and str(row.get("market_id") or BASE_MARKET_ID) != current_market():
            row = None
    if not row:
        return {"in_progress": False, "run": None}
    return {"in_progress": True, "run": run_status_payload(row, include_errors=False)}


@app.get("/api/runs/schedule-gaps")
def api_runs_schedule_gaps(
    weeks: int = 8,
    months: int = 3,
    include_ok: bool = False,
) -> dict[str, Any]:
    from aeo.schedule import compute_schedule_gaps, resolve_cron_expressions

    weeks = max(1, min(weeks, 26))
    months = max(1, min(months, 12))
    with db_session() as conn:
        gaps = compute_schedule_gaps(
            conn,
            weeks=weeks,
            months=months,
            include_ok=include_ok,
        )
    return {
        "status": "ok",
        "crons": resolve_cron_expressions(),
        "gaps": gaps,
        "weeks": weeks,
        "months": months,
    }


@app.get("/api/runs/{run_id}")
def api_run_detail(run_id: str) -> dict[str, Any]:
    with db_session() as conn:
        row = get_run(conn, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    return run_status_payload(row)


@app.get("/api/runs/{run_id}/events")
def api_run_events(run_id: str, limit: int = 200) -> dict[str, Any]:
    with db_session() as conn:
        row = get_run(conn, run_id)
        if not row:
            raise HTTPException(status_code=404, detail="Run not found")
        events = list_run_events(conn, run_id, limit=max(1, min(limit, 500)))
    return {"run_id": run_id, "events": events}


@app.get("/api/runs/{run_id}/coverage")
def api_run_coverage(run_id: str) -> dict[str, Any]:
    with db_session() as conn:
        payload = get_run_coverage(conn, run_id)
    if not payload.get("found"):
        raise HTTPException(status_code=404, detail="Run not found")
    return payload


@app.post("/api/runs/{run_id}/abort")
async def api_run_abort(run_id: str) -> dict[str, Any]:
    try:
        result = await abort_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Run not found") from exc
    with db_session() as conn:
        row = get_run(conn, run_id)
    return {
        **result,
        "run": run_status_payload(row, include_errors=False) if row else None,
    }


@app.post("/api/runs/{run_id}/restart")
async def api_run_restart(run_id: str) -> dict[str, Any]:
    """Abort parent if still running, then start a full new run for the same planned scope."""
    with db_session() as conn:
        row = get_run(conn, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    if row.get("status") == "running":
        await abort_run(run_id)
    if is_run_in_progress():
        raise HTTPException(status_code=409, detail="Another run is already in progress")

    planned = parse_json_field(row.get("planned_prompt_ids"))
    if not isinstance(planned, list):
        planned = []
    planned_ids = [str(p) for p in planned if p]
    mode = str(row.get("mode") or "all")
    scope = str(row.get("scope") or "all")
    cluster = row.get("scope_cluster")
    try:
        if planned_ids:
            plan = plan_run(
                mode,
                scope="prompts",
                prompt_ids=planned_ids,
                manual=True,
            )
        elif scope == "cluster" and cluster:
            plan = plan_run(mode, scope="cluster", cluster=str(cluster), manual=True)
        else:
            plan = plan_run(mode, scope="all", manual=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    plan.source_run_id = run_id
    if not plan.within_monthly_budget:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Estimated ${plan.cost_estimated_usd:.2f} exceeds monthly budget "
                f"(spent ${plan.monthly_spent_usd:.2f} / ${plan.monthly_budget_usd:.2f})"
            ),
        )
    try:
        new_run_id = await start_background_run(plan, force=True)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "status": "started",
        "run_id": new_run_id,
        "source_run_id": run_id,
        "estimate": plan_to_dict(plan),
    }


@app.post("/api/runs/{run_id}/retry-missing")
async def api_run_retry_missing(run_id: str, request: Request = None) -> dict[str, Any]:  # type: ignore[assignment]
    if is_run_in_progress():
        raise HTTPException(status_code=409, detail="Another run is already in progress")
    from aeo.db import resolve_root_run_id

    with db_session() as conn:
        if not get_run(conn, run_id):
            raise HTTPException(status_code=404, detail="Run not found")
        root_id = resolve_root_run_id(conn, run_id)
        coverage = get_run_coverage(conn, root_id)
        row = get_run(conn, root_id)
    if not coverage.get("found") or not row:
        raise HTTPException(status_code=404, detail="Run not found")
    missing = list(coverage.get("missing_prompt_ids") or [])
    if not missing:
        raise HTTPException(status_code=422, detail="No missing prompts to retry")
    # Narrow mode to what is actually missing so estimates/jobs don't re-plan
    # already-complete SERP or LLM legs (pair-level skip still happens in pipeline).
    has_serp_gap = bool(coverage.get("missing_serp_prompt_ids"))
    has_llm_gap = bool(coverage.get("missing_llm_pairs") or coverage.get("missing_llm_prompt_ids"))
    if has_serp_gap and has_llm_gap:
        mode = "all"
    elif has_serp_gap:
        mode = "serp"
    elif has_llm_gap:
        mode = "llm"
    else:
        mode = str(row.get("mode") or "all")
    try:
        plan = plan_run(
            mode,
            scope="prompts",
            prompt_ids=missing,
            manual=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # Always attach to the root so data is ingested under the original daily run.
    plan.source_run_id = root_id
    if not plan.within_monthly_budget:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Estimated ${plan.cost_estimated_usd:.2f} exceeds monthly budget "
                f"(spent ${plan.monthly_spent_usd:.2f} / ${plan.monthly_budget_usd:.2f})"
            ),
        )
    actor, origin = _run_actor(request) if request else (None, "api")
    try:
        new_run_id = await start_background_run(plan, force=True, actor=actor, origin=origin)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "status": "started",
        "run_id": new_run_id,
        "source_run_id": root_id,
        "missing_count": len(missing),
        "estimate": plan_to_dict(plan),
    }


@app.post("/api/runs/estimate")
def api_runs_estimate(body: RunEstimateRequest) -> dict[str, Any]:
    cluster = normalize_cluster_id(body.cluster) if body.cluster else None
    if body.scope == "cluster" and not cluster:
        raise HTTPException(status_code=422, detail="scope=cluster requires cluster")
    schedule = body.schedule  # type: ignore[assignment]
    try:
        plan = plan_run(
            body.mode,
            scope=body.scope,
            cluster=cluster or None,
            prompt_ids=body.prompt_ids or None,
            manual=not bool(schedule),
            schedule=schedule,
            target_period=body.target_period,
            cohort=body.cohort,
            market_id=body.market_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    payload = plan_to_dict(plan)
    if schedule:
        payload["schedule"] = schedule
        payload["target_period"] = body.target_period
    return {"status": "ok", **payload}


def _run_actor(request: Request) -> tuple[str, str]:
    state = request.scope.get("state")
    user = state.get("user") if isinstance(state, dict) else None
    if user is None:
        user = getattr(request.state, "user", None)
    header = (request.headers.get("x-aeo-origin") or "").strip().lower()
    origin = "ui" if header == "ui" else "api"
    email = ""
    if isinstance(user, dict):
        email = str(user.get("email") or "")
        if user.get("service") and origin != "ui":
            email = email or "api-key"
    return (email or origin), origin


@app.post("/api/runs/start")
async def api_runs_start(body: RunStartRequest, request: Request) -> dict[str, Any]:
    if is_run_in_progress():
        raise HTTPException(status_code=409, detail="Another run is already in progress")
    cluster = normalize_cluster_id(body.cluster) if body.cluster else None
    schedule = body.schedule  # type: ignore[assignment]
    try:
        plan = plan_run(
            body.mode,
            scope=body.scope,
            cluster=cluster or None,
            prompt_ids=body.prompt_ids or None,
            manual=not bool(schedule),
            schedule=schedule,
            target_period=body.target_period,
            cohort=body.cohort,
            market_id=body.market_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not plan.within_monthly_budget:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Estimated ${plan.cost_estimated_usd:.2f} exceeds monthly budget "
                f"(spent ${plan.monthly_spent_usd:.2f} / ${plan.monthly_budget_usd:.2f})"
            ),
        )
    if schedule and str(schedule).startswith("monthly") and not body.confirm_cost:
        raise HTTPException(
            status_code=428,
            detail=(
                f"CONFIRM_COST ${plan.cost_estimated_usd:.2f} "
                f"run={plan.run_id} serp={plan.n_serp} llm={plan.n_llm}"
            ),
        )
    actor, origin = _run_actor(request)
    try:
        run_id = await start_background_run(plan, force=body.force, actor=actor, origin=origin)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "status": "started",
        "run_id": run_id,
        "estimate": plan_to_dict(plan),
        "schedule": schedule,
        "target_period": body.target_period,
    }


@app.get("/api/kpis")
def api_kpis(
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
    cohort: str = "d2_base",
) -> dict[str, Any]:
    from aeo.report_cache import (
        cache_key,
        load_cached_report,
        spawn_cached_build,
        store_cached_report,
    )

    from aeo.markets import reads_base_cache

    # Cache the common Visibilidad default (closed week, d2_base, not latest_run).
    # Spain keeps this key. Other markets compute their own payload and do not read it.
    use_cache = (
        reads_base_cache()
        and not run_id
        and not latest_run
        and not allow_partial
        and (cohort or "d2_base") == "d2_base"
    )
    if use_cache:
        key = cache_key(
            grain="kpis",
            period=week,
            cohort="d2_base",
            composition="lfl",
        )
        with db_session() as conn:
            cached = load_cached_report(conn, key)
        if cached is not None:
            return cached

        def _build() -> dict[str, Any]:
            with db_session() as conn:
                return get_global_kpis(
                    conn,
                    week=week,
                    run_id=run_id,
                    latest_run=latest_run,
                    allow_partial=allow_partial,
                    cohort=cohort,
                )

        def _store(payload: dict[str, Any]) -> None:
            with db_session() as conn:
                store_cached_report(conn, key, payload)
                resolved = str(payload.get("week") or payload.get("period") or "")
                if not week and resolved:
                    store_cached_report(
                        conn,
                        cache_key(
                            grain="kpis",
                            period=resolved,
                            cohort="d2_base",
                            composition="lfl",
                        ),
                        payload,
                    )

        ready = spawn_cached_build(
            key=key,
            build=_build,
            store=_store,
            holder_key="report",
            thread_name="kpis",
            join_s=10.0,
        )
        if ready is not None:
            return ready
        raise HTTPException(
            status_code=504,
            detail="Los KPIs siguen calculándose. Reintenta en unos segundos.",
        )

    with db_session() as conn:
        return get_global_kpis(
            conn,
            week=week,
            run_id=run_id,
            latest_run=latest_run,
            allow_partial=allow_partial,
            cohort=cohort,
        )


@app.get("/api/kpis/compare")
def api_kpis_compare(
    run_a: str, run_b: str, cohort: str = "d2_base"
) -> dict[str, Any]:
    with db_session() as conn:
        return compare_kpis(conn, run_a, run_b, cohort=cohort)


@app.get("/api/kpis/what-changed")
def api_kpis_what_changed(allow_partial: bool = False) -> dict[str, Any]:
    """Week-vs-week compare, the same formula as the executive report."""
    from aeo.markets import reads_base_cache
    from aeo.report_cache import cache_key, load_cached_report
    from aeo.reports import _what_changed

    if not reads_base_cache():
        with db_session() as conn:
            return _what_changed(conn, allow_partial=allow_partial)

    with db_session() as conn:
        cached = load_cached_report(
            conn,
            cache_key(
                grain="week_share", period=None, cohort="d2_base", composition="lfl"
            ),
        )
        if isinstance(cached, dict):
            what = cached.get("what_changed")
            if isinstance(what, dict):
                return what
        return _what_changed(conn, allow_partial=allow_partial)


@app.post("/api/runs/{run_id}/insights/regenerate")
def api_run_insights_regenerate(run_id: str) -> dict[str, Any]:
    """Force regenerate persisted conclusions/actionables for a run."""
    from aeo.insights import generate_and_store_run_insights

    with db_session() as conn:
        row = get_run(conn, run_id)
        if not row:
            raise HTTPException(status_code=404, detail="Run not found")
        result = generate_and_store_run_insights(conn, run_id, force=True)
    return {"status": "ok", **result}


@app.get("/api/kpis/prompt-movers")
def api_kpis_prompt_movers(
    allow_partial: bool = False,
    limit: int = 5,
) -> dict[str, Any]:
    """Top prompt presence gains/drops vs previous ok runs."""
    with db_session() as conn:
        return get_prompt_movers(
            conn, allow_partial=allow_partial, limit=max(1, min(limit, 25))
        )


@app.get("/api/visibility")
def api_visibility(
    cluster: str | None = None,
    engine: str | None = None,
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
) -> list[dict[str, Any]]:
    cluster_param: str | None = None
    if cluster is not None:
        cluster_param = (
            UNCLUSTERED_ID
            if cluster in ("", "__none__", "__unclustered__")
            else cluster
        )
    with db_session() as conn:
        labels = label_map(conn)
        rows = get_prompt_visibility(
            conn,
            cluster=cluster_param,
            engine=engine,
            week=week,
            run_id=run_id,
            latest_run=latest_run,
            allow_partial=allow_partial,
        )
        out = []
        for row in rows:
            cid = normalize_cluster_id(row.get("cluster"))
            out.append(
                {
                    **row,
                    "cluster": cid,
                    "cluster_label": display_cluster_label(cid, labels),
                }
            )
        return out


@app.post("/api/prompts/import-q4-csv")
def api_import_q4_csv(
    body: dict[str, Any],
) -> dict[str, Any]:
    """Import q4_geo cohort from CSV text. Body: {csv: str, dry_run?: bool, type?: serp|chat|both}."""
    from aeo.cohort_import import import_q4_geo_csv

    csv_text = body.get("csv") or body.get("csv_text") or ""
    if not str(csv_text).strip():
        raise HTTPException(status_code=400, detail="csv required")
    dry_run = bool(body.get("dry_run", False))
    ptype = body.get("type") or "both"
    if ptype not in ("serp", "chat", "both"):
        raise HTTPException(status_code=400, detail="type must be serp|chat|both")
    with db_session() as conn:
        try:
            return import_q4_geo_csv(
                conn, str(csv_text), default_type=ptype, dry_run=dry_run
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc



@app.get("/api/prompts")
def api_prompts(
    cluster: str | None = None,
    status: str | None = None,
    type: str | None = None,
    icp: str | None = None,
    cohort: str | None = None,
    q: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> Any:
    from aeo.markets import BASE_MARKET_ID, current_market

    mid = current_market()
    query = "SELECT * FROM prompts WHERE COALESCE(market_id, ?) = ?"
    count_query = "SELECT COUNT(*) AS n FROM prompts WHERE COALESCE(market_id, ?) = ?"
    params: list[Any] = [BASE_MARKET_ID, mid]
    if cluster is not None:
        if cluster in ("", "__none__", "__unclustered__"):
            clause = " AND (cluster IS NULL OR cluster = '')"
            query += clause
            count_query += clause
        else:
            clause = " AND cluster = ?"
            query += clause
            count_query += clause
            params.append(cluster)
    if status:
        query += " AND status = ?"
        count_query += " AND status = ?"
        params.append(status)
    if type:
        query += " AND type = ?"
        count_query += " AND type = ?"
        params.append(type)
    if icp:
        query += " AND icp = ?"
        count_query += " AND icp = ?"
        params.append(icp)
    if cohort:
        query += " AND COALESCE(cohort, 'd2_base') = ?"
        count_query += " AND COALESCE(cohort, 'd2_base') = ?"
        params.append(cohort)
    if q:
        like = f"%{q.strip()}%"
        query += " AND (prompt_id LIKE ? OR text LIKE ? OR COALESCE(source_keyword,'') LIKE ?)"
        count_query += " AND (prompt_id LIKE ? OR text LIKE ? OR COALESCE(source_keyword,'') LIKE ?)"
        params.extend([like, like, like])
    query += " ORDER BY cluster, prompt_id"
    with db_session() as conn:
        labels = label_map(conn)
        if limit is not None:
            lim = max(1, min(int(limit), 500))
            off = max(0, int(offset))
            total_row = fetch_one(conn, count_query, tuple(params))
            total = int((total_row or {}).get("n") or 0)
            page_params = list(params) + [lim, off]
            rows = fetch_all(conn, query + " LIMIT ? OFFSET ?", tuple(page_params))
            items = [enrich_prompt_row(row, labels) for row in rows]
            type_rows = fetch_all(
                conn,
                """
                SELECT COALESCE(type, '') AS prompt_type, COUNT(*) AS n
                FROM prompts
                WHERE status = 'active' AND COALESCE(market_id, ?) = ?
                GROUP BY prompt_type
                """,
                (BASE_MARKET_ID, mid),
            )
            by_type = {
                str(r.get("prompt_type") or "sin_tipo"): int(r["n"] or 0)
                for r in type_rows
                if r.get("n")
            }
            archived_row = fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM prompts WHERE status = 'archived' AND COALESCE(market_id, ?) = ?",
                (BASE_MARKET_ID, mid),
            )
            return {
                "items": items,
                "total": total,
                "limit": lim,
                "offset": off,
                "by_type": by_type,
                "archived": int((archived_row or {}).get("n") or 0),
            }
        rows = fetch_all(conn, query, tuple(params))
        items = [enrich_prompt_row(row, labels) for row in rows]
        return items


@app.get("/api/prompts/candidates")
def api_prompt_candidates() -> dict[str, Any]:
    from aeo.candidate_inbox import build_candidate_pairs
    from aeo.db import list_prompt_candidates
    from aeo.run import LLM_ENGINES

    with db_session() as conn:
        labels = label_map(conn)
        rows = list_prompt_candidates(conn)
        items = [enrich_prompt_row(dict(row), labels) for row in rows]
        pairs = build_candidate_pairs(conn)
        for pair in pairs:
            if pair.get("chat"):
                pair["chat"] = enrich_prompt_row(dict(pair["chat"]), labels)
            if pair.get("serp"):
                pair["serp"] = enrich_prompt_row(dict(pair["serp"]), labels)
        settings = get_settings()
        return {
            "prompts": items,
            "pairs": pairs,
            "unit_costs": {
                "serp_usd": settings.serp_unit_cost,
                "llm_usd": float(settings.llm_response_unit),
                "llm_engines": len(LLM_ENGINES),
            },
        }


@app.post("/api/prompts/metric-impact")
def api_prompt_metric_impact(body: MetricImpactRequest) -> dict[str, Any]:
    from aeo.candidate_inbox import prompts_by_ids
    from aeo.sov import metric_impact_for_prompts

    with db_session() as conn:
        rows = prompts_by_ids(conn, body.prompt_ids)
        found = {str(row["prompt_id"]) for row in rows}
        missing = [pid for pid in body.prompt_ids if pid not in found]
        return {
            "metric_impact": metric_impact_for_prompts(conn, rows),
            "missing": missing,
        }


@app.get("/api/meta/clusters")
@app.get("/api/prompts/clusters")
def api_prompt_clusters() -> list[dict[str, Any]]:
    with db_session() as conn:
        return list_clusters(conn)


@app.post("/api/meta/clusters")
def api_create_cluster(body: ClusterCreate) -> dict[str, Any]:
    with db_session() as conn:
        try:
            cluster_id = create_cluster(
                conn,
                cluster_id=body.id,
                label=body.label,
                terms=body.terms,
                sort_order=body.sort_order,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": "ok", "id": cluster_id, "label": body.label}


@app.put("/api/meta/clusters/{cluster_id}")
def api_update_cluster(cluster_id: str, body: ClusterUpdate) -> dict[str, str]:
    with db_session() as conn:
        try:
            update_cluster(
                conn,
                cluster_id,
                label=body.label,
                terms=body.terms,
                sort_order=body.sort_order,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok", "id": cluster_id}


@app.delete("/api/meta/clusters/{cluster_id}")
def api_delete_cluster(cluster_id: str) -> dict[str, Any]:
    with db_session() as conn:
        try:
            moved = delete_cluster(conn, cluster_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "status": "ok",
        "id": cluster_id,
        "prompts_unassigned": moved,
        "message": f"{moved} prompt(s) moved to '{UNCLUSTERED_LABEL}'",
    }


@app.post("/api/prompts")
def api_create_prompt(body: PromptCreate) -> dict[str, str]:
    cluster_id = normalize_cluster_id(body.cluster)
    with db_session() as conn:
        if cluster_id and not cluster_exists(conn, cluster_id):
            raise HTTPException(status_code=422, detail=f"Unknown cluster '{cluster_id}'")

        prompt_id = body.prompt_id or _next_manual_id(conn, cluster_id)
        exists = fetch_one(conn, "SELECT 1 FROM prompts WHERE prompt_id = ?", (prompt_id,))
        if exists and body.prompt_id:
            raise HTTPException(status_code=409, detail=f"prompt_id '{prompt_id}' already exists")
        upsert_prompt(
            conn,
            prompt_id=prompt_id,
            cluster=cluster_id,
            text=body.text,
            ptype=body.type,
            status=body.status,
            source="manual",
        )
    return {"status": "ok", "prompt_id": prompt_id}


@app.get("/api/prompts/duplicates")
def api_prompt_duplicates(status: str | None = "active", limit: int = 100) -> dict[str, Any]:
    from aeo.prompts_ops import find_duplicate_prompts

    with db_session() as conn:
        groups = find_duplicate_prompts(conn, status=status, limit=max(1, min(limit, 500)))
    return {"groups": groups, "count": len(groups)}


@app.post("/api/prompts/{prompt_id}/duplicate")
def api_duplicate_prompt(prompt_id: str) -> dict[str, Any]:
    from aeo.prompts_ops import duplicate_prompt

    with db_session() as conn:
        try:
            return duplicate_prompt(conn, prompt_id, new_id_fn=_next_manual_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/prompts/export.csv")
def api_prompts_export_csv(
    cluster: str | None = None,
    status: str | None = "active",
    type: str | None = None,
    icp: str | None = None,
    q: str | None = None,
) -> Response:
    from aeo.exports_csv import prompts_csv

    with db_session() as conn:
        body = prompts_csv(conn, cluster=cluster, status=status, ptype=type, icp=icp, q=q)
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="prompts.csv"'},
    )


@app.patch("/api/prompts/{prompt_id}")
def api_update_prompt(prompt_id: str, body: PromptUpdate) -> dict[str, Any]:
    """Update text, type, and/or cluster. Omitted fields stay unchanged."""
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=422, detail="No fields to update")
    if "text" in updates:
        text = (updates.get("text") or "").strip()
        if len(text) < 3:
            raise HTTPException(status_code=422, detail="text too short")
        updates["text"] = text
    if "type" in updates and updates["type"] not in ("serp", "chat", "both"):
        raise HTTPException(status_code=422, detail="Invalid type")

    with db_session() as conn:
        row = fetch_one(conn, "SELECT * FROM prompts WHERE prompt_id = ?", (prompt_id,))
        if not row:
            raise HTTPException(status_code=404, detail="Prompt not found")

        if "cluster" in updates:
            cluster_id = normalize_cluster_id(updates["cluster"])
            if cluster_id and not cluster_exists(conn, cluster_id):
                raise HTTPException(status_code=422, detail=f"Unknown cluster '{cluster_id}'")
            updates["cluster"] = cluster_id

        sets: list[str] = []
        params: list[Any] = []
        for col in ("text", "type", "cluster", "icp", "business_weight"):
            if col in updates:
                sets.append(f"{col} = ?")
                params.append(updates[col])
        sets.append("updated_at = ?")
        params.append(utc_now())
        params.append(prompt_id)
        execute(
            conn,
            f"UPDATE prompts SET {', '.join(sets)} WHERE prompt_id = ?",
            tuple(params),
        )
        labels = label_map(conn)
        updated = fetch_one(conn, "SELECT * FROM prompts WHERE prompt_id = ?", (prompt_id,))
    return {"status": "ok", "prompt": enrich_prompt_row(updated or {}, labels)}


@app.post("/api/prompts/bulk-type")
def api_bulk_prompt_type(body: PromptBulkTypeUpdate) -> dict[str, Any]:
    """Set type for up to 200 prompt_ids. Missing IDs are reported, not fatal."""
    ids = list(dict.fromkeys(pid.strip() for pid in body.prompt_ids if pid and pid.strip()))
    if not ids:
        raise HTTPException(status_code=422, detail="prompt_ids required")
    if len(ids) > 200:
        raise HTTPException(status_code=422, detail="Maximum 200 prompt_ids per request")

    with db_session() as conn:
        placeholders = ",".join("?" * len(ids))
        existing_rows = fetch_all(
            conn,
            f"SELECT prompt_id FROM prompts WHERE prompt_id IN ({placeholders})",
            tuple(ids),
        )
        existing = {str(r["prompt_id"]) for r in existing_rows}
        missing = [pid for pid in ids if pid not in existing]
        to_update = [pid for pid in ids if pid in existing]
        updated = 0
        if to_update:
            ph = ",".join("?" * len(to_update))
            execute(
                conn,
                f"UPDATE prompts SET type = ?, updated_at = ? WHERE prompt_id IN ({ph})",
                (body.type, utc_now(), *to_update),
            )
            updated = len(to_update)
    return {
        "status": "ok",
        "type": body.type,
        "updated": updated,
        "missing": missing,
        "requested": len(ids),
    }


@app.post("/api/prompts/bulk-status")
def api_bulk_prompt_status(body: PromptBulkStatusUpdate) -> dict[str, Any]:
    ids = list(dict.fromkeys(pid.strip() for pid in body.prompt_ids if pid and pid.strip()))
    if not ids:
        raise HTTPException(status_code=422, detail="prompt_ids required")
    with db_session() as conn:
        placeholders = ",".join("?" * len(ids))
        existing_rows = fetch_all(
            conn,
            f"SELECT prompt_id FROM prompts WHERE prompt_id IN ({placeholders})",
            tuple(ids),
        )
        existing = {str(r["prompt_id"]) for r in existing_rows}
        missing = [pid for pid in ids if pid not in existing]
        to_update = [pid for pid in ids if pid in existing]
        updated = 0
        if to_update:
            ph = ",".join("?" * len(to_update))
            execute(
                conn,
                f"UPDATE prompts SET status = ?, updated_at = ? WHERE prompt_id IN ({ph})",
                (body.status, utc_now(), *to_update),
            )
            updated = len(to_update)
    return {
        "status": "ok",
        "new_status": body.status,
        "updated": updated,
        "missing": missing,
        "requested": len(ids),
    }


@app.post("/api/prompts/generate")
async def api_generate_prompts(body: GenerateRequest) -> dict[str, Any]:
    """Legacy cluster-based generation. Prefer POST /api/research/discover + /api/research/generate."""
    cluster_id = normalize_cluster_id(body.cluster)
    if not cluster_id:
        raise HTTPException(status_code=422, detail="Generation requires a cluster")
    with db_session() as conn:
        if not cluster_exists(conn, cluster_id):
            raise HTTPException(status_code=422, detail=f"Unknown cluster '{cluster_id}'")
    try:
        candidates = await generate_candidates(cluster_id, body.top)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Generation failed: {exc}") from exc
    return {"status": "ok", "cluster": body.cluster, "count": len(candidates), "candidates": candidates}


@app.post("/api/research/discover")
async def api_research_discover(body: DiscoverRequest) -> dict[str, Any]:
    """Start focused keyword research as a background job."""
    cluster_id = normalize_cluster_id(body.cluster)
    if not cluster_id:
        raise HTTPException(status_code=422, detail="Research requires a cluster")
    with db_session() as conn:
        if not cluster_exists(conn, cluster_id):
            raise HTTPException(status_code=422, detail=f"Unknown cluster '{cluster_id}'")
    try:
        session_id = await start_discover(
            seed=body.seed,
            cluster_id=cluster_id,
            limit=body.limit,
            strategy=body.strategy,
            deep_serp=body.deep_serp,
        )
    except BudgetExceededError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Research failed: {exc}") from exc
    return {
        "status": "started",
        "session_id": session_id,
        "cluster": cluster_id,
        "seed": body.seed.strip(),
        "in_progress": True,
    }


@app.get("/api/research/sessions")
def api_research_sessions(cluster: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    cluster_id = normalize_cluster_id(cluster) if cluster else None
    with db_session() as conn:
        return list_research_sessions(conn, cluster=cluster_id or None, limit=limit)


@app.get("/api/research/active")
def api_research_active(cluster: str | None = None) -> dict[str, Any]:
    cluster_id = normalize_cluster_id(cluster) if cluster else None
    with db_session() as conn:
        sessions = get_active_research_sessions(conn, cluster=cluster_id or None)
    return {"in_progress": len(sessions) > 0, "sessions": sessions}


@app.get("/api/research/sessions/{session_id}")
def api_research_session(session_id: str) -> dict[str, Any]:
    with db_session() as conn:
        session = get_research_session(conn, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Research session not found")
    return session


@app.get("/api/research/sessions/{session_id}/raw")
def api_research_session_raw(session_id: str) -> dict[str, Any]:
    from aeo.db import get_research_raw, get_research_session

    with db_session() as conn:
        session = get_research_session(conn, session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Research session not found")
        raw = get_research_raw(conn, session_id)
    return raw or {"phases": [], "openrouter": None}


@app.patch("/api/research/sessions/{session_id}")
def api_research_session_patch(session_id: str, body: ResearchPreviewPatch) -> dict[str, Any]:
    if body.candidates is None and body.prompt_suggestions is None:
        raise HTTPException(status_code=422, detail="Nothing to patch")
    with db_session() as conn:
        try:
            session = patch_research_preview(
                conn,
                session_id,
                candidates=body.candidates,
                prompt_suggestions=body.prompt_suggestions,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not session:
        raise HTTPException(status_code=404, detail="Research session not found")
    return {"status": "ok", "session": session}


@app.post("/api/research/sessions/{session_id}/abort")
async def api_research_session_abort(session_id: str) -> dict[str, Any]:
    try:
        result = await abort_research(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Research session not found") from None
    with db_session() as conn:
        session = get_research_session(conn, session_id)
    return {**result, "session": session}


@app.post("/api/research/generate")
async def api_research_generate(body: ResearchGenerateRequest) -> dict[str, Any]:
    """Start generating prompt candidates from a research session (async job)."""
    cluster_id = normalize_cluster_id(body.cluster)
    if not cluster_id:
        raise HTTPException(status_code=422, detail="Generation requires a cluster")
    if not body.keywords and not body.proposals:
        raise HTTPException(status_code=422, detail="Select at least one keyword or proposal")
    with db_session() as conn:
        if not cluster_exists(conn, cluster_id):
            raise HTTPException(status_code=422, detail=f"Unknown cluster '{cluster_id}'")
    try:
        session_id = await start_generate(
            session_id=body.session_id,
            cluster_id=cluster_id,
            keywords=body.keywords,
            proposals=body.proposals,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Research session not found") from None
    except BudgetExceededError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Generation failed: {exc}") from exc
    return {
        "status": "started",
        "session_id": session_id,
        "cluster": cluster_id,
        "in_progress": True,
    }


@app.post("/api/research/competitors/confirm")
def api_research_competitors_confirm(body: ResearchCompetitorsConfirm) -> dict[str, Any]:
    """Persist competitor domains suggested from a research SERP landscape."""
    with db_session() as conn:
        session = get_research_session(conn, body.session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Research session not found")
        allowed = set(session.get("landscape", {}).get("competitor_domains") or [])
        # Also allow domains present in paid/organic/aio
        landscape = session.get("landscape") or {}
        for row in (landscape.get("paid") or []) + (landscape.get("organic") or []) + (
            landscape.get("aio_citations") or []
        ):
            d = row.get("domain")
            if d:
                allowed.add(d)
        requested = [d.strip().lower() for d in body.domains if d and d.strip()]
        if allowed:
            requested = [d for d in requested if d in {a.lower() for a in allowed}]
        if not requested:
            raise HTTPException(status_code=422, detail="No valid domains from this research session")
        saved = confirm_discovered_domains(
            conn,
            requested,
            status=body.status,
            cluster=session.get("cluster"),
        )
    return {
        "status": "ok",
        "session_id": body.session_id,
        "saved": saved,
        "count": len(saved),
    }


@app.get("/api/prompts/{prompt_id}/detail")
def api_prompt_detail(
    prompt_id: str,
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
) -> dict[str, Any]:
    with db_session() as conn:
        detail = get_prompt_detail(conn, prompt_id, week=week, run_id=run_id, latest_run=latest_run)
    if not detail:
        raise HTTPException(status_code=404, detail="Prompt not found")
    return detail


@app.post("/api/prompts/{prompt_id}/promote")
def api_promote_prompt(prompt_id: str, request: Request) -> dict[str, str]:
    from aeo.domain_roles import record_prompt_event

    actor, _origin = _run_actor(request)
    with db_session() as conn:
        row = fetch_one(conn, "SELECT 1 FROM prompts WHERE prompt_id=?", (prompt_id,))
        if not row:
            raise HTTPException(status_code=404, detail="Prompt not found")
        execute(conn, "UPDATE prompts SET status='active' WHERE prompt_id=?", (prompt_id,))
        record_prompt_event(conn, prompt_id=prompt_id, event="promoted", actor=actor)
        from aeo.annotations import note_auto

        note_auto(conn, kind="promotion", note=f"Prompt {prompt_id} promovido", actor=actor)
    return {"status": "ok", "prompt_id": prompt_id}


@app.post("/api/prompts/{prompt_id}/archive")
def api_archive_prompt(prompt_id: str) -> dict[str, str]:
    with db_session() as conn:
        row = fetch_one(conn, "SELECT 1 FROM prompts WHERE prompt_id=?", (prompt_id,))
        if not row:
            raise HTTPException(status_code=404, detail="Prompt not found")
        execute(conn, "UPDATE prompts SET status='archived' WHERE prompt_id=?", (prompt_id,))
        from aeo.annotations import note_auto

        note_auto(conn, kind="catalog", note=f"Prompt {prompt_id} archivado")
    return {"status": "ok", "prompt_id": prompt_id}


@app.post("/api/prompts/{prompt_id}/execute")
async def api_execute_prompt(
    prompt_id: str, force: bool = True, confirm_cost: bool = False, request: Request = None  # type: ignore[assignment]
) -> dict[str, Any]:
    """
    Execute ingestion for a single prompt.

    Mode is derived from prompt.type:
    - serp -> serp
    - chat -> llm
    - both -> all
    """
    if is_run_in_progress():
        raise HTTPException(status_code=409, detail="Another run is already in progress")
    with db_session() as conn:
        prompt = fetch_one(conn, "SELECT prompt_id, type, cluster FROM prompts WHERE prompt_id = ?", (prompt_id,))
        if not prompt:
            raise HTTPException(status_code=404, detail="Prompt not found")

    ptype = (prompt.get("type") or "").strip()
    mode = "serp" if ptype == "serp" else ("llm" if ptype == "chat" else "all")

    try:
        plan = plan_run(
            mode,
            scope="prompts",
            cluster=None,
            prompt_ids=[prompt_id],
            manual=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not plan.within_monthly_budget:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Estimated ${plan.cost_estimated_usd:.2f} exceeds monthly budget "
                f"(spent ${plan.monthly_spent_usd:.2f} / ${plan.monthly_budget_usd:.2f})"
            ),
        )

    estimate = plan_to_dict(plan)
    if not confirm_cost:
        return {"status": "preview", "run_id": None, "estimate": estimate}
    actor, origin = _run_actor(request) if request else (None, "api")
    run_id = await start_background_run(plan, force=force, actor=actor, origin=origin)
    return {"status": "started", "run_id": run_id, "estimate": estimate}


@app.post("/api/live/test/estimate")
def api_live_test_estimate(body: LiveTestRequest) -> dict[str, Any]:
    with db_session() as conn:
        try:
            prepared = estimate_live_test(
                conn,
                prompt_id=body.prompt_id,
                text=body.text,
                ptype=body.type,
                cluster=body.cluster,
                mode=body.mode,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": "ok", **prepared, **prepared["estimate"]}


@app.post("/api/live/test")
async def api_live_test_start(body: LiveTestRequest, request: Request = None) -> dict[str, Any]:  # type: ignore[assignment]
    if is_run_in_progress():
        raise HTTPException(status_code=409, detail="Another run is already in progress")
    with db_session() as conn:
        try:
            prepared = prepare_live_test(
                conn,
                prompt_id=body.prompt_id,
                text=body.text,
                ptype=body.type,
                cluster=body.cluster,
                mode=body.mode,
                save_as=body.save_as,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    plan = prepared["plan"]
    if not plan.within_monthly_budget:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Estimated ${plan.cost_estimated_usd:.2f} exceeds monthly budget "
                f"(spent ${plan.monthly_spent_usd:.2f} / ${plan.monthly_budget_usd:.2f})"
            ),
        )
    actor, origin = _run_actor(request) if request else (None, "api")
    run_id = await start_background_run(plan, force=body.force, actor=actor, origin=origin)
    return {
        "status": "started",
        "run_id": run_id,
        "prompt_id": prepared["prompt_id"],
        "created": prepared["created"],
        "mode": prepared["mode"],
        "save_as": prepared["save_as"],
        "estimate": prepared["estimate"],
    }


@app.get("/api/live/test/{run_id}")
async def api_live_test_poll(run_id: str, prompt_id: str | None = None) -> dict[str, Any]:
    from aeo.live_test import live_test_status_with_analysis

    with db_session() as conn:
        try:
            return await live_test_status_with_analysis(
                conn,
                run_id,
                prompt_id=prompt_id,
                get_detail=get_prompt_detail,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/gaps/export.csv")
def api_gaps_export_csv(
    threshold: float = 0.3,
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
) -> Response:
    from aeo.exports_csv import gaps_csv

    with db_session() as conn:
        body = gaps_csv(
            conn,
            threshold=threshold,
            week=week,
            run_id=run_id,
            latest_run=latest_run,
            allow_partial=allow_partial,
        )
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="gaps.csv"'},
    )


@app.get("/api/competitors/export.csv")
def api_competitors_export_csv(status: str | None = None) -> Response:
    from aeo.exports_csv import competitors_csv

    with db_session() as conn:
        body = competitors_csv(conn, status=status)
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="competitors.csv"'},
    )


@app.get("/api/competitors/series")
def api_competitors_multi_series(weeks: int = 8, domains: str | None = None) -> dict[str, Any]:
    from aeo.competitors import get_multi_competitor_series
    from aeo.report_cache import (
        cache_key,
        load_cached_report,
        spawn_cached_build,
        store_cached_report,
    )

    from aeo.markets import reads_base_cache

    weeks_n = max(2, min(weeks, 24))
    domain_list = [d.strip() for d in (domains or "").split(",") if d.strip()] or None
    if not reads_base_cache():
        with db_session() as conn:
            return get_multi_competitor_series(conn, weeks=weeks_n, domains=domain_list)
    domains_key = ",".join(sorted(domain_list)) if domain_list else ""
    key = cache_key(
        grain=f"competitor_series|{weeks_n}|{domains_key}",
        period=None,
        cohort="d2_base",
        composition="lfl",
    )
    with db_session() as conn:
        cached = load_cached_report(conn, key)
    if cached is not None:
        return cached

    def _build() -> dict[str, Any]:
        with db_session() as conn:
            return get_multi_competitor_series(
                conn,
                weeks=weeks_n,
                domains=domain_list,
            )

    def _store(payload: dict[str, Any]) -> None:
        with db_session() as conn:
            store_cached_report(conn, key, payload)

    ready = spawn_cached_build(
        key=key,
        build=_build,
        store=_store,
        holder_key="report",
        thread_name="competitor-series",
        join_s=12.0,
    )
    if ready is not None:
        return ready
    raise HTTPException(
        status_code=504,
        detail="La serie de competidores sigue calculándose. Reintenta en unos segundos.",
    )


@app.get("/api/competitors/playbook")
def api_competitors_playbook(
    domain: str | None = None,
    limit: int = 40,
) -> dict[str, Any]:
    from aeo.competitors import get_rival_playbook

    with db_session() as conn:
        return get_rival_playbook(conn, domain=domain, limit=max(1, min(limit, 100)))


@app.get("/api/competitors")
def api_competitors(cluster: str | None = None, status: str | None = None) -> Any:
    from aeo.competitors import competitors_overview

    with db_session() as conn:
        if status:
            return get_competitors(conn, cluster=cluster, status=status)
        return competitors_overview(conn, cluster=cluster)


@app.post("/api/competitors")
def api_create_competitor(body: CompetitorCreate) -> dict[str, Any]:
    with db_session() as conn:
        try:
            row = create_competitor(
                conn,
                body.domain,
                name=body.name,
                status=body.status,
                cluster=body.cluster,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok", "competitor": row}


@app.get("/api/competitors/discovered")
def api_competitors_discovered(
    page: int = 1,
    limit: int = 50,
    q: str | None = None,
    cluster: str | None = None,
) -> dict[str, Any]:
    from aeo.competitors import get_discovered_page

    with db_session() as conn:
        return get_discovered_page(conn, page=page, limit=limit, q=q, cluster=cluster)


@app.get("/api/competitors/new")
def api_new_competitors(
    limit: int = 50,
    offset: int = 0,
    q: str | None = None,
    cluster: str | None = None,
) -> dict[str, Any]:
    with db_session() as conn:
        return get_new_competitors(conn, limit=limit, q=q, offset=offset, cluster=cluster)


@app.get("/api/competitors/kpis")
def api_competitors_kpis(week: str | None = None) -> dict[str, Any]:
    from aeo.report_cache import (
        cache_key,
        load_cached_report,
        spawn_cached_build,
        store_cached_report,
    )

    from aeo.markets import reads_base_cache

    if not reads_base_cache():
        with db_session() as conn:
            return get_competitor_kpis(conn, week=week)

    key = cache_key(
        grain="competitor_kpis",
        period=week,
        cohort="d2_base",
        composition="lfl",
    )
    with db_session() as conn:
        cached = load_cached_report(conn, key)
    if cached is not None:
        return cached

    def _build() -> dict[str, Any]:
        with db_session() as conn:
            return get_competitor_kpis(conn, week=week)

    def _store(payload: dict[str, Any]) -> None:
        with db_session() as conn:
            store_cached_report(conn, key, payload)
            resolved = str(payload.get("week") or "")
            if not week and resolved:
                store_cached_report(
                    conn,
                    cache_key(
                        grain="competitor_kpis",
                        period=resolved,
                        cohort="d2_base",
                        composition="lfl",
                    ),
                    payload,
                )

    ready = spawn_cached_build(
        key=key,
        build=_build,
        store=_store,
        holder_key="report",
        thread_name="competitor-kpis",
        join_s=10.0,
    )
    if ready is not None:
        return ready
    raise HTTPException(
        status_code=504,
        detail="Los KPIs de competidores siguen calculándose. Reintenta en unos segundos.",
    )


@app.post("/api/competitors/discover/estimate")
def api_competitors_discover_estimate(body: CompetitorDiscoverRequest) -> dict[str, Any]:
    return estimate_discover_cost(include_external=body.include_external)


@app.post("/api/competitors/discover")
async def api_competitors_discover(body: CompetitorDiscoverRequest) -> dict[str, Any]:
    with db_session() as conn:
        try:
            return await discover_competitors(
                conn,
                cluster=body.cluster,
                seed_keyword=body.seed_keyword,
                include_external=body.include_external,
                limit=body.limit,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except BudgetExceededError as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc


@app.post("/api/competitors/discover/confirm")
def api_competitors_discover_confirm(body: CompetitorDiscoverConfirm) -> dict[str, Any]:
    with db_session() as conn:
        try:
            saved = confirm_discovered_domains(
                conn,
                body.domains,
                status=body.status,
                cluster=body.cluster,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok", "saved": saved, "count": len(saved)}


@app.post("/api/competitors/bulk-status")
def api_bulk_competitor_status(body: CompetitorBulkStatus) -> dict[str, Any]:
    with db_session() as conn:
        try:
            result = bulk_update_competitor_status(conn, body.domains, status=body.status)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": "ok", **result}


@app.get("/api/competitors/sentiment")
def api_competitor_sentiment() -> dict[str, Any]:
    from aeo.sentiment import sentiment_summary

    with db_session() as conn:
        return sentiment_summary(conn)



@app.get("/api/competitors/{domain}")
def api_competitor_detail(
    domain: str,
    weeks: int = 8,
    cluster: str | None = None,
    mentions_limit: int = 50,
) -> dict[str, Any]:
    with db_session() as conn:
        from aeo.markets import BASE_MARKET_ID, current_market
        from aeo.sql_dialect import parse_json_field

        market_id = current_market()
        row = fetch_one(
            conn,
            "SELECT * FROM competitors WHERE domain = ? AND COALESCE(market_id, ?) = ?",
            (domain, BASE_MARKET_ID, market_id),
        )
        if not row:
            raise HTTPException(status_code=404, detail="Competitor not found")
        row["clusters"] = parse_json_field(row.get("clusters_json"))
        series = get_competitor_series(conn, domain, weeks=weeks)
        mentions = get_competitor_mentions(
            conn, domain, cluster=cluster, limit=mentions_limit
        )
        if market_id == BASE_MARKET_ID:
            share_row = fetch_one(
                conn,
                """
                SELECT SUM(citations) AS citations, AVG(share) AS avg_share
                FROM competitor_sov_weekly
                WHERE domain = ?
                """,
                (domain,),
            )
            row["citations"] = share_row["citations"] if share_row else 0
            row["avg_share"] = share_row["avg_share"] if share_row else 0.0
        else:
            row["citations"] = 0
            row["avg_share"] = 0.0
        return {"competitor": row, "series": series, "mentions": mentions}


@app.post("/api/competitors/{domain}")
def api_update_competitor(domain: str, body: CompetitorUpdate) -> dict[str, str]:
    with db_session() as conn:
        from aeo.markets import BASE_MARKET_ID, current_market

        existing = fetch_one(
            conn,
            "SELECT domain FROM competitors WHERE domain = ? AND COALESCE(market_id, ?) = ?",
            (domain, BASE_MARKET_ID, current_market()),
        )
        if not existing:
            raise HTTPException(status_code=404, detail="Competitor not found")
        update_competitor_status(conn, domain, status=body.status, name=body.name)
    return {"status": "ok", "domain": domain}


@app.get("/api/today")
def api_today() -> dict[str, Any]:
    from aeo.report_cache import (
        load_today_digest,
        payload_has_required_keys,
        spawn_cached_build,
        store_today_digest,
    )
    from aeo.markets import reads_base_cache
    from aeo.reports import build_today_digest

    if not reads_base_cache():
        with db_session() as conn:
            return build_today_digest(conn)

    with db_session() as conn:
        cached = load_today_digest(conn)
    if payload_has_required_keys("today", cached):
        return cached

    def _build() -> dict[str, Any]:
        with db_session() as conn:
            return build_today_digest(conn)

    def _store(payload: dict[str, Any]) -> None:
        with db_session() as conn:
            store_today_digest(conn, payload)

    ready = spawn_cached_build(
        key="today_digest|latest",
        build=_build,
        store=_store,
        holder_key="payload",
        thread_name="today-digest",
    )
    if ready is not None:
        return ready
    raise HTTPException(
        status_code=504,
        detail="El panel Hoy sigue calculándose. Reintenta en unos segundos.",
    )


@app.get("/api/opportunities")
def api_list_opportunities(
    status: str | None = None,
    opportunity_type: str | None = None,
    type: str | None = None,
    limit: int = 50,
    offset: int = 0,
    latest_run: bool = False,
    source_run_id: str | None = None,
    owner: str | None = None,
) -> dict[str, Any]:
    from aeo.opportunities import list_opportunities

    opp_type = opportunity_type or type
    with db_session() as conn:
        return list_opportunities(
            conn,
            status=status,
            opportunity_type=opp_type,
            limit=max(1, min(limit, 200)),
            offset=max(0, offset),
            latest_run=latest_run,
            source_run_id=source_run_id,
            owner=owner,
        )


@app.get("/api/opportunities/summary")
def api_opportunities_summary(
    latest_run: bool = False,
    source_run_id: str | None = None,
) -> dict[str, Any]:
    from aeo.opportunities import opportunity_summary

    with db_session() as conn:
        return opportunity_summary(
            conn, latest_run=latest_run, source_run_id=source_run_id
        )


@app.get("/api/opportunities/quick-wins")
def api_opportunity_quick_wins(
    week: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    from aeo.opportunities import build_weekly_quick_wins

    with db_session() as conn:
        return build_weekly_quick_wins(
            conn, week=week, limit=max(1, min(limit, 20))
        )


@app.post("/api/opportunities")
def api_create_opportunity(body: OpportunityCreate) -> dict[str, Any]:
    from aeo.opportunities import create_opportunity

    with db_session() as conn:
        try:
            row = create_opportunity(conn, body.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": "ok", "opportunity": row}


@app.post("/api/opportunities/generate")
async def api_generate_opportunities(body: OpportunityGenerateBody | None = None) -> dict[str, Any]:
    from aeo.opportunity_engine import generate_for_run

    payload = body or OpportunityGenerateBody()
    result = await generate_for_run(
        payload.run_id,
        limit=payload.limit,
        enrich=payload.enrich,
    )
    return {"status": "ok", **result}


@app.post("/api/opportunities/bulk-status")
def api_bulk_opportunity_status(body: OpportunityBulkStatus) -> dict[str, Any]:
    from aeo.opportunities import bulk_update_opportunity_status

    with db_session() as conn:
        try:
            result = bulk_update_opportunity_status(
                conn, body.opportunity_ids, status=body.status
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": "ok", **result}


@app.patch("/api/opportunities/{opportunity_id}")
def api_update_opportunity(opportunity_id: str, body: OpportunityUpdate) -> dict[str, Any]:
    from aeo.opportunities import update_opportunity

    with db_session() as conn:
        try:
            row = update_opportunity(conn, opportunity_id, body.model_dump(exclude_unset=True))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not row:
            raise HTTPException(status_code=404, detail="Opportunity not found")
    return {"status": "ok", "opportunity": row}


@app.get("/api/reports/weekly")
def api_weekly_report(
    week: str | None = None, cohort: str = "d2_base"
) -> dict[str, Any]:
    from aeo.reports import build_weekly_report

    with db_session() as conn:
        return build_weekly_report(conn, week=week, cohort=cohort)


@app.post("/api/reports/weekly/share")
def api_weekly_share(body: dict[str, Any], request: Request) -> dict[str, Any]:
    from aeo.share_links import create_share_link

    user = getattr(request.state, "user", None) or {}
    with db_session() as conn:
        try:
            link = create_share_link(
                conn,
                kind="weekly_report",
                params={
                    "week": body.get("week"),
                    "cohort": body.get("cohort") or "d2_base",
                    "market": body.get("market") or "es",
                },
                created_by=str(user.get("email") or ""),
                ttl_days=int(body.get("ttl_days") or 30),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return link


@app.get("/api/share/{token}")
def api_resolve_share(token: str) -> dict[str, Any]:
    from aeo.report_cache import (
        cache_key,
        load_cached_report,
        payload_has_required_keys,
        spawn_cached_build,
        store_cached_report,
    )
    from aeo.reports import build_weekly_report
    from aeo.share_links import resolve_share_link

    with db_session() as conn:
        try:
            payload = resolve_share_link(conn, token)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    if payload.get("kind") != "weekly_report":
        return payload

    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    week = params.get("week")
    week_key = str(week) if week else None
    cohort = str(params.get("cohort") or "d2_base")
    from aeo.markets import BASE_MARKET_ID, GLOBAL_MARKET, build_global_report, build_market_executive

    market = str(params.get("market") or BASE_MARKET_ID).strip().lower()
    if market == GLOBAL_MARKET or market != BASE_MARKET_ID:
        with db_session() as conn:
            if market == GLOBAL_MARKET:
                report = build_global_report(conn, grain="week", period=week_key, cohort=cohort)
            else:
                report = build_market_executive(
                    conn, market, grain="week", period=week_key, cohort=cohort
                )
        payload["report"] = report
        return payload
    key = cache_key(
        grain="week_share", period=week_key, cohort=cohort, composition="lfl"
    )
    with db_session() as conn:
        cached = load_cached_report(conn, key)
    if payload_has_required_keys("week_share", cached):
        payload["report"] = cached
        return payload

    def _build() -> dict[str, Any]:
        with db_session() as conn:
            return build_weekly_report(conn, week=week_key, cohort=cohort)

    def _store(report: dict[str, Any]) -> None:
        with db_session() as conn:
            store_cached_report(conn, key, report)
            resolved = str(report.get("period") or "")
            if not week_key and resolved:
                store_cached_report(
                    conn,
                    cache_key(
                        grain="week_share",
                        period=resolved,
                        cohort=cohort,
                        composition="lfl",
                    ),
                    report,
                )

    ready = spawn_cached_build(
        key=key,
        build=_build,
        store=_store,
        holder_key="report",
        thread_name="week-share-report",
    )
    if ready is not None:
        payload["report"] = ready
        return payload
    raise HTTPException(
        status_code=504,
        detail="El informe compartido sigue calculándose. Reintenta en unos segundos.",
    )


@app.get("/api/saved-views")
def api_list_saved_views(scope: str | None = None) -> dict[str, Any]:
    from aeo.saved_views import list_saved_views

    with db_session() as conn:
        try:
            return {"items": list_saved_views(conn, scope=scope)}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/saved-views")
def api_create_saved_view(body: dict[str, Any], request: Request) -> dict[str, Any]:
    from aeo.saved_views import create_saved_view

    user = getattr(request.state, "user", None) or {}
    with db_session() as conn:
        try:
            return create_saved_view(
                conn,
                name=str(body.get("name") or ""),
                scope=str(body.get("scope") or ""),
                filters=body.get("filters") if isinstance(body.get("filters"), dict) else {},
                created_by=str(user.get("email") or ""),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/api/saved-views/{view_id}")
def api_delete_saved_view(view_id: str) -> dict[str, Any]:
    from aeo.saved_views import delete_saved_view

    with db_session() as conn:
        ok = delete_saved_view(conn, view_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Vista no encontrada")
    return {"status": "deleted", "id": view_id}


@app.post("/api/admin/sentiment/classify")
async def api_sentiment_classify(
    request: Request, body: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Backfill sentiment for a run_id or week (e.g. 2026-W40)."""
    verify_admin_key(request)
    from aeo.sentiment import classify_run_mentions, resolve_run_id_for_week

    payload = body or {}
    with db_session() as conn:
        run_id = payload.get("run_id")
        if not run_id and payload.get("week"):
            run_id = resolve_run_id_for_week(conn, str(payload["week"]))
        if not run_id:
            return {"status": "empty", "reason": "no_mentions", "saved": 0}
        return await classify_run_mentions(conn, str(run_id))


@app.get("/api/reports/executive")
def api_executive_report(
    grain: str = "week",
    period: str | None = None,
    cohort: str = "d2_base",
    composition: str = "lfl",
    market: str | None = None,
) -> dict[str, Any]:
    from aeo.report_cache import (
        cache_key,
        load_cached_report,
        payload_has_required_keys,
        spawn_cached_build,
        store_cached_report,
    )
    from aeo.reports import build_executive_report

    if grain not in ("week", "month"):
        raise HTTPException(status_code=422, detail="grain must be 'week' or 'month'")
    if composition not in ("lfl", "full"):
        raise HTTPException(status_code=422, detail="composition must be lfl or full")
    from aeo.markets import BASE_MARKET_ID, GLOBAL_MARKET, build_global_report, build_market_executive

    selected = (market or BASE_MARKET_ID).strip().lower()
    if selected == GLOBAL_MARKET:
        with db_session() as conn:
            return build_global_report(conn, grain=grain, period=period, cohort=cohort)
    if selected != BASE_MARKET_ID:
        with db_session() as conn:
            try:
                return build_market_executive(
                    conn,
                    selected,
                    grain=grain,
                    period=period,
                    cohort=cohort,
                    composition=composition,
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
    key = cache_key(grain=grain, period=period, cohort=cohort, composition=composition)
    with db_session() as conn:
        cached = load_cached_report(conn, key)
    if payload_has_required_keys(grain, cached):
        return cached

    def _build() -> dict[str, Any]:
        with db_session() as conn:
            return build_executive_report(
                conn,
                grain=grain,
                period=period,
                cohort=cohort,
                composition=composition,
            )

    def _store(report: dict[str, Any]) -> None:
        with db_session() as conn:
            store_cached_report(conn, key, report)
            resolved = str(report.get("period") or "")
            if not period and resolved:
                store_cached_report(
                    conn,
                    cache_key(
                        grain=grain,
                        period=resolved,
                        cohort=cohort,
                        composition=composition,
                    ),
                    report,
                )

    ready = spawn_cached_build(
        key=key,
        build=_build,
        store=_store,
        holder_key="report",
        thread_name="executive-report",
    )
    if ready is not None:
        return ready
    raise HTTPException(
        status_code=504,
        detail="El informe ejecutivo sigue calculándose. Reintenta en unos segundos.",
    )


@app.get("/api/reports/forecast")
def api_executive_forecast(grain: str = "week", periods: int = 12, horizon: int = 4) -> dict[str, Any]:
    from aeo.forecast import build_executive_forecast

    if grain not in ("week", "month"):
        raise HTTPException(status_code=422, detail="grain must be 'week' or 'month'")
    with db_session() as conn:
        return build_executive_forecast(
            conn,
            grain="week",
            periods=max(4, min(periods, 24)),
            horizon=max(1, min(horizon, 12)),
        )


@app.get("/api/citations")
def api_citations(
    grain: str = "week",
    period: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
    ownership: str = "all",
    q: str | None = None,
    domain: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    from aeo.citations import list_citations, enrich_citations_page, prepare_citations_rows
    from aeo.report_cache import (
        cache_key,
        load_cached_report,
        spawn_cached_build,
        store_cached_report,
    )

    if grain not in ("week", "month"):
        raise HTTPException(status_code=422, detail="grain must be 'week' or 'month'")
    if ownership not in ("own", "competitor", "earned", "all"):
        raise HTTPException(status_code=422, detail="ownership must be own|competitor|earned|all")

    lim_i = max(1, min(limit, 500))
    off_i = max(0, offset)

    from aeo.markets import reads_base_cache

    # R2 (Ronda 7): cache the full filtered row list once per
    # (ownership, engine, q, domain) and slice + enrich per page.
    # The key is Spain's. Other markets fall through to a live, market-scoped read.
    if grain == "week" and not cluster and reads_base_cache():
        key = cache_key(
            grain=(
                f"citations_items|{ownership}|{engine or ''}"
                f"|{(q or '').strip().lower()[:48]}|{domain or ''}"
            ),
            period=period,
            cohort="d2_base",
            composition="lfl",
        )

        def _page_from(full: dict[str, Any]) -> dict[str, Any]:
            rows = list(full.get("rows") or [])
            total = len(rows)
            off_clamped = min(off_i, total)
            page = rows[off_clamped : off_clamped + lim_i]
            with db_session() as conn:
                enrich_citations_page(conn, page)
            return {
                "grain": full.get("grain"),
                "period": full.get("period"),
                "items": page,
                "total": total,
                "limit": lim_i,
                "offset": off_i,
            }

        with db_session() as conn:
            cached = load_cached_report(conn, key)
        if cached is not None:
            return _page_from(cached)

        def _build_rows() -> dict[str, Any]:
            with db_session() as conn:
                rows, meta = prepare_citations_rows(
                    conn,
                    grain="week",
                    period=period,
                    engine=engine or None,
                    cluster=None,
                    ownership=ownership,  # type: ignore[arg-type]
                    q=q,
                    domain=domain,
                    scan_limit=20000,
                )
                return {"rows": rows, **meta}

        def _store_rows(payload: dict[str, Any]) -> None:
            with db_session() as conn:
                store_cached_report(conn, key, payload)
                resolved = str(payload.get("period") or "")
                if not period and resolved:
                    store_cached_report(
                        conn,
                        cache_key(
                            grain=(
                                f"citations_items|{ownership}|{engine or ''}"
                                f"|{(q or '').strip().lower()[:48]}|{domain or ''}"
                            ),
                            period=resolved,
                            cohort="d2_base",
                            composition="lfl",
                        ),
                        payload,
                    )

        ready = spawn_cached_build(
            key=key,
            build=_build_rows,
            store=_store_rows,
            holder_key="report",
            thread_name="citations-items",
            join_s=_CITATION_JOIN_S,
        )
        if ready is not None:
            return _page_from(ready)
        _still_calculating("Las citas siguen calculándose. Reintenta en unos segundos.")

    with db_session() as conn:
        return list_citations(
            conn,
            grain=grain,
            period=period,
            engine=engine or None,
            cluster=cluster or None,
            ownership=ownership,  # type: ignore[arg-type]
            q=q,
            domain=domain,
            limit=lim_i,
            offset=off_i,
        )


@app.get("/api/citations/aggregate")
def api_citations_aggregate(
    group: str = "url",
    grain: str = "week",
    period: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
    ownership: str = "all",
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    from aeo.citations import aggregate_citations
    from aeo.report_cache import (
        cache_key,
        load_cached_report,
        spawn_cached_build,
        store_cached_report,
    )

    if grain not in ("week", "month"):
        raise HTTPException(status_code=422, detail="grain must be 'week' or 'month'")
    if group not in ("url", "domain"):
        raise HTTPException(status_code=422, detail="group must be url or domain")
    if ownership not in ("own", "competitor", "earned", "all"):
        raise HTTPException(status_code=422, detail="ownership must be own|competitor|earned|all")

    lim = max(1, min(limit, 200))
    off = max(0, offset)
    eng = engine or None
    clu = cluster or None
    qq = (q or "").strip() or None
    from aeo.markets import reads_base_cache

    # Cache default week views (no free-text / engine / cluster filters).
    use_cache = grain in ("week", "month") and not eng and not clu and not qq and reads_base_cache()

    def _compute() -> dict[str, Any]:
        with db_session() as conn:
            return aggregate_citations(
                conn,
                group=group,
                grain=grain,
                period=period,
                engine=eng,
                cluster=clu,
                ownership=ownership,  # type: ignore[arg-type]
                q=qq,
                limit=lim,
                offset=off,
            )

    if use_cache:
        # R2 (Ronda 7): cache the FULL aggregation once per (group, ownership,
        # engine) and slice pages server-side. No per-offset keys → any offset
        # (including beyond total) answers instantly, never a cold 504.
        full_cap = 20000
        key = cache_key(
            grain=f"citations_agg_full|{group}|{ownership}|{eng or ''}",
            period=period,
            cohort="d2_base",
            composition="lfl",
        )

        def _page_from(full: dict[str, Any]) -> dict[str, Any]:
            items = list(full.get("items") or [])
            total_groups = int(full.get("total_groups") or len(items))
            off_clamped = min(off, total_groups)
            page = items[off_clamped : off_clamped + lim]
            return {**full, "items": page, "limit": lim, "offset": off}

        with db_session() as conn:
            cached = load_cached_report(conn, key)
        if cached is not None:
            return _page_from(cached)

        def _build_full() -> dict[str, Any]:
            with db_session() as conn:
                return aggregate_citations(
                    conn,
                    group=group,
                    grain=grain,
                    period=period,
                    engine=eng,
                    cluster=clu,
                    ownership=ownership,  # type: ignore[arg-type]
                    q=qq,
                    limit=full_cap,
                    offset=0,
                )

        def _store_full(payload: dict[str, Any]) -> None:
            with db_session() as conn:
                store_cached_report(conn, key, payload)
                resolved = str(payload.get("period") or "")
                if not period and resolved:
                    store_cached_report(
                        conn,
                        cache_key(
                            grain=f"citations_agg_full|{group}|{ownership}|{eng or ''}",
                            period=resolved,
                            cohort="d2_base",
                            composition="lfl",
                        ),
                        payload,
                    )

        ready = spawn_cached_build(
            key=key,
            build=_build_full,
            store=_store_full,
            holder_key="report",
            thread_name=f"citations-agg-full-{group}",
            join_s=_CITATION_JOIN_S,
        )
        if ready is not None:
            return _page_from(ready)
        _still_calculating("El agregado de citas sigue calculándose. Reintenta en unos segundos.")

    return _compute()


@app.get("/api/citations/geo-audit/estimate")
def api_geo_audit_estimate(limit: int = 200) -> dict[str, Any]:
    from aeo.geo_audit import estimate_geo_audit

    with db_session() as conn:
        return estimate_geo_audit(conn, limit=limit)


@app.get("/api/citations/geo-audit")
def api_geo_audit_list(
    priority: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    from aeo.geo_audit import geo_audit_summary, list_geo_audits

    if priority is not None and priority not in ("high", "medium", "low"):
        raise HTTPException(status_code=422, detail="priority must be high|medium|low")
    with db_session() as conn:
        items = list_geo_audits(conn, limit=limit, priority=priority)
        return {
            "items": items,
            "count": len(items),
            "priority": priority,
            "summary": geo_audit_summary(conn),
        }


@app.post("/api/citations/geo-audit")
async def api_geo_audit_run(limit: int = 200) -> dict[str, Any]:
    """Audit owned cited URLs (cap 200; weekly cron)."""
    from aeo.geo_audit import audit_owned_urls, collect_geo_audit_urls

    cap = max(1, min(limit, 200))
    with db_session() as conn:
        urls = collect_geo_audit_urls(conn, limit=cap)
        items = await audit_owned_urls(conn, urls, limit=cap)
    return {"items": items, "count": len(items)}



def _brand_week(week: str | None) -> str | None:
    if week is None or not str(week).strip():
        return None
    cleaned = str(week).strip()
    if not re.fullmatch(r"\d{4}-W\d{2}", cleaned):
        raise HTTPException(status_code=422, detail="week must be YYYY-Www")
    return cleaned


def _require_brand_index() -> None:
    from aeo.features import is_enabled

    if not is_enabled("brand_index"):
        raise HTTPException(status_code=404, detail="Feature brand_index is disabled")


@app.get("/api/brand-citations/summary")
def api_brand_citations_summary(week: str | None = None) -> dict[str, Any]:
    _require_brand_index()
    from aeo.brand_citations import brand_citation_report
    from aeo.markets import current_market

    period = _brand_week(week)
    with db_session() as conn:
        return brand_citation_report(conn, grain="week", period=period, market_id=current_market())


@app.get("/api/brand-citations/domains")
def api_brand_citation_domains(week: str | None = None) -> dict[str, Any]:
    _require_brand_index()
    from aeo.brand_citations import list_brand_domains
    from aeo.markets import current_market

    period = _brand_week(week)
    with db_session() as conn:
        return list_brand_domains(conn, week=period, market_id=current_market())


@app.get("/api/brand-citations/domains/{domain}")
def api_brand_citation_domain_pages(domain: str, week: str | None = None) -> dict[str, Any]:
    _require_brand_index()
    from aeo.brand_citations import list_brand_pages
    from aeo.markets import current_market

    period = _brand_week(week)
    with db_session() as conn:
        return list_brand_pages(conn, domain=domain, week=period, market_id=current_market())


@app.get("/api/brand-citations/pages")
def api_brand_citation_page_events(url: str, week: str | None = None) -> dict[str, Any]:
    _require_brand_index()
    from aeo.brand_citations import list_brand_page_events
    from aeo.markets import current_market

    if not url.strip():
        raise HTTPException(status_code=422, detail="url is required")
    period = _brand_week(week)
    with db_session() as conn:
        return list_brand_page_events(conn, url=url, week=period, market_id=current_market())


@app.get("/api/citations/summary")
def api_citations_summary(
    grain: str = "week",
    period: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
    ownership: str = "all",
) -> dict[str, Any]:
    from aeo.citations import citations_summary
    from aeo.report_cache import (
        cache_key,
        load_cached_report,
        spawn_cached_build,
        store_cached_report,
    )

    if grain not in ("week", "month"):
        raise HTTPException(status_code=422, detail="grain must be 'week' or 'month'")
    if ownership not in ("own", "competitor", "earned", "all"):
        raise HTTPException(
            status_code=422, detail="ownership must be own|competitor|earned|all"
        )

    eng = engine or None
    clu = cluster or None
    own = ownership or "all"
    from aeo.markets import reads_base_cache

    # R2 (Ronda 7): cache every ownership × engine combination for week grain
    # (no cluster filter). Ownership/engine live IN the cache key.
    use_cache = grain in ("week", "month") and not clu and reads_base_cache()
    key_grain = (
        "citations_summary"
        if (own == "all" and not eng)
        else f"citations_summary|{own}|{eng or ''}"
    )
    key = cache_key(
        grain=key_grain,
        period=period,
        cohort="d2_base",
        composition="lfl",
    )
    if use_cache:
        with db_session() as conn:
            cached = load_cached_report(conn, key)
        if cached is not None:
            return cached

        def _build() -> dict[str, Any]:
            with db_session() as conn:
                return citations_summary(
                    conn, grain=grain, period=period, engine=eng, ownership=own
                )

        def _store(payload: dict[str, Any]) -> None:
            with db_session() as conn:
                store_cached_report(conn, key, payload)
                resolved = str(payload.get("period") or "")
                if not period and resolved:
                    store_cached_report(
                        conn,
                        cache_key(
                            grain=key_grain,
                            period=resolved,
                            cohort="d2_base",
                            composition="lfl",
                        ),
                        payload,
                    )

        ready = spawn_cached_build(
            key=key,
            build=_build,
            store=_store,
            holder_key="report",
            thread_name="citations-summary",
            join_s=_CITATION_JOIN_S,
        )
        if ready is not None:
            return ready
        _still_calculating("El resumen de citas sigue calculándose. Reintenta en unos segundos.")

    with db_session() as conn:
        return citations_summary(
            conn,
            grain=grain,
            period=period,
            engine=eng,
            cluster=clu,
            ownership=own,  # type: ignore[arg-type]
        )


@app.get("/api/citations/export.csv")
def api_citations_export_csv(
    grain: str = "week",
    period: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
    ownership: str = "all",
    q: str | None = None,
    domain: str | None = None,
    limit: int = 5000,
) -> Response:
    from aeo.citations import citations_csv

    if grain not in ("week", "month"):
        raise HTTPException(status_code=422, detail="grain must be 'week' or 'month'")
    if ownership not in ("own", "competitor", "earned", "all"):
        raise HTTPException(status_code=422, detail="ownership must be own|competitor|earned|all")
    with db_session() as conn:
        body = citations_csv(
            conn,
            grain=grain,
            period=period,
            engine=engine or None,
            cluster=cluster or None,
            ownership=ownership,  # type: ignore[arg-type]
            q=q,
            domain=domain,
            limit=max(1, min(limit, 10000)),
        )
    filename = f"citations-{grain}-{period or 'latest'}.csv"
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/attribution/owned")
def api_owned_citations(
    limit: int = 50,
    week: str | None = None,
    month: str | None = None,
) -> dict[str, Any]:
    from aeo.reports import list_owned_citations

    with db_session() as conn:
        items = list_owned_citations(
            conn,
            limit=max(1, min(limit, 200)),
            week=week,
            month=month,
        )
    return {"items": items, "total": len(items)}


@app.get("/api/markets")
def api_markets() -> dict[str, Any]:
    from aeo.markets import BRAND_ID, list_markets

    with db_session() as conn:
        rows = list_markets(conn)
    return {"items": rows, "brand_id": BRAND_ID}


class MarketCreateBody(BaseModel):
    market_id: str
    label: str
    country_iso: str
    language_code: str
    language_name: str
    location_name: str
    location_code: int | None = None
    gsc_country: str | None = None
    onboarding: str = "research"
    seed_prompt_ids: list[str] = Field(default_factory=list)


@app.post("/api/admin/markets")
async def api_create_market(body: MarketCreateBody, request: Request) -> dict[str, Any]:
    verify_admin_key(request)
    from aeo.markets import create_market

    with db_session() as conn:
        try:
            return await create_market(
                conn,
                market_id=body.market_id,
                label=body.label,
                country_iso=body.country_iso,
                language_code=body.language_code,
                language_name=body.language_name,
                location_name=body.location_name,
                location_code=body.location_code,
                gsc_country=body.gsc_country,
                onboarding=body.onboarding,
                seed_prompt_ids=body.seed_prompt_ids,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/admin/markets/{market_id}/activate")
def api_activate_market(market_id: str, request: Request, promote_candidates: bool = True) -> dict[str, Any]:
    verify_admin_key(request)
    from aeo.markets import activate_market

    with db_session() as conn:
        try:
            market = activate_market(conn, market_id, promote_candidates=promote_candidates)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"market": market}


@app.post("/api/admin/markets/{market_id}/cron")
def api_market_cron(market_id: str, request: Request, enabled: bool = False) -> dict[str, Any]:
    verify_admin_key(request)
    from aeo.markets import set_market_cron

    with db_session() as conn:
        try:
            market = set_market_cron(conn, market_id, enabled)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"market": market}


@app.get("/api/admin/status")
async def api_admin_status() -> dict[str, Any]:
    status = build_admin_status()
    probe = await test_dfs_credentials()
    status["dataforseo"]["auth_ok"] = probe.get("ok", False)
    status["dataforseo"]["balance_usd"] = probe.get("balance_usd")
    if not probe.get("ok") and probe.get("error"):
        status["dataforseo"]["auth_error"] = probe.get("error")
    return status


@app.get("/api/admin/config")
def api_admin_config() -> dict[str, Any]:
    return get_admin_config()


@app.patch("/api/admin/config")
def api_admin_config_patch(body: AdminConfigPatch, request: Request) -> dict[str, Any]:
    verify_admin_key(request)
    payload = body.model_dump(exclude_none=True)
    user = getattr(request.state, "user", None) or {}
    actor = user.get("email") if isinstance(user, dict) else None
    return patch_admin_config(payload, actor=actor)


@app.post("/api/admin/test/dfs")
async def api_admin_test_dfs(body: DfsTestRequest | None = None) -> dict[str, Any]:
    req = body or DfsTestRequest()
    return await test_dfs_credentials(req.login, req.password)


@app.post("/api/admin/test/alert")
async def api_admin_test_alert(request: Request) -> dict[str, Any]:
    verify_admin_key(request)
    from aeo.alerts import send_test_alert

    result = await send_test_alert()
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("error") or "Alerta no enviada")
    return result


@app.get("/api/admin/domain-roles")
def api_list_domain_roles() -> dict[str, Any]:
    from aeo.domain_roles import list_domain_roles

    with db_session() as conn:
        return {"items": list_domain_roles(conn)}


class DomainRoleBody(BaseModel):
    pattern: str = Field(min_length=3, max_length=200)
    role: str = Field(pattern="^(owned|earned|competitor)$")
    note: str | None = None


@app.post("/api/admin/domain-roles")
def api_upsert_domain_role(body: DomainRoleBody, request: Request) -> dict[str, Any]:
    verify_admin_key(request)
    from aeo.domain_roles import upsert_domain_role

    with db_session() as conn:
        try:
            saved = upsert_domain_role(
                conn, pattern=body.pattern, role=body.role, note=body.note
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": "ok", "item": saved}


@app.delete("/api/admin/domain-roles")
def api_delete_domain_role(pattern: str, request: Request) -> dict[str, Any]:
    verify_admin_key(request)
    from aeo.domain_roles import delete_domain_role

    with db_session() as conn:
        delete_domain_role(conn, pattern)
    return {"status": "ok", "pattern": pattern}


class LlmExpansionBody(BaseModel):
    target: int = Field(default=150, ge=1, le=500)
    confirm: bool = False


@app.get("/api/admin/llm-expansion")
def api_llm_expansion_preview(target: int = 150) -> dict[str, Any]:
    """Preview LLM expansion without making changes (no admin key required for read)."""
    from aeo.llm_coverage import preview_llm_expansion

    with db_session() as conn:
        return preview_llm_expansion(conn, target=max(1, min(target, 500)))


@app.post("/api/admin/llm-expansion")
def api_llm_expansion(body: LlmExpansionBody, request: Request) -> dict[str, Any]:
    verify_admin_key(request)
    from aeo.llm_coverage import apply_llm_expansion

    with db_session() as conn:
        try:
            return apply_llm_expansion(conn, target=body.target, confirm=body.confirm)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/admin/test/ai-mode")
async def api_admin_test_ai_mode(request: Request) -> dict[str, Any]:
    verify_admin_key(request)
    from aeo.dfs_client import DataForSEOClient

    client = DataForSEOClient()
    result = await client.probe_google_ai_mode()
    if result.get("supported"):
        from aeo.system_config import set_config_values

        set_config_values({"google_ai_mode_enabled": "true"})
        result["enabled"] = True
    return result


@app.post("/api/admin/secrets/dfs")
async def api_admin_update_dfs(body: DfsCredentialsUpdate, request: Request) -> dict[str, Any]:
    verify_admin_key(request)
    return await update_dfs_credentials(body.login, body.password)


@app.get("/api/admin/secrets/api-key")
def api_admin_api_key_status(request: Request) -> dict[str, Any]:
    verify_admin_key(request)
    return get_api_key_status()


@app.post("/api/admin/secrets/api-key")
def api_admin_api_key_set(body: ApiKeyUpdate, request: Request) -> dict[str, Any]:
    """Create (generate) or save AEO_API_KEY. Returns plaintext once for copy/export."""
    verify_admin_key(request)
    if not body.generate and not (body.api_key or "").strip():
        raise HTTPException(status_code=422, detail="Provide api_key or set generate=true")
    return set_api_key(api_key=body.api_key, generate=body.generate)


@app.get("/api/admin/secrets/api-key/export")
def api_admin_api_key_export(request: Request) -> dict[str, Any]:
    """Reveal full AEO_API_KEY for MCP/scripts (admin only)."""
    verify_admin_key(request)
    return export_api_key()


@app.get("/api/annotations")
def api_list_annotations() -> dict[str, Any]:
    from aeo.annotations import list_annotations

    with db_session() as conn:
        return {"items": list_annotations(conn)}


@app.post("/api/annotations")
def api_add_annotation(body: dict[str, Any], request: Request) -> dict[str, Any]:
    from aeo.annotations import add_annotation

    user = getattr(request.state, "user", None) or {}
    with db_session() as conn:
        try:
            return add_annotation(
                conn,
                week=body.get("week"),
                note=str(body.get("note") or ""),
                kind=str(body.get("kind") or "manual"),
                actor=str(user.get("email") or body.get("actor") or ""),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/citations/source-types")
def api_source_types(grain: str = "week", period: str | None = None) -> dict[str, Any]:
    from aeo.source_types import source_type_summary

    with db_session() as conn:
        return {"items": source_type_summary(conn, grain=grain, period=period)}


@app.get("/api/citations/social")
def api_cited_social(grain: str = "week", period: str | None = None) -> dict[str, Any]:
    from aeo.report_cache import (
        cache_key,
        load_cached_report,
        spawn_cached_build,
        store_cached_report,
    )
    from aeo.source_types import cited_social

    if grain not in ("week", "month"):
        grain = "week"

    def _compute() -> dict[str, Any]:
        with db_session() as conn:
            return cited_social(conn, grain=grain, period=period or None)

    from aeo.markets import reads_base_cache

    if grain == "week" and reads_base_cache():
        key = cache_key(
            grain="citations_social",
            period=period,
            cohort="d2_base",
            composition="lfl",
        )
        with db_session() as conn:
            cached = load_cached_report(conn, key)
        if cached is not None:
            return cached

        def _store(payload: dict[str, Any]) -> None:
            with db_session() as conn:
                store_cached_report(conn, key, payload)
                resolved = str(payload.get("period") or "")
                if not period and resolved:
                    store_cached_report(
                        conn,
                        cache_key(
                            grain="citations_social",
                            period=resolved,
                            cohort="d2_base",
                            composition="lfl",
                        ),
                        payload,
                    )

        ready = spawn_cached_build(
            key=key,
            build=_compute,
            store=_store,
            holder_key="report",
            thread_name="citations-social",
            join_s=_CITATION_JOIN_S,
        )
        if ready is not None:
            return ready
        _still_calculating("Las citas sociales siguen calculándose. Reintenta en unos segundos.")

    return _compute()


@app.get("/api/topics")
def api_topics(week: str | None = None) -> dict[str, Any]:
    from aeo.canonical import resolve_display_period
    from aeo.clusters import list_clusters
    from aeo.db import fetch_all
    from aeo.sentiment import ensure_sentiment_table_dialect
    from aeo.sov import citation_counts_for_period, get_gaps

    with db_session() as conn:
        resolved = resolve_display_period(conn, grain="week", period=week, prefer_complete=True)
        period = str(resolved.get("period") or "") or None
        clusters = list_clusters(conn)
        gaps = get_gaps(conn, threshold=0.35, latest_run=True) if period else []
        gap_by_cluster: dict[str, dict[str, Any]] = {}
        for g in gaps or []:
            cid = str(g.get("cluster") or "")
            if not cid:
                continue
            prev = gap_by_cluster.get(cid)
            presence = float(g.get("presence_rate") or 0)
            if prev is None or presence < float(prev.get("presence_rate") or 1):
                gap_by_cluster[cid] = g

        sentiment_by_cluster: dict[str, dict[str, int]] = {}
        try:
            ensure_sentiment_table_dialect(conn)
            sent_rows = fetch_all(
                conn,
                """
                SELECT p.cluster AS cluster, ms.sentiment AS sentiment, COUNT(*) AS n
                FROM mention_sentiment ms
                JOIN prompts p ON p.prompt_id = ms.prompt_id
                WHERE p.cluster IS NOT NULL AND TRIM(p.cluster) <> ''
                GROUP BY p.cluster, ms.sentiment
                """,
            )
            for row in sent_rows:
                cid = str(row.get("cluster") or "")
                sent = str(row.get("sentiment") or "").strip().lower() or "unknown"
                if not cid:
                    continue
                bucket = sentiment_by_cluster.setdefault(
                    cid, {"positive": 0, "mixed": 0, "negative": 0, "neutral": 0}
                )
                if sent in bucket:
                    bucket[sent] += int(row.get("n") or 0)
                elif sent == "neg":
                    bucket["negative"] += int(row.get("n") or 0)
                else:
                    bucket["mixed"] += int(row.get("n") or 0)
        except Exception:
            sentiment_by_cluster = {}

        for cluster in clusters:
            cid = str(cluster.get("id") or "")
            if not cid:
                continue
            gap = gap_by_cluster.get(cid) or {}
            if gap:
                cluster["presence_rate"] = float(gap.get("presence_rate") or 0)
                rival_share = float(gap.get("top_competitor_share") or 0)
                cluster["gap_pp"] = round(
                    (float(gap.get("presence_rate") or 0) - rival_share) * 100, 2
                )
            if period:
                counts = citation_counts_for_period(
                    conn, grain="week", period=period, cluster=cid
                )
                uni = int(counts.get("universe") or 0)
                own = int(counts.get("own") or 0)
                cluster["citation_share"] = (own / uni) if uni else 0.0
            counts_sent = sentiment_by_cluster.get(cid) or {}
            total_sent = sum(int(v) for v in counts_sent.values())
            if total_sent:
                dominant = max(counts_sent.items(), key=lambda kv: int(kv[1]))[0]
                cluster["sentiment"] = dominant
                cluster["sentiment_counts"] = counts_sent
                cluster["sentiment_n"] = total_sent
        return {"topics": clusters, "period": period, "partial": bool(resolved.get("partial"))}


@app.get("/api/signals/crawlers")
def api_crawlers() -> dict[str, Any]:
    from aeo.optional_signals import crawler_hits

    return crawler_hits()


@app.get("/api/signals/engines")
def api_optional_engines() -> dict[str, Any]:
    from aeo.optional_signals import optional_engines

    return optional_engines()


@app.post("/api/signals/hallucinations")
def api_scan_hallucinations(body: dict[str, Any] | None = None) -> dict[str, Any]:
    from aeo.optional_signals import scan_hallucinations

    payload = body or {}
    with db_session() as conn:
        return scan_hallucinations(conn, run_id=payload.get("run_id"))
