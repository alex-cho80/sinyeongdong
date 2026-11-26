"""Symmetric encryption helpers.

Two deliberately separate keys:
- ``encrypt``/``decrypt``: Fernet with ``Settings.connection_enc_key`` (external API keys,
  used by later tasks).
- MFA secrets: Fernet with a key derived (HKDF-SHA256, info=b"mfa-secret") from
  ``Settings.app_secret_key``.
"""

import base64

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings


def _connection_fernet() -> Fernet:
    key = get_settings().connection_enc_key
    if not key:
        raise RuntimeError("CONNECTION_ENC_KEY is not configured")
    return Fernet(key.encode())


def encrypt(plain: str) -> str:
    return _connection_fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    return _connection_fernet().decrypt(token.encode()).decode()


def mask(plain: str) -> str:
    """Display form of a secret: ``****`` + last 4 chars; ``****`` alone if shorter than 8."""
    return "****" + plain[-4:] if len(plain) >= 8 else "****"


def _mfa_fernet() -> Fernet:
    secret = get_settings().app_secret_key
    if not secret:
        raise RuntimeError("APP_SECRET_KEY is not configured")
    raw = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"mfa-secret"
    ).derive(secret.encode())
    return Fernet(base64.urlsafe_b64encode(raw))


def encrypt_mfa_secret(plain: str) -> str:
    return _mfa_fernet().encrypt(plain.encode()).decode()


def decrypt_mfa_secret(token: str) -> str:
    return _mfa_fernet().decrypt(token.encode()).decode()
