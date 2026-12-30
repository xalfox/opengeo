"""Opportunity entity — prioritized work items from gaps / movers."""

from __future__ import annotations

import re
import uuid
from typing import Any

from aeo.db import DbConnection, execute, fetch_all, fetch_one, utc_now
from aeo.disambiguation import normalize_domain

OPP_STATUSES = frozenset({"open", "in_progress", "done", "dismissed"})

OPP_TYPES = frozenset(
    {
        "mejorar_contenido",
        "pr_lb_medios",
        "replicar_estrategia",
        "recuperar_caida",
        "gap_visibilidad",
        "format_signal",
        "cubrir_gap_rival",
        "dominio_emergente",
    }
)

_EXTRA_COLUMNS = (
    ("opportunity_type", "TEXT"),
    ("title", "TEXT"),
    ("action", "TEXT"),
    ("baseline_metric", "REAL"),
    ("baseline_at", "TEXT"),
    ("baseline_run_id", "TEXT"),
    ("after_metric", "REAL"),
    ("after_at", "TEXT"),
    ("after_run_id", "TEXT"),
)


def retype_blank_opportunity_types(conn: DbConnection) -> int:
    """H2: blank or ``unknown`` is not an OPP_TYPES value.

    The engine falls back to ``gap_visibilidad`` when a candidate has no type.
    """
    row = fetch_one(
        conn,
        """
        SELECT COUNT(*) AS n FROM opportunities
        WHERE opportunity_type IS NULL
           OR TRIM(COALESCE(opportunity_type, '')) = ''
           OR opportunity_type = 'unknown'
        """,
    )
    pending = int((row or {}).get("n") or 0)
    if not pending:
        return 0
    execute(
        conn,
        """
        UPDATE opportunities
        SET opportunity_type = 'gap_visibilidad',
            updated_at = ?
        WHERE opportunity_type IS NULL
           OR TRIM(COALESCE(opportunity_type, '')) = ''
           OR opportunity_type = 'unknown'
        """,
        (utc_now(),),
    )
    return pending


def ensure_opportunities_table(conn: DbConnection) -> None:
    from aeo.db import is_postgres

    if is_postgres():
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS opportunities (
              opportunity_id TEXT PRIMARY KEY,
              prompt_id TEXT NOT NULL,
              cluster TEXT,
              engine TEXT NOT NULL,
              rival_domain TEXT,
              impact_score REAL,
              cited_url TEXT,
              owner TEXT,
              status TEXT NOT NULL DEFAULT 'open',
              notes TEXT,
              source_gap_week TEXT,
              source_run_id TEXT,
              opportunity_type TEXT,
              title TEXT,
              action TEXT,
              created_at TEXT,
              updated_at TEXT
            )
            """,
        )
        for col, ddl in _EXTRA_COLUMNS:
            execute(conn, f"ALTER TABLE opportunities ADD COLUMN IF NOT EXISTS {col} {ddl}")
        execute(conn, "CREATE INDEX IF NOT EXISTS idx_opp_status ON opportunities(status, impact_score DESC)")
        execute(conn, "CREATE INDEX IF NOT EXISTS idx_opp_prompt ON opportunities(prompt_id, engine)")
        execute(
            conn,
            "CREATE INDEX IF NOT EXISTS idx_opp_type ON opportunities(opportunity_type, status)",
        )
    else:
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS opportunities (
              opportunity_id TEXT PRIMARY KEY,
              prompt_id TEXT NOT NULL,
              cluster TEXT,
              engine TEXT NOT NULL,
              rival_domain TEXT,
              impact_score REAL,
              cited_url TEXT,
              owner TEXT,
              status TEXT NOT NULL DEFAULT 'open',
              notes TEXT,
              source_gap_week TEXT,
              source_run_id TEXT,
              opportunity_type TEXT,
              title TEXT,
              action TEXT,
              created_at TEXT,
              updated_at TEXT
            )
            """,
        )
        cols = {row[1] for row in conn.execute("PRAGMA table_info(opportunities)").fetchall()}
        for col, ddl in _EXTRA_COLUMNS:
            if cols and col not in cols:
                execute(conn, f"ALTER TABLE opportunities ADD COLUMN {col} {ddl}")
        execute(conn, "CREATE INDEX IF NOT EXISTS idx_opp_status ON opportunities(status, impact_score DESC)")
        execute(conn, "CREATE INDEX IF NOT EXISTS idx_opp_prompt ON opportunities(prompt_id, engine)")
        execute(
            conn,
            "CREATE INDEX IF NOT EXISTS idx_opp_type ON opportunities(opportunity_type, status)",
        )
    retype_blank_opportunity_types(conn)


