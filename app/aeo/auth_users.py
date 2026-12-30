"""User accounts, sessions, and hybrid RBAC for the dashboard."""

from __future__ import annotations

import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from fastapi import HTTPException, Request, Response

from aeo.db import DbConnection, db_session, execute, fetch_all, fetch_one, utc_now
from aeo.settings import get_settings
from aeo.sql_dialect import is_postgres
from aeo.system_config import get_config_value

logger = logging.getLogger(__name__)

SESSION_COOKIE = "aeo_session"
ROLES = frozenset({"admin", "viewer"})
DEFAULT_ALLOWED_DOMAINS = "example.com"
DEFAULT_SESSION_DAYS = 14
RECOVERY_HASH_KEY = "auth_recovery_code_hash"
# Legacy plaintext pending key. New installs never write it.
RECOVERY_PENDING_KEY = "auth_recovery_code_pending"

# Mutations viewers may perform (hybrid model). Method must match.
VIEWER_MUTATION_ALLOWLIST = frozenset(
    {
        ("POST", "/api/opportunities"),
        ("POST", "/api/opportunities/bulk-status"),
    }
)
VIEWER_MUTATION_PREFIXES = (
    # PATCH /api/opportunities/{id}
    ("PATCH", "/api/opportunities/"),
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def ensure_auth_tables(conn: DbConnection) -> None:
    if is_postgres():
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS app_users (
              user_id TEXT PRIMARY KEY,
              email TEXT NOT NULL UNIQUE,
              password_hash TEXT NOT NULL,
              role TEXT NOT NULL DEFAULT 'viewer',
              active SMALLINT NOT NULL DEFAULT 1,
              created_at TEXT,
              updated_at TEXT
            )
            """,
        )
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS app_sessions (
              session_id TEXT PRIMARY KEY,
              user_id TEXT NOT NULL REFERENCES app_users(user_id) ON DELETE CASCADE,
              expires_at TEXT NOT NULL,
              created_at TEXT
            )
            """,
        )
    else:
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS app_users (
              user_id TEXT PRIMARY KEY,
              email TEXT NOT NULL UNIQUE,
              password_hash TEXT NOT NULL,
              role TEXT NOT NULL DEFAULT 'viewer',
              active INTEGER NOT NULL DEFAULT 1,
              created_at TEXT,
              updated_at TEXT
            )
            """,
        )
        execute(
            conn,
            """
            CREATE TABLE IF NOT EXISTS app_sessions (
              session_id TEXT PRIMARY KEY,
              user_id TEXT NOT NULL REFERENCES app_users(user_id) ON DELETE CASCADE,
              expires_at TEXT NOT NULL,
              created_at TEXT
            )
            """,
        )
    execute(conn, "CREATE INDEX IF NOT EXISTS idx_app_users_email ON app_users(email)")
    execute(conn, "CREATE INDEX IF NOT EXISTS idx_app_sessions_user ON app_sessions(user_id)")
    execute(conn, "CREATE INDEX IF NOT EXISTS idx_app_sessions_expires ON app_sessions(expires_at)")
    _ensure_must_change_password_column(conn)
    # Drop any leftover plaintext recovery codes from earlier beta builds.
    if _raw_config_get(conn, RECOVERY_PENDING_KEY):
        _raw_config_delete(conn, RECOVERY_PENDING_KEY)
        logger.warning("Removed a leftover plaintext recovery code from system_config")
    if count_users(conn) > 0 and not _raw_config_get(conn, RECOVERY_HASH_KEY):
        # Hash only. The plaintext is never logged; an admin must rotate from the UI.
        issue_recovery_code(conn)
        logger.warning(
            "Issued a recovery-code hash for an existing install. "
            "Rotate it from Sistema while signed in; the previous code is unknown."
        )


def _ensure_must_change_password_column(conn: DbConnection) -> None:
    cols: set[str] = set()
    if is_postgres():
        rows = fetch_all(
            conn,
            """
            SELECT column_name AS name
            FROM information_schema.columns
            WHERE table_name = 'app_users'
            """,
        )
        cols = {str(row["name"]) for row in rows}
    else:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(app_users)").fetchall()}
    if not cols or "must_change_password" in cols:
        return
    if is_postgres():
        execute(
            conn,
            "ALTER TABLE app_users ADD COLUMN IF NOT EXISTS must_change_password SMALLINT NOT NULL DEFAULT 0",
        )
    else:
        execute(conn, "ALTER TABLE app_users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def _raw_config_get(conn: DbConnection, key: str) -> str | None:
    from aeo.system_config import ensure_system_config

    ensure_system_config(conn)
    row = fetch_one(conn, "SELECT value FROM system_config WHERE key = ?", (key,))
    if not row:
        return None
    raw = row["value"]
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith('"') and text.endswith('"'):
            try:
                import json

                return str(json.loads(text))
            except Exception:  # noqa: BLE001
                return text.strip('"')
        return text
    return str(raw) if raw is not None else None


def _raw_config_set(conn: DbConnection, key: str, value: str) -> None:
    import json

    from aeo.system_config import ensure_system_config

    ensure_system_config(conn)
    execute(
        conn,
        """
        INSERT INTO system_config (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, json.dumps(value), utc_now()),
    )


