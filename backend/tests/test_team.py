"""Team management: invitations (create, accept, register, expiry), roles and removal rules."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_current_membership, get_current_user
from app.core.security import decode_access_token
from app.db.session import engine, get_db
from app.main import app
from app.models import Invitation, Membership, Organization, Role, User
from app.services import team


@pytest.fixture
def db():
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
    yield session
    session.close()
    transaction.rollback()
    connection.close()


def _user(db, name):
    user = User(email=f"{name}-{uuid.uuid4().hex[:6]}@example.com", full_name=name.title(), hashed_password="x",
                email_verified_at=datetime.now(UTC))
    db.add(user)
    db.flush()
    return user


@pytest.fixture
def org(db):
    o = Organization(name="Team Co", slug=f"team-co-{uuid.uuid4().hex[:6]}")
    db.add(o)
    db.flush()
    people = {}
    for name, role in (("owner", Role.owner), ("admin", Role.admin), ("member", Role.member)):
        user = _user(db, name)
        people[name] = Membership(user_id=user.id, organization_id=o.id, role=role)
        db.add(people[name])
    db.commit()
    return {"org": o, **people}


# ---------- invitations ----------

def test_invite_stores_only_a_hash_and_accepting_joins(db, org):
    invitation, token = team.invite(db, org["admin"], "  New.Person@Example.com ", "member")
    assert invitation.email == "new.person@example.com"
    assert token not in invitation.token_hash and len(invitation.token_hash) == 64

    person = User(email="new.person@example.com", full_name="New", hashed_password="x", email_verified_at=datetime.now(UTC))
    db.add(person)
    db.commit()
    joined = team.accept(db, person, token)
    assert joined.organization_id == org["org"].id and joined.role == Role.member
    with pytest.raises(team.TeamError, match="already used"):
        team.find_by_token(db, token)


def test_invite_is_for_one_email_only(db, org):
    _, token = team.invite(db, org["owner"], "someone@example.com", "member")
    stranger = _user(db, "stranger")
    with pytest.raises(team.TeamError, match="is for someone@example.com"):
        team.accept(db, stranger, token)


def test_new_account_from_invitation_is_confirmed_and_has_no_extra_workspace(db, org):
    _, token = team.invite(db, org["owner"], "fresh@example.com", "admin")
    user, joined = team.register_and_accept(db, token, "Fresh Person", "a-good-password")
    assert user.email_verified_at is not None  # the link reached that inbox
    assert joined.role == Role.admin
    assert [m.organization_id for m in db.query(Membership).filter_by(user_id=user.id)] == [org["org"].id]


def test_inviting_again_replaces_the_old_link(db, org):
    invitation, first = team.invite(db, org["owner"], "twice@example.com", "member")
    invitation.last_sent_at -= timedelta(minutes=5)  # past the resend cooldown
    db.commit()
    _, second = team.invite(db, org["owner"], "twice@example.com", "member")
    with pytest.raises(team.TeamError, match="invalid or was replaced"):
        team.find_by_token(db, first)
    assert team.find_by_token(db, second)


def test_expired_and_member_and_owner_invites_are_refused(db, org):
    invitation, token = team.invite(db, org["owner"], "late@example.com", "member")
    invitation.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    with pytest.raises(team.TeamError, match="expired"):
        team.find_by_token(db, token)
    member_email = db.get(User, org["member"].user_id).email
    with pytest.raises(team.TeamError, match="already a member"):
        team.invite(db, org["owner"], member_email, "member")
    with pytest.raises(team.TeamError, match="admin or member"):
        team.invite(db, org["owner"], "boss@example.com", "owner")


# ---------- roles and removal ----------

def test_admins_cannot_touch_owners_or_make_owners(db, org):
    with pytest.raises(team.TeamError, match="Only an owner"):
        team.change_role(db, org["admin"], org["owner"].id, Role.member)
    with pytest.raises(team.TeamError, match="make someone an owner"):
        team.change_role(db, org["admin"], org["member"].id, Role.owner)
    assert team.change_role(db, org["admin"], org["member"].id, Role.admin).role == Role.admin


def test_the_last_owner_stays(db, org):
    with pytest.raises(team.TeamError, match="at least one owner"):
        team.change_role(db, org["owner"], org["owner"].id, Role.admin)
    with pytest.raises(team.TeamError, match="last owner"):
        team.remove_member(db, org["owner"], org["owner"].id)
    team.change_role(db, org["owner"], org["admin"].id, Role.owner)  # a second owner...
    team.remove_member(db, org["owner"], org["owner"].id)  # ...lets the first one leave


def test_members_can_leave_but_not_remove_others(db, org):
    with pytest.raises(team.TeamError, match="owners and admins"):
        team.remove_member(db, org["member"], org["admin"].id)
    team.remove_member(db, org["member"], org["member"].id)
    assert db.get(Membership, org["member"].id) is None


# ---------- API ----------

@pytest.fixture
def client(db, org):
    acting = {"as": org["owner"]}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: acting["as"]
    app.dependency_overrides[get_current_user] = lambda: db.get(User, acting["as"].user_id)
    c = TestClient(app)
    c.acting = acting
    yield c
    app.dependency_overrides.clear()


def test_api_invite_lookup_register_and_list(client, org, db, monkeypatch):
    sent = []
    monkeypatch.setattr(team, "send_invitation", lambda invitation_id, token: sent.append(token))
    r = client.post("/api/team/invitations", json={"email": "api-new@example.com", "role": "member"})
    assert r.status_code == 201 and r.json()["expired"] is False
    token = sent[0]

    info = client.post("/api/team/invite/lookup", json={"token": token}).json()
    assert info == {"organization": "Team Co", "email": "api-new@example.com", "role": "member",
                    "invited_by": "Owner", "account_exists": False}
    r = client.post("/api/team/invite/register", json={"token": token, "full_name": "Api New", "password": "long-enough"})
    assert r.status_code == 201 and decode_access_token(r.json()["access_token"]) is not None

    names = [m["full_name"] for m in client.get("/api/team/members").json()]
    assert "Api New" in names and client.get("/api/team/invitations").json() == []


def test_api_members_see_the_team_but_cannot_invite(client, org):
    client.acting["as"] = org["member"]
    members = client.get("/api/team/members").json()
    assert len(members) == 3 and [m["is_you"] for m in members].count(True) == 1
    assert client.post("/api/team/invitations", json={"email": "x@example.com"}).status_code == 403
