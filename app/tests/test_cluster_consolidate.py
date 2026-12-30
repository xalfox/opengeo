"""Tests for cluster taxonomy consolidation."""

from __future__ import annotations

from pathlib import Path

import pytest

from aeo.cluster_consolidate import _load_taxonomy, _resolve_target_cluster, consolidate
from aeo.cluster_consolidate import role_to_category
from aeo.settings import clear_settings_cache

TAXONOMY_PATH = Path(__file__).resolve().parent.parent / "config" / "cluster_taxonomy.yaml"


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    clear_settings_cache()
    yield
    clear_settings_cache()


def test_role_to_category_samples():
    # Without a proprietary roadmap file, unmapped roles fall back to otros.
    assert role_to_category("") == "otros"
    assert role_to_category("unknown-role-xyz") == "otros"
    tax = _load_taxonomy(TAXONOMY_PATH)
    # Overrides/legacy still resolve through consolidate helpers.
    if "machine-learning-engineer" in tax.role_overrides:
        assert role_to_category("machine-learning-engineer") == tax.role_overrides["machine-learning-engineer"]


def test_resolve_target_cluster_overrides_and_legacy():
    tax = _load_taxonomy(TAXONOMY_PATH)
    assert _resolve_target_cluster(tax, "brand") == "brand"
    assert _resolve_target_cluster(tax, "genericos") == "genericos"
    assert _resolve_target_cluster(tax, "backend") == "software-engineering"
    assert _resolve_target_cluster(tax, "contact-center") == "otros"
    assert _resolve_target_cluster(tax, "machine-learning-engineer") == "ai-ml"
    assert _resolve_target_cluster(tax, "blockchain-web3-developer") == "otros"
    assert _resolve_target_cluster(tax, "full-stack-developer") == "software-engineering"
    assert _resolve_target_cluster(tax, "") == "otros"


def test_consolidate_dry_run_no_mutation(tmp_path, monkeypatch):
    db = tmp_path / "consolidate_dry.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)

    from aeo.clusters import upsert_cluster
    from aeo.db import db_session, fetch_all, init_db, upsert_prompt

    init_db()
    with db_session() as conn:
        upsert_cluster(conn, cluster_id="brand", label="Brand", terms=[])
        upsert_cluster(conn, cluster_id="full-stack-developer", label="Full Stack", terms=["react"])
        upsert_prompt(
            conn,
            prompt_id="h2_full-stack-developer_001",
            cluster="full-stack-developer",
            text="desarrollador full stack",
            ptype="serp",
            status="active",
            source="roadmap_h2_2026",
        )

    before = None
    with db_session() as conn:
        before = fetch_all(conn, "SELECT cluster FROM prompts WHERE prompt_id = ?", ("h2_full-stack-developer_001",))

    stats = consolidate(taxonomy_path=TAXONOMY_PATH, dry_run=True)
    assert stats["dry_run"] is True
    assert stats["per_category_active"].get("software-engineering", 0) >= 1

    with db_session() as conn:
        after = fetch_all(conn, "SELECT cluster FROM prompts WHERE prompt_id = ?", ("h2_full-stack-developer_001",))
    assert before == after


