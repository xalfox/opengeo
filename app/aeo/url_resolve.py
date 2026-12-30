"""Resolve citation redirector URLs (e.g. Gemini grounding) to final publisher domains."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx

from aeo.disambiguation import normalize_domain

logger = logging.getLogger(__name__)

# Hosts that wrap/redirect to the real publisher (Gemini grounding, etc.).
REDIRECTOR_HOST_SUFFIXES: tuple[str, ...] = (
    "vertexaisearch.cloud.google.com",
)

# Google /url wrappers are redirectors only when the path looks like a redirect hop.
_GOOGLE_REDIRECTOR_PATH_PREFIXES: tuple[str, ...] = (
    "/url",
    "/grounding-api-redirect",
)

_TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "gclid", "fbclid"}


def canonical_page(url: str) -> str:
    """Normalize a page URL: lowercase host, drop fragment, trailing slash and tracking params."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    kept = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=False) if k.lower() not in _TRACKING_PARAMS]
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    return urlunparse((parsed.scheme or "https", parsed.netloc.lower(), path, "", urlencode(kept), ""))


DEFAULT_TIMEOUT_S = 10.0
DEFAULT_MAX_REDIRECTS = 8
DEFAULT_RETRIES = 3

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; OpenGEO/1.0)"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,es;q=0.8",
}

_resolve_cache: dict[str, "ResolvedUrl"] = {}


@dataclass(frozen=True)
class ResolvedUrl:
    original_url: str
    final_url: str
    final_domain: str
    redirected: bool
    unresolved: bool = False


def clear_resolve_cache() -> None:
    _resolve_cache.clear()


def is_redirector_host(domain: str) -> bool:
    d = normalize_domain(domain)
    if not d:
        return False
    for suffix in REDIRECTOR_HOST_SUFFIXES:
        if d == suffix or d.endswith(f".{suffix}"):
            return True
    return False


def needs_redirect_resolution(url: str, domain: str | None = None) -> bool:
    """True when the citation host/URL is a known intermediary redirector."""
    host = normalize_domain(domain or "") or normalize_domain(url or "")
    if is_redirector_host(host):
        return True
    if not url:
        return False
    parsed = urlparse(url.strip())
    path = (parsed.path or "").lower()
    if not host:
        host = normalize_domain(parsed.netloc or "")
    if host == "google.com" or host.endswith(".google.com") or host in {"google.es", "google.co.uk"}:
        for prefix in _GOOGLE_REDIRECTOR_PATH_PREFIXES:
            if path.startswith(prefix) or prefix.strip("/") in path:
                return True
    if "grounding-api-redirect" in path:
        return True
    return False


def _ensure_absolute_url(url: str, domain: str = "") -> str:
    value = (url or "").strip()
    if value:
        if "://" not in value:
            return f"https://{value.lstrip('/')}"
        return value
    d = normalize_domain(domain)
    if d:
        return f"https://{d}"
    return ""


def _uses_mock_transport(client: httpx.Client) -> bool:
    transport = getattr(client, "_transport", None)
    return isinstance(transport, httpx.MockTransport)


def _build_client(
    *,
    timeout: float,
    max_redirects: int,
) -> httpx.Client:
    return httpx.Client(
        follow_redirects=False,
        timeout=timeout,
        max_redirects=max_redirects,
        trust_env=False,
        headers=DEFAULT_HEADERS,
    )


