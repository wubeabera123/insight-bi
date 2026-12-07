import uuid
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash

from app.core.config import get_settings

# Argon2 is the current recommended password hashing algorithm.
password_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hasher.verify(password, hashed)


def create_access_token(user_id: uuid.UUID) -> tuple[str, int]:
    """Returns (token, expires_in_seconds). The token's subject is the user id."""
    settings = get_settings()
    expires_in = settings.access_token_expire_minutes * 60
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
        "type": "access",
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
    return token, expires_in


def decode_access_token(token: str) -> uuid.UUID | None:
    """Returns the user id if the token is valid and unexpired, otherwise None."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token, settings.secret_key, algorithms=[settings.jwt_algorithm]
        )
        if payload.get("type") != "access":
            return None
        return uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def create_email_token(user_id: uuid.UUID, email: str, hours: int) -> str:
    """Signed, expiring token for the verification link. Its own `type`, so it can
    never be used as a login token (and a login token can't verify an email)."""
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "email": email,
        "iat": now,
        "exp": now + timedelta(hours=hours),
        "type": "verify_email",
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_email_token(token: str) -> tuple[uuid.UUID, str] | None:
    """Returns (user id, email) if the token is a valid, unexpired verification token."""
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
        if payload.get("type") != "verify_email":
            return None
        return uuid.UUID(payload["sub"]), str(payload["email"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None



def create_unsubscribe_token(user_id: uuid.UUID, kind: str, target_id: uuid.UUID) -> str:
    """Link in every report/alert email: removes that one recipient from that one report
    or alert (`kind` = "report" | "alert"). Long-lived (emails are read late) and only
    able to do this one thing."""
    settings = get_settings()
    payload = {"sub": str(user_id), "kind": kind, "target": str(target_id), "type": "unsubscribe"}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_unsubscribe_token(token: str) -> tuple[uuid.UUID, str, uuid.UUID] | None:
    """Returns (user id, kind, report or alert id) for a valid unsubscribe token."""
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
        if payload.get("type") != "unsubscribe" or payload.get("kind") not in ("report", "alert"):
            return None
        return uuid.UUID(payload["sub"]), payload["kind"], uuid.UUID(payload["target"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None