def test_consolidate_apply_moves_and_trims_clusters(tmp_path, monkeypatch):
    db = tmp_path / "consolidate_apply.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)

    from aeo.clusters import upsert_cluster
    from aeo.db import db_session, fetch_all, fetch_one, init_db, upsert_prompt

    init_db()
    with db_session() as conn:
        upsert_cluster(conn, cluster_id="brand", label="Brand", terms=[])
        upsert_cluster(conn, cluster_id="genericos", label="Genericos", terms=[])
        upsert_cluster(conn, cluster_id="full-stack-developer", label="Full Stack", terms=[])
        upsert_cluster(conn, cluster_id="backend", label="Backend", terms=["java"])
        upsert_prompt(
            conn,
            prompt_id="brand_001",
            cluster="brand",
            text="acme",
            ptype="serp",
            status="active",
            source="manual",
        )
        upsert_prompt(
            conn,
            prompt_id="h2_full-stack-developer_001",
            cluster="full-stack-developer",
            text="desarrollador full stack",
            ptype="serp",
            status="active",
            source="roadmap_h2_2026",
        )
        upsert_prompt(
            conn,
            prompt_id="be_001",
            cluster="backend",
            text="contratar backend",
            ptype="serp",
            status="active",
            source="manual",
        )

    stats = consolidate(taxonomy_path=TAXONOMY_PATH, dry_run=False)
    assert stats["moved_prompts"] >= 2
    assert stats["deleted_clusters"] >= 2

    with db_session() as conn:
        row = fetch_one(
            conn,
            "SELECT cluster FROM prompts WHERE prompt_id = 'h2_full-stack-developer_001'",
        )
        assert row["cluster"] == "software-engineering"
        legacy = fetch_one(conn, "SELECT cluster FROM prompts WHERE prompt_id = 'be_001'")
        assert legacy["cluster"] == "software-engineering"
        brand = fetch_one(conn, "SELECT cluster FROM prompts WHERE prompt_id = 'brand_001'")
        assert brand["cluster"] == "brand"
        clusters = {r["cluster_id"] for r in fetch_all(conn, "SELECT cluster_id FROM clusters")}
        assert "full-stack-developer" not in clusters
        assert "backend" not in clusters
        assert "software-engineering" in clusters


def test_consolidate_dedupes_same_text_in_category(tmp_path, monkeypatch):
    db = tmp_path / "consolidate_dedup.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)

    from aeo.clusters import upsert_cluster
    from aeo.db import db_session, fetch_all, init_db, upsert_prompt

    init_db()
    with db_session() as conn:
        upsert_cluster(conn, cluster_id="backend-developer", label="Backend Dev", terms=[])
        upsert_cluster(conn, cluster_id="java-developer", label="Java Dev", terms=[])
        upsert_prompt(
            conn,
            prompt_id="h2_backend-developer_001",
            cluster="backend-developer",
            text="desarrollador backend",
            ptype="serp",
            status="active",
            source="roadmap_h2_2026",
        )
        upsert_prompt(
            conn,
            prompt_id="h2_java-developer_001",
            cluster="java-developer",
            text="desarrollador backend",
            ptype="serp",
            status="active",
            source="roadmap_h2_2026",
        )

    stats = consolidate(taxonomy_path=TAXONOMY_PATH, dry_run=False)
    assert stats["deduped_prompts"] == 1
    assert stats["deleted_prompts"] == 1

    with db_session() as conn:
        rows = fetch_all(
            conn,
            "SELECT prompt_id FROM prompts WHERE text = 'desarrollador backend' AND status = 'active'",
        )
        assert len(rows) == 1
        assert rows[0]["prompt_id"] in {"h2_backend-developer_001", "h2_java-developer_001"}


def test_consolidate_backfill_facts(tmp_path, monkeypatch):
    db = tmp_path / "consolidate_facts.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)

    from aeo.clusters import upsert_cluster
    from aeo.db import db_session, execute, fetch_one, init_db, upsert_prompt

    init_db()
    with db_session() as conn:
        upsert_cluster(conn, cluster_id="devops-engineer", label="DevOps", terms=[])
        upsert_prompt(
            conn,
            prompt_id="h2_devops-engineer_001",
            cluster="devops-engineer",
            text="devops engineer",
            ptype="serp",
            status="active",
            source="roadmap_h2_2026",
        )
        execute(
            conn,
            """
            INSERT INTO serp_aio (
              run_id, prompt_id, cluster, snapshot_date, aio_present, references_json
            )
            VALUES ('run1', 'h2_devops-engineer_001', 'devops-engineer', '2026-01-01', 0, '[]')
            """,
        )

    consolidate(taxonomy_path=TAXONOMY_PATH, dry_run=False, backfill_facts=True)

    with db_session() as conn:
        fact = fetch_one(
            conn,
            "SELECT cluster FROM serp_aio WHERE prompt_id = 'h2_devops-engineer_001'",
        )
        assert fact["cluster"] == "cloud-devops"
