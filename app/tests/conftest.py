"""Guard global de tests — Ronda 7.1 (lección W99).

Los tests NUNCA deben tocar la BD de producción. Este conftest se ejecuta
antes que cualquier test y:

1. Elimina DATABASE_URL heredada del entorno (compose/prod) salvo que se
   fije explícitamente AEO_TESTS_ALLOW_REMOTE_DB=1 (CI con BD efímera).
2. Fuerza DB_PATH a un sqlite temporal por sesión si el test no lo
   monkeypatchea.

Un test que necesite postgres debe usar docker-compose.tests.yml (test-db
efímero) y declararlo aquí; nunca la BD del stack.
"""

from __future__ import annotations

import os
import tempfile

_REMOTE_DB_ACK = os.environ.get("AEO_TESTS_ALLOW_REMOTE_DB", "").strip()

if _REMOTE_DB_ACK != "1":
    _db_url = os.environ.get("DATABASE_URL", "")
    if _db_url and "localhost" not in _db_url and "127.0.0.1" not in _db_url:
        # Guard duro: silenciar la URL de prod heredada del compose.
        os.environ.pop("DATABASE_URL", None)
        os.environ["AEO_TESTS_PROD_URL_BLOCKED"] = "1"

# TestClient boots the app lifespan. The report warm is a long daemon thread;
# left running it races later tests (settings cache, sqlite). Production does
# not set this variable.
os.environ["AEO_SKIP_STARTUP_WARM"] = "1"
os.environ.setdefault("AEO_INSTALL_TOKEN", "test-install-token-value")
os.environ.setdefault("AEO_ENV", "test")

# Brand identity for tests (forced: a local .env must not leak a real brand).
os.environ["BRAND_ID"] = "acme"
os.environ["BRAND_NAME"] = "Acme"
os.environ["BRAND_DOMAIN"] = "acme.example"
os.environ["BASE_MARKET_ID"] = "es"

# DB_PATH por defecto: sqlite efímero por sesión de pytest.
if not os.environ.get("DB_PATH"):
    os.environ["DB_PATH"] = os.path.join(
        tempfile.mkdtemp(prefix="aeo-tests-"), "tests.db"
    )


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _join_background_report_threads():
    """run_pipeline spawns a daemon `refresh-*` thread that opens the DB lazily.

    Without joining it, it can connect to the *next* test's DB_PATH and hold a
    write lock ("database is locked" flake).
    """
    from aeo.rate_limit import reset_for_tests

    reset_for_tests()
    yield
    import threading

    for t in threading.enumerate():
        if t.name.startswith(("refresh-", "report-warm")) and t is not threading.current_thread():
            t.join(timeout=10)
    reset_for_tests()
