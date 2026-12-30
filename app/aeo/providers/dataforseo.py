"""DataForSEO adapter. Live calls stay in dfs_client; this wraps the contract."""

from __future__ import annotations

from aeo.providers.base import NormalizedObservation, ProviderError, ProviderInfo
from aeo.settings import get_settings
from aeo.system_config import get_config_value


class DataForSEOProvider:
    info = ProviderInfo(
        id="dataforseo",
        name="DataForSEO",
        kind="serp_llm",
        paid=True,
        demo=False,
        notes=(
            "Authorized DataForSEO APIs for Google SERP, AI Overviews, and LLM responses. "
            "Each installation uses its own API login and password. Respect DataForSEO terms."
        ),
    )

    def configured(self) -> bool:
        settings = get_settings()
        login = get_config_value("dataforseo_login") or settings.dataforseo_login
        password = get_config_value("dataforseo_password") or settings.dataforseo_password
        return bool(str(login or "").strip() and str(password or "").strip())

    def estimate_cost_usd(self, *, prompts: int, engines: int) -> float:
        settings = get_settings()
        # Conservative upper bound: one SERP + one LLM response per prompt/engine.
        unit = float(settings.serp_unit_cost) + float(settings.llm_response_unit)
        return round(max(0, prompts) * max(1, engines) * unit, 4)

    async def fetch_observation(
        self, *, prompt: str, engine: str, market_id: str
    ) -> NormalizedObservation:
        settings = get_settings()
        if settings.aeo_demo_mode:
            raise ProviderError(
                "Demo mode blocks paid DataForSEO calls",
                retryable=False,
                code="demo_mode",
            )
        if not self.configured():
            raise ProviderError("DataForSEO credentials are not configured", code="not_configured")
        raise ProviderError(
            "Use the existing run pipeline for live DataForSEO ingestion",
            code="use_run_pipeline",
        )
