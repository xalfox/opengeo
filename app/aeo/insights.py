"""Per-run KPI insights: conclusions + actionables persisted after each SERP-capable run."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from aeo.db import DbConnection, execute, fetch_all, fetch_one, utc_now
from aeo.sql_dialect import json_db_value, parse_json_field

logger = logging.getLogger(__name__)

# Shared with WhatChangedBlock / executive narrative labels.
METRIC_LABELS: dict[str, str] = {
    "brand_visibility_rate": "Visibilidad de marca",
    "mention_share_of_voice": "Cuota de voz (menciones)",
    "share_of_voice": "AEO citation SoV",
    "citation_share_of_voice": "AEO citation SoV",
    "aio_present_rate": "AIO availability",
    "serp_citation_rate": "Brand citation in AIO",
    "llm_mention_rate": "LLM mentions",
    "llm_citation_rate": "LLM citations",
    "classic_sov": "Classic SERP SoV",
    "gap_vs_rival_pp": "Gap vs rival",
}

INSIGHT_METRIC_KEYS: tuple[str, ...] = (
    "brand_visibility_rate",
    "mention_share_of_voice",
    "share_of_voice",
    "serp_citation_rate",
    "classic_sov",
    "llm_mention_rate",
    "gap_vs_rival_pp",
)

# Show insight when |delta| >= 0.5 pp
INSIGHT_DELTA_THRESHOLD = 0.005
# Stricter bar for recovery-style actionables (1.0 pp)
ACTION_DELTA_THRESHOLD = 0.01
COVERAGE_RETRY_THRESHOLD = 0.85
TOP_INSIGHTS = 5
TOP_MOVERS_IN_CONCLUSION = 3
GAP_THRESHOLD = 0.3


def ensure_run_insights_table(conn: DbConnection) -> None:
    from aeo.db import is_postgres

    if is_postgres():
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS run_insights (
              insight_id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL,
              previous_run_id TEXT,
              metric_key TEXT NOT NULL,
              delta REAL,
              direction TEXT,
              conclusion TEXT NOT NULL,
              actionables_json JSONB NOT NULL DEFAULT '[]'::jsonb,
              rank INTEGER NOT NULL DEFAULT 0,
              confidence TEXT,
              created_at TEXT,
              UNIQUE (run_id, metric_key)
            )
            """,
        )
    else:
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS run_insights (
              insight_id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL,
              previous_run_id TEXT,
              metric_key TEXT NOT NULL,
              delta REAL,
              direction TEXT,
              conclusion TEXT NOT NULL,
              actionables_json TEXT NOT NULL DEFAULT '[]',
              rank INTEGER NOT NULL DEFAULT 0,
              confidence TEXT,
              created_at TEXT,
              UNIQUE (run_id, metric_key)
            )
            """,
        )
    execute(conn, "CREATE INDEX IF NOT EXISTS idx_run_insights_run ON run_insights(run_id, rank)")


def replace_run_insights(
    conn: DbConnection,
    run_id: str,
    items: list[dict[str, Any]],
    *,
    previous_run_id: str | None = None,
    confidence: str | None = None,
) -> list[dict[str, Any]]:
    ensure_run_insights_table(conn)
    execute(conn, "DELETE FROM run_insights WHERE run_id = ?", (run_id,))
    now = utc_now()
    stored: list[dict[str, Any]] = []
    for item in items:
        insight_id = item.get("insight_id") or f"ins-{uuid.uuid4().hex[:12]}"
        actionables = list(item.get("actionables") or [])
        row = {
            "insight_id": insight_id,
            "run_id": run_id,
            "previous_run_id": previous_run_id or item.get("previous_run_id"),
            "metric_key": item["metric_key"],
            "delta": item.get("delta"),
            "direction": item.get("direction") or _direction(item.get("delta")),
            "conclusion": item["conclusion"],
            "actionables": actionables,
            "rank": int(item.get("rank") or 0),
            "confidence": confidence or item.get("confidence"),
            "created_at": now,
        }
        execute(
            conn,
            """
            INSERT INTO run_insights (
              insight_id, run_id, previous_run_id, metric_key, delta, direction,
              conclusion, actionables_json, rank, confidence, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["insight_id"],
                row["run_id"],
                row["previous_run_id"],
                row["metric_key"],
                row["delta"],
                row["direction"],
                row["conclusion"],
                json_db_value(actionables),
                row["rank"],
                row["confidence"],
                row["created_at"],
            ),
        )
        stored.append(row)
    return stored