def resolve_opportunity_run_id(
    conn: DbConnection,
    *,
    source_run_id: str | None = None,
    latest_run: bool = False,
) -> str | None:
    """Resolve which source_run_id to filter by (explicit id wins over latest_run)."""
    if source_run_id:
        return str(source_run_id)
    if not latest_run:
        return None
    # F3 (Ronda 7.1): "último run" = último run KPI canónico (semana cerrada,
    # run raíz ok) — no un manual/LLM posterior que no generó oportunidades.
    from aeo.canonical import latest_complete_week

    canonical = latest_complete_week(conn)
    if canonical:
        return canonical
    from aeo.sov import _latest_run_id

    return _latest_run_id(conn, allow_partial=True)


def list_opportunities(
    conn: DbConnection,
    *,
    status: str | None = None,
    opportunity_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
    latest_run: bool = False,
    source_run_id: str | None = None,
    owner: str | None = None,
) -> dict[str, Any]:
    from aeo.markets import BASE_MARKET_ID, current_market

    ensure_opportunities_table(conn)
    _retire_smoke_opportunities(conn)
    market = current_market()
    where = (
        "WHERE (o.prompt_id IN ("
        "SELECT prompt_id FROM prompts WHERE COALESCE(market_id, ?) = ?"
        ")"
    )
    params: list[Any] = [BASE_MARKET_ID, market]
    if market == BASE_MARKET_ID:
        # Opportunities whose prompt no longer exists have no market; keep
        # them visible in the base market instead of silently dropping them.
        where += " OR o.prompt_id NOT IN (SELECT prompt_id FROM prompts)"
    where += ")"
    if status:
        where += " AND o.status = ?"
        params.append(status)
    if opportunity_type:
        where += " AND o.opportunity_type = ?"
        params.append(opportunity_type)
    if owner is not None:
        if owner in ("", "__none__", "sin_owner"):
            # Show items with no owner assigned
            where += " AND (o.owner IS NULL OR o.owner = '')"
        else:
            where += " AND o.owner = ?"
            params.append(owner)
    run_filter = resolve_opportunity_run_id(
        conn, source_run_id=source_run_id, latest_run=latest_run
    )
    if run_filter:
        where += " AND o.source_run_id = ?"
        params.append(run_filter)
    total_row = fetch_one(
        conn, f"SELECT COUNT(*) AS n FROM opportunities o {where}", tuple(params)
    )
    total = int((total_row or {}).get("n") or 0)
    params.extend([limit, offset])
    items = fetch_all(
        conn,
        f"""
        SELECT o.*, p.text AS text, p.ai_search_volume AS ai_search_volume
        FROM opportunities o
        LEFT JOIN prompts p ON p.prompt_id = o.prompt_id
        {where}
        ORDER BY
          CASE o.status WHEN 'open' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END,
          (
            COALESCE(o.impact_score, 0.05)
            * (CASE WHEN o.cited_url IS NOT NULL AND o.cited_url != '' THEN 1.2 ELSE 0.8 END)
            * (1 + COALESCE(p.ai_search_volume, 0) / 1000.0)
          ) DESC,
          o.updated_at DESC
        LIMIT ? OFFSET ?
        """,
        tuple(params),
    )
    sentiment = _sentiment_factor(conn, [str(item.get("prompt_id") or "") for item in items])
    # R4 (Ronda 7): rival tracked/descubierto badge resolved at read time.
    rival_domains = sorted(
        {
            normalize_domain(str(item.get("rival_domain") or ""))
            for item in items
            if item.get("rival_domain")
        }
    )
    rival_status_map: dict[str, str] = {}
    if rival_domains:
        marks = ", ".join("?" for _ in rival_domains)
        for row in fetch_all(
            conn,
            f"SELECT domain, status FROM competitors WHERE domain IN ({marks})",
            tuple(rival_domains),
        ):
            rival_status_map[str(row.get("domain") or "")] = str(row.get("status") or "unknown")
    for item in items:
        d = normalize_domain(str(item.get("rival_domain") or "")) or ""
        item["rival_status"] = rival_status_map.get(d) or "descubierto"
    for item in items:
        presence = float(item.get("impact_score") or 0.05)
        cites = 1.2 if item.get("cited_url") else 0.8
        volume = 1 + float(item.get("ai_search_volume") or 0) / 1000.0
        pid = str(item.get("prompt_id") or "")
        item["priority_score"] = round(
            presence * sentiment.get(pid, 1.0) * cites * volume,
            4,
        )
        item["effort"] = _effort_from_notes(item.get("notes"))
        item["is_latest_run"] = bool(run_filter) and item.get("source_run_id") == run_filter
    # Re-sort by final priority_score (which incorporates the sentiment weight computed above)
    _status_rank = {"open": 0, "in_progress": 1}
    items.sort(
        key=lambda x: (
            _status_rank.get(str(x.get("status") or ""), 2),
            -float(x.get("priority_score") or 0),
        )
    )
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "source_run_id": run_filter,
        "latest_run": bool(latest_run or source_run_id),
    }


