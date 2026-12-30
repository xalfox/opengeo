"""Raise non-brand priority prompts to LLM eligibility, with a cost gate."""

from __future__ import annotations

from typing import Any

from aeo.db import DbConnection, execute, fetch_all, fetch_one
from aeo.settings import get_settings

LLM_TARGET = 150


def _market_id(market_id: str | None) -> str:
    from aeo.markets import current_market

    return market_id or current_market()


def _eligible_count(conn: DbConnection, market_id: str | None = None) -> int:
    """Non-brand expansion pool (objetivo 150)."""
    mid = _market_id(market_id)
    row = fetch_one(
        conn,
        """
        SELECT COUNT(*) AS n FROM prompts
        WHERE status = 'active'
          AND type IN ('chat', 'both')
          AND COALESCE(cluster, '') != 'brand'
          AND COALESCE(cohort, 'd2_base') = 'd2_base'
          AND COALESCE(market_id, 'es') = ?
        """,
        (mid,),
    )
    return int((row or {}).get("n") or 0)


def catalog_llm_prompt_count(conn: DbConnection, market_id: str | None = None) -> int:
    """All active d2_base chat|both prompts the weekly runner should measure (incl. brand).

    Alias of the canonical LLM denominator (elegibles). Prefer
    ``llm_denominator_snapshot`` for UI so catalog-vs-eligible stays explicit.
    """
    return eligible_llm_prompt_count(conn, market_id=market_id)


def eligible_llm_prompt_count(conn: DbConnection, market_id: str | None = None) -> int:
    """Prompts the weekly LLM runner should measure (active d2_base chat|both, incl. brand)."""
    mid = _market_id(market_id)
    row = fetch_one(
        conn,
        """
        SELECT COUNT(*) AS n FROM prompts
        WHERE status = 'active'
          AND type IN ('chat', 'both')
          AND COALESCE(cohort, 'd2_base') = 'd2_base'
          AND COALESCE(market_id, 'es') = ?
        """,
        (mid,),
    )
    return int((row or {}).get("n") or 0)


def active_prompt_catalog_count(conn: DbConnection, market_id: str | None = None) -> int:
    """All active d2_base prompts (chat|both|serp) — diagnostic size, not LLM denom."""
    mid = _market_id(market_id)
    row = fetch_one(
        conn,
        """
        SELECT COUNT(*) AS n FROM prompts
        WHERE status = 'active'
          AND COALESCE(cohort, 'd2_base') = 'd2_base'
          AND COALESCE(market_id, 'es') = ?
        """,
        (mid,),
    )
    return int((row or {}).get("n") or 0)


def measured_llm_prompts_for_week(conn: DbConnection, week: str | None = None) -> dict[str, Any]:
    """Distinct prompts with ≥1 llm_response in the canonical weekly run."""
    from aeo.canonical import latest_complete_week
    from aeo.sov import _latest_run_in_week

    period = week or latest_complete_week(conn)
    if not period:
        return {"week": None, "run_id": None, "measured": 0}
    run_id = _latest_run_in_week(conn, period) or period
    row = fetch_one(
        conn,
        """
        SELECT COUNT(DISTINCT prompt_id) AS n
        FROM llm_responses
        WHERE run_id = ?
        """,
        (run_id,),
    )
    return {
        "week": period,
        "run_id": run_id,
        "measured": int((row or {}).get("n") or 0),
    }


