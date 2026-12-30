"""Phased admin onboarding: status and mutations for first-run setup."""

from __future__ import annotations

import re
from typing import Any

from aeo.db import DbConnection, db_session, execute, fetch_one, utc_now
from aeo.disambiguation import normalize_domain
from aeo.markets import BASE_MARKET_ID, BRAND_ID, ensure_market_schema, get_market
from aeo.settings import get_settings
from aeo.system_config import get_config_value

PLACEHOLDER_DOMAINS = frozenset({"", "acme.example", "example.com"})
PLACEHOLDER_NAMES = frozenset({"", "acme", "brand"})
BRAND_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")


def _brand_row(conn: DbConnection) -> dict[str, Any] | None:
    ensure_market_schema(conn)
    row = fetch_one(conn, "SELECT * FROM brands ORDER BY created_at ASC LIMIT 1")
    return row


def credentials_done(user: dict[str, Any] | None) -> bool:
    if not user or user.get("service"):
        return True
    return not bool(user.get("must_change_password"))


def brand_done(conn: DbConnection) -> bool:
    row = _brand_row(conn)
    if not row or not row.get("setup_confirmed_at"):
        return False
    domain = normalize_domain(str(row.get("domain") or ""))
    name = (str(row.get("name") or "")).strip().lower()
    return bool(domain) and domain not in PLACEHOLDER_DOMAINS and name not in PLACEHOLDER_NAMES


def market_done(conn: DbConnection) -> bool:
    ensure_market_schema(conn)
    row = get_market(conn, BASE_MARKET_ID)
    if not row:
        return False
    return bool(row.get("setup_confirmed_at"))


def competitors_done(conn: DbConnection) -> bool:
    ensure_market_schema(conn)
    row = fetch_one(
        conn,
        """
        SELECT COUNT(*) AS n FROM competitors
        WHERE market_id = ? AND status = 'tracked'
        """,
        (BASE_MARKET_ID,),
    )
    return bool(row and int(row["n"] or 0) >= 1)


def dfs_done() -> bool:
    if get_settings().aeo_demo_mode:
        return True
    login = get_config_value("dataforseo_login")
    password = get_config_value("dataforseo_password")
    if login is None or password is None or (isinstance(login, str) and not str(login).strip()):
        settings = get_settings()
        login = settings.dataforseo_login
        password = settings.dataforseo_password
    return bool(str(login or "").strip() and str(password or "").strip())


def setup_status(user: dict[str, Any] | None = None) -> dict[str, Any]:
    with db_session() as conn:
        ensure_market_schema(conn)
        brand = _brand_row(conn)
        market = get_market(conn, BASE_MARKET_ID)
        steps = {
            "credentials": credentials_done(user),
            "brand": brand_done(conn),
            "market": market_done(conn),
            "competitors": competitors_done(conn),
            "dfs": dfs_done(),
        }
        complete = all(steps.values())
        return {
            "complete": complete,
            "steps": steps,
            "brand": {
                "brand_id": (brand or {}).get("brand_id") or BRAND_ID,
                "name": (brand or {}).get("name"),
                "domain": (brand or {}).get("domain"),
                "setup_confirmed_at": (brand or {}).get("setup_confirmed_at"),
            },
            "market": {
                "market_id": (market or {}).get("market_id") or BASE_MARKET_ID,
                "label": (market or {}).get("label"),
                "country_iso": (market or {}).get("country_iso"),
                "language_code": (market or {}).get("language_code"),
                "language_name": (market or {}).get("language_name"),
                "location_name": (market or {}).get("location_name"),
                "location_code": (market or {}).get("location_code"),
                "setup_confirmed_at": (market or {}).get("setup_confirmed_at"),
            },
            "competitors_tracked": int(
                (
                    fetch_one(
                        conn,
                        """
                        SELECT COUNT(*) AS n FROM competitors
                        WHERE market_id = ? AND status = 'tracked'
                        """,
                        (BASE_MARKET_ID,),
                    )
                    or {}
                ).get("n")
                or 0
            ),
        }


def update_brand(
    conn: DbConnection,
    *,
    name: str,
    domain: str,
    brand_id: str | None = None,
) -> dict[str, Any]:
    ensure_market_schema(conn)
    name = (name or "").strip()
    domain = normalize_domain(domain)
    if len(name) < 2:
        raise ValueError("El nombre de marca debe tener al menos 2 caracteres")
    if len(domain) < 3 or "." not in domain:
        raise ValueError("Dominio inválido")
    if domain in PLACEHOLDER_DOMAINS:
        raise ValueError("Usa el dominio real de la marca, no el placeholder")
    row = _brand_row(conn)
    if not row:
        raise ValueError("No hay marca sembrada")
    current_id = str(row["brand_id"])
    new_id = current_id
    if brand_id is not None:
        candidate = (brand_id or "").strip().lower()
        if candidate and candidate != current_id:
            if current_id not in {"acme"} and row.get("setup_confirmed_at"):
                raise ValueError("El brand_id solo se puede cambiar antes de confirmar la marca")
            if not BRAND_ID_RE.match(candidate):
                raise ValueError("brand_id inválido (2-32 chars, a-z0-9_-)")
            clash = fetch_one(conn, "SELECT brand_id FROM brands WHERE brand_id = ?", (candidate,))
            if clash:
                raise ValueError("Ya existe ese brand_id")
            new_id = candidate
    now = utc_now()
    if new_id != current_id:
        execute(
            conn,
            """
            UPDATE brands
            SET brand_id = ?, name = ?, domain = ?, setup_confirmed_at = ?
            WHERE brand_id = ?
            """,
            (new_id, name, domain, now, current_id),
        )
        execute(conn, "UPDATE markets SET brand_id = ? WHERE brand_id = ?", (new_id, current_id))
    else:
        execute(
            conn,
            """
            UPDATE brands
            SET name = ?, domain = ?, setup_confirmed_at = ?
            WHERE brand_id = ?
            """,
            (name, domain, now, current_id),
        )
    updated = fetch_one(conn, "SELECT * FROM brands WHERE brand_id = ?", (new_id,))
    assert updated is not None
    return dict(updated)


def confirm_base_market(
    conn: DbConnection,
    *,
    label: str,
    country_iso: str,
    language_code: str,
    language_name: str,
    location_name: str,
    location_code: int | None = None,
) -> dict[str, Any]:
    from aeo.markets import LOCATION_CODES

    ensure_market_schema(conn)
    market = get_market(conn, BASE_MARKET_ID)
    if not market:
        raise ValueError("Mercado base no encontrado")
    label = (label or "").strip()
    country_iso = (country_iso or "").strip().upper()
    language_code = (language_code or "").strip().lower()
    language_name = (language_name or "").strip()
    location_name = (location_name or "").strip()
    if not all([label, country_iso, language_code, language_name, location_name]):
        raise ValueError("Faltan campos del mercado")
    code = location_code
    if not code:
        code = LOCATION_CODES.get(country_iso)
    if not code:
        raise ValueError("location_code obligatorio si el país no está en la tabla conocida")
    now = utc_now()
    execute(
        conn,
        """
        UPDATE markets
        SET label = ?, country_iso = ?, language_code = ?, language_name = ?,
            location_name = ?, location_code = ?, setup_confirmed_at = ?, updated_at = ?
        WHERE market_id = ?
        """,
        (
            label,
            country_iso,
            language_code,
            language_name,
            location_name,
            int(code),
            now,
            now,
            BASE_MARKET_ID,
        ),
    )
    updated = get_market(conn, BASE_MARKET_ID)
    assert updated is not None
    return dict(updated)