def _effort_from_notes(notes: Any) -> str | None:
    text = str(notes or "")
    m = re.search(r"effort=(low|medium|high)", text)
    return m.group(1) if m else None


def _retire_smoke_opportunities(conn: DbConnection) -> None:
    execute(
        conn,
        """
        UPDATE opportunities
        SET status = 'dismissed', updated_at = ?
        WHERE status = 'open' AND COALESCE(source_run_id, '') LIKE '%smoke%'
        """,
        (utc_now(),),
    )


def _sentiment_factor(conn: DbConnection, prompt_ids: list[str]) -> dict[str, float]:
    ids = [pid for pid in prompt_ids if pid]
    if not ids:
        return {}
    marks = ", ".join("?" for _ in ids)
    try:
        rows = fetch_all(
            conn,
            f"""
            SELECT prompt_id, sentiment, COUNT(*) AS n
            FROM mention_sentiment
            WHERE prompt_id IN ({marks})
            GROUP BY prompt_id, sentiment
            """,
            tuple(ids),
        )
    except Exception:
        return {}
    score = {"positive": 1.2, "mixed": 1.0, "negative": 0.6}
    best: dict[str, tuple[int, float]] = {}
    for row in rows:
        pid = str(row.get("prompt_id") or "")
        n = int(row.get("n") or 0)
        factor = score.get(str(row.get("sentiment") or ""), 1.0)
        current = best.get(pid)
        if current is None or n > current[0]:
            best[pid] = (n, factor)
    return {pid: factor for pid, (_n, factor) in best.items()}


def opportunity_summary(
    conn: DbConnection,
    *,
    latest_run: bool = False,
    source_run_id: str | None = None,
) -> dict[str, Any]:
    """KPI strip: open / in_progress / resolved counts + avg impact of open + freshness."""
    ensure_opportunities_table(conn)
    run_filter = resolve_opportunity_run_id(
        conn, source_run_id=source_run_id, latest_run=latest_run
    )
    where = "WHERE 1=1"
    params: list[Any] = []
    if run_filter:
        where += " AND source_run_id = ?"
        params.append(run_filter)
    rows = fetch_all(
        conn,
        f"""
        SELECT status, COUNT(*) AS n, AVG(impact_score) AS avg_impact
        FROM opportunities
        {where}
        GROUP BY status
        """,
        tuple(params),
    )
    by_status = {str(r["status"]): int(r["n"] or 0) for r in rows}
    open_n = by_status.get("open", 0)
    in_progress_n = by_status.get("in_progress", 0)
    done_n = by_status.get("done", 0)
    dismissed_n = by_status.get("dismissed", 0)
    open_avg = None
    for r in rows:
        if r["status"] == "open" and r.get("avg_impact") is not None:
            open_avg = round(float(r["avg_impact"]), 4)
            break

    latest_id = resolve_opportunity_run_id(conn, latest_run=True)
    open_latest = 0
    open_older = 0
    if latest_id:
        latest_row = fetch_one(
            conn,
            """
            SELECT COUNT(*) AS n FROM opportunities
            WHERE status = 'open' AND source_run_id = ?
            """,
            (latest_id,),
        )
        older_row = fetch_one(
            conn,
            """
            SELECT COUNT(*) AS n FROM opportunities
            WHERE status = 'open'
              AND (source_run_id IS NULL OR source_run_id = '' OR source_run_id != ?)
            """,
            (latest_id,),
        )
        open_latest = int((latest_row or {}).get("n") or 0)
        open_older = int((older_row or {}).get("n") or 0)
    else:
        open_older = open_n

    last_gen = fetch_one(
        conn,
        """
        SELECT source_run_id, MAX(created_at) AS last_generated_at
        FROM opportunities
        WHERE source_run_id IS NOT NULL AND source_run_id != ''
        GROUP BY source_run_id
        ORDER BY MAX(created_at) DESC
        LIMIT 1
        """,
    )

    # F3 (Ronda 7.1): los chips de tipo cuentan Abiertas — mismo filtro de
    # estado que el listado por defecto. Antes contaban dismissed también
    # (chip 16 vs listado 1).
    type_rows = fetch_all(
        conn,
        f"""
        SELECT COALESCE(opportunity_type, '') AS opportunity_type, COUNT(*) AS n
        FROM opportunities
        {where} AND status = 'open'
        GROUP BY opportunity_type
        """,
        tuple(params),
    )
    by_type: dict[str, int] = {}
    for r in type_rows:
        n = int(r.get("n") or 0)
        if not n:
            continue
        label = str(r.get("opportunity_type") or "").strip()
        if label not in OPP_TYPES:
            continue
        by_type[label] = by_type.get(label, 0) + n

    return {
        "open": open_n,
        "in_progress": in_progress_n,
        "done": done_n,
        "dismissed": dismissed_n,
        "resolved": done_n + dismissed_n,
        "total": open_n + in_progress_n + done_n + dismissed_n,
        "avg_impact_open": open_avg,
        "last_source_run_id": (last_gen or {}).get("source_run_id") or latest_id,
        "last_generated_at": (last_gen or {}).get("last_generated_at"),
        "open_latest_run": open_latest,
        "open_older": open_older,
        "cadence": "after_each_ok_or_partial_run",
        "source_run_id": run_filter,
        "latest_run": bool(latest_run or source_run_id),
        "by_type": by_type,
    }


