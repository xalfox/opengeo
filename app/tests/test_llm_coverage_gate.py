"""Weekly LLM must not silently measure a subset of the catalog."""

from aeo.llm_coverage import catalog_llm_prompt_count


def test_catalog_count_includes_brand(tmp_path, monkeypatch):
    db = tmp_path / "cov.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import db_session, init_db, upsert_prompt
    from aeo.llm_coverage import _eligible_count

    init_db()
    with db_session() as conn:
        upsert_prompt(
            conn,
            prompt_id="p-brand",
            text="brand q",
            ptype="chat",
            cluster="brand",
            status="active",
            cohort="d2_base",
        )
        upsert_prompt(
            conn,
            prompt_id="p-nb",
            text="nonbrand q",
            ptype="both",
            cluster="hr",
            status="active",
            cohort="d2_base",
        )
        assert catalog_llm_prompt_count(conn) == 2
        assert _eligible_count(conn) == 1  # brand excluded from expansion pool


def test_weekly_gate_raises_on_short_plan(monkeypatch, tmp_path):
    db = tmp_path / "gate.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import db_session, init_db, upsert_prompt
    from aeo import run as run_mod

    init_db()
    with db_session() as conn:
        for i in range(5):
            upsert_prompt(
                conn,
                prompt_id=f"p{i}",
                text=f"q{i}",
                ptype="chat",
                cluster="hr",
                status="active",
                cohort="d2_base",
            )

    class FakePlan:
        run_id = "2026-W99"
        market_id = "es"
        prompts = [{"prompt_id": "p0", "type": "chat"}, {"prompt_id": "p1", "type": "chat"}]
        serp_prompts: list = []
        llm_prompts = prompts
        n_serp = 0
        n_llm = 6
        scope = "all"
        cluster = None
        prompt_ids = ["p0", "p1"]
        source_run_id = None
        cost_estimated_usd = 0.1

    monkeypatch.setattr(run_mod, "plan_run", lambda *a, **k: FakePlan())
    monkeypatch.setattr(run_mod, "run_exists", lambda *a, **k: False)
    monkeypatch.setattr(run_mod, "get_running_run", lambda *a, **k: None)
    monkeypatch.setattr(run_mod, "release_stale_running_runs", lambda *a, **k: None)

    import asyncio

    with __import__("pytest").raises(RuntimeError, match="Cobertura LLM incompleta"):
        asyncio.run(run_mod.run_pipeline(mode="llm", schedule="weekly", skip_budget=True))
