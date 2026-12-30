from __future__ import annotations

import httpx
import pytest

from aeo.url_resolve import (
    clear_resolve_cache,
    is_redirector_host,
    needs_redirect_resolution,
    normalize_citation,
    resolve_final_url,
)


GROUNDING_URL = (
    "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGDatacamp"
)
FINAL_URL = "https://www.datacamp.com/tutorial/python-ai"


@pytest.fixture(autouse=True)
def _clear_cache():
    clear_resolve_cache()
    yield
    clear_resolve_cache()


def test_is_redirector_host_vertex():
    assert is_redirector_host("vertexaisearch.cloud.google.com")
    assert is_redirector_host("https://vertexaisearch.cloud.google.com/foo")
    assert not is_redirector_host("datacamp.com")
    assert not is_redirector_host("google.com")


def test_needs_redirect_resolution_google_url_wrapper():
    assert needs_redirect_resolution(
        "https://www.google.com/url?q=https://example.com",
        "google.com",
    )
    assert not needs_redirect_resolution("https://www.datacamp.com/tutorial", "datacamp.com")


def test_resolve_final_url_follows_grounding_redirect():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "vertexaisearch.cloud.google.com":
            return httpx.Response(302, headers={"Location": FINAL_URL})
        return httpx.Response(200, text="ok")

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        resolved = resolve_final_url(GROUNDING_URL, client=client, use_cache=False)

    assert resolved.redirected is True
    assert resolved.unresolved is False
    assert resolved.final_domain == "datacamp.com"
    assert "datacamp.com" in resolved.final_url


def test_resolve_final_url_noop_for_normal_publisher():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, follow_redirects=True) as client:
        resolved = resolve_final_url(
            "https://www.datacamp.com/tutorial",
            domain="datacamp.com",
            client=client,
            use_cache=False,
        )

    assert calls["n"] == 0
    assert resolved.redirected is False
    assert resolved.final_domain == "datacamp.com"


def test_resolve_final_url_unresolved_on_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        resolved = resolve_final_url(
            GROUNDING_URL, client=client, use_cache=False, retries=1
        )

    assert resolved.unresolved is True
    assert resolved.final_domain == "vertexaisearch.cloud.google.com"


def test_normalize_citation_rewrites_to_final_domain():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "vertexaisearch.cloud.google.com":
            return httpx.Response(302, headers={"Location": FINAL_URL})
        return httpx.Response(200, text="ok")

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        out = normalize_citation(
            {
                "url": GROUNDING_URL,
                "domain": "vertexaisearch.cloud.google.com",
                "title": "DataCamp",
                "position": 1,
            },
            client=client,
        )

    assert out is not None
    assert out["domain"] == "datacamp.com"
    assert "datacamp.com" in out["url"]
    assert out["title"] == "DataCamp"
    assert out["position"] == 1


def test_normalize_citation_drops_unresolved_redirector():
    from aeo.url_resolve import ResolvedUrl, _resolve_cache

    _resolve_cache[GROUNDING_URL] = ResolvedUrl(
        original_url=GROUNDING_URL,
        final_url=GROUNDING_URL,
        final_domain="vertexaisearch.cloud.google.com",
        redirected=False,
        unresolved=True,
    )
    out = normalize_citation(
        {
            "url": GROUNDING_URL,
            "domain": "vertexaisearch.cloud.google.com",
            "title": "gone",
        }
    )
    assert out is None


def test_parse_llm_response_resolves_grounding_source(monkeypatch):
    from aeo import llm_responses
    from aeo.llm_responses import parse_llm_response

    def fake_normalize(src, url_keys=("url", "link", "source"), client=None):
        url = src.get("url") or ""
        if "vertexaisearch" in url or src.get("domain") == "vertexaisearch.cloud.google.com":
            return {
                "domain": "datacamp.com",
                "url": FINAL_URL,
                "title": src.get("title") or "",
            }
        from aeo.url_resolve import normalize_citation as real

        return real(src, url_keys=url_keys, client=client)

    monkeypatch.setattr(llm_responses, "normalize_citation", fake_normalize)

    api_response = {
        "tasks": [
            {
                "result": [
                    {
                        "model_name": "gemini-2.5-flash",
                        "items": [
                            {
                                "type": "message",
                                "sections": [
                                    {
                                        "type": "text",
                                        "text": "DataCamp ofrece cursos de Python.",
                                        "annotations": [
                                            {
                                                "url": GROUNDING_URL,
                                                "domain": "vertexaisearch.cloud.google.com",
                                                "title": "DataCamp",
                                            }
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
        prompt={"prompt_id": "be_001", "cluster": "backend", "text": "cursos python"},
        engine="gemini",
    )
    assert row["competitors"] == ["datacamp.com"]
    assert row["sources"][0]["domain"] == "datacamp.com"


def test_parse_serp_response_resolves_grounding_ref(monkeypatch):
    from aeo import serp_aio
    from aeo.serp_aio import parse_serp_response

    def fake_normalize(ref, url_keys=("url", "source", "link"), client=None):
        url = ref.get("url") or ""
        if "vertexaisearch" in url or ref.get("domain") == "vertexaisearch.cloud.google.com":
            return {
                "domain": "datacamp.com",
                "url": FINAL_URL,
                "title": ref.get("title") or "",
                "position": ref.get("position"),
            }
        from aeo.url_resolve import normalize_citation as real

        return real(ref, url_keys=url_keys, client=client)

    monkeypatch.setattr(serp_aio, "normalize_citation", fake_normalize)

    api_response = {
        "tasks": [
            {
                "result": [
                    {
                        "items": [
                            {
                                "type": "ai_overview",
                                "rank_absolute": 1,
                                "markdown": "Aprende Python con DataCamp",
                                "references": [
                                    {
                                        "url": GROUNDING_URL,
                                        "domain": "vertexaisearch.cloud.google.com",
                                        "title": "DataCamp",
                                    }
                                ],
                            }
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
            "text": "aprender python",
            "ai_search_volume": 10,
        },
    )
    assert row["competitors"] == ["datacamp.com"]
    assert row["references"][0]["domain"] == "datacamp.com"


def test_is_denied_covers_vertexaisearch():
    from aeo.competitors import is_denied
    from aeo.settings import load_denylist

    deny = load_denylist()
    assert is_denied("vertexaisearch.cloud.google.com", deny)
