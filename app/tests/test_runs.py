from __future__ import annotations

import pytest

from aeo.run import LLM_ENGINES, plan_run, plan_to_dict, resolve_prompts, run_id_for_mode


def test_run_id_manual_unique():
    a = run_id_for_mode("serp", manual=True)
    b = run_id_for_mode("serp", manual=True)
    assert a.startswith("serp-manual-")
    assert a != b


def test_plan_run_all_active(tmp_path, monkeypatch):
    db = tmp_path / "plan.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import db_session, init_db, upsert_prompt

    init_db()
    with db_session() as conn:
        upsert_prompt(
            conn,
            prompt_id="t1",
            cluster="backend",
            text="test serp query",
            ptype="serp",
        )
        upsert_prompt(
            conn,
            prompt_id="t2",
            cluster="backend",
            text="test chat question?",
            ptype="chat",
        )

    plan = plan_run("all", scope="all", manual=True)
    assert plan.n_serp == 1
    assert plan.n_llm == len(LLM_ENGINES)
    assert plan.cost_estimated_usd > 0
    payload = plan_to_dict(plan)
    assert payload["n_prompts"] == 2
    assert "within_monthly_budget" in payload


def test_plan_run_cluster_scope(tmp_path, monkeypatch):
    db = tmp_path / "plan2.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import db_session, init_db, upsert_prompt

    init_db()
    with db_session() as conn:
        upsert_prompt(conn, prompt_id="c1", cluster="frontend", text="react devs", ptype="both")
        upsert_prompt(conn, prompt_id="c2", cluster="backend", text="java devs", ptype="serp")

    plan = plan_run("serp", scope="cluster", cluster="frontend", manual=True)
    assert plan.n_serp == 1
    assert len(plan.prompts) == 1


def test_resolve_prompts_unknown_id(tmp_path, monkeypatch):
    db = tmp_path / "plan3.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import init_db

    init_db()
    with pytest.raises(ValueError, match="Unknown"):
        resolve_prompts(prompt_ids=["missing_id"])