_EFFORT_WEIGHT = {"low": 1.0, "medium": 1.6, "high": 2.4}
_QUICK_WIN_TYPES = frozenset(
    {
        "recuperar_caida",
        "cubrir_gap_rival",
        "gap_visibilidad",
        "mejorar_contenido",
        "format_signal",
    }
)


def build_weekly_quick_wins(
    conn: DbConnection,
    *,
    week: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Top actionable open opportunities from the latest run (effort-aware)."""
    ensure_opportunities_table(conn)
    latest_id = resolve_opportunity_run_id(conn, latest_run=True)
    listed = list_opportunities(
        conn,
        status="open",
        latest_run=True,
        limit=max(limit * 4, 20),
        offset=0,
    )
    items = listed.get("items") or []
    scored: list[dict[str, Any]] = []
    for item in items:
        if week and item.get("source_gap_week") and item.get("source_gap_week") != week:
            continue
        opp_type = str(item.get("opportunity_type") or "")
        if opp_type and opp_type not in _QUICK_WIN_TYPES:
            # Still allow if effort=low
            if item.get("effort") != "low":
                continue
        priority = float(item.get("priority_score") or item.get("impact_score") or 0.05)
        effort = item.get("effort") or ("low" if item.get("cited_url") else "medium")
        weight = _EFFORT_WEIGHT.get(str(effort), 1.6)
        quick_score = round(priority / weight, 4)
        if item.get("cited_url"):
            quick_score = round(quick_score * 1.15, 4)
        if effort == "low":
            quick_score = round(quick_score * 1.2, 4)
        row = dict(item)
        row["effort"] = effort
        row["quick_win_score"] = quick_score
        scored.append(row)
    scored.sort(key=lambda r: float(r.get("quick_win_score") or 0), reverse=True)
    top = scored[: max(1, min(limit, 20))]
    return {
        "items": top,
        "total": len(top),
        "limit": limit,
        "week": week,
        "source_run_id": latest_id,
        "cadence": "after_each_ok_or_partial_run",
    }


def bulk_update_opportunity_status(
    conn: DbConnection,
    opportunity_ids: list[str],
    *,
    status: str,
) -> dict[str, Any]:
    ensure_opportunities_table(conn)
    if status not in OPP_STATUSES:
        raise ValueError(f"Invalid status: {status}")
    updated: list[str] = []
    missing: list[str] = []
    now = utc_now()
    for raw in opportunity_ids:
        oid = str(raw or "").strip()
        if not oid:
            continue
        existing = fetch_one(conn, "SELECT opportunity_id FROM opportunities WHERE opportunity_id = ?", (oid,))
        if not existing:
            missing.append(oid)
            continue
        execute(
            conn,
            "UPDATE opportunities SET status = ?, updated_at = ? WHERE opportunity_id = ?",
            (status, now, oid),
        )
        updated.append(oid)
    return {"updated": updated, "missing": missing, "status": status}


def find_open_opportunity(
    conn: DbConnection,
    *,
    prompt_id: str,
    engine: str,
    opportunity_type: str | None = None,
    rival_domain: str | None = None,
    cited_url: str | None = None,
    owned_url: str | None = None,
) -> dict[str, Any] | None:
    """Find open/in_progress opportunity by tipo|url|rival|prompt (Ronda 4 F4)."""
    from aeo.disambiguation import normalize_domain
    from aeo.opportunity_engine import opportunity_dedup_key

    ensure_opportunities_table(conn)
    target = opportunity_dedup_key(
        opportunity_type=opportunity_type,
        cited_url=cited_url,
        owned_url=owned_url,
        rival_domain=rival_domain,
        prompt_id=prompt_id,
    )
    # Narrow by prompt (+ type when known) then match canonical key in Python.
    if opportunity_type:
        rows = fetch_all(
            conn,
            """
            SELECT * FROM opportunities
            WHERE prompt_id=? AND opportunity_type=?
              AND status IN ('open', 'in_progress')
            """,
            (prompt_id, opportunity_type),
        )
    else:
        rows = fetch_all(
            conn,
            """
            SELECT * FROM opportunities
            WHERE prompt_id=? AND engine=? AND status IN ('open', 'in_progress')
            """,
            (prompt_id, engine),
        )
    for row in rows:
        notes = str(row.get("notes") or "")
        owned_from_notes = None
        if "owned_url=" in notes:
            owned_from_notes = notes.split("owned_url=", 1)[1].split(" ·", 1)[0].strip()
        key = opportunity_dedup_key(
            opportunity_type=str(row.get("opportunity_type") or "") or None,
            cited_url=row.get("cited_url"),
            owned_url=owned_from_notes,
            rival_domain=row.get("rival_domain"),
            prompt_id=str(row.get("prompt_id") or "") or None,
        )
        if key == target:
            return row
    # Legacy fallback when caller only has prompt+engine (no type/url).
    if opportunity_type is None and rival_domain is None and not cited_url and not owned_url:
        rival = normalize_domain(rival_domain or "") if rival_domain is not None else None
        _ = rival  # kept for API compat
        return fetch_one(
            conn,
            """
            SELECT * FROM opportunities
            WHERE prompt_id=? AND engine=? AND status IN ('open', 'in_progress')
            LIMIT 1
            """,
            (prompt_id, engine),
        )
    return None


def dismiss_noisy_opportunities(conn: DbConnection) -> dict[str, Any]:
    """Dismiss open/in_progress rows that match known noise patterns.

    - rival_domain on denylist / format platforms (youtube, vertex, …)
    - titles with placeholder «un rival…»
    - duplicate keys (tipo|url|rival|prompt): keep highest impact / type priority
    - recuperar_caida with exact -100pp single-shot notes when no sustained marker
    """
    from aeo.competitors import is_denied
    from aeo.disambiguation import normalize_domain
    from aeo.opportunity_engine import TYPE_PRIORITY, is_format_platform, opportunity_dedup_key
    from aeo.settings import load_gap_excluded_domains

    ensure_opportunities_table(conn)
    deny = load_gap_excluded_domains(conn)
    now = utc_now()
    rows = fetch_all(
        conn,
        """
        SELECT * FROM opportunities
        WHERE status IN ('open', 'in_progress')
        ORDER BY COALESCE(impact_score, 0) DESC, created_at ASC
        """,
    )
    dismissed_ids: list[str] = []
    keep_keys: dict[str, dict[str, Any]] = {}

    def _key(row: dict[str, Any]) -> str:
        notes = str(row.get("notes") or "")
        owned_from_notes = None
        if "owned_url=" in notes:
            owned_from_notes = notes.split("owned_url=", 1)[1].split(" ·", 1)[0].strip()
        return opportunity_dedup_key(
            opportunity_type=str(row.get("opportunity_type") or "") or None,
            cited_url=row.get("cited_url"),
            owned_url=owned_from_notes,
            rival_domain=row.get("rival_domain"),
            prompt_id=str(row.get("prompt_id") or "") or None,
        )

    for row in rows:
        oid = row["opportunity_id"]
        rival = normalize_domain(row.get("rival_domain") or "")
        opp_type = row.get("opportunity_type") or ""
        notes = str(row.get("notes") or "")
        title = str(row.get("title") or "").lower()

        noisy = False
        if rival and is_denied(rival, deny) and opp_type != "format_signal":
            noisy = True
        elif rival and is_format_platform(rival) and opp_type != "format_signal":
            noisy = True
        elif "un rival" in title:
            noisy = True
        elif opp_type in ("pr_lb_medios", "replicar_estrategia", "cubrir_gap_rival") and not rival:
            noisy = True
        elif opp_type == "recuperar_caida" and "sustained" not in notes:
            # Legacy single-shot -100pp style rows
            if "delta=-1" in notes or "delta=-1.000" in notes or "delta=-1.0" in notes:
                noisy = True

        if noisy:
            new_notes = f"{notes} · dismissed_noisy".strip(" ·") if notes else "dismissed_noisy"
            execute(
                conn,
                "UPDATE opportunities SET status=?, notes=?, updated_at=? WHERE opportunity_id=?",
                ("dismissed", new_notes, now, oid),
            )
            dismissed_ids.append(oid)
            continue

        k = _key(row)
        existing = keep_keys.get(k)
        if not existing:
            keep_keys[k] = row
            continue
        # Duplicate key: keep better score / type, dismiss this one
        ex_score = float(existing.get("impact_score") or 0)
        row_score = float(row.get("impact_score") or 0)
        ex_pri = TYPE_PRIORITY.get(str(existing.get("opportunity_type") or ""), 0)
        row_pri = TYPE_PRIORITY.get(opp_type, 0)
        if (row_score, row_pri) > (ex_score, ex_pri):
            loser = existing
            keep_keys[k] = row
        else:
            loser = row
        loser_notes = str(loser.get("notes") or "")
        dup_notes = (
            f"{loser_notes} · dismissed_dup".strip(" ·") if loser_notes else "dismissed_dup"
        )
        execute(
            conn,
            "UPDATE opportunities SET status=?, notes=?, updated_at=? WHERE opportunity_id=?",
            ("dismissed", dup_notes, now, loser["opportunity_id"]),
        )
        dismissed_ids.append(loser["opportunity_id"])

    return {"dismissed": len(dismissed_ids), "ids": dismissed_ids}


def create_opportunity(conn: DbConnection, body: dict[str, Any]) -> dict[str, Any]:
    ensure_opportunities_table(conn)
    now = utc_now()
    opp_id = body.get("opportunity_id") or f"opp-{uuid.uuid4().hex[:12]}"
    status = body.get("status") or "open"
    if status not in OPP_STATUSES:
        raise ValueError(f"Invalid status: {status}")
    opp_type = body.get("opportunity_type")
    if opp_type is not None and opp_type not in OPP_TYPES:
        raise ValueError(f"Invalid opportunity_type: {opp_type}")
    row = {
        "opportunity_id": opp_id,
        "prompt_id": body["prompt_id"],
        "cluster": body.get("cluster"),
        "engine": body["engine"],
        "rival_domain": body.get("rival_domain"),
        "impact_score": body.get("impact_score"),
        "cited_url": body.get("cited_url"),
        "owner": body.get("owner"),
        "status": status,
        "notes": body.get("notes"),
        "source_gap_week": body.get("source_gap_week"),
        "source_run_id": body.get("source_run_id"),
        "opportunity_type": opp_type,
        "title": body.get("title"),
        "action": body.get("action"),
        "created_at": now,
        "updated_at": now,
    }
    execute(
        conn,
        """
        INSERT INTO opportunities (
          opportunity_id, prompt_id, cluster, engine, rival_domain, impact_score,
          cited_url, owner, status, notes, source_gap_week, source_run_id,
          opportunity_type, title, action, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            row["opportunity_id"],
            row["prompt_id"],
            row["cluster"],
            row["engine"],
            row["rival_domain"],
            row["impact_score"],
            row["cited_url"],
            row["owner"],
            row["status"],
            row["notes"],
            row["source_gap_week"],
            row["source_run_id"],
            row["opportunity_type"],
            row["title"],
            row["action"],
            row["created_at"],
            row["updated_at"],
        ),
    )
    return row


