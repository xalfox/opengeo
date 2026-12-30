from __future__ import annotations

import re
from typing import Any

from aeo.db import DbConnection, execute, fetch_all, fetch_one, utc_now
from aeo.settings import load_prompts_config
from aeo.sql_dialect import json_db_value, parse_json_field

UNCLUSTERED_ID = ""
UNCLUSTERED_LABEL = "Sin cluster"
CLUSTER_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def normalize_cluster_id(cluster: str | None) -> str:
    if cluster is None:
        return UNCLUSTERED_ID
    value = cluster.strip()
    return UNCLUSTERED_ID if not value else value


def display_cluster_label(cluster_id: str | None, label_map: dict[str, str] | None = None) -> str:
    cid = normalize_cluster_id(cluster_id)
    if not cid:
        return UNCLUSTERED_LABEL
    if label_map and cid in label_map:
        return label_map[cid]
    return cid


def slugify_cluster_id(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower().strip())
    slug = slug.strip("-")[:64]
    return slug or "cluster"


def validate_cluster_id(cluster_id: str) -> None:
    if not CLUSTER_ID_RE.match(cluster_id):
        raise ValueError(
            "cluster id must be lowercase alphanumeric, may include _ and -, 1-64 chars"
        )


def list_clusters(
    conn: DbConnection, *, include_counts: bool = True, market_id: str | None = None
) -> list[dict[str, Any]]:
    from aeo.markets import BASE_MARKET_ID, current_market

    mid = market_id or current_market()
    rows = fetch_all(
        conn,
        """
        SELECT cluster_id, label, terms_json, sort_order, created_at, updated_at
        FROM clusters
        WHERE COALESCE(market_id, ?) = ?
        ORDER BY sort_order, label, cluster_id
        """,
        (BASE_MARKET_ID, mid),
    )
    counts: dict[str, int] = {}
    if include_counts:
        for row in fetch_all(
            conn,
            """
            SELECT COALESCE(NULLIF(cluster, ''), '') AS cluster_id, COUNT(*) AS n
            FROM prompts
            WHERE status = 'active' AND COALESCE(market_id, ?) = ?
            GROUP BY COALESCE(NULLIF(cluster, ''), '')
            """,
            (BASE_MARKET_ID, mid),
        ):
            counts[row["cluster_id"]] = row["n"]

    out: list[dict[str, Any]] = []
    for row in rows:
        cid = row["cluster_id"]
        out.append(
            {
                "id": cid,
                "label": row["label"],
                "terms": parse_json_field(row.get("terms_json")),
                "sort_order": row.get("sort_order") or 0,
                "prompt_count": counts.get(cid, 0),
                "created_at": row.get("created_at"),
                "updated_at": row.get("updated_at"),
            }
        )

    unclustered = counts.get(UNCLUSTERED_ID, 0)
    if unclustered:
        out.append(
            {
                "id": UNCLUSTERED_ID,
                "label": UNCLUSTERED_LABEL,
                "terms": [],
                "sort_order": 9999,
                "prompt_count": unclustered,
                "virtual": True,
            }
        )
    return out


def get_cluster(conn: DbConnection, cluster_id: str) -> dict[str, Any] | None:
    row = fetch_one(
        conn,
        "SELECT cluster_id, label, terms_json, sort_order FROM clusters WHERE cluster_id = ?",
        (cluster_id,),
    )
    if not row:
        return None
    return {
        "id": row["cluster_id"],
        "label": row["label"],
        "terms": parse_json_field(row.get("terms_json")),
        "sort_order": row.get("sort_order") or 0,
    }


def cluster_exists(conn: DbConnection, cluster_id: str) -> bool:
    if not cluster_id:
        return True
    return get_cluster(conn, cluster_id) is not None


def upsert_cluster(
    conn: DbConnection,
    *,
    cluster_id: str,
    label: str,
    terms: list[str] | None = None,
    sort_order: int | None = None,
) -> None:
    validate_cluster_id(cluster_id)
    now = utc_now()
    existing = get_cluster(conn, cluster_id)
    order = sort_order if sort_order is not None else (existing["sort_order"] if existing else 0)
    from aeo.markets import current_market

    execute(
        conn,
        """
        INSERT INTO clusters (
          cluster_id, label, terms_json, sort_order, market_id, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(cluster_id) DO UPDATE SET
          label = excluded.label,
          terms_json = excluded.terms_json,
          sort_order = excluded.sort_order,
          updated_at = excluded.updated_at
        """,
        (
            cluster_id,
            label.strip(),
            json_db_value(terms or []),
            order,
            current_market(),
            now,
            now,
        ),
    )


def create_cluster(
    conn: DbConnection,
    *,
    cluster_id: str | None,
    label: str,
    terms: list[str] | None = None,
    sort_order: int = 0,
) -> str:
    cid = cluster_id or slugify_cluster_id(label)
    validate_cluster_id(cid)
    if get_cluster(conn, cid):
        raise ValueError(f"cluster '{cid}' already exists")
    upsert_cluster(conn, cluster_id=cid, label=label, terms=terms, sort_order=sort_order)
    return cid