def resolve_final_url(
    url: str,
    *,
    domain: str = "",
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    retries: int = DEFAULT_RETRIES,
    use_cache: bool = True,
) -> ResolvedUrl:
    """Follow redirects for known intermediary hosts; no-op for normal publishers."""
    absolute = _ensure_absolute_url(url, domain)
    host = normalize_domain(domain) or normalize_domain(absolute)
    original_domain = host

    if not absolute or not needs_redirect_resolution(absolute, host):
        return ResolvedUrl(
            original_url=absolute or url,
            final_url=absolute or url,
            final_domain=original_domain,
            redirected=False,
            unresolved=False,
        )

    if use_cache and absolute in _resolve_cache:
        return _resolve_cache[absolute]

    owns_client = client is None
    http_client = client or _build_client(timeout=timeout, max_redirects=max_redirects)
    try:
        final_url = _follow_redirects(
            http_client,
            absolute,
            max_redirects=max_redirects,
            retries=retries,
            # Injected MockTransport clients must keep the original host and
            # skip live DNS; production fetches still pin to a public IP.
            pin=owns_client and not _uses_mock_transport(http_client),
            check_public=not _uses_mock_transport(http_client),
        )
        final_domain = normalize_domain(final_url)
        still_redirector = is_redirector_host(final_domain) or needs_redirect_resolution(
            final_url, final_domain
        )
        if still_redirector or not final_domain:
            result = ResolvedUrl(
                original_url=absolute,
                final_url=absolute,
                final_domain=original_domain,
                redirected=False,
                unresolved=True,
            )
        else:
            redirected = (
                final_domain != original_domain
                or final_url.rstrip("/") != absolute.rstrip("/")
            )
            result = ResolvedUrl(
                original_url=absolute,
                final_url=final_url,
                final_domain=final_domain,
                redirected=redirected,
                unresolved=False,
            )
    except Exception as exc:  # noqa: BLE001 — network failures are expected
        logger.debug("Failed to resolve citation redirect %s: %s", absolute, exc)
        result = ResolvedUrl(
            original_url=absolute,
            final_url=absolute,
            final_domain=original_domain,
            redirected=False,
            unresolved=True,
        )
    finally:
        if owns_client:
            http_client.close()

    if use_cache:
        _resolve_cache[absolute] = result
    return result


def _follow_redirects(
    client: httpx.Client,
    url: str,
    *,
    max_redirects: int,
    retries: int,
    pin: bool = True,
    check_public: bool = True,
) -> str:
    """GET-first manual redirect following (HEAD often resets on Vertex grounding)."""
    current = url
    from aeo.ssrf import UnsafeUrlError, assert_public_http_url

    for _ in range(max(1, max_redirects)):
        if check_public:
            try:
                assert_public_http_url(current)
            except UnsafeUrlError as exc:
                raise httpx.HTTPError(str(exc)) from exc
        response = _get_with_retries(client, current, retries=retries, pin=pin)
        if response.is_redirect or response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("Location") or response.headers.get("location")
            if not location:
                raise httpx.HTTPError(f"Redirect without Location for {current}")
            current = urljoin(current, location)
            continue
        # Landed on a non-redirect response (incl. 403/404) — host is what matters.
        # Prefer the logical URL: pinned requests connect by IP.
        return current
    return current


def _get_with_retries(
    client: httpx.Client, url: str, *, retries: int, pin: bool = True
) -> httpx.Response:
    last_exc: Exception | None = None
    attempts = max(1, retries)
    for attempt in range(attempts):
        try:
            if pin:
                from aeo.ssrf import pin_public_request

                pinned_url, headers, extensions, _host = pin_public_request(url)
                return client.get(
                    pinned_url,
                    follow_redirects=False,
                    headers=headers,
                    extensions=extensions or None,
                )
            return client.get(url, follow_redirects=False)
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt + 1 >= attempts:
                break
            time.sleep(0.4 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def normalize_citation(
    raw: dict[str, Any],
    *,
    url_keys: tuple[str, ...] = ("url", "source", "link"),
    client: httpx.Client | None = None,
) -> dict[str, Any] | None:
    """Normalize a citation to the final publisher domain/URL.

    Returns None when the citation is an unresolved redirector intermediary
    (must not be stored as a rival / analyzed site).
    """
    url = ""
    for key in url_keys:
        value = raw.get(key)
        if value:
            url = str(value)
            break
    domain = str(raw.get("domain") or "") or normalize_domain(url)

    if needs_redirect_resolution(url, domain):
        resolved = resolve_final_url(url, domain=domain, client=client)
        if resolved.redirected and not resolved.unresolved and resolved.final_domain:
            url = resolved.final_url
            domain = resolved.final_domain
        else:
            # Do not persist grounding / proxy hosts as citations.
            return None

    domain = normalize_domain(domain or url)
    if not domain:
        return None
    if is_redirector_host(domain):
        return None

    out: dict[str, Any] = {
        "domain": domain,
        "url": url,
        "title": raw.get("title") or "",
    }
    if "position" in raw:
        out["position"] = raw.get("position")
    return out
