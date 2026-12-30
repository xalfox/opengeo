"""Consolidate prompt clusters into a small canonical taxonomy.

This project historically used:
- a small set of "legacy" clusters seeded from prompts.yaml
- a larger set of role-based clusters seeded from the H2 2026 roadmap

This script rewrites prompts.cluster to a top-level category set (and trims clusters table),
keeping `brand` and `genericos` intact.
"""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from aeo.clusters import get_cluster, list_clusters, upsert_cluster
from aeo.db import db_session, execute, fetch_all, fetch_one, init_db
from aeo.settings import get_settings

logger = logging.getLogger(__name__)


def role_to_category(role_slug: str, *, roadmap_path: str | Path | None = None) -> str:
    """Map a role/cluster id to a top-level category.

    Order: preserve → role_overrides → legacy_mappings → category id →
    token overlap with category terms → ``otros``.
    ``roadmap_path`` is accepted for call-site compatibility and ignored.
    """
    del roadmap_path
    slug = (role_slug or "").strip()
    if not slug:
        return "otros"
    tax = _load_taxonomy()
    if slug in tax.preserve:
        return slug
    if slug in tax.role_overrides:
        return tax.role_overrides[slug]
    if slug in tax.legacy_mappings:
        return tax.legacy_mappings[slug]
    if slug in tax.categories:
        return slug

    tokens = {
        t
        for t in slug.lower().replace("_", "-").split("-")
        if t and t not in {"engineer", "developer", "manager", "role", "roles"}
    }
    best: str | None = None
    best_hits = 0
    for cid, meta in tax.categories.items():
        if cid in {"otros", "brand", "genericos"}:
            continue
        bag = set(cid.lower().replace("_", "-").split("-"))
        for term in meta.get("terms") or []:
            bag.update(str(term).lower().replace("_", "-").replace(" ", "-").split("-"))
        hits = len(tokens & bag)
        if hits > best_hits:
            best_hits = hits
            best = cid
    return best if best_hits else "otros"

DEFAULT_TAXONOMY_PATH = Path(__file__).resolve().parent.parent / "config" / "cluster_taxonomy.yaml"


@dataclass(frozen=True)
class Taxonomy:
    categories: dict[str, dict[str, Any]]  # id -> {label, sort_order, terms}
    preserve: set[str]
    role_overrides: dict[str, str]
    legacy_mappings: dict[str, str]


def _load_taxonomy(path: str | Path | None = None) -> Taxonomy:
    settings = get_settings()
    candidate = Path(path) if path else (settings.config_dir / "cluster_taxonomy.yaml")
    if not candidate.exists():
        candidate = DEFAULT_TAXONOMY_PATH
    data = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}

    categories: dict[str, dict[str, Any]] = {}
    for row in (data.get("categories") or []):
        cid = str(row.get("id") or "").strip()
        if not cid:
            continue
        categories[cid] = {
            "id": cid,
            "label": str(row.get("label") or cid),
            "sort_order": int(row.get("sort_order") or 0),
            "terms": [str(t).strip() for t in (row.get("terms") or []) if str(t).strip()],
        }

    preserve = {str(x).strip() for x in (data.get("preserve") or []) if str(x).strip()}
    role_overrides = {
        str(k).strip(): str(v).strip()
        for k, v in (data.get("role_overrides") or {}).items()
        if str(k).strip() and str(v).strip()
    }
    legacy_mappings = {
        str(k).strip(): str(v).strip()
        for k, v in (data.get("legacy_mappings") or {}).items()
        if str(k).strip() and str(v).strip()
    }

    return Taxonomy(
        categories=categories,
        preserve=preserve,
        role_overrides=role_overrides,
        legacy_mappings=legacy_mappings,
    )


