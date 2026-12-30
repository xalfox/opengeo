"""Provider registry. New adapters register here without changing the core."""

from __future__ import annotations

from aeo.providers.base import MeasurementProvider, ProviderInfo
from aeo.providers.dataforseo import DataForSEOProvider
from aeo.providers.mock import MockProvider
from aeo.settings import get_settings

_PROVIDERS: dict[str, MeasurementProvider] = {
    "dataforseo": DataForSEOProvider(),
    "mock": MockProvider(),
}


def list_providers() -> list[ProviderInfo]:
    return [provider.info for provider in _PROVIDERS.values()]


def get_provider(provider_id: str | None = None) -> MeasurementProvider:
    settings = get_settings()
    if provider_id:
        key = provider_id.strip().lower()
        if key not in _PROVIDERS:
            raise KeyError(f"Unknown provider: {key}")
        return _PROVIDERS[key]
    if settings.aeo_demo_mode:
        return _PROVIDERS["mock"]
    return _PROVIDERS["dataforseo"]
