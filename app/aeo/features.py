"""Product feature registry.

Same ids drive API exposure, nav and cron. Core features stay on.
Optional features start disabled in the public fork.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

Kind = Literal["core", "optional"]


@dataclass(frozen=True)
class Feature:
    id: str
    kind: Kind
    ui_path: str | None
    backend_modules: tuple[str, ...]
    config_keys: tuple[str, ...]
    tests: tuple[str, ...]
    cron_modules: tuple[str, ...] = ()


FEATURES: tuple[Feature, ...] = (
    Feature(
        id="auth",
        kind="core",
        ui_path=None,
        backend_modules=("auth_users", "asgi_auth"),
        config_keys=("auth_allowed_domains", "auth_session_days"),
        tests=("test_auth_users.py", "test_api_auth.py", "test_route_auth_walk.py"),
    ),
    Feature(
        id="markets",
        kind="core",
        ui_path="/settings",
        backend_modules=("markets",),
        config_keys=(),
        tests=("test_markets.py",),
    ),
    Feature(
        id="prompts",
        kind="core",
        ui_path="/prompts",
        backend_modules=("prompts", "prompts_ops", "clusters", "research"),
        config_keys=(),
        tests=("test_prompts_edit.py", "test_research.py", "test_cluster_consolidate.py"),
    ),
    Feature(
        id="runs",
        kind="core",
        ui_path="/runs",
        backend_modules=("run", "run_controller", "dfs_client", "batch_serp"),
        config_keys=(
            "weekly_budget_eur",
            "daily_budget_eur",
            "monthly_budget_usd",
            "serp_method",
            "run_cron_weekly",
            "run_cron_monthly_primary",
            "run_cron_monthly_fallback",
        ),
        tests=("test_runs.py", "test_run_lifecycle.py", "test_core.py"),
        cron_modules=("run",),
    ),
    Feature(
        id="visibility",
        kind="core",
        ui_path="/visibility",
        backend_modules=("presentation", "sov", "canonical"),
        config_keys=(),
        tests=("test_presentation.py", "test_sov_scope.py", "test_canonical_series.py"),
    ),
    Feature(
        id="competitors",
        kind="core",
        ui_path="/competitors",
        backend_modules=("competitors", "rival_gap", "domain_roles"),
        config_keys=("gap_excluded_domains",),
        tests=("test_competitors.py", "test_rival_gap.py"),
    ),
    Feature(
        id="citations",
        kind="core",
        ui_path="/citations",
        backend_modules=("citations", "source_types"),
        config_keys=(),
        tests=("test_citations.py",),
    ),
    Feature(
        id="live",
        kind="core",
        ui_path="/live",
        backend_modules=("live_test", "live_recommendations"),
        config_keys=(),
        tests=("test_live_test.py", "test_live_recommendations.py"),
    ),
    Feature(
        id="settings",
        kind="core",
        ui_path="/settings",
        backend_modules=("system_config", "admin", "settings"),
        config_keys=(),
        tests=("test_settings_overrides.py", "test_admin.py"),
    ),
    Feature(
        id="today",
        kind="core",
        ui_path="/today",
        backend_modules=("opportunity_engine",),
        config_keys=(),
        tests=(),
    ),
    Feature(
        id="opportunities",
        kind="core",
        ui_path="/opportunities",
        backend_modules=("opportunity_engine",),
        config_keys=("opportunity_owner_defaults",),
        tests=(),
    ),
    Feature(
        id="executive",
        kind="core",
        ui_path="/executive",
        backend_modules=("reports",),
        config_keys=("run_cron_weekly_report",),
        tests=(),
        cron_modules=("weekly_report",),
    ),
    Feature(
        id="topics",
        kind="core",
        ui_path="/topics",
        backend_modules=("sov", "clusters"),
        config_keys=(),
        tests=(),
    ),
    Feature(
        id="detail",
        kind="core",
        ui_path="/detail",
        backend_modules=("sov",),
        config_keys=(),
        tests=(),
    ),
    Feature(
        id="share",
        kind="core",
        ui_path="/share",
        backend_modules=("share_links",),
        config_keys=(),
        tests=(),
    ),
    Feature(
        id="brand_index",
        kind="optional",
        ui_path="/brand-citations",
        backend_modules=("brand_citations",),
        config_keys=("brand_citations_max_rows",),
        tests=("test_brand_citations.py",),
        cron_modules=("brand_citations",),
    ),
)

_BY_ID = {f.id: f for f in FEATURES}


def get_feature(feature_id: str) -> Feature | None:
    return _BY_ID.get(feature_id)


def _env_flag(name: str) -> bool | None:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return None
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return None


def is_enabled(feature_id: str) -> bool:
    feature = _BY_ID.get(feature_id)
    if feature is None:
        return False
    if feature.kind == "core":
        return True
    # Optional: off unless explicitly enabled. Brand index also needs a domain.
    override = _env_flag(f"FEATURE_{feature_id.upper()}")
    if feature_id == "brand_index":
        if override is False:
            return False
        if override is True:
            return True
        # Default off for public fork.
        return False
    return bool(override)


def enabled_features() -> list[Feature]:
    return [f for f in FEATURES if is_enabled(f.id)]


def enabled_feature_ids() -> list[str]:
    return [f.id for f in enabled_features()]


def cron_module_allowed(module: str) -> bool:
    """True if any enabled feature owns this cron module, or no feature claims it."""
    claimed = False
    for feature in FEATURES:
        if module in feature.cron_modules:
            claimed = True
            if is_enabled(feature.id):
                return True
    return not claimed