def _presence_for_prompt(
    conn: DbConnection, *, prompt_id: str, engine: str | None = None
) -> tuple[float | None, str | None]:
    """Return (presence_rate, run_id) for the latest ok run covering this prompt."""
    from aeo.sov import _prompt_presence_map_for_run

    run = fetch_one(
        conn,
        """
        SELECT run_id FROM runs
        WHERE status = 'ok'
        ORDER BY finished_at DESC NULLS LAST, started_at DESC
        LIMIT 1
        """,
    )
    if not run or not prompt_id:
        return None, None
    run_id = str(run["run_id"])
    try:
        pmap = _prompt_presence_map_for_run(conn, serp_run_id=run_id, llm_run_id=run_id)
    except Exception:
        return None, run_id
    hit = pmap.get(prompt_id) if isinstance(pmap, dict) else None
    if not isinstance(hit, dict):
        return None, run_id
    if engine and isinstance(hit.get("engines"), dict) and engine in hit["engines"]:
        # engines[engine] is 0/1 visibility flag for that engine observation
        return float(hit["engines"][engine]), run_id
    rate = hit.get("presence_rate")
    return (float(rate) if rate is not None else None), run_id


def capture_baseline(conn: DbConnection, opportunity_id: str) -> dict[str, Any] | None:
    ensure_opportunities_table(conn)
    row = fetch_one(conn, "SELECT * FROM opportunities WHERE opportunity_id = ?", (opportunity_id,))
    if not row:
        return None
    if row.get("baseline_at"):
        return dict(row)
    metric, run_id = _presence_for_prompt(
        conn, prompt_id=str(row.get("prompt_id") or ""), engine=str(row.get("engine") or "") or None
    )
    if metric is None:
        # Fall back to inverse of impact_score when presence is unavailable.
        impact = row.get("impact_score")
        metric = round(1.0 - float(impact), 4) if impact is not None else 0.0
    now = utc_now()
    execute(
        conn,
        """
        UPDATE opportunities
        SET baseline_metric = ?, baseline_at = ?, baseline_run_id = ?, updated_at = ?
        WHERE opportunity_id = ?
        """,
        (metric, now, run_id, now, opportunity_id),
    )
    return fetch_one(conn, "SELECT * FROM opportunities WHERE opportunity_id = ?", (opportunity_id,))