def update_cluster(
    conn: DbConnection,
    cluster_id: str,
    *,
    label: str | None = None,
    terms: list[str] | None = None,
    sort_order: int | None = None,
) -> None:
    row = get_cluster(conn, cluster_id)
    if not row:
        raise ValueError(f"cluster '{cluster_id}' not found")
    upsert_cluster(
        conn,
        cluster_id=cluster_id,
        label=label if label is not None else row["label"],
        terms=terms if terms is not None else row["terms"],
        sort_order=sort_order if sort_order is not None else row["sort_order"],
    )


def delete_cluster(conn: DbConnection, cluster_id: str) -> int:
    if not cluster_id:
        raise ValueError("cannot delete the virtual unclustered bucket")
    row = get_cluster(conn, cluster_id)
    if not row:
        raise ValueError(f"cluster '{cluster_id}' not found")

    moved = execute(
        conn,
        "UPDATE prompts SET cluster = '' WHERE cluster = ?",
        (cluster_id,),
    ).rowcount
    execute(conn, "DELETE FROM clusters WHERE cluster_id = ?", (cluster_id,))
    return moved


def seed_clusters_from_yaml(conn: DbConnection) -> int:
    cfg = load_prompts_config()
    count = 0
    for idx, cluster in enumerate(cfg.get("clusters") or []):
        cid = cluster["id"]
        upsert_cluster(
            conn,
            cluster_id=cid,
            label=cluster.get("label") or cid.replace("-", " ").title(),
            terms=cluster.get("terms") or [],
            sort_order=idx,
        )
        count += 1
    return count


def seed_clusters_from_taxonomy(conn: DbConnection) -> int:
    """Insert taxonomy categories that are not already in the clusters catalog."""
    from aeo.settings import load_yaml

    data = load_yaml("cluster_taxonomy.yaml")
    count = 0
    for cat in data.get("categories") or []:
        cid = str(cat.get("id") or "").strip()
        if not cid or cluster_exists(conn, cid):
            continue
        upsert_cluster(
            conn,
            cluster_id=cid,
            label=cat.get("label") or cid.replace("-", " ").title(),
            terms=cat.get("terms") or [],
            sort_order=int(cat.get("sort_order") or 0),
        )
        count += 1
    return count


def ensure_clusters_migrated(conn: DbConnection) -> None:
    """Seed catalog from YAML once, then backfill any orphan prompt clusters."""
    row = fetch_one(conn, "SELECT COUNT(*) AS n FROM clusters")
    existing = int((row or {}).get("n") or 0)
    if existing == 0:
        seed_clusters_from_yaml(conn)
    seed_clusters_from_taxonomy(conn)

    orphan_rows = fetch_all(
        conn,
        """
        SELECT DISTINCT p.cluster AS cluster_id
        FROM prompts p
        LEFT JOIN clusters c ON c.cluster_id = p.cluster
        WHERE p.cluster != '' AND c.cluster_id IS NULL
        """,
    )
    for row in orphan_rows:
        cid = row["cluster_id"]
        upsert_cluster(conn, cluster_id=cid, label=cid.replace("-", " ").title(), terms=[])


def clusters_overview(conn: DbConnection) -> list[dict[str, Any]]:
    """Catalog plus latest SoV per engine. Cached by GET /api/clusters."""
    from aeo.sov import get_classic_sov_by_cluster, get_sov_series

    catalog = list_clusters(conn)
    sov = get_sov_series(conn, weeks=2)
    classic = get_classic_sov_by_cluster(conn)
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for row in sov:
        key = (row["cluster"], row["engine"])
        if key not in latest:
            latest[key] = row

    out: list[dict[str, Any]] = []
    for c in catalog:
        if c.get("virtual"):
            continue
        cluster_id = c["id"]
        engines = [v for k, v in latest.items() if k[0] == cluster_id]
        out.append(
            {
                "id": cluster_id,
                "label": c["label"],
                "engines": engines,
                "classic_sov": classic.get(cluster_id, 0.0),
                "prompt_count": c.get("prompt_count", 0),
            }
        )

    unclustered_count = next(
        (c.get("prompt_count", 0) for c in catalog if c.get("virtual")),
        0,
    )
    if unclustered_count:
        engines = [v for k, v in latest.items() if k[0] in ("", UNCLUSTERED_ID)]
        out.append(
            {
                "id": UNCLUSTERED_ID,
                "label": UNCLUSTERED_LABEL,
                "engines": engines,
                "classic_sov": classic.get(UNCLUSTERED_ID, 0.0),
                "prompt_count": unclustered_count,
            }
        )
    return out


def label_map(conn: DbConnection) -> dict[str, str]:
    rows = fetch_all(conn, "SELECT cluster_id, label FROM clusters")
    return {row["cluster_id"]: row["label"] for row in rows}


def enrich_prompt_row(row: dict[str, Any], labels: dict[str, str]) -> dict[str, Any]:
    cid = normalize_cluster_id(row.get("cluster"))
    row = dict(row)
    row["cluster"] = cid
    row["cluster_label"] = display_cluster_label(cid, labels)
    return row
