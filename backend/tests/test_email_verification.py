import re
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.rate_limit import limiter
from app.core.security import create_access_token, create_email_token
from app.db.session import engine, get_db
from app.main import app
from app.models import User
from app.services import verification
from app.services.auth import sign_in_with_google
from app.services.google_auth import GoogleIdentity

PASSWORD = "correct-horse-1"


@pytest.fixture
def db():
    """Session whose changes are rolled back after the test (commits become savepoints)."""
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
    yield session
    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def outbox(monkeypatch):
    """Captures emails instead of sending them."""
    sent: list[dict] = []
    monkeypatch.setattr(
        verification, "send_email", lambda to, subject, text, html: sent.append({"to": to, "text": text, "html": html})
    )
    return sent


@pytest.fixture
def client(db, outbox):
    app.dependency_overrides[get_db] = lambda: db
    limiter._hits.clear()
    yield TestClient(app)
    app.dependency_overrides.clear()
    limiter._hits.clear()


def register(client, email=None):
    email = email or f"user-{uuid.uuid4().hex[:8]}@example.com"
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": PASSWORD, "full_name": "Selam Tesfaye", "organization_name": "Selam Trading"},
    )
    return email, response


def login(client, email, password=PASSWORD):
    return client.post("/api/auth/login", data={"username": email, "password": password})


def token_from(mail: dict) -> str:
    link = re.search(r"https?://\S+/verify-email\?token=\S+", mail["text"]).group(0)
    return parse_qs(urlparse(link).query)["token"][0]


def test_register_sends_link_and_does_not_log_in(client, outbox):
    email, response = register(client)
    assert response.status_code == 201
    assert "access_token" not in response.json()
    assert response.json()["verification_required"] is True
    assert len(outbox) == 1 and outbox[0]["to"] == email
    assert "Confirm email" in outbox[0]["html"]


def test_login_is_refused_until_verified(client):
    email, _ = register(client)
    response = login(client, email)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "email_not_verified"


def test_wrong_password_on_unverified_account_reveals_nothing(client):
    email, _ = register(client)
    response = login(client, email, "wrong-password")
    assert response.status_code == 401  # same as any wrong password: no hint the account is unverified


def test_link_verifies_logs_in_and_unlocks_login(client, outbox):
    email, _ = register(client)
    response = client.post("/api/auth/verify-email", json={"token": token_from(outbox[0])})
    assert response.status_code == 200 and response.json()["access_token"]
    assert login(client, email).status_code == 200


def test_clicking_the_link_twice_is_fine(client, outbox):
    register(client)
    token = token_from(outbox[0])
    assert client.post("/api/auth/verify-email", json={"token": token}).status_code == 200
    assert client.post("/api/auth/verify-email", json={"token": token}).status_code == 200


def test_expired_or_forged_links_are_rejected(client, db, outbox):
    email, _ = register(client)
    user = db.query(User).filter_by(email=email).one()
    expired = create_email_token(user.id, user.email, hours=-1)
    assert client.post("/api/auth/verify-email", json={"token": expired}).status_code == 400
    forged = token_from(outbox[0])[:-4] + "AAAA"
    assert client.post("/api/auth/verify-email", json={"token": forged}).status_code == 400


def test_login_token_cannot_be_used_as_verification_link(client, db):
    email, _ = register(client)
    user = db.query(User).filter_by(email=email).one()
    access_token, _ = create_access_token(user.id)
    assert client.post("/api/auth/verify-email", json={"token": access_token}).status_code == 400


def test_link_stops_working_if_the_email_changes(client, db, outbox):
    email, _ = register(client)
    user = db.query(User).filter_by(email=email).one()
    user.email = f"changed-{uuid.uuid4().hex[:6]}@example.com"
    db.commit()
    assert client.post("/api/auth/verify-email", json={"token": token_from(outbox[0])}).status_code == 400


def test_resend_gives_the_same_answer_for_any_email(client, outbox):
    email, _ = register(client)
    outbox.clear()
    known = client.post("/api/auth/resend-verification", json={"email": email})
    unknown = client.post("/api/auth/resend-verification", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()  # can't be used to discover accounts
    assert [m["to"] for m in outbox] == [email]  # but only the real account gets an email


def test_resend_is_rate_limited_per_email(client):
    email, _ = register(client)
    for _ in range(3):
        assert client.post("/api/auth/resend-verification", json={"email": email}).status_code == 202
    assert client.post("/api/auth/resend-verification", json={"email": email}).status_code == 429


def test_google_sign_in_verifies_and_removes_an_unproven_password(client, db):
    # Someone registers the victim's address with their own password, never verifies...
    email, _ = register(client)
    # ...then the real owner signs in with Google (which proves ownership).
    user, is_new = sign_in_with_google(db, GoogleIdentity(sub="g-123", email=email, full_name="Real Owner", picture=None))
    assert not is_new and user.is_email_verified
    assert user.hashed_password is None  # the squatter's password no longer works
    assert login(client, email).status_code == 401
