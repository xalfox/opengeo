"""In-process sliding-window limiter for auth endpoints.

A single uvicorn worker is the supported runtime (MCP sessions are in-memory),
so process memory is sufficient. Limits are keyed by client IP + action.

Forwarded client headers are trusted only when the immediate peer is in
AEO_TRUSTED_PROXIES. Untrusted callers cannot spoof X-Forwarded-For.
"""

from __future__ import annotations

import ipaddress
import threading
import time
from collections import defaultdict, deque

from aeo.settings import get_settings

_LOCK = threading.Lock()
_HITS: dict[str, deque[float]] = defaultdict(deque)

AUTH_WINDOW_S = 15 * 60
AUTH_MAX_ATTEMPTS = 8


def _parse_networks(raw: str) -> list[ipaddress._BaseNetwork]:
    networks: list[ipaddress._BaseNetwork] = []
    for part in (raw or "").split(","):
        item = part.strip()
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            try:
                networks.append(ipaddress.ip_network(f"{item}/32", strict=False))
            except ValueError:
                continue
    return networks


def peer_is_trusted(peer_ip: str | None) -> bool:
    if not peer_ip:
        return False
    try:
        addr = ipaddress.ip_address(peer_ip)
    except ValueError:
        return False
    networks = _parse_networks(get_settings().aeo_trusted_proxies)
    return any(addr in network for network in networks)


def client_ip(
    headers: dict[str, str],
    fallback: str = "unknown",
    *,
    peer_ip: str | None = None,
) -> str:
    peer = (peer_ip or fallback or "").strip() or "unknown"
    if peer_is_trusted(peer):
        real = (headers.get("x-real-ip") or "").strip()
        if real:
            return real
    return peer


def too_many(key: str, *, limit: int = AUTH_MAX_ATTEMPTS, window_s: float = AUTH_WINDOW_S) -> bool:
    now = time.monotonic()
    with _LOCK:
        bucket = _HITS[key]
        cutoff = now - window_s
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            return True
        bucket.append(now)
        return False


def reset_for_tests() -> None:
    with _LOCK:
        _HITS.clear()