def remeasure_open_opportunities(conn: DbConnection, *, run_id: str | None = None) -> dict[str, Any]:
    """Fill after_* for in_progress/done rows that already have a baseline."""
    ensure_opportunities_table(conn)
    rows = fetch_all(
        conn,
        """
        SELECT opportunity_id, prompt_id, engine
        FROM opportunities
        WHERE status IN ('in_progress', 'done')
          AND baseline_at IS NOT NULL
          AND after_at IS NULL
        """,
    )
    updated = 0
    now = utc_now()
    for row in rows:
        metric, measured_run = _presence_for_prompt(
            conn,
            prompt_id=str(row.get("prompt_id") or ""),
            engine=str(row.get("engine") or "") or None,
        )
        if metric is None:
            continue
        use_run = run_id or measured_run
        execute(
            conn,
            """
            UPDATE opportunities
            SET after_metric = ?, after_at = ?, after_run_id = ?, updated_at = ?
            WHERE opportunity_id = ?
            """,
            (metric, now, use_run, now, row["opportunity_id"]),
        )
        updated += 1
    return {"updated": updated, "run_id": run_id}


def update_opportunity(conn: DbConnection, opportunity_id: str, body: dict[str, Any]) -> dict[str, Any] | None:
    ensure_opportunities_table(conn)
    existing = fetch_one(conn, "SELECT * FROM opportunities WHERE opportunity_id = ?", (opportunity_id,))
    if not existing:
        return None
    status = body.get("status", existing["status"])
    if status not in OPP_STATUSES:
        raise ValueError(f"Invalid status: {status}")
    opp_type = body.get("opportunity_type", existing.get("opportunity_type"))
    if opp_type is not None and opp_type not in OPP_TYPES:
        raise ValueError(f"Invalid opportunity_type: {opp_type}")
    fields = {
        "prompt_id": body.get("prompt_id", existing["prompt_id"]),
        "cluster": body.get("cluster", existing.get("cluster")),
        "engine": body.get("engine", existing["engine"]),
        "rival_domain": body.get("rival_domain", existing.get("rival_domain")),
        "impact_score": body.get("impact_score", existing.get("impact_score")),
        "cited_url": body.get("cited_url", existing.get("cited_url")),
        "owner": body.get("owner", existing.get("owner")),
        "status": status,
        "notes": body.get("notes", existing.get("notes")),
        "opportunity_type": opp_type,
        "title": body.get("title", existing.get("title")),
        "action": body.get("action", existing.get("action")),
        "updated_at": utc_now(),
    }
    execute(
        conn,
        """
        UPDATE opportunities SET
          prompt_id=?, cluster=?, engine=?, rival_domain=?, impact_score=?,
          cited_url=?, owner=?, status=?, notes=?,
          opportunity_type=?, title=?, action=?, updated_at=?
        WHERE opportunity_id=?
        """,
        (
            fields["prompt_id"],
            fields["cluster"],
            fields["engine"],
            fields["rival_domain"],
            fields["impact_score"],
            fields["cited_url"],
            fields["owner"],
            fields["status"],
            fields["notes"],
            fields["opportunity_type"],
            fields["title"],
            fields["action"],
            fields["updated_at"],
            opportunity_id,
        ),
    )
    # Capture baseline when accepting workflow (open → in_progress).
    prev_status = str(existing.get("status") or "")
    if status == "in_progress" and prev_status != "in_progress" and not existing.get("baseline_at"):
        capture_baseline(conn, opportunity_id)
    refreshed = fetch_one(conn, "SELECT * FROM opportunities WHERE opportunity_id = ?", (opportunity_id,))
    return dict(refreshed or {**existing, **fields, "opportunity_id": opportunity_id})