def llm_denominator_snapshot(conn: DbConnection, *, week: str | None = None) -> dict[str, Any]:
    """Single source for LLM medidos/elegibles used by Sistema, Visibilidad and Hoy.

    - measured: distinct prompts with ≥1 llm_response in the closed week run
    - eligible: active chat|both (incl. brand) — the runner denominator
    - catalog: all active prompts (incl. serp) — diagnostic only (e.g. 424)
    """
    from aeo.markets import BASE_MARKET_ID, current_market

    mid = current_market()
    if mid != BASE_MARKET_ID:
        measured_row = fetch_one(
            conn,
            """
            SELECT COUNT(DISTINCT prompt_id) AS n
            FROM llm_responses
            WHERE prompt_id IN (
              SELECT prompt_id FROM prompts WHERE COALESCE(market_id, ?) = ?
            )
            """,
            (BASE_MARKET_ID, mid),
        )
        measured = int((measured_row or {}).get("n") or 0)
        eligible = eligible_llm_prompt_count(conn, market_id=mid)
        catalog = active_prompt_catalog_count(conn, market_id=mid)
        return {
            "week": None,
            "run_id": None,
            "measured": measured,
            "eligible": eligible,
            "catalog": catalog,
            "ratio_label": f"{measured}/{eligible}",
            "coverage_ok": bool(eligible and measured >= eligible),
            "note": (
                "Denominador de este mercado = elegibles (chat|both). "
                "No incluye las corridas de España."
            ),
        }

    measured_info = measured_llm_prompts_for_week(conn, week=week)
    eligible = eligible_llm_prompt_count(conn)
    catalog = active_prompt_catalog_count(conn)
    measured = int(measured_info.get("measured") or 0)
    return {
        "week": measured_info.get("week"),
        "run_id": measured_info.get("run_id"),
        "measured": measured,
        "eligible": eligible,
        "catalog": catalog,
        "ratio_label": f"{measured}/{eligible}",
        "coverage_ok": bool(eligible and measured >= eligible),
        "note": (
            "Denominador canónico = elegibles (chat|both). "
            "Catálogo (incl. serp) es diagnóstico y no debe usarse como denominador LLM."
        ),
    }


def preview_llm_expansion(conn: DbConnection, *, target: int = LLM_TARGET) -> dict[str, Any]:
    """Non-brand serp prompts ordered by search volume, until `target` are LLM-eligible."""
    settings = get_settings()
    current = _eligible_count(conn)
    need = max(0, target - current)
    candidates = fetch_all(
        conn,
        """
        SELECT prompt_id, cluster, text, ai_search_volume
        FROM prompts
        WHERE status = 'active'
          AND type = 'serp'
          AND COALESCE(cluster, '') != 'brand'
          AND COALESCE(cohort, 'd2_base') = 'd2_base'
        ORDER BY COALESCE(ai_search_volume, 0) DESC, prompt_id
        LIMIT ?
        """,
        (need,),
    ) if need else []
    engines = 3
    weeks = 4.33
    unit = float(settings.llm_response_unit or 0)
    monthly = round(len(candidates) * engines * weeks * unit, 2)
    budget = float(settings.monthly_budget_usd or 0)
    return {
        "target": target,
        "eligible_now": current,
        "to_add": len(candidates),
        "eligible_after": current + len(candidates),
        "monthly_cost_usd": monthly,
        "monthly_budget_usd": budget,
        "within_budget": monthly <= budget,
        "at_target": current >= target,
        "prompt_ids": [r["prompt_id"] for r in candidates],
        "sample": candidates[:8],
    }


def apply_llm_expansion(conn: DbConnection, *, target: int = LLM_TARGET, confirm: bool = False) -> dict[str, Any]:
    preview = preview_llm_expansion(conn, target=target)
    if not confirm:
        return {"status": "preview", **preview}
    if not preview["within_budget"]:
        raise ValueError(
            f"Coste mensual estimado ${preview['monthly_cost_usd']:.2f} "
            f"supera MONTHLY_BUDGET_USD ({preview['monthly_budget_usd']:.2f})"
        )
    ids = preview["prompt_ids"]
    if not ids:
        return {"status": "noop", **preview}
    placeholders = ",".join("?" * len(ids))
    execute(
        conn,
        f"UPDATE prompts SET type = 'both' WHERE prompt_id IN ({placeholders}) AND type = 'serp'",
        tuple(ids),
    )
    preview["eligible_now"] = _eligible_count(conn)
    return {"status": "applied", **preview}
