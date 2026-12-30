"""Tests for CSV exports, duplicates, forecast, and playbook helpers."""

from __future__ import annotations

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "sprint_bc.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import db_session, init_db, migrate_db
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    migrate_db()
    with db_session() as c:
        yield c
    clear_settings_cache()


def test_prompts_csv_and_duplicates(conn):
    from aeo.db import upsert_prompt
    from aeo.exports_csv import prompts_csv
    from aeo.prompts_ops import duplicate_prompt, find_duplicate_prompts

    upsert_prompt(conn, prompt_id="a1", cluster="brand", text="Contratar devops freelance", ptype="serp")
    upsert_prompt(conn, prompt_id="a2", cluster="brand", text="contratar devops freelance!", ptype="serp")
    csv_text = prompts_csv(conn)
    assert "prompt_id" in csv_text
    assert "a1" in csv_text

    groups = find_duplicate_prompts(conn)
    assert groups
    assert groups[0]["count"] >= 2

    def _next(c, cluster):
        return "man_brand_001"

    out = duplicate_prompt(conn, "a1", new_id_fn=_next)
    assert out["prompt_id"] == "man_brand_001"
    assert out["duplicated_from"] == "a1"


def test_forecast_defaults(conn):
    from aeo.forecast import build_executive_forecast, get_vp_targets

    targets = get_vp_targets()
    assert 0 < targets["vp_sov_target"] <= 1
    payload = build_executive_forecast(conn, grain="week", periods=8, horizon=4)
    assert "forecast" in payload
    assert len(payload["forecast"]["citation_sov"]) == 4


def test_competitors_csv_headers(conn):
    from aeo.competitors import create_competitor
    from aeo.exports_csv import competitors_csv

    create_competitor(conn, "rival.example", name="Rival", status="tracked")
    text = competitors_csv(conn, status="tracked")
    assert "domain" in text
    assert "rival.example" in text
