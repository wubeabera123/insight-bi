import uuid

import pytest
from sqlalchemy.orm import Session

from app.db.session import engine
from app.models import Membership, Role, User
from app.services import google_auth
from app.services.auth import authenticate, sign_in_with_google
from app.services.google_auth import GoogleAuthError, GoogleIdentity, verify_google_credential

CLIENT_ID = "test-client.apps.googleusercontent.com"


def fake_claims(**overrides):
    claims = {
        "iss": "https://accounts.google.com",
        "sub": "1234567890",
        "email": "Abebe@Example.com",
        "email_verified": True,
        "name": "Abebe Kebede",
        "picture": "https://example.com/a.png",
    }
    claims.update(overrides)
    return claims


@pytest.fixture
def google_returns(monkeypatch):
    """Replace Google's signature check with a fake that returns given claims (or raises)."""

    def install(result):
        def fake_verify(token, request, audience):
            assert audience == CLIENT_ID  # we must always pass OUR client id as audience
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(google_auth.id_token, "verify_oauth2_token", fake_verify)

    return install


@pytest.fixture
def db():
    """A session whose changes are rolled back after each test (commits become savepoints)."""
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    yield session
    session.close()
    transaction.rollback()
    connection.close()


def identity(email: str, sub: str | None = None, name: str = "Abebe Kebede") -> GoogleIdentity:
    return GoogleIdentity(sub=sub or uuid.uuid4().hex, email=email, full_name=name, picture=None)


# ---------- token verification ----------

def test_valid_token_returns_identity_with_lowercased_email(google_returns):
    google_returns(fake_claims())
    result = verify_google_credential("token", CLIENT_ID)
    assert result.email == "abebe@example.com"
    assert result.sub == "1234567890"
    assert result.full_name == "Abebe Kebede"


def test_bad_signature_or_wrong_audience_is_rejected(google_returns):
    google_returns(ValueError("Token has wrong audience"))
    with pytest.raises(GoogleAuthError):
        verify_google_credential("token", CLIENT_ID)


def test_unverified_email_is_rejected(google_returns):
    google_returns(fake_claims(email_verified=False))
    with pytest.raises(GoogleAuthError, match="not verified"):
        verify_google_credential("token", CLIENT_ID)


def test_non_google_issuer_is_rejected(google_returns):
    google_returns(fake_claims(iss="https://evil.example.com"))
    with pytest.raises(GoogleAuthError):
        verify_google_credential("token", CLIENT_ID)


# ---------- account matching ----------

def test_new_google_user_gets_account_and_owned_workspace(db):
    email = f"new-{uuid.uuid4().hex[:8]}@example.com"
    user, is_new = sign_in_with_google(db, identity(email))
    assert is_new is True
    assert user.hashed_password is None
    membership = db.query(Membership).filter_by(user_id=user.id).one()
    assert membership.role == Role.owner
    assert membership.organization.name == "Abebe's workspace"


def test_second_sign_in_returns_same_user(db):
    ident = identity(f"again-{uuid.uuid4().hex[:8]}@example.com")
    first, _ = sign_in_with_google(db, ident)
    second, is_new = sign_in_with_google(db, ident)
    assert is_new is False
    assert second.id == first.id


def test_existing_password_account_is_linked_by_verified_email(db):
    email = f"linked-{uuid.uuid4().hex[:8]}@example.com"
    existing = User(email=email, hashed_password="x", full_name="Existing")
    db.add(existing)
    db.commit()

    user, is_new = sign_in_with_google(db, identity(email, sub="google-sub-42"))
    assert is_new is False
    assert user.id == existing.id
    assert user.google_sub == "google-sub-42"


def test_google_only_account_cannot_log_in_with_a_password(db):
    email = f"nopass-{uuid.uuid4().hex[:8]}@example.com"
    sign_in_with_google(db, identity(email))
    assert authenticate(db, email, "anything") is None
