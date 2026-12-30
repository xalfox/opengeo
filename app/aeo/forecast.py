"""VP targets and simple linear forecast for executive KPIs."""

from __future__ import annotations

from typing import Any

from aeo.db import DbConnection
from aeo.sov import get_own_kpi_spark_series


# Seed values — review before treating as production targets. Do not invent new targets.
DEFAULT_VP_TARGETS: dict[str, Any] = {
    "vp_sov_target": 0.12,  # citation SoV north-star (fraction, same denom as KPIs)
    "vp_sov_extra_mile": 0.18,
    "vp_window_weeks": 8,
    "vp_brand_visibility_target": 0.25,
}
TARGETS_REVIEW_STATUS = "PENDIENTE DE REVISIÓN"


def get_vp_targets() -> dict[str, Any]:
    from aeo.system_config import get_config_value

    out = dict(DEFAULT_VP_TARGETS)
    for key in DEFAULT_VP_TARGETS:
        raw = get_config_value(key)
        if raw is None or str(raw).strip() == "":
            continue
        try:
            if key == "vp_window_weeks":
                out[key] = int(raw)
            else:
                out[key] = float(raw)
        except (TypeError, ValueError):
            continue
    return out


def _linear_forecast(values: list[float], *, horizon: int = 4) -> list[float]:
    """Naive slope extrapolation from last points (oldest→newest input)."""
    clean = [float(v) for v in values if isinstance(v, (int, float))]
    if len(clean) < 2:
        last = clean[-1] if clean else 0.0
        return [last] * horizon
    # Use last up to 8 points for slope
    window = clean[-8:]
    n = len(window)
    x_mean = (n - 1) / 2.0
    y_mean = sum(window) / n
    num = sum((i - x_mean) * (y - y_mean) for i, y in enumerate(window))
    den = sum((i - x_mean) ** 2 for i in range(n)) or 1.0
    slope = num / den
    last = window[-1]
    return [max(0.0, min(1.0, last + slope * (i + 1))) for i in range(horizon)]


def build_executive_forecast(
    conn: DbConnection,
    *,
    grain: str = "week",
    periods: int | None = None,
    horizon: int = 4,
    cohort: str | None = None,
    period: str | None = None,
) -> dict[str, Any]:
    from aeo.cohort import DEFAULT_COHORT, normalize_cohort

    cohort_key = normalize_cohort(cohort if cohort is not None else DEFAULT_COHORT)
    targets = get_vp_targets()
    window = int(periods or targets.get("vp_window_weeks") or 8)
    sparks = get_own_kpi_spark_series(
        conn, grain=grain, periods=window, cohort=cohort_key
    )

    citation = list(sparks.get("share_of_voice") or sparks.get("citation_share_of_voice") or [])
    brand = list(sparks.get("brand_visibility_rate") or [])
    # Canonical actual = same metric as KPIs / Visibilidad (canon 5d5cfa4), not a
    # divergent spark denominator.
    from aeo.sov import get_global_kpis

    if grain == "week":
        # Weekly actual stays on the latest closed week. Callers pass period
        # only for the monthly card; leaving week=None keeps vp_window_weeks.
        kpis = get_global_kpis(conn, week=None, cohort=cohort_key)
    else:
        month_key = (period or "").strip() or None
        if not month_key:
            from aeo.canonical import resolve_display_period

            resolved = resolve_display_period(
                conn, grain="month", period=None, prefer_complete=True
            )
            month_key = str(resolved.get("period") or "") or None
        kpis = (
            get_global_kpis(conn, month=month_key, cohort=cohort_key)
            if month_key
            else {"totals": {}}
        )
    totals = (kpis or {}).get("totals") or {}
    actual_sov = (
        float(totals["share_of_voice"])
        if isinstance(totals.get("share_of_voice"), (int, float))
        else (float(citation[-1]) if citation else None)
    )
    actual_brand = (
        float(totals["brand_visibility_rate"])
        if isinstance(totals.get("brand_visibility_rate"), (int, float))
        else (float(brand[-1]) if brand else None)
    )
    if citation:
        citation = citation[:-1] + [actual_sov if actual_sov is not None else citation[-1]]
    if brand:
        brand = brand[:-1] + [
            actual_brand if actual_brand is not None else brand[-1]
        ]

    forecast_sov = _linear_forecast(citation, horizon=horizon)
    forecast_brand = _linear_forecast(brand, horizon=horizon)

    target = float(targets["vp_sov_target"])
    extra = float(targets["vp_sov_extra_mile"])
    brand_target = float(targets["vp_brand_visibility_target"])

    def _gap(actual: float | None, tgt: float) -> float | None:
        if actual is None:
            return None
        return round(tgt - actual, 4)

    return {
        "grain": grain,
        "cohort": cohort_key,
        "window": window,
        "horizon": horizon,
        "targets": {
            "citation_sov": target,
            "citation_sov_extra_mile": extra,
            "brand_visibility": brand_target,
            "window_weeks": window,
            "review_status": TARGETS_REVIEW_STATUS,
        },
        "actual": {
            "citation_sov": actual_sov,
            "brand_visibility": actual_brand,
        },
        "gap_to_target": {
            "citation_sov": _gap(actual_sov, target),
            "brand_visibility": _gap(actual_brand, brand_target),
        },
        "forecast": {
            "citation_sov": [round(v, 4) for v in forecast_sov],
            "brand_visibility": [round(v, 4) for v in forecast_brand],
        },
        "history": {
            "citation_sov": [round(float(v), 4) for v in citation],
            "brand_visibility": [round(float(v), 4) for v in brand],
        },
    }
