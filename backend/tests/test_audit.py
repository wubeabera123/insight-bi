"""Audit log: events recorded by the routes, append-only storage, filters, paging and CSV export."""

import csv
import io
import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.api.deps import get_current_membership
from app.db.session import engine, get_db
from app.main import app
from app.models import AuditEvent, Membership, Organization, Role, User
from app.services import audit


@pytest.fixture
def db():
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
    yield session
    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def org(db):
    o = Organization(name="Audit Co", slug=f"audit-co-{uuid.uuid4().hex[:6]}")
    db.add(o)
    db.flush()
    people = {}
    for name, role in (("owner", Role.owner), ("admin", Role.admin), ("member", Role.member)):
        user = User(email=f"{name}-{uuid.uuid4().hex[:6]}@example.com", full_name=name.title(), hashed_password="x",
                    email_verified_at=datetime.now(UTC))
        db.add(user)
        db.flush()
        people[name] = Membership(user_id=user.id, organization_id=o.id, role=role)
        db.add(people[name])
    db.commit()
    return {"org": o, **people}


@pytest.fixture
def client(db, org):
    acting = {"as": org["owner"]}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: acting["as"]
    c = TestClient(app)
    c.acting = acting
    yield c
    app.dependency_overrides.clear()


def events(db, org) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.organization_id == org["org"].id)
                           .order_by(AuditEvent.created_at)))


# ---------- recording ----------

def test_changes_made_through_the_api_are_recorded(client, db, org):
    term = client.post("/api/glossary", json={"term": "Net revenue", "definition": "After discounts"}).json()
    client.put(f"/api/glossary/{term['id']}", json={"term": "Net revenue", "definition": "After discounts and returns"})
    client.delete(f"/api/glossary/{term['id']}")
    client.patch(f"/api/team/members/{org['member'].id}", json={"role": "admin"})

    log = events(db, org)
    assert [e.action for e in log] == ["glossary.added", "glossary.updated", "glossary.deleted", "member.role_changed"]
    owner = db.get(User, org["owner"].user_id)
    assert all(e.actor_id == owner.id and e.actor_name == f"Owner <{owner.email}>" for e in log)
    assert log[0].target_type == "glossary_term" and log[0].target_label == "Net revenue"
    assert log[2].target_id == uuid.UUID(term["id"])  # still known after the term is gone
    assert log[1].details == {"from": "After discounts", "to": "After discounts and returns"}
    assert audit.describe(log[3]).endswith("(member -> admin)")
    assert log[0].ip_address == "testclient"


def test_failed_changes_and_reads_are_not_recorded(client, db, org):
    client.acting["as"] = org["member"]
    assert client.post("/api/glossary", json={"term": "X", "definition": "y"}).status_code == 403
    client.get("/api/glossary")
    assert events(db, org) == []


def test_leaving_is_recorded_as_leaving(client, db, org):
    client.acting["as"] = org["member"]
    assert client.delete(f"/api/team/members/{org['member'].id}").status_code == 204
    [event] = events(db, org)
    assert event.action == "member.left" and event.target_label.startswith("Member (")


def test_only_known_actions_can_be_recorded(db, org):
    with pytest.raises(ValueError):
        audit.record(db, org["org"].id, None, "dataset.stolen")


# ---------- append-only ----------

def test_entries_cannot_be_changed_or_deleted(db, org):
    event = audit.record(db, org["org"].id, None, "tile.added", target_label="Revenue")
    for statement in (
        text("UPDATE audit_events SET actor_name = 'Someone else' WHERE id = :id"),
        text("DELETE FROM audit_events WHERE id = :id"),
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            with db.begin_nested():
                db.execute(statement, {"id": event.id})
    assert db.scalar(select(AuditEvent.actor_name).where(AuditEvent.id == event.id)) == "System"


def test_deleting_the_organization_or_the_person_still_works(db, org):
    user = db.get(User, org["owner"].user_id)
    audit.record(db, org["org"].id, user, "tile.added")
    db.execute(delete(User).where(User.id == user.id))  # cascade: actor_id -> NULL, name kept
    assert [(e.actor_id, e.actor_name.startswith("Owner")) for e in events(db, org)] == [(None, True)]
    db.execute(delete(Organization).where(Organization.id == org["org"].id))  # cascade: rows removed
    assert db.scalar(select(AuditEvent).where(AuditEvent.organization_id == org["org"].id)) is None


# ---------- reading ----------

def test_owners_and_admins_read_members_cannot(client, org):
    client.post("/api/glossary", json={"term": "Margin", "definition": "Profit share"})
    client.acting["as"] = org["admin"]
    [event] = client.get("/api/audit").json()
    assert event["description"] == "Added a glossary term: Margin" and event["actor_name"].startswith("Owner <")
    client.acting["as"] = org["member"]
    assert client.get("/api/audit").status_code == 403
    assert client.get("/api/audit/export").status_code == 403


def test_filters_and_paging(client, db, org):
    owner, admin = db.get(User, org["owner"].user_id), db.get(User, org["admin"].user_id)
    for i in range(5):
        audit.record(db, org["org"].id, owner if i % 2 else admin, "tile.added", target_label=f"Tile {i}")
    audit.record(db, org["org"].id, owner, "member.invited", target_label="new@example.com")

    assert [e["action"] for e in client.get("/api/audit", params={"category": "member"}).json()] == ["member.invited"]
    mine = client.get("/api/audit", params={"actor_id": str(owner.id)}).json()
    assert len(mine) == 3 and {e["actor_id"] for e in mine} == {str(owner.id)}
    assert client.get("/api/audit", params={"category": "nonsense"}).status_code == 422

    first = client.get("/api/audit", params={"limit": 4}).json()
    rest = client.get("/api/audit", params={"limit": 4, "before": first[-1]["created_at"],
                                            "before_id": first[-1]["id"]}).json()
    labels = [e["target_label"] for e in first + rest]
    assert labels == ["new@example.com", "Tile 4", "Tile 3", "Tile 2", "Tile 1", "Tile 0"]  # newest first, no gaps


def test_csv_export_is_safe_to_open_in_a_spreadsheet(client, db, org):
    audit.record(db, org["org"].id, db.get(User, org["owner"].user_id), "dataset.uploaded",
                 target_label='=HYPERLINK("http://evil.example","Click")', ip_address="196.188.1.2")
    response = client.get("/api/audit/export")
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"].startswith('attachment; filename="audit-log-')
    header, row = list(csv.reader(io.StringIO(response.text)))
    assert header[:3] == ["time_utc", "who", "action"]
    assert row[2] == "dataset.uploaded" and row[6] == "196.188.1.2"
    assert row[3] == "Uploaded a dataset: =HYPERLINK(\"http://evil.example\",\"Click\")"  # not at the start: inert
    assert audit._cell("=1+1") == "'=1+1" and audit._cell("-5") == "'-5"
