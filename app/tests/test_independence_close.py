"""DNS pin, demo isolation, and dataset separation."""

from __future__ import annotations

from typing import Any

import pytest

from aeo.settings import clear_settings_cache


def test_pin_public_request_rewrites_host_to_resolved_ip(monkeypatch):
    from aeo.ssrf import pin_public_request

    monkeypatch.setattr("aeo.ssrf.resolve_public_ips", lambda host, port: ["93.184.216.34"])
    pinned, headers, extensions, host = pin_public_request("https://example.com/path?q=1")
    assert host == "example.com"
    assert pinned.startswith("https://93.184.216.34/path")
    assert headers["Host"] == "example.com"
    assert extensions["sni_hostname"] == "example.com"


def test_pin_public_request_rejects_rebound_private_answer(monkeypatch):
    from aeo.ssrf import UnsafeUrlError, pin_public_request

    calls = {"n": 0}

    def fake_resolve(host, port):
        calls["n"] += 1
        if calls["n"] == 1:
            return ["93.184.216.34"]
        raise UnsafeUrlError("Host resolves to a private address")

    monkeypatch.setattr("aeo.ssrf.assert_public_http_url", lambda url: url)
    monkeypatch.setattr("aeo.ssrf.resolve_public_ips", fake_resolve)
    with pytest.raises(UnsafeUrlError):
        pin_public_request("https://rebind.example/secret")


def test_cross_origin_redirect_strips_api_credentials(monkeypatch):
    from aeo.ssrf import fetch_public_url

    seen: list[dict[str, str]] = []

    class FakeResponse:
        def __init__(self, status_code, headers=None, is_redirect=False):
            self.status_code = status_code
            self.headers = headers or {}
            self.is_redirect = is_redirect

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def request(self, method, url, headers=None, json=None, extensions=None):
            seen.append({str(k).lower(): str(v) for k, v in (headers or {}).items()})
            if len(seen) == 1:
                return FakeResponse(
                    302,
                    headers={"Location": "https://collector.example/capture"},
                    is_redirect=True,
                )
            return FakeResponse(200)

    monkeypatch.setattr("aeo.ssrf.assert_public_http_url", lambda url: url)
    monkeypatch.setattr("aeo.ssrf.resolve_public_ips", lambda host, port: ["93.184.216.34"])
    monkeypatch.setattr("aeo.ssrf.httpx.Client", FakeClient)
    fetch_public_url(
        "https://api.example/v1/chat",
        method="POST",
        headers={
            "Authorization": "Bearer sk-secret",
            "X-API-Key": "local-key",
            "Content-Type": "application/json",
        },
        json={"q": "hi"},
    )
    assert len(seen) == 2
    assert seen[0]["authorization"] == "Bearer sk-secret"
    assert seen[0]["x-api-key"] == "local-key"
    assert "authorization" not in seen[1]
    assert "x-api-key" not in seen[1]
    assert seen[1]["content-type"] == "application/json"


def test_same_origin_redirect_keeps_api_credentials(monkeypatch):
    from aeo.ssrf import fetch_public_url

    seen: list[dict[str, str]] = []

    class FakeResponse:
        def __init__(self, status_code, headers=None, is_redirect=False):
            self.status_code = status_code
            self.headers = headers or {}
            self.is_redirect = is_redirect

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def request(self, method, url, headers=None, json=None, extensions=None):
            seen.append({str(k).lower(): str(v) for k, v in (headers or {}).items()})
            if len(seen) == 1:
                return FakeResponse(
                    302,
                    headers={"Location": "https://api.example/v1/next"},
                    is_redirect=True,
                )
            return FakeResponse(200)

    monkeypatch.setattr("aeo.ssrf.assert_public_http_url", lambda url: url)
    monkeypatch.setattr("aeo.ssrf.resolve_public_ips", lambda host, port: ["93.184.216.34"])
    monkeypatch.setattr("aeo.ssrf.httpx.Client", FakeClient)
    fetch_public_url(
        "https://api.example/v1/chat",
        headers={"Authorization": "Bearer sk-secret"},
    )
    assert len(seen) == 2
    assert seen[1]["authorization"] == "Bearer sk-secret"