def _raw_config_delete(conn: DbConnection, key: str) -> None:
    from aeo.system_config import ensure_system_config

    ensure_system_config(conn)
    execute(conn, "DELETE FROM system_config WHERE key = ?", (key,))


def generate_recovery_code() -> str:
    # 192-bit URL-safe token. Prefix keeps the value recognizable to operators.
    return "OG-" + secrets.token_urlsafe(24)


def issue_recovery_code(conn: DbConnection, *, display: bool = True) -> str:
    """Create a new recovery code and store only its bcrypt hash.

    The plaintext is returned to the caller for a one-time authenticated
    response. It is never written to system_config or logs.
    """
    del display  # kept for call-site compatibility
    code = generate_recovery_code()
    _raw_config_set(conn, RECOVERY_HASH_KEY, hash_password(code))
    _raw_config_delete(conn, RECOVERY_PENDING_KEY)
    logger.info("Auth recovery code rotated")
    return code


def pending_recovery_code(conn: DbConnection | None = None) -> str | None:
    """Plaintext pending codes are no longer stored."""
    del conn
    return None


def acknowledge_recovery_code(conn: DbConnection) -> None:
    _raw_config_delete(conn, RECOVERY_PENDING_KEY)


RECOVERY_ENV_USED_KEY = "auth_recovery_env_used"


def verify_recovery_code(conn: DbConnection, code: str) -> bool:
    code = (code or "").strip()
    if not code:
        return False
    settings = get_settings()
    env_code = (settings.aeo_recovery_code or "").strip()
    if env_code and secrets.compare_digest(code, env_code):
        used = _raw_config_get(conn, RECOVERY_ENV_USED_KEY)
        if used and verify_password(env_code, used):
            return False
        return True
    stored = _raw_config_get(conn, RECOVERY_HASH_KEY)
    if not stored:
        return False
    return verify_password(code, stored)


def consume_recovery_code(conn: DbConnection, code: str) -> None:
    """Invalidate the presented recovery secret immediately after a successful check."""
    settings = get_settings()
    env_code = (settings.aeo_recovery_code or "").strip()
    if env_code and secrets.compare_digest((code or "").strip(), env_code):
        _raw_config_set(conn, RECOVERY_ENV_USED_KEY, hash_password(env_code))
    _raw_config_delete(conn, RECOVERY_HASH_KEY)


def allowed_domains(conn: DbConnection | None = None) -> list[str]:
    raw = get_config_value("auth_allowed_domains", conn=conn)
    if raw is None or (isinstance(raw, str) and not str(raw).strip()):
        settings = get_settings()
        raw = settings.auth_allowed_domains or DEFAULT_ALLOWED_DOMAINS
    if isinstance(raw, list):
        parts = [str(p).strip().lower().lstrip("@") for p in raw if str(p).strip()]
    else:
        parts = [
            p.strip().lower().lstrip("@")
            for p in re.split(r"[\n,;]+", str(raw))
            if p.strip()
        ]
    return parts or [DEFAULT_ALLOWED_DOMAINS]


def session_days() -> int:
    raw = get_config_value("auth_session_days")
    if raw is None:
        return int(get_settings().auth_session_days or DEFAULT_SESSION_DAYS)
    try:
        days = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_SESSION_DAYS
    return max(1, min(days, 90))