def get_run_insights(conn: DbConnection, run_id: str) -> list[dict[str, Any]]:
    ensure_run_insights_table(conn)
    rows = fetch_all(
        conn,
        """
        SELECT insight_id, run_id, previous_run_id, metric_key, delta, direction,
               conclusion, actionables_json, rank, confidence, created_at
        FROM run_insights
        WHERE run_id = ?
        ORDER BY rank ASC, ABS(COALESCE(delta, 0)) DESC
        """,
        (run_id,),
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        actionables = parse_json_field(row.get("actionables_json"))
        if not isinstance(actionables, list):
            actionables = []
        out.append(
            {
                "insight_id": row["insight_id"],
                "run_id": row["run_id"],
                "previous_run_id": row.get("previous_run_id"),
                "metric_key": row["metric_key"],
                "delta": row.get("delta"),
                "direction": row.get("direction"),
                "conclusion": row.get("conclusion") or "",
                "actionables": actionables,
                "rank": int(row.get("rank") or 0),
                "confidence": row.get("confidence"),
                "created_at": row.get("created_at"),
            }
        )
    return out


def generate_and_store_run_insights(
    conn: DbConnection,
    run_id: str,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Build conclusions/actionables for a SERP-capable run, persist, seed opportunities.

    Idempotent: replaces existing insights for ``run_id``. Returns payload with insights list.
    """
    from aeo.db import get_run
    from aeo.opportunities import seed_from_insight_actionables
    from aeo.sov import compare_kpis, get_gaps, get_run_coverage, previous_ok_run_id

    ensure_run_insights_table(conn)
    row = get_run(conn, run_id)
    if not row:
        return {"available": False, "run_id": run_id, "insights": [], "reason": "run_not_found"}

    mode = str(row.get("mode") or "")
    status = str(row.get("status") or "")
    if mode not in ("serp", "all") and not force:
        return {"available": False, "run_id": run_id, "insights": [], "reason": "not_serp_capable"}
    if status not in ("ok", "partial") and not force:
        return {"available": False, "run_id": run_id, "insights": [], "reason": f"status_{status}"}

    prev = previous_ok_run_id(conn, before_run_id=run_id, serp=True)
    if not prev:
        replace_run_insights(conn, run_id, [], previous_run_id=None, confidence=None)
        return {
            "available": False,
            "run_id": run_id,
            "previous_run_id": None,
            "insights": [],
            "reason": "no_previous_run",
        }

    cmp = compare_kpis(conn, prev, run_id)
    confidence = cmp.get("confidence")
    deltas = cmp.get("deltas") or {}
    if confidence == "incomparable":
        replace_run_insights(conn, run_id, [], previous_run_id=prev, confidence=confidence)
        return {
            "available": False,
            "run_id": run_id,
            "previous_run_id": prev,
            "confidence": confidence,
            "insights": [],
            "reason": "incomparable",
        }

    movers = _movers_for_run_pair(conn, current_run_id=run_id, previous_run_id=prev, limit=5)
    gaps = get_gaps(conn, run_id=run_id, threshold=GAP_THRESHOLD)
    coverage = get_run_coverage(conn, run_id)

    candidates: list[dict[str, Any]] = []
    for key in INSIGHT_METRIC_KEYS:
        delta = deltas.get(key)
        if not isinstance(delta, (int, float)):
            continue
        if abs(float(delta)) < INSIGHT_DELTA_THRESHOLD:
            continue
        built = _build_insight_for_metric(
            metric_key=key,
            delta=float(delta),
            previous_run_id=prev,
            current_run_id=run_id,
            confidence=str(confidence or ""),
            movers=movers,
            gaps=gaps,
            coverage=coverage,
        )
        candidates.append(built)

    candidates.sort(key=lambda x: abs(float(x.get("delta") or 0)), reverse=True)
    top = candidates[:TOP_INSIGHTS]
    for i, item in enumerate(top):
        item["rank"] = i
    fill_gap_prompt_ids(conn, run_id, top)

    # Seed opportunities from actionables that carry prompt_id+engine; write ids back.
    all_actionables: list[dict[str, Any]] = []
    for item in top:
        for a in item.get("actionables") or []:
            if isinstance(a, dict):
                all_actionables.append(a)
    seeded = seed_from_insight_actionables(conn, all_actionables, source_run_id=run_id)
    opp_by_key = {
        (str(o["prompt_id"]), str(o["engine"])): str(o["opportunity_id"]) for o in seeded
    }
    # Also map existing open opps referenced during seed
    for item in top:
        for a in item.get("actionables") or []:
            if not isinstance(a, dict):
                continue
            pid, eng = a.get("prompt_id"), a.get("engine")
            if pid and eng and (str(pid), str(eng)) in opp_by_key:
                a["opportunity_id"] = opp_by_key[(str(pid), str(eng))]

    stored = replace_run_insights(
        conn,
        run_id,
        top,
        previous_run_id=prev,
        confidence=str(confidence) if confidence else None,
    )
    return {
        "available": bool(stored),
        "run_id": run_id,
        "previous_run_id": prev,
        "confidence": confidence,
        "insights": stored,
        "opportunities_seeded": len(seeded),
    }


def ensure_insights_for_run(conn: DbConnection, run_id: str) -> list[dict[str, Any]]:
    """Return stored insights; lazy-generate once if missing."""
    existing = get_run_insights(conn, run_id)
    if existing:
        return existing
    result = generate_and_store_run_insights(conn, run_id)
    return list(result.get("insights") or [])


def _direction(delta: Any) -> str:
    if not isinstance(delta, (int, float)):
        return "flat"
    if delta > 0:
        return "up"
    if delta < 0:
        return "down"
    return "flat"


def _pp(delta: float) -> str:
    v = delta * 100
    sign = "+" if v > 0 else ""
    return f"{sign}{v:.1f} pp"


def _short_text(text: str | None, prompt_id: str, *, max_len: int = 48) -> str:
    t = (text or "").strip() or prompt_id
    if len(t) > max_len:
        return t[: max_len - 1] + "…"
    return t


def _movers_for_run_pair(
    conn: DbConnection,
    *,
    current_run_id: str,
    previous_run_id: str,
    limit: int = 5,
) -> dict[str, Any]:
    from aeo.sov import _prompt_presence_map_for_run

    cur_map = _prompt_presence_map_for_run(
        conn, serp_run_id=current_run_id, llm_run_id=current_run_id
    )
    prev_map = _prompt_presence_map_for_run(
        conn, serp_run_id=previous_run_id, llm_run_id=previous_run_id
    )
    shared = sorted(set(cur_map) & set(prev_map))
    if not shared:
        return {"available": False, "gains": [], "drops": []}

    texts = {
        str(r["prompt_id"]): r.get("text") or ""
        for r in fetch_all(
            conn,
            f"""
            SELECT prompt_id, text FROM prompts
            WHERE prompt_id IN ({",".join("?" * len(shared))})
            """,
            tuple(shared),
        )
    }
    movers: list[dict[str, Any]] = []
    for prompt_id in shared:
        cur = float(cur_map[prompt_id].get("presence_rate") or 0)
        prev = float(prev_map[prompt_id].get("presence_rate") or 0)
        delta = cur - prev
        movers.append(
            {
                "prompt_id": prompt_id,
                "text": texts.get(prompt_id, ""),
                "presence_rate": cur,
                "previous_presence_rate": prev,
                "delta": delta,
            }
        )
    gains = sorted([m for m in movers if m["delta"] > 0], key=lambda m: m["delta"], reverse=True)[
        : max(1, limit)
    ]
    drops = sorted([m for m in movers if m["delta"] < 0], key=lambda m: m["delta"])[
        : max(1, limit)
    ]
    return {"available": True, "gains": gains, "drops": drops}


def _sample_prompt_for_gap(
    conn: DbConnection, *, run_id: str, cluster: str, engine: str
) -> str | None:
    if engine == "google_aio":
        row = fetch_one(
            conn,
            """
            SELECT s.prompt_id
            FROM serp_aio s
            JOIN prompts p ON p.prompt_id = s.prompt_id
            WHERE s.run_id = ? AND p.cluster = ? AND COALESCE(s.brand_cited, 0) = 0
            ORDER BY s.prompt_id
            LIMIT 1
            """,
            (run_id, cluster),
        )
    else:
        row = fetch_one(
            conn,
            """
            SELECT r.prompt_id
            FROM llm_responses r
            JOIN prompts p ON p.prompt_id = r.prompt_id
            WHERE r.run_id = ? AND p.cluster = ? AND r.engine = ?
              AND COALESCE(r.brand_cited, 0) = 0 AND COALESCE(r.brand_mentioned, 0) = 0
            ORDER BY r.prompt_id
            LIMIT 1
            """,
            (run_id, cluster, engine),
        )
    if row and row.get("prompt_id"):
        return str(row["prompt_id"])
    return None


def _build_insight_for_metric(
    *,
    metric_key: str,
    delta: float,
    previous_run_id: str,
    current_run_id: str,
    confidence: str,
    movers: dict[str, Any],
    gaps: list[dict[str, Any]],
    coverage: dict[str, Any],
) -> dict[str, Any]:
    label = METRIC_LABELS.get(metric_key, metric_key.replace("_", " "))
    direction = _direction(delta)
    verb = "subió" if direction == "up" else "bajó" if direction == "down" else "sin cambio"
    parts = [
        f"{label} {verb} {_pp(delta)} LFL vs {previous_run_id} (confianza {confidence or '—'})."
    ]

    drops = list(movers.get("drops") or [])
    gains = list(movers.get("gains") or [])
    relevant_movers = drops if direction == "down" else gains if direction == "up" else drops[:1]
    if relevant_movers:
        snippets = []
        for m in relevant_movers[:TOP_MOVERS_IN_CONCLUSION]:
            snippets.append(
                f"{_short_text(m.get('text'), str(m.get('prompt_id') or ''))} ({_pp(float(m.get('delta') or 0))})"
            )
        kind = "caídas" if direction == "down" else "subidas"
        parts.append(f"Prompts con mayores {kind}: " + "; ".join(snippets) + ".")

    if gaps and direction == "down":
        g0 = gaps[0]
        parts.append(
            f"Gap destacado: cluster {g0.get('cluster')} / {g0.get('engine')} "
            f"al {float(g0.get('presence_rate') or 0) * 100:.0f}% presencia."
        )

    serp_cov = (coverage or {}).get("serp_coverage") or {}
    cov_rate = float(serp_cov.get("rate") or 1.0)
    missing_n = int((coverage or {}).get("missing_count") or 0)
    if missing_n > 0 and cov_rate < COVERAGE_RETRY_THRESHOLD:
        parts.append(
            f"Cobertura SERP {cov_rate * 100:.0f}% con {missing_n} prompts faltantes."
        )

    actionables = _actionables_for_metric(
        metric_key=metric_key,
        delta=delta,
        direction=direction,
        label=label,
        current_run_id=current_run_id,
        movers=movers,
        gaps=gaps,
        coverage=coverage,
    )

    return {
        "insight_id": f"ins-{uuid.uuid4().hex[:12]}",
        "metric_key": metric_key,
        "delta": delta,
        "direction": direction,
        "conclusion": " ".join(parts),
        "actionables": actionables,
        "previous_run_id": previous_run_id,
        "confidence": confidence,
    }


def _actionables_for_metric(
    *,
    metric_key: str,
    delta: float,
    direction: str,
    label: str,
    current_run_id: str,
    movers: dict[str, Any],
    gaps: list[dict[str, Any]],
    coverage: dict[str, Any],
) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []

    if direction == "down" and abs(delta) >= ACTION_DELTA_THRESHOLD:
        actions.append(
            {
                "id": f"act-{uuid.uuid4().hex[:8]}",
                "title": f"Recuperar {label}",
                "detail": f"Caída de {_pp(delta)}; prioriza evidencia en Detalle y contenido citable.",
                "href": "/detail",
            }
        )

    serp_cov = (coverage or {}).get("serp_coverage") or {}
    cov_rate = float(serp_cov.get("rate") or 1.0)
    missing_n = int((coverage or {}).get("missing_count") or 0)
    if missing_n > 0 and cov_rate < COVERAGE_RETRY_THRESHOLD:
        actions.append(
            {
                "id": f"act-{uuid.uuid4().hex[:8]}",
                "title": "Reintentar faltantes en Ejecuciones",
                "detail": (
                    f"Cobertura {cov_rate * 100:.0f}% — {missing_n} prompts sin dato "
                    f"en {current_run_id}."
                ),
                "href": "/runs",
            }
        )

    drops = list(movers.get("drops") or [])
    if direction == "down":
        for m in drops[:2]:
            pid = m.get("prompt_id")
            if not pid:
                continue
            engine = "google_aio" if metric_key in (
                "brand_visibility_rate",
                "serp_citation_rate",
                "share_of_voice",
                "classic_sov",
                "gap_vs_rival_pp",
                "mention_share_of_voice",
            ) else "chatgpt"
            actions.append(
                {
                    "id": f"act-{uuid.uuid4().hex[:8]}",
                    "title": f"Revisar caída en {_short_text(m.get('text'), str(pid))}",
                    "detail": f"Presencia {_pp(float(m.get('delta') or 0))} en este run.",
                    "prompt_id": str(pid),
                    "engine": engine,
                    "href": "/detail",
                }
            )

    if direction == "down" and gaps:
        g = gaps[0]
        cluster = g.get("cluster")
        engine = g.get("engine") or "google_aio"
        pid = g.get("example_prompt_id") or g.get("prompt_id")
        actions.append(
            {
                "id": f"act-{uuid.uuid4().hex[:8]}",
                "title": f"Priorizar gap {cluster} / {engine}",
                "detail": (
                    f"Presencia {float(g.get('presence_rate') or 0) * 100:.0f}% "
                    f"(umbral {GAP_THRESHOLD * 100:.0f}%)."
                    + (
                        f" Rival top: {g.get('top_competitor')}."
                        if g.get("top_competitor")
                        else ""
                    )
                ),
                "prompt_id": str(pid) if pid else None,
                "engine": str(engine),
                "cluster": cluster,
                "href": "/visibility",
                "rival_domain": g.get("top_competitor"),
                "impact_score": round(1.0 - float(g.get("presence_rate") or 0), 4),
            }
        )

    if direction == "up" and abs(delta) >= ACTION_DELTA_THRESHOLD:
        gains = list(movers.get("gains") or [])
        if gains:
            m = gains[0]
            actions.append(
                {
                    "id": f"act-{uuid.uuid4().hex[:8]}",
                    "title": f"Replicar patrón de {_short_text(m.get('text'), str(m.get('prompt_id') or ''))}",
                    "detail": f"Ganancia {_pp(float(m.get('delta') or 0))}; documenta URL/cita propia.",
                    "prompt_id": str(m["prompt_id"]) if m.get("prompt_id") else None,
                    "href": "/detail",
                }
            )
        else:
            actions.append(
                {
                    "id": f"act-{uuid.uuid4().hex[:8]}",
                    "title": f"Consolidar mejora en {label}",
                    "detail": f"Subida {_pp(delta)}; revisa URLs propias citadas en Detalle.",
                    "href": "/detail",
                }
            )

    if not actions:
        actions.append(
            {
                "id": f"act-{uuid.uuid4().hex[:8]}",
                "title": "Revisar movers y evidencia",
                "detail": "Sin acción automática fuerte; revisa Detalle y gaps <30%.",
                "href": "/visibility",
            }
        )

    # Dedupe by title
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for a in actions:
        t = str(a.get("title") or "")
        if t in seen:
            continue
        seen.add(t)
        unique.append(a)
    return unique[:5]


def fill_gap_prompt_ids(conn: DbConnection, run_id: str, items: list[dict[str, Any]]) -> None:
    """Attach sample prompt_id to gap actionables missing one (mutates in place)."""
    for item in items:
        for a in item.get("actionables") or []:
            if not isinstance(a, dict):
                continue
            if a.get("prompt_id") or not a.get("cluster") or not a.get("engine"):
                continue
            if "gap" not in str(a.get("title") or "").lower() and "Priorizar gap" not in str(
                a.get("title") or ""
            ):
                continue
            sample = _sample_prompt_for_gap(
                conn,
                run_id=run_id,
                cluster=str(a["cluster"]),
                engine=str(a["engine"]),
            )
            if sample:
                a["prompt_id"] = sample
