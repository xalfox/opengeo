"""AES-GCM helpers for integration secrets. The key never leaves the process."""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ENC_PREFIX = "enc:v1:"


def secrets_key_configured() -> bool:
    return bool(os.environ.get("AEO_SECRETS_KEY", "").strip())


def _key() -> bytes:
    raw = os.environ.get("AEO_SECRETS_KEY", "").strip()
    if not raw:
        raise RuntimeError("AEO_SECRETS_KEY is not set")
    try:
        decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        if len(decoded) == 32:
            return decoded
    except Exception:
        pass
    # Accept a passphrase only outside production. Production must use 32 raw bytes.
    env = (os.environ.get("AEO_ENV") or os.environ.get("ENV") or "").strip().lower()
    if env in {"prod", "production"}:
        raise RuntimeError("AEO_SECRETS_KEY must be 32 url-safe base64 bytes in production")
    return hashlib.sha256(raw.encode("utf-8")).digest()


def encrypt_secret(plaintext: str) -> str:
    aes = AESGCM(_key())
    nonce = os.urandom(12)
    blob = aes.encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.urlsafe_b64encode(nonce + blob).decode("ascii")


def decrypt_secret(token: str) -> str:
    raw = base64.urlsafe_b64decode(token.encode("ascii"))
    nonce, blob = raw[:12], raw[12:]
    return AESGCM(_key()).decrypt(nonce, blob, None).decode("utf-8")


def wrap_secret(plaintext: str) -> str:
    """Encrypt when a key is configured; otherwise return plaintext (dev/tests)."""
    if not secrets_key_configured():
        return plaintext
    return ENC_PREFIX + encrypt_secret(plaintext)


def unwrap_secret(value: str) -> str:
    text = value or ""
    if not text.startswith(ENC_PREFIX):
        return text
    if not secrets_key_configured():
        raise RuntimeError("Encrypted secret present but AEO_SECRETS_KEY is not set")
    return decrypt_secret(text[len(ENC_PREFIX) :])
