"""Deterministic mock provider for development, tests, and demo mode.

All observations are synthetic and marked demo=True / observed=False so they
cannot be confused with live measurements.
"""

from __future__ import annotations

import hashlib

from aeo.providers.base import NormalizedObservation, ProviderInfo


class MockProvider:
    info = ProviderInfo(
        id="mock",
        name="Mock provider",
        kind="synthetic",
        paid=False,
        demo=True,
        notes="Synthetic observations for demo and tests. Not live measurements.",
    )

    def configured(self) -> bool:
        return True

    def estimate_cost_usd(self, *, prompts: int, engines: int) -> float:
        return 0.0

    async def fetch_observation(
        self, *, prompt: str, engine: str, market_id: str
    ) -> NormalizedObservation:
        digest = hashlib.sha256(f"{prompt}|{engine}|{market_id}".encode()).hexdigest()
        mentioned = int(digest[:2], 16) % 3 != 0
        cited = mentioned and int(digest[2:4], 16) % 2 == 0
        sources = []
        if cited:
            sources.append(
                {
                    "url": "https://docs.northwind.example/opengeo-demo",
                    "domain": "docs.northwind.example",
                    "title": "Northwind Analytics demo source",
                }
            )
        return NormalizedObservation(
            prompt_id=digest[:12],
            engine=engine,
            market_id=market_id,
            observed=False,
            mentioned=mentioned,
            cited=cited,
            sources=sources,
            raw_excerpt=f"[demo] Synthetic {engine} answer for: {prompt[:80]}",
            cost_usd=0.0,
            demo=True,
        )
