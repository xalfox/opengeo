from __future__ import annotations

import argparse
import logging
import sys

from aeo.clusters import upsert_cluster
from aeo.db import db_session, execute, fetch_all, fetch_one, init_db, upsert_prompt
from aeo.generate import run_generate
from aeo.settings import load_prompts_config

logger = logging.getLogger(__name__)


def import_prompts(if_empty: bool = False) -> int:
    cfg = load_prompts_config()
    count = 0
    with db_session() as conn:
        if if_empty:
            row = fetch_one(conn, "SELECT COUNT(*) AS n FROM prompts")
            existing = int((row or {}).get("n") or 0)
            if existing > 0:
                logger.info("Prompts table not empty (%d rows), skipping import", existing)
                return 0

        for cluster in cfg.get("clusters") or []:
            cluster_id = cluster["id"]
            upsert_cluster(
                conn,
                cluster_id=cluster_id,
                label=cluster.get("label") or cluster_id.replace("-", " ").title(),
                terms=cluster.get("terms") or [],
            )
            for prompt in cluster.get("prompts") or []:
                upsert_prompt(
                    conn,
                    prompt_id=prompt["id"],
                    cluster=cluster_id,
                    text=prompt["text"],
                    ptype=prompt["type"],
                    status="active",
                    source="manual",
                    ai_search_volume=prompt.get("ai_search_volume"),
                )
                count += 1
    logger.info("Imported %d prompts", count)
    return count


def sync_prompts() -> int:
    cfg = load_prompts_config()
    yaml_ids: set[str] = set()
    count = 0
    with db_session() as conn:
        for cluster in cfg.get("clusters") or []:
            cluster_id = cluster["id"]
            upsert_cluster(
                conn,
                cluster_id=cluster_id,
                label=cluster.get("label") or cluster_id.replace("-", " ").title(),
                terms=cluster.get("terms") or [],
            )
            for prompt in cluster.get("prompts") or []:
                yaml_ids.add(prompt["id"])
                upsert_prompt(
                    conn,
                    prompt_id=prompt["id"],
                    cluster=cluster["id"],
                    text=prompt["text"],
                    ptype=prompt["type"],
                    status="active",
                    source="manual",
                )
                count += 1

        rows = fetch_all(conn, "SELECT prompt_id FROM prompts WHERE status = 'active' AND source = 'manual'")
        for row in rows:
            if row["prompt_id"] not in yaml_ids:
                execute(
                    conn,
                    "UPDATE prompts SET status = 'archived' WHERE prompt_id = ?",
                    (row["prompt_id"],),
                )
    return count


def list_prompts(cluster: str | None = None, status: str | None = None) -> None:
    query = "SELECT prompt_id, cluster, type, status, ai_search_volume, substr(text,1,80) AS text FROM prompts WHERE 1=1"
    params: list[str] = []
    if cluster:
        query += " AND cluster = ?"
        params.append(cluster)
    if status:
        query += " AND status = ?"
        params.append(status)
    query += " ORDER BY cluster, prompt_id"
    with db_session() as conn:
        rows = fetch_all(conn, query, tuple(params))
    for row in rows:
        print(f"{row['prompt_id']:20} {row['cluster']:16} {row['type']:5} {row['status']:10} vol={row['ai_search_volume']}  {row['text']}")


def set_status(prompt_id: str, status: str) -> None:
    with db_session() as conn:
        execute(conn, "UPDATE prompts SET status = ? WHERE prompt_id = ?", (status, prompt_id))


def promote(prompt_id: str) -> None:
    with db_session() as conn:
        execute(
            conn,
            "UPDATE prompts SET status = 'active' WHERE prompt_id = ? AND status = 'candidate'",
            (prompt_id,),
        )


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="aeo.prompts")
    sub = parser.add_subparsers(dest="command", required=True)

    p_import = sub.add_parser("import")
    p_import.add_argument("--if-empty", action="store_true")

    sub.add_parser("sync")

    p_list = sub.add_parser("list")
    p_list.add_argument("--cluster")
    p_list.add_argument("--status")

    p_act = sub.add_parser("activate")
    p_act.add_argument("prompt_id")

    p_deact = sub.add_parser("deactivate")
    p_deact.add_argument("prompt_id")

    p_gen = sub.add_parser("generate")
    p_gen.add_argument("--cluster", required=True)
    p_gen.add_argument("--top", type=int, default=15)

    p_promote = sub.add_parser("promote")
    p_promote.add_argument("prompt_id")

    args = parser.parse_args(argv)

    if args.command == "import":
        import_prompts(if_empty=args.if_empty)
    elif args.command == "sync":
        sync_prompts()
    elif args.command == "list":
        list_prompts(cluster=args.cluster, status=args.status)
    elif args.command == "activate":
        set_status(args.prompt_id, "active")
    elif args.command == "deactivate":
        set_status(args.prompt_id, "archived")
    elif args.command == "generate":
        run_generate(args.cluster, args.top)
    elif args.command == "promote":
        promote(args.prompt_id)


if __name__ == "__main__":
    main()
