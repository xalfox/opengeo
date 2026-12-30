"""Anti-regresión: ciclo get_settings <-> db.get_connection durante overrides.

Contexto (26-oct-26): al importar aeo.api, la primera resolución de settings
entraba en recursión infinita (get_settings -> _apply_db_overrides ->
load_all_config -> db_session -> get_connection -> get_settings) cuyo
RecursionError —con el stack profundo de uvicorn— era tragado por el except
del nivel exterior, cacheando para siempre una instancia SIN overrides de
system_config (p. ej. monthly_budget_usd congelado al valor de env pese a un
PATCH admin correcto en BD).

La guarda de re-entrada rompe el ciclo: la llamada interior se resuelve solo
con env y la exterior completa aplicando los overrides.
"""

from __future__ import annotations

import pytest

import aeo.settings as settings_mod
from aeo.settings import Settings, _apply_db_overrides, clear_settings_cache, get_settings


def test_apply_db_overrides_breaks_reentry_cycle(monkeypatch):
    """Sin guarda, load_all_config que re-resuelve settings recursa infinito."""
    calls = {"n": 0}

    def fake_load_all_config(conn=None):
        calls["n"] += 1
        # El ciclo real: la capa de BD re-resuelve settings mientras se aplican
        # los overrides (lru_cache aún no ha cachesado la llamada exterior).
        get_settings()
        return {"monthly_budget_usd": 150.0}

    monkeypatch.setattr("aeo.system_config.load_all_config", fake_load_all_config)

    clear_settings_cache()
    try:
        fresh = Settings()
        _apply_db_overrides(fresh)  # código viejo: RecursionError aquí
        assert calls["n"] == 1
        assert fresh.monthly_budget_usd_effective == 150.0
    finally:
        clear_settings_cache()


def test_apply_db_overrides_guard_resets_after_failure(monkeypatch):
    """La guarda debe resetearse aunque load_all_config falle (finally)."""

    def boom(conn=None):
        raise RuntimeError("db caída durante bootstrap")

    monkeypatch.setattr("aeo.system_config.load_all_config", boom)
    clear_settings_cache()
    try:
        fresh = Settings()
        value_before = fresh.monthly_budget_usd_effective
        # No rompe el arranque: se traga el error (ahora con log).
        _apply_db_overrides(fresh)
        assert fresh.monthly_budget_usd_effective == value_before
        # ...y la guarda quedó libre: una segunda aplicación sí funciona.
        monkeypatch.setattr(
            "aeo.system_config.load_all_config", lambda conn=None: {"monthly_budget_usd": 150.0}
        )
        _apply_db_overrides(fresh)
        assert fresh.monthly_budget_usd_effective == 150.0
    finally:
        clear_settings_cache()
