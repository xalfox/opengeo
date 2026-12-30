"""
Run SERP ingestion in small batches (cluster or prompt chunks).

Designed for local/dev use until production deploy: resilient to reboots,
per-prompt errors, and long DataForSEO queues.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from datetime import date
from typing import Any

from aeo.clusters import display_cluster_label, label_map, list_clusters
from aeo.db import db_session, fetch_all, get_run, release_stale_running_runs
from aeo.run import run_pipeline

logger = logging.getLogger(__name__)


def pending_serp_prompt_ids(
    conn,
    *,
    cluster_id: str,
    skip_snapshot_date: str | None = None,
) -> list[str]:
    query = """
        SELECT p.prompt_id
        FROM prompts p
        WHERE p.status = 'active'
          AND p.type IN ('serp', 'both')
          AND COALESCE(p.cluster, '') = ?
    """
    params: list[Any] = [cluster_id]
    if skip_snapshot_date:
        query += """
          AND p.prompt_id NOT IN (
            SELECT prompt_id FROM serp_aio WHERE snapshot_date = ?
          )
        """
        params.append(skip_snapshot_date)
    query += " ORDER BY p.prompt_id"
    return [row["prompt_id"] for row in fetch_all(conn, query, tuple(params))]


def plan_batches(
    *,
    skip_today: bool = True,
    cluster_filter: str | None = None,
    max_batch_size: int = 0,
) -> list[dict[str, Any]]:
    skip_date = date.today().isoformat() if skip_today else None
    with db_session() as conn:
        labels = label_map(conn)
        catalog = list_clusters(conn)
        cluster_ids = [c["id"] for c in catalog if not c.get("virtual")]
        if cluster_filter:
            cluster_ids = [cluster_filter]

        batches: list[dict[str, Any]] = []
        for cid in cluster_ids:
            pending = pending_serp_prompt_ids(conn, cluster_id=cid, skip_snapshot_date=skip_date)
            if not pending:
                continue
            label = display_cluster_label(cid, labels)
            if max_batch_size and len(pending) > max_batch_size:
                for i in range(0, len(pending), max_batch_size):
                    chunk = pending[i : i + max_batch_size]
                    batches.append(
                        {
                            "cluster": cid,
                            "label": label,
                            "prompt_ids": chunk,
                        }
                    )
            else:
                batches.append({"cluster": cid, "label": label, "prompt_ids": pending})
        return batches


async def run_batches(
    batches: list[dict[str, Any]],
    *,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    total = len(batches)
    for idx, batch in enumerate(batches, start=1):
        label = batch["label"]
        pids = batch["prompt_ids"]
        header = f"[{idx}/{total}] {label} ({len(pids)} prompts)"
        if dry_run:
            logger.info("DRY RUN %s → %s", header, ", ".join(pids))
            results.append({"batch": batch, "status": "dry_run"})
            continue

        logger.info("Starting %s", header)
        try:
            run_id = await run_pipeline(
                mode="serp",
                force=True,
                prompt_ids=pids,
                cluster=batch["cluster"] or None,
                manual=True,
            )
            with db_session() as conn:
                row = get_run(conn, run_id)
            status = (row or {}).get("status", "unknown")
            serp = (row or {}).get("n_serp_calls", 0)
            logger.info("Finished %s → run_id=%s status=%s serp=%s", header, run_id, status, serp)
            results.append(
                {
                    "batch": batch,
                    "run_id": run_id,
                    "status": status,
                    "n_serp_calls": serp,
                }
            )
        except Exception as exc:
            logger.exception("Batch failed %s: %s", header, exc)
            results.append({"batch": batch, "status": "error", "error": str(exc)})
    return results


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(
        prog="aeo.batch_serp",
        description="Run SERP in small batches (cluster or prompt chunks)",
    )
    parser.add_argument("--cluster", help="Only run this cluster id")
    parser.add_argument("--max-batch-size", type=int, default=0, help="Split into chunks of N prompts")
    parser.add_argument("--include-today", action="store_true", help="Re-run prompts already ingested today")
    parser.add_argument("--dry-run", action="store_true", help="Print batches without calling DataForSEO")
    parser.add_argument(
        "--release-stale",
        action="store_true",
        default=True,
        help="Release stuck running rows before starting (default: on)",
    )
    parser.add_argument("--no-release-stale", action="store_false", dest="release_stale")
    args = parser.parse_args()

    if args.release_stale:
        with db_session() as conn:
            released = release_stale_running_runs(conn)
        if released:
            logger.warning("Released stale runs: %s", ", ".join(released))

    batches = plan_batches(
        skip_today=not args.include_today,
        cluster_filter=args.cluster,
        max_batch_size=args.max_batch_size,
    )
    if not batches:
        logger.info("No pending SERP prompts for selected scope.")
        return

    pending_total = sum(len(b["prompt_ids"]) for b in batches)
    logger.info("%d batch(es), %d prompt(s) pending", len(batches), pending_total)

    results = asyncio.run(run_batches(batches, dry_run=args.dry_run))
    ok = sum(1 for r in results if r.get("status") in ("ok", "partial"))
    err = sum(1 for r in results if r.get("status") == "error")
    logger.info("Done: %d ok/partial, %d errors, %d total batches", ok, err, len(results))


if __name__ == "__main__":
    main()