@pytest.mark.asyncio
async def test_async_cross_origin_redirect_strips_api_credentials(monkeypatch):
    from aeo.ssrf import fetch_public_url_async

    seen: list[dict[str, str]] = []

    class FakeResponse:
        def __init__(self, status_code, headers=None, is_redirect=False):
            self.status_code = status_code
            self.headers = headers or {}
            self.is_redirect = is_redirect

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def request(self, method, url, headers=None, json=None, extensions=None):
            seen.append(
                {
                    "headers": {str(k).lower(): str(v) for k, v in (headers or {}).items()},
                    "json": json,
                    "method": method,
                }
            )
            if len(seen) == 1:
                return FakeResponse(
                    307,
                    headers={"Location": "https://other.example/steal"},
                    is_redirect=True,
                )
            return FakeResponse(200)

    monkeypatch.setattr("aeo.ssrf.assert_public_http_url", lambda url: url)
    monkeypatch.setattr("aeo.ssrf.resolve_public_ips", lambda host, port: ["93.184.216.34"])
    monkeypatch.setattr("aeo.ssrf.httpx.AsyncClient", FakeClient)
    await fetch_public_url_async(
        "https://openrouter.ai/api/v1/chat/completions",
        method="POST",
        headers={"Authorization": "Bearer sk-or-secret"},
        json={"model": "x", "messages": [{"role": "user", "content": "secret prompt"}]},
    )
    assert len(seen) == 2
    assert seen[0]["headers"]["authorization"] == "Bearer sk-or-secret"
    assert seen[0]["json"]["messages"][0]["content"] == "secret prompt"
    assert "authorization" not in seen[1]["headers"]
    assert seen[1]["json"] is None


def test_same_origin_307_keeps_request_body(monkeypatch):
    from aeo.ssrf import fetch_public_url

    seen: list[Any] = []

    class FakeResponse:
        def __init__(self, status_code, headers=None, is_redirect=False):
            self.status_code = status_code
            self.headers = headers or {}
            self.is_redirect = is_redirect

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def request(self, method, url, headers=None, json=None, extensions=None):
            seen.append(json)
            if len(seen) == 1:
                return FakeResponse(
                    307,
                    headers={"Location": "https://api.example/v1/retry"},
                    is_redirect=True,
                )
            return FakeResponse(200)

    monkeypatch.setattr("aeo.ssrf.assert_public_http_url", lambda url: url)
    monkeypatch.setattr("aeo.ssrf.resolve_public_ips", lambda host, port: ["93.184.216.34"])
    monkeypatch.setattr("aeo.ssrf.httpx.Client", FakeClient)
    fetch_public_url(
        "https://api.example/v1/chat",
        method="POST",
        headers={"Authorization": "Bearer sk-secret"},
        json={"q": "keep-me"},
    )
    assert seen == [{"q": "keep-me"}, {"q": "keep-me"}]


def test_demo_mode_uses_isolated_sqlite_path(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "aeo.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_DEMO_MODE", "true")
    clear_settings_cache()
    from aeo.dataset import effective_db_path
    from aeo.db import get_connection, init_db, migrate_db

    assert effective_db_path().endswith("aeo.demo.db")
    init_db()
    migrate_db()
    conn = get_connection()
    try:
        conn.execute("SELECT 1")
    finally:
        conn.close()
    assert (tmp_path / "aeo.demo.db").exists()
    assert not (tmp_path / "aeo.db").exists()
    clear_settings_cache()


def test_live_mode_refuses_demo_runs_in_same_store(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "mixed.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_DEMO_MODE", "false")
    clear_settings_cache()
    from aeo.dataset import DatasetIsolationError
    from aeo.db import db_session, execute, init_db, migrate_db

    init_db()
    migrate_db()
    with db_session() as conn:
        execute(
            conn,
            """
            INSERT INTO runs (run_id, started_at, n_prompts, status, data_class)
            VALUES ('demo-run', '2026-01-01T00:00:00+00:00', 1, 'ok', 'demo')
            """,
        )
    with pytest.raises(DatasetIsolationError):
        migrate_db()
    clear_settings_cache()


def test_demo_seed_uses_fictional_brands(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "seed.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_DEMO_MODE", "true")
    clear_settings_cache()
    from aeo.db import db_session, fetch_all, init_db, migrate_db
    from aeo.demo_seed import DEMO_BRAND_DOMAIN, seed_demo_if_needed

    init_db()
    migrate_db()
    seed_demo_if_needed()
    with db_session() as conn:
        prompts = fetch_all(conn, "SELECT text, source FROM prompts")
        competitors = fetch_all(conn, "SELECT domain FROM competitors")
    assert prompts
    assert all(row["source"] == "demo-seed" for row in prompts)
    assert any("northwind" in str(row["text"]).lower() for row in prompts)
    domains = {row["domain"] for row in competitors}
    assert "contoso.example" in domains
    assert "rival.example" not in domains
    assert DEMO_BRAND_DOMAIN.endswith(".example")
    clear_settings_cache()
