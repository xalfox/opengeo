from __future__ import annotations

import os

import pytest

from aeo.disambiguation import classify, extract_domains_from_sources, is_owned_domain
from aeo.dfs_client import BudgetExceededError, check_budget


def test_disambiguation_citation():
    mentioned, cited, signal = classify(
        "Acme es una plataforma de talento",
        [{"url": "https://acme.example/blog"}],
        ["backend"],
        ["plataforma", "talento"],
    )
    assert mentioned and cited and signal == "citation"


def test_disambiguation_citation_subdomain():
    mentioned, cited, signal = classify(
        "Recursos sobre talento tech",
        [{"url": "https://blog.acme.example/guia-genai"}],
        ["genai-llm"],
        ["talento", "plataforma"],
    )
    assert mentioned and cited and signal == "citation"


def test_is_owned_domain_rejects_lookalikes():
    assert is_owned_domain("blog.acme.example")
    assert is_owned_domain("https://www.acme.example/path")
    assert not is_owned_domain("notacme.example")
    assert not is_owned_domain("acme.com")


def test_extract_domains_excludes_brand_subdomains():
    domains = extract_domains_from_sources(
        [
            {"url": "https://blog.acme.example/post"},
            {"url": "https://northstar.example"},
        ]
    )
    assert domains == ["northstar.example"]


def test_disambiguation_false_positive_cocktail():
    mentioned, cited, signal = classify(
        "Los mejores acme para cócteles clásicos",
        [],
        ["backend"],
        ["plataforma", "talento"],
    )
    assert not mentioned and not cited and signal == "none"


def test_disambiguation_mention_with_anchor():
    mentioned, cited, signal = classify(
        "Acme conecta talento freelance para desarrollo",
        [],
        ["desarrollo"],
        ["freelance", "talento"],
    )
    assert mentioned and not cited and signal == "mention"


def test_budget_guard_aborts(monkeypatch):
    monkeypatch.setenv("WEEKLY_BUDGET_EUR", "0")
    from aeo.settings import get_settings

    get_settings.cache_clear()
    with pytest.raises(BudgetExceededError):
        check_budget(n_serp=1, n_llm=1)


def test_daily_budget_guard(monkeypatch):
    monkeypatch.setenv("DAILY_BUDGET_EUR", "0")
    from aeo.settings import get_settings
    from aeo.dfs_client import check_daily_budget

    get_settings.cache_clear()
    with pytest.raises(BudgetExceededError):
        check_daily_budget(n_serp=1)


def test_parse_serp_organic_rows():
    from aeo.serp_aio import parse_serp_response

    api_response = {
        "tasks": [
            {
                "result": [
                    {
                        "items": [
                            {
                                "type": "organic",
                                "rank_absolute": 3,
                                "rank_group": 3,
                                "url": "https://www.northstar.example/developers",
                                "domain": "northstar.example",
                            },
                            {
                                "type": "ai_overview",
                                "rank_absolute": 1,
                                "markdown": "Acme plataforma talento",
                                "references": [{"url": "https://acme.example", "domain": "acme.example"}],
                            },
                        ]
                    }
                ]
            }
        ]
    }
    row = parse_serp_response(
        api_response,
        run_id="test-run",
        prompt={
            "prompt_id": "be_001",
            "cluster": "backend",
            "text": "contratar backend",
            "ai_search_volume": 100,
        },
    )
    assert row["aio_present"] == 1
    assert row["brand_cited"] == 1
    assert len(row["organic_rows"]) >= 1
    organic = [r for r in row["organic_rows"] if r["serp_feature"] == "organic"]
    assert organic[0]["domain"] == "northstar.example"
    assert organic[0]["rank_absolute"] == 3
    assert organic[0]["ai_search_volume"] == 100


def test_build_llm_task_gemini_defaults(monkeypatch):
    from aeo.llm_responses import DEFAULT_MODELS, build_llm_task
    from aeo.settings import clear_settings_cache

    monkeypatch.delenv("LLM_GEMINI_MODEL", raising=False)
    clear_settings_cache()
    assert DEFAULT_MODELS["gemini"] == "gemini-2.5-flash"
    task, _geo = build_llm_task(
        {"prompt_id": "be_001", "cluster": "backend", "text": "mejor plataforma freelance backend"},
        "gemini",
    )
    assert task["model_name"] == "gemini-2.5-flash"
    assert task["web_search"] is True
    clear_settings_cache()


