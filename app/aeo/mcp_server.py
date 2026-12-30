"""OpenGEO — native MCP server.

Transport: Streamable HTTP (JSON-RPC 2.0) at POST /mcp.
Tools call service-layer functions directly (no HTTP loopback).
Tools are read-only.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from aeo.db import db_session, fetch_all, fetch_one, get_run, get_running_run, list_runs
from aeo.run_controller import run_status_payload
from aeo.sov import (
    compare_kpis,
    get_aio_overlap,
    get_classic_sov_by_cluster,
    get_classic_sov_series,
    get_gap_prompts,
    get_gaps,
    get_global_kpis,
    get_prompt_detail,
    get_prompt_movers,
    get_prompt_visibility,
    get_run_coverage,
    get_sov_series,
    previous_ok_run_id,
)

# Behind nginx + API-key auth: disable DNS-rebinding Host checks so public
# hostnames (and TestClient) work. Auth is enforced by ApiKeyAuthMiddleware.
mcp = FastMCP(
    "OpenGEO",
    instructions=(
        "AEO/GEO visibility data for the configured brand: KPIs, prompt visibility, "
        "SERP/AIO share of voice, gaps, runs, competitors, opportunities, citations "
        "and executive reports. "
        "Use get_health first. Prefer latest_run=true for KPIs. "
        "Other mutations (start runs, research, admin) stay on REST."
    ),
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def _dumps(payload: Any) -> str:
    return json.dumps(payload, default=str, ensure_ascii=False)


def _err(message: str) -> str:
    return _dumps({"error": message})


# ── Health ──────────────────────────────────────────────────────────


@mcp.tool()
def get_health() -> str:
    """Connectivity check: API version, DB backend, feature flags, active prompts, last run."""
    from aeo.sql_dialect import is_postgres

    with db_session() as conn:
        last_run = fetch_one(conn, "SELECT * FROM runs ORDER BY started_at DESC LIMIT 1")
        row = fetch_one(conn, "SELECT COUNT(*) AS n FROM prompts WHERE status='active'")
        count = int((row or {}).get("n") or 0)
    return _dumps(
        {
            "status": "ok",
            "api_version": "1.0.0",
            "db_backend": "postgresql" if is_postgres() else "sqlite",
            "features": ["mcp", "kpis", "visibility", "competitors", "opportunities", "citations"],
            "active_prompts": count,
            "last_run": dict(last_run) if last_run else None,
        }
    )


# ── KPIs / visibility / SoV ─────────────────────────────────────────


@mcp.tool()
def get_kpis(
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = True,
    allow_partial: bool = False,
    cohort: str = "d2_base",
) -> str:
    """Global AEO KPIs for a week, run_id, or latest ok hybrid run (default).

    Default latest_run=true ignores week — pass latest_run=false to query by week.
    Convention A: weekly run_id YYYY-Www equals the closed ISO week label.
    cohort defaults to d2_base (frozen D2 base); never sums cohorts.
    """
    with db_session() as conn:
        return _dumps(
            get_global_kpis(
                conn,
                week=week,
                run_id=run_id,
                latest_run=latest_run,
                allow_partial=allow_partial,
                cohort=cohort,
            )
        )


@mcp.tool()
def compare_kpis_tool(run_a: str, run_b: str, cohort: str = "d2_base") -> str:
    """Compare KPIs between two runs (like-for-like deltas), scoped to cohort."""
    with db_session() as conn:
        return _dumps(compare_kpis(conn, run_a, run_b, cohort=cohort))


@mcp.tool()
def what_changed(allow_partial: bool = False, cohort: str = "d2_base") -> str:
    """Latest SERP run vs previous ok SERP run: deltas and insights."""
    from aeo.insights import ensure_insights_for_run

    with db_session() as conn:
        current = get_global_kpis(
            conn, latest_run=True, allow_partial=allow_partial, cohort=cohort
        )
        serp_id = (current.get("data_health") or {}).get("serp_run_id") or current.get("run_id")
        prev = previous_ok_run_id(conn, before_run_id=serp_id, serp=True)
        if not serp_id or not prev:
            return _dumps(
                {
                    "available": False,
                    "current_run_id": serp_id,
                    "previous_run_id": prev,
                    "compare": None,
                    "insights": [],
                    "cohort": cohort,
                }
            )
        cmp = compare_kpis(conn, prev, serp_id, cohort=cohort)
        insights = ensure_insights_for_run(conn, serp_id)
        return _dumps(
            {
                "available": True,
                "current_run_id": serp_id,
                "previous_run_id": prev,
                "compare": cmp,
                "insights": insights,
                "cohort": cohort,
            }
        )


@mcp.tool()
def prompt_movers(allow_partial: bool = False, limit: int = 5) -> str:
    """Top prompts by presence gain/drop vs previous ok runs."""
    with db_session() as conn:
        return _dumps(
            get_prompt_movers(conn, allow_partial=allow_partial, limit=max(1, min(limit, 25)))
        )


@mcp.tool()
def get_visibility(
    cluster: str | None = None,
    engine: str | None = None,
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
) -> str:
    """Per-prompt visibility matrix (presence / citations by engine)."""
    with db_session() as conn:
        return _dumps(
            get_prompt_visibility(
                conn,
                cluster=cluster,
                engine=engine,
                week=week,
                run_id=run_id,
                latest_run=latest_run,
                allow_partial=allow_partial,
            )
        )


@mcp.tool()
def list_clusters() -> str:
    """Cluster catalog with classic SERP SoV and recent engine signals."""
    from aeo.clusters import UNCLUSTERED_ID, UNCLUSTERED_LABEL, list_clusters as _list

    with db_session() as conn:
        catalog = _list(conn)
        sov = get_sov_series(conn, weeks=2)
        classic = get_classic_sov_by_cluster(conn)
        latest: dict[tuple[str, str], dict[str, Any]] = {}
        for row in sov:
            key = (row["cluster"], row["engine"])
            if key not in latest:
                latest[key] = row
        out: list[dict[str, Any]] = []
        for c in catalog:
            if c.get("virtual"):
                continue
            cluster_id = c["id"]
            engines = [v for k, v in latest.items() if k[0] == cluster_id]
            out.append(
                {
                    "id": cluster_id,
                    "label": c["label"],
                    "engines": engines,
                    "classic_sov": classic.get(cluster_id, 0.0),
                    "prompt_count": c.get("prompt_count", 0),
                }
            )
        unclustered_count = next(
            (c.get("prompt_count", 0) for c in catalog if c.get("virtual")),
            0,
        )
        if unclustered_count:
            engines = [v for k, v in latest.items() if k[0] in ("", UNCLUSTERED_ID)]
            out.append(
                {
                    "id": UNCLUSTERED_ID,
                    "label": UNCLUSTERED_LABEL,
                    "engines": engines,
                    "classic_sov": classic.get(UNCLUSTERED_ID, 0.0),
                    "prompt_count": unclustered_count,
                }
            )
        return _dumps(out)


@mcp.tool()
def get_sov(cluster: str | None = None, engine: str | None = None, weeks: int = 8) -> str:
    """Weekly AEO presence/citation SoV series."""
    with db_session() as conn:
        return _dumps(get_sov_series(conn, cluster=cluster, engine=engine, weeks=weeks))


@mcp.tool()
def get_serp_sov(cluster: str | None = None, weeks: int = 8) -> str:
    """Classic organic SERP SoV by domain (weekly)."""
    with db_session() as conn:
        return _dumps(get_classic_sov_series(conn, cluster=cluster, weeks=weeks))


@mcp.tool()
def get_aio_overlap(cluster: str | None = None, week: str | None = None) -> str:
    """AIO citations vs organic rank overlap."""
    with db_session() as conn:
        return _dumps(get_aio_overlap(conn, cluster=cluster, week=week))


@mcp.tool()
def list_gaps(
    threshold: float = 0.0,
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
    allow_partial: bool = False,
) -> str:
    """Visibility gaps (prompts/clusters below threshold)."""
    with db_session() as conn:
        return _dumps(
            get_gaps(
                conn,
                threshold=threshold,
                week=week,
                run_id=run_id,
                latest_run=latest_run,
                allow_partial=allow_partial,
            )
        )


@mcp.tool()
def gap_prompts(
    cluster: str,
    engine: str,
    run_id: str | None = None,
    week: str | None = None,
    latest_run: bool = True,
    allow_partial: bool = False,
) -> str:
    """Drilldown: prompts without presence for a cluster+engine pair."""
    with db_session() as conn:
        return _dumps(
            get_gap_prompts(
                conn,
                cluster=cluster,
                engine=engine,
                run_id=run_id,
                week=week,
                latest_run=latest_run,
                allow_partial=allow_partial,
            )
        )


# ── Runs ────────────────────────────────────────────────────────────


@mcp.tool()
def list_runs_tool(limit: int = 50, include_hidden: bool = False) -> str:
    """Recent ingestion runs with status and progress."""
    with db_session() as conn:
        rows = list_runs(conn, limit=max(1, min(limit, 200)), include_hidden=include_hidden)
        return _dumps([dict(r) for r in rows])


@mcp.tool()
def get_run_tool(run_id: str) -> str:
    """Detail for one run (status, coverage, errors)."""
    with db_session() as conn:
        row = get_run(conn, run_id)
        if not row:
            return _err(f"Run {run_id} not found")
        return _dumps(run_status_payload(row))


@mcp.tool()
def run_coverage(run_id: str) -> str:
    """Planned vs ingested coverage for a run."""
    with db_session() as conn:
        payload = get_run_coverage(conn, run_id)
        if not payload.get("found"):
            return _err(f"Run {run_id} not found")
        return _dumps(payload)


@mcp.tool()
def runs_active() -> str:
    """Currently running ingestion job, if any."""
    with db_session() as conn:
        row = get_running_run(conn)
        if not row:
            return _dumps({"active": False, "run": None})
        return _dumps({"active": True, "run": run_status_payload(row)})


# ── Prompts ─────────────────────────────────────────────────────────


@mcp.tool()
def list_prompts_tool(
    cluster: str | None = None,
    status: str = "active",
    type: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> str:
    """List prompts from the catalog (default status=active)."""
    from aeo.clusters import enrich_prompt_row

    query = "SELECT * FROM prompts WHERE 1=1"
    params: list[Any] = []
    if cluster is not None:
        if cluster in ("", "__none__", "__unclustered__"):
            query += " AND (cluster IS NULL OR cluster = '')"
        else:
            query += " AND cluster = ?"
            params.append(cluster)
    if status:
        query += " AND status = ?"
        params.append(status)
    if type:
        query += " AND type = ?"
        params.append(type)
    if q:
        like = f"%{q.strip()}%"
        query += " AND (prompt_id LIKE ? OR text LIKE ? OR COALESCE(source_keyword,'') LIKE ?)"
        params.extend([like, like, like])
    query += " ORDER BY prompt_id LIMIT ? OFFSET ?"
    params.extend([max(1, min(limit, 200)), max(0, offset)])
    with db_session() as conn:
        rows = [enrich_prompt_row(dict(r)) for r in fetch_all(conn, query, tuple(params))]
        return _dumps({"items": rows, "count": len(rows)})


@mcp.tool()
def prompt_detail(
    prompt_id: str,
    week: str | None = None,
    run_id: str | None = None,
    latest_run: bool = False,
) -> str:
    """Full detail for one prompt (SERP + LLM signals)."""
    with db_session() as conn:
        detail = get_prompt_detail(
            conn,
            prompt_id,
            week=week,
            run_id=run_id,
            latest_run=latest_run,
        )
        if not detail:
            return _err(f"Prompt {prompt_id} not found")
        return _dumps(detail)


@mcp.tool()
def list_candidates(limit: int = 50) -> str:
    """Candidate prompts awaiting promotion."""
    from aeo.clusters import enrich_prompt_row

    with db_session() as conn:
        rows = fetch_all(
            conn,
            "SELECT * FROM prompts WHERE status='candidate' ORDER BY created_at DESC LIMIT ?",
            (max(1, min(limit, 200)),),
        )
        return _dumps([enrich_prompt_row(dict(r)) for r in rows])


# ── Competitors ─────────────────────────────────────────────────────


@mcp.tool()
def list_competitors(cluster: str | None = None, status: str | None = "tracked") -> str:
    """Tracked competitors with citation stats."""
    from aeo.competitors import get_competitors

    with db_session() as conn:
        return _dumps(get_competitors(conn, cluster=cluster, status=status))


@mcp.tool()
def competitor_detail(domain: str, weeks: int = 8) -> str:
    """One competitor: weekly series + prompt mentions."""
    from aeo.competitors import get_competitor_mentions, get_competitor_series

    with db_session() as conn:
        row = fetch_one(conn, "SELECT * FROM competitors WHERE domain = ?", (domain,))
        if not row:
            return _err(f"Competitor {domain} not found")
        return _dumps(
            {
                "competitor": dict(row),
                "series": get_competitor_series(conn, domain, weeks=weeks),
                "mentions": get_competitor_mentions(conn, domain, limit=50),
            }
        )


@mcp.tool()
def competitor_kpis() -> str:
    """Aggregate competitor KPI cards for the latest citation week."""
    from aeo.competitors import get_competitor_kpis

    with db_session() as conn:
        return _dumps(get_competitor_kpis(conn))


@mcp.tool()
def competitor_series(weeks: int = 8, domains: str | None = None) -> str:
    """Multi-domain SoV series (comma-separated domains optional)."""
    from aeo.competitors import get_multi_competitor_series

    domain_list = [d.strip() for d in (domains or "").split(",") if d.strip()] or None
    with db_session() as conn:
        return _dumps(
            get_multi_competitor_series(
                conn,
                weeks=max(2, min(weeks, 24)),
                domains=domain_list,
            )
        )


@mcp.tool()
def competitor_playbook(domain: str | None = None, limit: int = 20) -> str:
    """Gaps where a rival domain wins (+ mentions)."""
    from aeo.competitors import get_rival_playbook

    with db_session() as conn:
        return _dumps(
            get_rival_playbook(conn, domain=domain, limit=max(1, min(limit, 100)))
        )


# ── Opportunities / citations / reports ─────────────────────────────


@mcp.tool()
def list_opportunities(
    status: str | None = None,
    opportunity_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
    latest_run: bool = True,
    source_run_id: str | None = None,
) -> str:
    """Actionable opportunities queue (defaults to latest run)."""
    from aeo.opportunities import list_opportunities as _list

    with db_session() as conn:
        return _dumps(
            _list(
                conn,
                status=status,
                opportunity_type=opportunity_type,
                limit=max(1, min(limit, 200)),
                offset=max(0, offset),
                latest_run=latest_run,
                source_run_id=source_run_id,
            )
        )


@mcp.tool()
def opportunities_summary(
    latest_run: bool = True,
    source_run_id: str | None = None,
) -> str:
    """Counts by opportunity status/type + freshness metadata."""
    from aeo.opportunities import opportunity_summary

    with db_session() as conn:
        return _dumps(
            opportunity_summary(
                conn, latest_run=latest_run, source_run_id=source_run_id
            )
        )


@mcp.tool()
def list_opportunity_quick_wins(week: str | None = None, limit: int = 5) -> str:
    """Weekly quick wins: top low-effort opportunities from the latest run."""
    from aeo.opportunities import build_weekly_quick_wins

    with db_session() as conn:
        return _dumps(
            build_weekly_quick_wins(conn, week=week, limit=max(1, min(limit, 20)))
        )


@mcp.tool()
def list_citations(
    grain: str = "week",
    period: str | None = None,
    engine: str | None = None,
    cluster: str | None = None,
    ownership: str = "all",
    q: str | None = None,
    domain: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> str:
    """Paginated citation rows (URL × prompt × engine)."""
    from aeo.citations import list_citations as _list

    with db_session() as conn:
        try:
            return _dumps(
                _list(
                    conn,
                    grain=grain,
                    period=period,
                    engine=engine,
                    cluster=cluster,
                    ownership=ownership,  # type: ignore[arg-type]
                    q=q,
                    domain=domain,
                    limit=max(1, min(limit, 200)),
                    offset=max(0, offset),
                )
            )
        except ValueError as exc:
            return _err(str(exc))


@mcp.tool()
def citations_summary_tool(
    grain: str = "week",
    period: str | None = None,
) -> str:
    """Citation aggregates for a week or month."""
    from aeo.citations import citations_summary

    with db_session() as conn:
        return _dumps(citations_summary(conn, grain=grain, period=period))


@mcp.tool()
def owned_citations(
    week: str | None = None,
    month: str | None = None,
    limit: int = 50,
) -> str:
    """Citations attributed to owned domains."""
    from aeo.citations import list_owned_citations

    with db_session() as conn:
        return _dumps(
            list_owned_citations(
                conn,
                week=week,
                month=month,
                limit=max(1, min(limit, 200)),
            )
        )


@mcp.tool()
def today_digest() -> str:
    """Daily digest: KPIs, movers, open opportunities."""
    from aeo.reports import build_today_digest

    with db_session() as conn:
        return _dumps(build_today_digest(conn))


@mcp.tool()
def weekly_report(week: str | None = None, cohort: str = "d2_base") -> str:
    """Weekly narrative report (single cohort; default d2_base)."""
    from aeo.reports import build_weekly_report

    with db_session() as conn:
        return _dumps(build_weekly_report(conn, week=week, cohort=cohort))


@mcp.tool()
def executive_report(
    grain: str = "week", period: str | None = None, cohort: str = "d2_base"
) -> str:
    """Executive report with targets and narrative (week or month)."""
    from aeo.reports import build_executive_report

    if grain not in ("week", "month"):
        return _err("grain must be 'week' or 'month'")
    with db_session() as conn:
        return _dumps(
            build_executive_report(conn, grain=grain, period=period, cohort=cohort)
        )


@mcp.tool()
def forecast(periods: int = 12, horizon: int = 4) -> str:
    """Linear forecast for Citation SoV / brand visibility."""
    from aeo.forecast import build_executive_forecast

    with db_session() as conn:
        return _dumps(
            build_executive_forecast(
                conn,
                grain="week",
                periods=max(4, min(periods, 24)),
                horizon=max(1, min(horizon, 12)),
            )
        )


# Catalog for /api/meta/integration (name, description, args)
MCP_TOOL_CATALOG: list[dict[str, Any]] = [
    {"name": "get_health", "description": "Connectivity / feature flags", "args": []},
    {
        "name": "get_kpis",
        "description": "Global KPIs",
        "args": ["week?", "run_id?", "latest_run?", "allow_partial?", "cohort?"],
    },
    {
        "name": "compare_kpis_tool",
        "description": "Compare two runs",
        "args": ["run_a", "run_b", "cohort?"],
    },
    {
        "name": "what_changed",
        "description": "Latest vs previous SERP",
        "args": ["allow_partial?", "cohort?"],
    },
    {"name": "prompt_movers", "description": "Top presence movers", "args": ["allow_partial?", "limit?"]},
    {
        "name": "get_visibility",
        "description": "Prompt visibility matrix",
        "args": ["cluster?", "engine?", "week?", "run_id?", "latest_run?", "allow_partial?"],
    },
    {"name": "list_clusters", "description": "Clusters + classic SoV", "args": []},
    {"name": "get_sov", "description": "AEO SoV series", "args": ["cluster?", "engine?", "weeks?"]},
    {"name": "get_serp_sov", "description": "Classic SERP SoV", "args": ["cluster?", "weeks?"]},
    {"name": "get_aio_overlap", "description": "AIO vs organic overlap", "args": ["cluster?", "week?"]},
    {
        "name": "list_gaps",
        "description": "Visibility gaps",
        "args": ["threshold?", "week?", "run_id?", "latest_run?", "allow_partial?"],
    },
    {
        "name": "gap_prompts",
        "description": "Prompts without signal",
        "args": ["cluster", "engine", "run_id?", "week?", "latest_run?", "allow_partial?"],
    },
    {"name": "list_runs_tool", "description": "Run history", "args": ["limit?", "include_hidden?"]},
    {"name": "get_run_tool", "description": "Run detail", "args": ["run_id"]},
    {"name": "run_coverage", "description": "Run coverage", "args": ["run_id"]},
    {"name": "runs_active", "description": "Active run", "args": []},
    {
        "name": "list_prompts_tool",
        "description": "Prompt catalog",
        "args": ["cluster?", "status?", "type?", "q?", "limit?", "offset?"],
    },
    {
        "name": "prompt_detail",
        "description": "One prompt detail",
        "args": ["prompt_id", "week?", "run_id?", "latest_run?"],
    },
    {"name": "list_candidates", "description": "Candidate prompts", "args": ["limit?"]},
    {"name": "list_competitors", "description": "Competitors list", "args": ["cluster?", "status?"]},
    {"name": "competitor_detail", "description": "Competitor detail", "args": ["domain", "weeks?"]},
    {"name": "competitor_kpis", "description": "Competitor KPIs", "args": []},
    {"name": "competitor_series", "description": "Multi-domain series", "args": ["weeks?", "domains?"]},
    {"name": "competitor_playbook", "description": "Rival playbook", "args": ["domain?", "limit?"]},
    {
        "name": "list_opportunities",
        "description": "Opportunities (latest_run default true)",
        "args": ["status?", "opportunity_type?", "limit?", "offset?", "latest_run?", "source_run_id?"],
    },
    {
        "name": "opportunities_summary",
        "description": "Opportunity counts + freshness",
        "args": ["latest_run?", "source_run_id?"],
    },
    {
        "name": "list_opportunity_quick_wins",
        "description": "Weekly quick wins from latest run",
        "args": ["week?", "limit?"],
    },
    {
        "name": "list_citations",
        "description": "Citation rows",
        "args": ["grain?", "period?", "engine?", "cluster?", "ownership?", "q?", "domain?", "limit?", "offset?"],
    },
    {"name": "citations_summary_tool", "description": "Citation aggregates", "args": ["grain?", "period?"]},
    {"name": "owned_citations", "description": "Owned citations", "args": ["week?", "month?", "limit?"]},
    {"name": "today_digest", "description": "Daily digest", "args": []},
    {"name": "weekly_report", "description": "Weekly report", "args": ["week?", "cohort?"]},
    {
        "name": "executive_report",
        "description": "Executive report",
        "args": ["grain?", "period?", "cohort?"],
    },
    {"name": "forecast", "description": "SoV forecast", "args": ["periods?", "horizon?"]},
]