def _norm_text(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


def _prompt_history_weight(conn, prompt_id: str) -> int:
    # Prefer prompts with more historical snapshots (SERP + LLM). Cheap approximate.
    row = fetch_one(
        conn,
        """
        SELECT
          (SELECT COUNT(*) FROM serp_aio WHERE prompt_id = ?) +
          (SELECT COUNT(*) FROM serp_organic WHERE prompt_id = ?) +
          (SELECT COUNT(*) FROM llm_responses WHERE prompt_id = ?) AS n
        """,
        (prompt_id, prompt_id, prompt_id),
    )
    return int((row or {}).get("n") or 0)


def _resolve_target_cluster(tax: Taxonomy, current_cluster: str) -> str:
    cid = (current_cluster or "").strip()
    if not cid:
        return "otros"
    if cid in tax.preserve or cid in tax.categories:
        return cid
    if cid in tax.legacy_mappings:
        return tax.legacy_mappings[cid]
    if cid in tax.role_overrides:
        return tax.role_overrides[cid]
    # Roadmap role → section category (may still be overridden above).
    target = role_to_category(cid)
    if target in tax.categories:
        return target
    return "otros"


def consolidate(
    *,
    taxonomy_path: str | Path | None = None,
    dry_run: bool = False,
    backfill_facts: bool = False,
) -> dict[str, Any]:
    tax = _load_taxonomy(taxonomy_path)
    if not tax.categories:
        raise ValueError("taxonomy has no categories")

    expected_clusters = set(tax.categories.keys()) | tax.preserve
    if "otros" not in expected_clusters:
        # Catch-all must exist.
        raise ValueError("taxonomy must include 'otros' category")

    stats: dict[str, Any] = {
        "dry_run": dry_run,
        "taxonomy_path": str(taxonomy_path or ""),
        "backfill_facts": backfill_facts,
        "moved_prompts": 0,
        "deleted_prompts": 0,
        "deduped_prompts": 0,
        "created_clusters": 0,
        "deleted_clusters": 0,
        "per_category_active": {},
    }

    with db_session() as conn:
        prompts = fetch_all(
            conn,
            """
            SELECT prompt_id, cluster, text
            FROM prompts
            WHERE status = 'active'
            """,
        )

        # Decide target cluster for each prompt.
        targets: dict[str, str] = {}
        for p in prompts:
            pid = p["prompt_id"]
            cur = (p.get("cluster") or "").strip()
            target = _resolve_target_cluster(tax, cur)
            if target not in expected_clusters:
                target = "otros"
            targets[pid] = target

        # Deduplicate by (target_cluster, normalized_text).
        key_to_prompts: dict[tuple[str, str], list[str]] = {}
        for p in prompts:
            pid = p["prompt_id"]
            key = (targets[pid], _norm_text(p.get("text") or ""))
            key_to_prompts.setdefault(key, []).append(pid)

        delete_ids: set[str] = set()
        for (target, text_key), ids in key_to_prompts.items():
            if not text_key or len(ids) <= 1:
                continue
            # Keep the one with the most history; tiebreaker: smallest id.
            weighted = [(pid, _prompt_history_weight(conn, pid)) for pid in ids]
            weighted.sort(key=lambda x: (-x[1], x[0]))
            keep = weighted[0][0]
            for pid, _w in weighted[1:]:
                delete_ids.add(pid)
                stats["deduped_prompts"] += 1
                # Ensure it isn't moved later.
                targets.pop(pid, None)

        # Upsert canonical clusters with merged terms.
        # Merge terms from existing child clusters into the category terms to preserve knowledge.
        existing_clusters = {c["id"]: c for c in list_clusters(conn, include_counts=False)}
        terms_acc: dict[str, set[str]] = {cid: set(tax.categories[cid].get("terms") or []) for cid in tax.categories}

        for c in existing_clusters.values():
            cid = c["id"]
            if cid in tax.preserve or cid in tax.categories:
                continue
            # Map child cluster to category; if unknown, put into 'otros'.
            target = tax.legacy_mappings.get(cid) or tax.role_overrides.get(cid) or role_to_category(cid) or "otros"
            if target not in terms_acc:
                target = "otros"
            for t in (c.get("terms") or []):
                tt = str(t).strip()
                if tt:
                    terms_acc[target].add(tt)

        # Also add explicit taxonomy terms for preserved clusters if missing.
        for cid in tax.preserve:
            if cid in tax.categories:
                continue
            if cid not in existing_clusters and cid not in terms_acc:
                terms_acc[cid] = set()

        if dry_run:
            per: dict[str, int] = {}
            for p in prompts:
                pid = p["prompt_id"]
                if pid in delete_ids:
                    continue
                tgt = targets.get(pid) or "otros"
                per[tgt] = per.get(tgt, 0) + 1
            stats["per_category_active"] = per
            stats["moved_prompts"] = sum(
                1
                for p in prompts
                if p["prompt_id"] not in delete_ids
                and (p.get("cluster") or "").strip() != targets.get(p["prompt_id"])
            )
            return stats

        # Apply: upsert clusters
        for cid, meta in tax.categories.items():
            upsert_cluster(
                conn,
                cluster_id=cid,
                label=meta["label"],
                terms=sorted(terms_acc.get(cid, set())),
                sort_order=meta.get("sort_order") or 0,
            )
            stats["created_clusters"] += 1

        # Ensure preserved clusters exist (label/terms unchanged if already present).
        for cid in tax.preserve:
            if cid in tax.categories:
                continue
            existing = get_cluster(conn, cid)
            if existing:
                continue
            upsert_cluster(conn, cluster_id=cid, label=cid.replace("-", " ").title(), terms=[])
            stats["created_clusters"] += 1

        # Delete deduped prompts.
        if delete_ids:
            placeholders = ",".join("?" * len(delete_ids))
            stats["deleted_prompts"] += execute(
                conn,
                f"DELETE FROM prompts WHERE prompt_id IN ({placeholders})",
                tuple(sorted(delete_ids)),
            ).rowcount

        # Move prompts.
        for pid, target in targets.items():
            row = fetch_one(conn, "SELECT cluster FROM prompts WHERE prompt_id = ?", (pid,))
            if not row:
                continue
            cur = (row.get("cluster") or "").strip()
            if cur == target:
                continue
            execute(conn, "UPDATE prompts SET cluster = ? WHERE prompt_id = ?", (target, pid))
            stats["moved_prompts"] += 1

        # Trim clusters table to canonical + preserved only.
        keep = sorted(set(tax.categories.keys()) | tax.preserve)
        placeholders = ",".join("?" * len(keep))
        stats["deleted_clusters"] = execute(
            conn,
            f"DELETE FROM clusters WHERE cluster_id NOT IN ({placeholders})",
            tuple(keep),
        ).rowcount

        if backfill_facts:
            # Backfill facts for moved prompts (only those still present).
            moved = [(pid, tgt) for pid, tgt in targets.items()]
            for pid, tgt in moved:
                execute(conn, "UPDATE serp_aio SET cluster = ? WHERE prompt_id = ?", (tgt, pid))
                execute(conn, "UPDATE serp_organic SET cluster = ? WHERE prompt_id = ?", (tgt, pid))
                execute(conn, "UPDATE llm_responses SET cluster = ? WHERE prompt_id = ?", (tgt, pid))

        # Recompute per-category active counts (post-apply).
        per_rows = fetch_all(
            conn,
            """
            SELECT cluster, COUNT(*) AS n
            FROM prompts
            WHERE status = 'active'
            GROUP BY cluster
            """,
        )
        stats["per_category_active"] = {r["cluster"]: int(r["n"]) for r in per_rows}

    return stats


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="aeo.cluster_consolidate")
    parser.add_argument(
        "--taxonomy",
        default="cluster_taxonomy.yaml",
        help="Taxonomy YAML filename inside config_dir, or a full path",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print stats without writing")
    parser.add_argument("--apply", action="store_true", help="Apply consolidation to the database")
    parser.add_argument(
        "--backfill-facts",
        action="store_true",
        help="Also rewrite cluster in serp_aio/serp_organic/llm_responses for moved prompts",
    )
    args = parser.parse_args(argv)

    if not args.dry_run and not args.apply:
        parser.error("one of --dry-run or --apply is required")
    if args.apply:
        init_db()

    # Allow passing either a filename in config_dir or an absolute/relative path.
    taxonomy_path: str | Path
    candidate = Path(args.taxonomy)
    if candidate.exists():
        taxonomy_path = candidate
    else:
        taxonomy_path = str(get_settings().config_dir / args.taxonomy)

    stats = consolidate(
        taxonomy_path=taxonomy_path,
        dry_run=bool(args.dry_run),
        backfill_facts=bool(args.backfill_facts),
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

