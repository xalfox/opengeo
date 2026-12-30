"""Canonical metric definitions. Observed values come from stored runs.

Estimates (forecasts, opportunity scores) are labeled separately and must
never be presented as measurements.
"""

from __future__ import annotations

from typing import Any

METRIC_DEFINITIONS: list[dict[str, Any]] = [
    {
        "id": "brand_visibility",
        "name": "Brand visibility",
        "kind": "observed",
        "formula": "Share of tracked prompts where the brand is mentioned or cited in the latest comparable run.",
        "notes": "Uses stored SERP/AIO and LLM rows. Partial runs are flagged in data_health.",
    },
    {
        "id": "share_of_voice",
        "name": "Share of voice",
        "kind": "observed",
        "formula": "Brand mentions / (brand mentions + tracked competitor mentions) on the same prompt set.",
        "notes": "Computed from the latest comparable run, not from a live scrape at page load.",
    },
    {
        "id": "citation_share",
        "name": "Citation share",
        "kind": "observed",
        "formula": "Citations of the owned domain / all extracted citations in the selected universe.",
        "notes": "A citation is a source URL attributed to an answer. Mentions without a URL are not citations.",
    },
    {
        "id": "aio_presence",
        "name": "AI Overview presence",
        "kind": "observed",
        "formula": "Prompts whose stored SERP snapshot includes an AI Overview block.",
        "notes": "Availability of the overview is distinct from brand presence inside it.",
    },
    {
        "id": "sentiment",
        "name": "Sentiment",
        "kind": "observed",
        "formula": "Classifier label on stored answer text (positive / neutral / negative / mixed).",
        "notes": "Depends on the configured classifier. Treat as a directional signal, not a survey.",
    },
    {
        "id": "query_cost",
        "name": "Query cost",
        "kind": "observed",
        "formula": "Sum of provider-billed or unit-estimated costs recorded on each run.",
        "notes": "Budgets gate new paid calls. Demo mode records zero cost.",
    },
    {
        "id": "forecast",
        "name": "Forecast",
        "kind": "estimated",
        "formula": "Projection from historical observed series using the configured decay and window.",
        "notes": "Not a measurement. Always shown as an estimate.",
    },
    {
        "id": "opportunity_score",
        "name": "Opportunity score",
        "kind": "estimated",
        "formula": "Heuristic combining gap size, prompt weight, and competitor presence.",
        "notes": "Used for prioritization. Not a ranking guarantee.",
    },
]
