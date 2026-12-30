"""Block server-side fetches to private, loopback, and link-local targets.

DNS is resolved and validated before connect. The TCP connection is then
pinned to a validated public address so a later rebinding answer cannot
redirect the request to an internal host.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

BLOCKED_HOSTS = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata",
    }
)

DEFAULT_MAX_REDIRECTS = 5

# Dropped when a redirect leaves the original origin so API credentials
# cannot be forwarded to another host.
_SENSITIVE_HEADERS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "x-api-key",
        "x-admin-key",
    }
)


class UnsafeUrlError(ValueError):
    """Raised when a URL must not be fetched by the server."""


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def resolve_public_ips(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeUrlError("Host could not be resolved") from exc
    addresses: list[str] = []
    seen: set[str] = set()
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if _is_blocked_ip(ip):
            raise UnsafeUrlError("Host resolves to a private address")
        text = str(ip)
        if text not in seen:
            seen.add(text)
            addresses.append(text)
    if not addresses:
        raise UnsafeUrlError("Host could not be resolved")
    return addresses


def assert_public_http_url(url: str) -> str:
    """Return the URL if it is http(s) and resolves only to public addresses."""
    raw = (url or "").strip()
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"}:
        raise UnsafeUrlError("Only http and https URLs can be fetched")
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise UnsafeUrlError("URL is missing a host")
    if host in BLOCKED_HOSTS or host.endswith(".localhost") or host.endswith(".local"):
        raise UnsafeUrlError("Refusing to fetch a local host")
    try:
        parsed_ip = ipaddress.ip_address(host)
    except ValueError:
        parsed_ip = None
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if parsed_ip is not None:
        if _is_blocked_ip(parsed_ip):
            raise UnsafeUrlError("Refusing to fetch a private address")
        return raw
    resolve_public_ips(host, port)
    return raw


def _host_header(host: str, port: int, scheme: str) -> str:
    default_port = 443 if scheme == "https" else 80
    if port == default_port:
        return host
    return f"{host}:{port}"


def _pinned_netloc(ip: str, port: int, scheme: str) -> str:
    default_port = 443 if scheme == "https" else 80
    host = f"[{ip}]" if ":" in ip else ip
    if port == default_port:
        return host
    return f"{host}:{port}"


def pin_public_request(
    url: str,
    headers: dict[str, str] | None = None,
) -> tuple[str, dict[str, str], dict[str, Any], str]:
    """Resolve, validate, and rewrite a URL so the client connects to a pinned IP.

    Returns (pinned_url, headers, extensions, original_host).
    """
    raw = assert_public_http_url(url)
    parts = urlsplit(raw)
    host = (parts.hostname or "").strip().lower().rstrip(".")
    scheme = parts.scheme
    port = parts.port or (443 if scheme == "https" else 80)
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        pinned_ip = str(literal)
    else:
        pinned_ip = resolve_public_ips(host, port)[0]
        # Re-check immediately before connect to shrink the rebinding window.
        if pinned_ip not in resolve_public_ips(host, port):
            raise UnsafeUrlError("Host resolved to a different address during pin")
        try:
            if _is_blocked_ip(ipaddress.ip_address(pinned_ip)):
                raise UnsafeUrlError("Pinned address is not public")
        except ValueError as exc:
            raise UnsafeUrlError("Pinned address is invalid") from exc

    pinned_url = urlunsplit(
        (scheme, _pinned_netloc(pinned_ip, port, scheme), parts.path or "/", parts.query, "")
    )
    pinned_headers = {str(k): str(v) for k, v in (headers or {}).items()}
    pinned_headers["Host"] = _host_header(host, port, scheme)
    extensions: dict[str, Any] = {}
    if scheme == "https" and literal is None:
        extensions["sni_hostname"] = host
    return pinned_url, pinned_headers, extensions, host


def _origin(url: str) -> tuple[str, str, int]:
    parts = urlsplit(url)
    scheme = (parts.scheme or "").lower()
    host = (parts.hostname or "").strip().lower().rstrip(".")
    port = parts.port or (443 if scheme == "https" else 80)
    return scheme, host, port


def _strip_sensitive_headers(headers: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in headers.items() if key.lower() not in _SENSITIVE_HEADERS}


def _headers_after_redirect(
    headers: dict[str, str],
    current: str,
    nxt: str,
) -> dict[str, str]:
    """Keep credentials only while every hop stays on the same origin."""
    if _origin(current) == _origin(nxt):
        return headers
    return _strip_sensitive_headers(headers)


def _payload_after_redirect(payload: Any, current: str, nxt: str) -> Any:
    """Drop the request body when a redirect leaves the original origin."""
    if _origin(current) == _origin(nxt):
        return payload
    return None


def _next_redirect(current: str, response: httpx.Response) -> str | None:
    if response.is_redirect or response.status_code in {301, 302, 303, 307, 308}:
        location = response.headers.get("Location") or response.headers.get("location")
        if not location:
            raise UnsafeUrlError("Redirect without Location")
        nxt = urljoin(current, location)
        assert_public_http_url(nxt)
        return nxt
    return None


def fetch_public_url(
    url: str,
    *,
    method: str = "GET",
    timeout: float = 12.0,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    headers: dict[str, str] | None = None,
    json: Any = None,
) -> httpx.Response:
    """Fetch a public URL, pinning each hop to a validated public IP."""
    current = assert_public_http_url(url)
    hop_headers = {str(k): str(v) for k, v in (headers or {}).items()}
    with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        for _ in range(max(1, max_redirects) + 1):
            pinned_url, pinned_headers, extensions, _host = pin_public_request(current, hop_headers)
            response = client.request(
                method,
                pinned_url,
                headers=pinned_headers,
                json=json,
                extensions=extensions or None,
            )
            nxt = _next_redirect(current, response)
            if not nxt:
                return response
            hop_headers = _headers_after_redirect(hop_headers, current, nxt)
            json = _payload_after_redirect(json, current, nxt)
            current = nxt
            method = "GET" if response.status_code in {301, 302, 303} else method
            if method == "GET":
                json = None
    raise UnsafeUrlError("Too many redirects")


async def fetch_public_url_async(
    url: str,
    *,
    method: str = "GET",
    timeout: float = 12.0,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    headers: dict[str, str] | None = None,
    json: Any = None,
) -> httpx.Response:
    current = assert_public_http_url(url)
    hop_headers = {str(k): str(v) for k, v in (headers or {}).items()}
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        for _ in range(max(1, max_redirects) + 1):
            pinned_url, pinned_headers, extensions, _host = pin_public_request(current, hop_headers)
            response = await client.request(
                method,
                pinned_url,
                headers=pinned_headers,
                json=json,
                extensions=extensions or None,
            )
            nxt = _next_redirect(current, response)
            if not nxt:
                return response
            hop_headers = _headers_after_redirect(hop_headers, current, nxt)
            json = _payload_after_redirect(json, current, nxt)
            current = nxt
            method = "GET" if response.status_code in {301, 302, 303} else method
            if method == "GET":
                json = None
    raise UnsafeUrlError("Too many redirects")
