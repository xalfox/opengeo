"""Import q4_geo cohort prompts from CSV (never via research_generate on d2_base)."""
from __future__ import annotations

import csv
import io
import re
from typing import Any

from aeo.cohort import COHORT_Q4_GEO, estimate_q4_run_cost_usd, normalize_country
from aeo.db import DbConnection, fetch_one, upsert_prompt
from aeo.settings import get_settings

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slug(value: str, *, max_len: int = 40) -> str:
    s = _SLUG_RE.sub("_", (value or "").strip().lower()).strip("_")
    return (s or "prompt")[:max_len]


def _next_prompt_id(conn: DbConnection, family: str, cluster: str) -> str:
    prefix = f"q4_{_slug(family, max_len=12)}_{_slug(cluster, max_len=20)}"
    row = fetch_one(
        conn,
        """
        SELECT prompt_id FROM prompts
        WHERE prompt_id LIKE ?
        ORDER BY prompt_id DESC LIMIT 1
        """,
        (f"{prefix}_%",),
    )
    n = 1
    if row and row.get("prompt_id"):
        tail = str(row["prompt_id"]).rsplit("_", 1)[-1]
        if tail.isdigit():
            n = int(tail) + 1
    return f"{prefix}_{n:03d}"


def import_q4_geo_csv(
    conn: DbConnection,
    csv_text: str,
    *,
    default_type: str = "both",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Parse CSV with columns: prompt, family, cluster, language, country.

    Creates active prompts with cohort=q4_geo. Returns import summary + cost estimate.
    """
    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        raise ValueError("CSV has no header row")
    fields = {f.strip().lower(): f for f in reader.fieldnames if f}
    required = ("prompt", "family", "cluster", "country")
    missing = [c for c in required if c not in fields]
    if missing:
        raise ValueError(f"CSV missing columns: {missing}")

    created: list[dict[str, Any]] = []
    errors: list[str] = []
    for i, raw in enumerate(reader, start=2):
        try:
            text = (raw.get(fields["prompt"]) or "").strip()
            family = (raw.get(fields["family"]) or "").strip()
            cluster = (raw.get(fields["cluster"]) or "").strip()
            country = normalize_country(raw.get(fields["country"]))
            language = ""
            if "language" in fields:
                language = (raw.get(fields["language"]) or "").strip()
            if not text or len(text) < 3:
                raise ValueError("prompt text too short")
            if not cluster:
                raise ValueError("cluster required")
            if not country:
                raise ValueError("country required")
            prompt_id = _next_prompt_id(conn, family or "geo", cluster)
            row = {
                "prompt_id": prompt_id,
                "cluster": cluster,
                "text": text,
                "type": default_type,
                "family": family,
                "language": language or None,
                "country": country,
                "cohort": COHORT_Q4_GEO,
            }
            if not dry_run:
                upsert_prompt(
                    conn,
                    prompt_id=prompt_id,
                    cluster=cluster,
                    text=text,
                    ptype=default_type,
                    status="active",
                    source="q4_geo_csv",
                    cohort=COHORT_Q4_GEO,
                    country=country,
                )
            created.append(row)
        except Exception as exc:
            errors.append(f"row {i}: {exc}")

    n_serp = sum(1 for r in created if r["type"] in ("serp", "both"))
    n_llm = sum(1 for r in created if r["type"] in ("chat", "both"))
    settings = get_settings()
    cost = estimate_q4_run_cost_usd(
        n_serp=n_serp,
        n_llm_prompts=n_llm,
        serp_unit=settings.serp_unit_cost,
        llm_unit=settings.llm_response_unit,
    )
    return {
        "ok": not errors,
        "dry_run": dry_run,
        "created": len(created),
        "errors": errors,
        "prompts": created,
        "cost_estimate": cost,
    }