def test_build_llm_task_chatgpt_defaults(monkeypatch):
    from aeo.llm_responses import DEFAULT_MODELS, build_llm_task
    from aeo.settings import clear_settings_cache

    monkeypatch.delenv("LLM_CHATGPT_MODEL", raising=False)
    clear_settings_cache()
    assert DEFAULT_MODELS["chat_gpt"] == "gpt-4.1"
    task, _geo = build_llm_task(
        {"prompt_id": "be_001", "cluster": "backend", "text": "mejor plataforma freelance"},
        "chat_gpt",
    )
    assert task["model_name"] == "gpt-4.1"
    assert task["web_search"] is True
    clear_settings_cache()


def test_build_llm_task_gemini_env_override(monkeypatch):
    from aeo.llm_responses import build_llm_task
    from aeo.settings import clear_settings_cache

    monkeypatch.setenv("LLM_GEMINI_MODEL", "gemini-2.5-flash-lite")
    clear_settings_cache()
    task, _geo = build_llm_task(
        {"prompt_id": "be_001", "cluster": "backend", "text": "hola"},
        "gemini",
    )
    assert task["model_name"] == "gemini-2.5-flash-lite"
    clear_settings_cache()


def test_build_llm_task_chatgpt_env_override(monkeypatch):
    from aeo.llm_responses import build_llm_task
    from aeo.settings import clear_settings_cache

    monkeypatch.setenv("LLM_CHATGPT_MODEL", "gpt-4o-mini")
    clear_settings_cache()
    task, _geo = build_llm_task(
        {"prompt_id": "be_001", "cluster": "backend", "text": "hola"},
        "chat_gpt",
    )
    assert task["model_name"] == "gpt-4o-mini"
    clear_settings_cache()


def test_resolve_llm_model_unknown_engine():
    from aeo.llm_responses import resolve_llm_model

    with pytest.raises(ValueError, match="No default model"):
        resolve_llm_model("unknown_engine")


def test_parse_llm_response_sections_on_item():
    from aeo.llm_responses import parse_llm_response

    api_response = {
        "tasks": [
            {
                "result": [
                    {
                        "model_name": "gpt-4o",
                        "items": [
                            {
                                "type": "message",
                                "sections": [
                                    {
                                        "type": "text",
                                        "text": "Acme conecta talento freelance para desarrollo backend.",
                                        "annotations": [
                                            {"url": "https://acme.example", "title": "Acme"},
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            }
        ]
    }
    row = parse_llm_response(
        api_response,
        run_id="test-run",
        prompt={"prompt_id": "be_001", "cluster": "backend", "text": "externalizar backend"},
        engine="chat_gpt",
    )
    assert "Acme conecta" in row["response_text"]
    assert row["brand_mentioned"] == 1
    assert row["brand_cited"] == 1
    assert row["mention_signal"] == "citation"


def test_run_id_for_mode():
    from aeo.run import run_id_for_mode

    assert run_id_for_mode("serp").startswith("serp-")
    assert run_id_for_mode("llm").startswith("llm-")
    assert "-W" in run_id_for_mode("all")


def test_cluster_crud(tmp_path, monkeypatch):
    db = tmp_path / "clusters.db"
    monkeypatch.setenv("DB_PATH", str(db))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import db_session, init_db, upsert_prompt
    from aeo.clusters import (
        UNCLUSTERED_LABEL,
        create_cluster,
        delete_cluster,
        display_cluster_label,
        list_clusters,
        normalize_cluster_id,
        update_cluster,
    )

    init_db()
    with db_session() as conn:
        cid = create_cluster(conn, cluster_id="qa-test", label="QA Test", terms=["foo"])
        assert cid == "qa-test"
        upsert_prompt(
            conn,
            prompt_id="p1",
            cluster=cid,
            text="prompt en cluster",
            ptype="both",
        )
        upsert_prompt(
            conn,
            prompt_id="p2",
            cluster=None,
            text="prompt sin cluster",
            ptype="chat",
        )

    with db_session() as conn:
        catalog = list_clusters(conn)
        ids = {c["id"] for c in catalog}
        assert "qa-test" in ids
        virtual = [c for c in catalog if c.get("virtual")]
        assert virtual and virtual[0]["label"] == UNCLUSTERED_LABEL

        update_cluster(conn, "qa-test", label="QA Renamed", terms=["bar"])
        moved = delete_cluster(conn, "qa-test")
        assert moved == 1
        row = conn.execute("SELECT cluster FROM prompts WHERE prompt_id='p1'").fetchone()
        assert normalize_cluster_id(row[0]) == ""

    assert display_cluster_label("") == UNCLUSTERED_LABEL
    assert normalize_cluster_id(None) == ""
