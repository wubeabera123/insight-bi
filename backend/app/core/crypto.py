"""Encrypts secrets we must store and use again (database connection passwords).

Fernet = AES-128 + HMAC (authenticated: tampering is detected). The key is derived from
SECRET_KEY, so changing SECRET_KEY makes stored passwords unreadable (connections then need
their password entered again).
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class DecryptionError(Exception):
    pass


def _fernet() -> Fernet:
    digest = hashlib.sha256(b"insightbi-connections:" + get_settings().secret_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise DecryptionError("Stored password can't be decrypted (was SECRET_KEY changed?)") from exc