def email_domain_allowed(email: str, conn: DbConnection | None = None) -> bool:
    email = normalize_email(email)
    if "@" not in email:
        return False
    domain = email.rsplit("@", 1)[-1]
    return domain in set(allowed_domains(conn))


def validate_email(email: str, conn: DbConnection | None = None) -> str:
    email = normalize_email(email)
    if not EMAIL_RE.match(email):
        raise ValueError("Email inválido")
    if not email_domain_allowed(email, conn=conn):
        domains = ", ".join(f"@{d}" for d in allowed_domains(conn))
        raise ValueError(f"Solo se permiten correos de: {domains}")
    return email


def public_user(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "user_id": row["user_id"],
        "email": row["email"],
        "role": row["role"],
        "active": bool(int(row.get("active") or 0)),
        "must_change_password": bool(int(row.get("must_change_password") or 0)),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def count_users(conn: DbConnection | None = None) -> int:
    def _count(session: DbConnection) -> int:
        row = fetch_one(session, "SELECT COUNT(*) AS n FROM app_users")
        return int(row["n"]) if row else 0

    if conn is not None:
        return _count(conn)
    with db_session() as session:
        return _count(session)


def bootstrap_admin_if_needed() -> dict[str, Any] | None:
    """Create the first admin only when operator-supplied env credentials exist.

    Empty installs stay empty so the UI can create the first admin. There is
    no product-default password.
    """
    settings = get_settings()
    email = (settings.aeo_bootstrap_admin_email or "").strip()
    password = settings.aeo_bootstrap_admin_password or ""
    if not email or not password:
        return None
    with db_session() as conn:
        ensure_auth_tables(conn)
        if count_users(conn) > 0:
            return None
        try:
            ensure_email_domain_allowed(email, conn)
            email = validate_email(email, conn=conn)
        except ValueError as exc:
            logger.warning("Bootstrap admin skipped: %s", exc)
            return None
        user = create_user(
            conn,
            email=email,
            password=password,
            role="admin",
            active=True,
            must_change_password=True,
        )
        issue_recovery_code(conn)
        logger.info("Bootstrap admin created from environment for %s", email)
        return user


def setup_first_admin(
    conn: DbConnection, *, email: str, password: str, install_token: str
) -> dict[str, Any]:
    """Create the first admin from the public setup form. Fails if any user exists."""
    from aeo.install_token import consume_install_token, lock_install, verify_install_token

    lock_install(conn)
    if count_users(conn) > 0:
        raise ValueError("La instalación ya tiene un administrador")
    if not verify_install_token(conn, install_token):
        raise ValueError("Token de instalación inválido")
    if len(password) < 10:
        raise ValueError("La contraseña debe tener al menos 10 caracteres")
    ensure_email_domain_allowed(email, conn)
    user = create_user(
        conn,
        email=email,
        password=password,
        role="admin",
        active=True,
        must_change_password=False,
    )
    if count_users(conn) != 1:
        raise ValueError("La instalación ya tiene un administrador")
    consume_install_token(conn)
    recovery = issue_recovery_code(conn)
    payload = dict(user)
    payload["recovery_code"] = recovery
    return payload


def create_user(
    conn: DbConnection,
    *,
    email: str,
    password: str,
    role: str = "viewer",
    active: bool = True,
    must_change_password: bool = False,
) -> dict[str, Any]:
    email = validate_email(email, conn=conn)
    role = (role or "viewer").strip().lower()
    if role not in ROLES:
        raise ValueError("role must be admin or viewer")
    if len(password) < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres")
    existing = fetch_one(conn, "SELECT user_id FROM app_users WHERE email = ?", (email,))
    if existing:
        raise ValueError("Ya existe un usuario con ese email")
    now = utc_now()
    user_id = secrets.token_urlsafe(12)
    execute(
        conn,
        """
        INSERT INTO app_users (
          user_id, email, password_hash, role, active, must_change_password, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            email,
            hash_password(password),
            role,
            1 if active else 0,
            1 if must_change_password else 0,
            now,
            now,
        ),
    )
    row = fetch_one(conn, "SELECT * FROM app_users WHERE user_id = ?", (user_id,))
    assert row is not None
    return public_user(row)


def login_hints() -> dict[str, Any]:
    """Public login metadata. Never returns passwords or recovery codes."""
    with db_session() as conn:
        ensure_auth_tables(conn)
        users = count_users(conn)
        env_recovery = bool((get_settings().aeo_recovery_code or "").strip())
        has_hash = bool(_raw_config_get(conn, RECOVERY_HASH_KEY))
        must_change = fetch_one(
            conn,
            """
            SELECT email FROM app_users
            WHERE role = 'admin' AND active = 1 AND COALESCE(must_change_password, 0) = 1
            ORDER BY created_at ASC
            LIMIT 1
            """,
        )
        return {
            "needs_setup": users == 0,
            "must_change_password": bool(must_change),
            "prefill_defaults": False,
            "recovery_available": bool(env_recovery or has_hash),
            "demo_mode": bool(get_settings().aeo_demo_mode),
            "setup_requires_token": users == 0,
        }


def ensure_email_domain_allowed(email: str, conn: DbConnection) -> None:
    """Add the email domain to auth_allowed_domains if missing."""
    email = normalize_email(email)
    if "@" not in email:
        return
    domain = email.rsplit("@", 1)[-1]
    current = allowed_domains(conn)
    if domain in set(current):
        return
    from aeo.system_config import set_config_value
    from aeo.settings import clear_settings_cache

    merged = sorted({*current, domain})
    set_config_value("auth_allowed_domains", ",".join(merged), conn=conn)
    clear_settings_cache()


def change_credentials(
    conn: DbConnection,
    *,
    user_id: str,
    current_password: str,
    email: str,
    password: str,
) -> dict[str, Any]:
    row = fetch_one(conn, "SELECT * FROM app_users WHERE user_id = ?", (user_id,))
    if not row:
        raise ValueError("Usuario no encontrado")
    if not verify_password(current_password, row["password_hash"]):
        raise ValueError("Contraseña actual incorrecta")
    if len(password) < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres")
    new_email_norm = normalize_email(email)
    if verify_password(password, row["password_hash"]) and new_email_norm == normalize_email(row["email"]):
        raise ValueError("Elige un email o contraseña distintos a los actuales")
    ensure_email_domain_allowed(email, conn)
    new_email = validate_email(email, conn=conn)
    if new_email != row["email"]:
        clash = fetch_one(conn, "SELECT user_id FROM app_users WHERE email = ?", (new_email,))
        if clash and clash["user_id"] != user_id:
            raise ValueError("Ya existe un usuario con ese email")
    now = utc_now()
    new_hash = hash_password(password)
    execute(
        conn,
        """
        UPDATE app_users
        SET email = ?, password_hash = ?, must_change_password = 0, updated_at = ?
        WHERE user_id = ?
        """,
        (new_email, new_hash, now, user_id),
    )
    updated = fetch_one(conn, "SELECT * FROM app_users WHERE user_id = ?", (user_id,))
    assert updated is not None
    if normalize_email(updated["email"]) != new_email:
        raise ValueError("No se pudo persistir el nuevo email")
    if int(updated.get("must_change_password") or 0) != 0:
        raise ValueError("No se pudo cerrar el flag must_change_password")
    if not verify_password(password, updated["password_hash"]):
        raise ValueError("No se pudo verificar la nueva contraseña en base de datos")
    # Drop other sessions for this user so old cookies cannot linger with stale expectations.
    execute(conn, "DELETE FROM app_sessions WHERE user_id = ?", (user_id,))
    recovery = issue_recovery_code(conn)
    payload = public_user(updated)
    payload["recovery_code"] = recovery
    return payload


def recover_admin_access(
    conn: DbConnection,
    *,
    recovery_code: str,
    email: str,
    password: str,
) -> dict[str, Any]:
    """Beta break-glass: reset the first admin using a recovery code (no email needed)."""
    from aeo.install_token import lock_install

    lock_install(conn)
    if not verify_recovery_code(conn, recovery_code):
        raise ValueError("Código de recuperación inválido")
    consume_recovery_code(conn, recovery_code)
    if len(password) < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres")
    ensure_email_domain_allowed(email, conn)
    new_email = validate_email(email, conn=conn)
    admin = fetch_one(
        conn,
        """
        SELECT * FROM app_users
        WHERE role = 'admin'
        ORDER BY created_at ASC
        LIMIT 1
        """,
    )
    if not admin:
        raise ValueError("No hay admin que recuperar")
    if new_email != admin["email"]:
        clash = fetch_one(conn, "SELECT user_id FROM app_users WHERE email = ?", (new_email,))
        if clash and clash["user_id"] != admin["user_id"]:
            raise ValueError("Ya existe un usuario con ese email")
    now = utc_now()
    new_hash = hash_password(password)
    execute(
        conn,
        """
        UPDATE app_users
        SET email = ?, password_hash = ?, must_change_password = 0, active = 1, updated_at = ?
        WHERE user_id = ?
        """,
        (new_email, new_hash, now, admin["user_id"]),
    )
    updated = fetch_one(conn, "SELECT * FROM app_users WHERE user_id = ?", (admin["user_id"],))
    assert updated is not None
    if not verify_password(password, updated["password_hash"]):
        raise ValueError("No se pudo verificar la nueva contraseña en base de datos")
    execute(conn, "DELETE FROM app_sessions WHERE user_id = ?", (admin["user_id"],))
    recovery = issue_recovery_code(conn)
    payload = public_user(updated)
    payload["recovery_code"] = recovery
    return payload


def update_user(
    conn: DbConnection,
    user_id: str,
    *,
    email: str | None = None,
    password: str | None = None,
    role: str | None = None,
    active: bool | None = None,
) -> dict[str, Any]:
    row = fetch_one(conn, "SELECT * FROM app_users WHERE user_id = ?", (user_id,))
    if not row:
        raise ValueError("Usuario no encontrado")
    new_email = validate_email(email) if email is not None else row["email"]
    if email is not None and new_email != row["email"]:
        clash = fetch_one(conn, "SELECT user_id FROM app_users WHERE email = ?", (new_email,))
        if clash:
            raise ValueError("Ya existe un usuario con ese email")
    new_role = row["role"]
    if role is not None:
        new_role = role.strip().lower()
        if new_role not in ROLES:
            raise ValueError("role must be admin or viewer")
    new_active = int(row.get("active") or 0)
    if active is not None:
        new_active = 1 if active else 0
        if not new_active and row["role"] == "admin":
            admins = fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM app_users WHERE role = 'admin' AND active = 1 AND user_id != ?",
                (user_id,),
            )
            if not admins or int(admins["n"]) < 1:
                raise ValueError("No se puede desactivar el último admin")
    password_hash = row["password_hash"]
    if password is not None and password != "":
        if len(password) < 8:
            raise ValueError("La contraseña debe tener al menos 8 caracteres")
        password_hash = hash_password(password)
    now = utc_now()
    execute(
        conn,
        """
        UPDATE app_users
        SET email = ?, password_hash = ?, role = ?, active = ?, updated_at = ?
        WHERE user_id = ?
        """,
        (new_email, password_hash, new_role, new_active, now, user_id),
    )
    if new_role != "admin" and row["role"] == "admin":
        admins = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM app_users WHERE role = 'admin' AND active = 1",
        )
        if not admins or int(admins["n"]) < 1:
            raise ValueError("Debe quedar al menos un admin activo")
    updated = fetch_one(conn, "SELECT * FROM app_users WHERE user_id = ?", (user_id,))
    assert updated is not None
    return public_user(updated)


def delete_user(conn: DbConnection, user_id: str) -> None:
    row = fetch_one(conn, "SELECT * FROM app_users WHERE user_id = ?", (user_id,))
    if not row:
        raise ValueError("Usuario no encontrado")
    if row["role"] == "admin" and int(row.get("active") or 0):
        admins = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM app_users WHERE role = 'admin' AND active = 1 AND user_id != ?",
            (user_id,),
        )
        if not admins or int(admins["n"]) < 1:
            raise ValueError("No se puede eliminar el último admin")
    execute(conn, "DELETE FROM app_sessions WHERE user_id = ?", (user_id,))
    execute(conn, "DELETE FROM app_users WHERE user_id = ?", (user_id,))


def list_users(conn: DbConnection) -> list[dict[str, Any]]:
    rows = fetch_all(conn, "SELECT * FROM app_users ORDER BY email ASC")
    return [public_user(r) for r in rows]


def authenticate(conn: DbConnection, email: str, password: str) -> dict[str, Any]:
    email = normalize_email(email)
    row = fetch_one(conn, "SELECT * FROM app_users WHERE email = ?", (email,))
    if not row or not verify_password(password, row["password_hash"]):
        raise ValueError("Email o contraseña incorrectos")
    if not int(row.get("active") or 0):
        raise ValueError("Usuario desactivado")
    if not email_domain_allowed(email):
        raise ValueError("Dominio de email no permitido")
    return public_user(row)


def create_session(conn: DbConnection, user_id: str) -> tuple[str, str]:
    session_id = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    expires = now + timedelta(days=session_days())
    expires_at = expires.isoformat()
    execute(
        conn,
        """
        INSERT INTO app_sessions (session_id, user_id, expires_at, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (session_id, user_id, expires_at, now.isoformat()),
    )
    return session_id, expires_at


def delete_session(conn: DbConnection, session_id: str) -> None:
    execute(conn, "DELETE FROM app_sessions WHERE session_id = ?", (session_id,))


def resolve_session(conn: DbConnection, session_id: str | None) -> dict[str, Any] | None:
    if not session_id:
        return None
    row = fetch_one(
        conn,
        """
        SELECT u.*
        FROM app_sessions s
        JOIN app_users u ON u.user_id = s.user_id
        WHERE s.session_id = ?
        """,
        (session_id,),
    )
    if not row:
        return None
    expires_row = fetch_one(
        conn,
        "SELECT expires_at FROM app_sessions WHERE session_id = ?",
        (session_id,),
    )
    if not expires_row:
        return None
    try:
        expires = datetime.fromisoformat(str(expires_row["expires_at"]).replace("Z", "+00:00"))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
    except ValueError:
        delete_session(conn, session_id)
        return None
    if expires < datetime.now(timezone.utc):
        delete_session(conn, session_id)
        return None
    if not int(row.get("active") or 0):
        return None
    return public_user(row)


def set_session_cookie(response: Response, session_id: str, expires_at: str) -> None:
    settings = get_settings()
    try:
        expires = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
    except ValueError:
        expires = datetime.now(timezone.utc) + timedelta(days=session_days())
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        httponly=True,
        secure=bool(settings.auth_cookie_secure),
        samesite="lax",
        expires=expires,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def service_admin_user() -> dict[str, Any]:
    return {
        "user_id": "service",
        "email": "service@local",
        "role": "admin",
        "active": True,
        "must_change_password": False,
        "created_at": None,
        "updated_at": None,
        "service": True,
    }


def get_request_user(request: Request) -> dict[str, Any] | None:
    return getattr(request.state, "user", None)


def require_user(request: Request) -> dict[str, Any]:
    user = get_request_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def require_admin(request: Request) -> dict[str, Any]:
    user = require_user(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin role required")
    return user


def viewer_mutation_allowed(method: str, path: str) -> bool:
    method = method.upper()
    path = path.rstrip("/") or path
    if (method, path) in VIEWER_MUTATION_ALLOWLIST:
        return True
    # Exact POST /api/opportunities (no trailing id)
    if method == "POST" and path == "/api/opportunities":
        return True
    if method == "POST" and path == "/api/opportunities/bulk-status":
        return True
    if method == "PATCH" and path.startswith("/api/opportunities/"):
        rest = path[len("/api/opportunities/") :]
        if rest and "/" not in rest and rest != "generate" and rest != "bulk-status":
            return True
    return False


def mutation_forbidden_for_role(role: str, method: str, path: str) -> bool:
    """Return True if this role must not perform the mutation."""
    if method.upper() not in {"POST", "PATCH", "PUT", "DELETE"}:
        return False
    if role == "admin":
        return False
    if role == "viewer":
        return not viewer_mutation_allowed(method, path)
    return True


def path_is_auth_open(path: str) -> bool:
    return path in {
        "/health",
        "/api/auth/login",
        "/api/auth/logout",
        "/api/auth/login-hints",
        "/api/auth/recovery",
        "/api/auth/setup",
    }
