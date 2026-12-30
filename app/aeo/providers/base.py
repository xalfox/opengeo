"""Common contract for measurement providers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class ProviderError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False, code: str = "provider_error"):
        super().__init__(message)
        self.retryable = retryable
        self.code = code


@dataclass(frozen=True)
class ProviderInfo:
    id: str
    name: str
    kind: str
    paid: bool
    demo: bool
    notes: str = ""


@dataclass
class NormalizedObservation:
    """One observed measurement. Estimates must set observed=False."""

    prompt_id: str
    engine: str
    market_id: str
    observed: bool
    mentioned: bool | None = None
    cited: bool | None = None
    sources: list[dict[str, Any]] = field(default_factory=list)
    raw_excerpt: str | None = None
    cost_usd: float = 0.0
    demo: bool = False


class MeasurementProvider(Protocol):
    info: ProviderInfo

    def configured(self) -> bool: ...

    def estimate_cost_usd(self, *, prompts: int, engines: int) -> float: ...

    async def fetch_observation(
        self, *, prompt: str, engine: str, market_id: str
    ) -> NormalizedObservation: ...