def seed_from_gaps(conn: DbConnection, gaps: list[dict[str, Any]], *, limit: int = 20) -> list[dict[str, Any]]:
    """Legacy helper — prefer opportunity_engine.generate_for_run. Idempotent by type."""
    ensure_opportunities_table(conn)
    created: list[dict[str, Any]] = []
    for gap in gaps[:limit]:
        prompt_id = gap.get("example_prompt_id") or gap.get("prompt_id")
        engine = gap.get("engine")
        if not prompt_id or not engine:
            continue
        opp_type = gap.get("opportunity_type") or "gap_visibilidad"
        if find_open_opportunity(conn, prompt_id=prompt_id, engine=engine, opportunity_type=opp_type):
            continue
        impact = 1.0 - float(gap.get("presence_rate") or 0)
        row = create_opportunity(
            conn,
            {
                "prompt_id": prompt_id,
                "cluster": gap.get("cluster"),
                "engine": engine,
                "rival_domain": gap.get("top_competitor"),
                "impact_score": round(impact, 4),
                "source_gap_week": gap.get("week"),
                "source_run_id": gap.get("run_id"),
                "opportunity_type": opp_type,
                "title": gap.get("title"),
                "action": gap.get("action"),
                "notes": gap.get("notes") or f"Auto from gap presence={gap.get('presence_rate')}",
            },
        )
        created.append(row)
    return created


