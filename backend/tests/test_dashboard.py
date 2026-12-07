import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai.executor import QueryResult
from app.api.deps import get_current_membership
from app.db.session import engine, get_db
from app.main import app
from app.models import Dataset, Membership, Organization, QueryLog, Role, User
from app.services import dashboard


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
    """An organization with a 'sales' dataset, an owner and a member, and two logged answers."""
    o = Organization(name="Tile Co", slug=f"tile-co-{uuid.uuid4().hex[:6]}")
    owner = User(email=f"owner-{uuid.uuid4().hex[:6]}@example.com", full_name="Owner", hashed_password="x")
    member = User(email=f"member-{uuid.uuid4().hex[:6]}@example.com", full_name="Member", hashed_password="x")
    db.add_all([o, owner, member])
    db.flush()
    dataset = Dataset(organization_id=o.id, name="Sales", schema_name="s", table_name="sales",
                      source_filename="sales.csv", row_count=3, columns=[])
    ok = QueryLog(organization_id=o.id, question="Revenue by branch?", sql="SELECT branch, SUM(total) FROM sales GROUP BY 1",
                  status="success", attempts=1, duration_ms=5, model="m", dataset_ids=[])
    failed = QueryLog(organization_id=o.id, question="Profit?", sql=None, status="cannot_answer",
                      attempts=1, duration_ms=5, model="m", dataset_ids=[])
    db.add_all([dataset, ok, failed,
                Membership(user_id=owner.id, organization_id=o.id, role=Role.owner),
                Membership(user_id=member.id, organization_id=o.id, role=Role.member)])
    db.commit()
    memberships = {m.role: m for m in db.query(Membership).filter_by(organization_id=o.id)}
    return {"org": o, "owner": memberships[Role.owner], "member": memberships[Role.member],
            "ok_log": ok, "failed_log": failed, "dataset": dataset}


@pytest.fixture
def client(db, org, monkeypatch):
    acting = {"as": org["owner"]}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: acting["as"]
    monkeypatch.setattr(dashboard, "execute_readonly",
                        lambda org_id, sql, max_rows, timeout: QueryResult(columns=["branch", "total"], rows=[["Bole", 10.5]], truncated=False))
    c = TestClient(app)
    c.acting = acting
    yield c
    app.dependency_overrides.clear()


def save(client, log, title=None):
    return client.post("/api/dashboard/tiles", json={"log_id": str(log.id), "title": title})


def test_save_an_answer_and_list_it(client, org):
    r = save(client, org["ok_log"], "Revenue by branch")
    assert r.status_code == 201 and r.json()["title"] == "Revenue by branch"
    tiles = client.get("/api/dashboard/tiles").json()
    assert [t["title"] for t in tiles] == ["Revenue by branch"]


def test_title_defaults_to_the_question(client, org):
    assert save(client, org["ok_log"]).json()["title"] == "Revenue by branch?"


def test_unanswered_question_cannot_be_saved(client, org):
    r = save(client, org["failed_log"])
    assert r.status_code == 400


def test_tile_refresh_reruns_the_saved_sql(client, org):
    tile = save(client, org["ok_log"]).json()
    data = client.get(f"/api/dashboard/tiles/{tile['id']}/data").json()
    assert data["columns"] == ["branch", "total"] and data["rows"] == [["Bole", 10.5]]
    assert data["refreshed_at"]


def test_tile_whose_dataset_was_deleted_says_so(client, db, org):
    tile = save(client, org["ok_log"]).json()
    db.delete(org["dataset"])
    db.commit()
    r = client.get(f"/api/dashboard/tiles/{tile['id']}/data")
    assert r.status_code == 409 and "no longer available" in r.json()["detail"]


def test_move_up_and_rename(client, org):
    first = save(client, org["ok_log"], "A").json()
    second = save(client, org["ok_log"], "B").json()
    client.patch(f"/api/dashboard/tiles/{second['id']}", json={"move": "up", "title": "B renamed"})
    assert [t["title"] for t in client.get("/api/dashboard/tiles").json()] == ["B renamed", "A"]
    assert first["id"] != second["id"]


def test_member_cannot_remove_someone_elses_tile_but_owner_can(client, org):
    tile = save(client, org["ok_log"]).json()  # added by the owner
    client.acting["as"] = org["member"]
    assert client.delete(f"/api/dashboard/tiles/{tile['id']}").status_code == 403
    client.acting["as"] = org["owner"]
    assert client.delete(f"/api/dashboard/tiles/{tile['id']}").status_code == 204


def test_other_organizations_cannot_see_or_use_tiles(client, org, db):
    tile = save(client, org["ok_log"]).json()
    stranger = Membership(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=Role.owner)
    client.acting["as"] = stranger
    assert client.get("/api/dashboard/tiles").json() == []
    assert client.get(f"/api/dashboard/tiles/{tile['id']}/data").status_code == 404
    assert save(client, org["ok_log"]).status_code == 404  # can't save another org's answer