def seed_from_insight_actionables(
    conn: DbConnection,
    actionables: list[dict[str, Any]],
    *,
    source_run_id: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Create/reuse open opportunities from insight actionables with prompt_id+engine.

    Idempotent by prompt+engine+open/in_progress. Returns rows that were created
    or already open (so callers can attach opportunity_id on actionables).
    """
    ensure_opportunities_table(conn)
    resolved: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for act in actionables:
        if len(resolved) >= limit:
            break
        prompt_id = act.get("prompt_id")
        engine = act.get("engine")
        if not prompt_id or not engine:
            continue
        pair = (str(prompt_id), str(engine))
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        opp_type = act.get("opportunity_type") or _insight_opportunity_type(act)
        existing = find_open_opportunity(
            conn, prompt_id=pair[0], engine=pair[1], opportunity_type=opp_type
        )
        if existing:
            resolved.append(dict(existing))
            act["opportunity_id"] = existing["opportunity_id"]
            continue
        impact = act.get("impact_score")
        if impact is None and isinstance(act.get("delta"), (int, float)):
            impact = abs(float(act["delta"]))
        row = create_opportunity(
            conn,
            {
                "prompt_id": pair[0],
                "cluster": act.get("cluster"),
                "engine": pair[1],
                "rival_domain": act.get("rival_domain"),
                "impact_score": impact,
                "source_run_id": source_run_id or act.get("source_run_id"),
                "opportunity_type": opp_type,
                "title": act.get("title"),
                "action": act.get("detail") or act.get("action"),
                "notes": act.get("detail") or act.get("title") or "Auto from run insight",
            },
        )
        act["opportunity_id"] = row["opportunity_id"]
        resolved.append(row)
    return resolved


def _insight_opportunity_type(act: dict[str, Any]) -> str:
    title = str(act.get("title") or "").lower()
    if "gap" in title:
        return "gap_visibilidad"
    if "caída" in title or "caida" in title or "recuperar" in title:
        return "recuperar_caida"
    if "replicar" in title:
        return "replicar_estrategia"
    return "mejorar_contenido"
