"""Dataset versions: upload newer data into the same dataset, keep the earlier data, restore it."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import get_current_membership
from app.core.identifiers import org_history_schema_name, org_reader_role
from app.db.session import engine, get_db
from app.main import app
from app.models import AuditEvent, DashboardTile, Dataset, DatasetVersion, Membership, Organization, Role, User
from app.services import access, versions
from app.services.ingestion import delete_dataset, ingest_file

V1 = b"Branch,Total (ETB),Discount\nBole,100,5\nPiassa,80,0\n"
V2 = b"Branch,Total (ETB),Discount,City\nBole,100,5,Addis\nPiassa,80,0,Addis\nAdama,50,1,Adama\n"
NO_DISCOUNT = b"Branch,Total (ETB)\nBole,1\n"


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
    o = Organization(name="Version Co", slug=f"version-co-{uuid.uuid4().hex[:6]}")
    db.add(o)
    db.flush()
    people = {}
    for name, role in (("owner", Role.owner), ("member", Role.member)):
        user = User(email=f"{name}-{uuid.uuid4().hex[:6]}@example.com", full_name=name.title(), hashed_password="x")
        db.add(user)
        db.flush()
        people[name] = Membership(user_id=user.id, organization_id=o.id, role=role)
        db.add(people[name])
    db.commit()
    sales = ingest_file(db, people["owner"], "sales.csv", V1, "Sales")
    return {"org": o, "sales": sales, **people}


def rows(db, dataset):
    return db.execute(text(f'SELECT * FROM "{dataset.schema_name}"."{dataset.table_name}" ORDER BY 1')).all()


def test_new_upload_replaces_the_data_and_keeps_the_old(db, org):
    sales = org["sales"]
    version, changes = versions.replace_data(db, org["owner"], sales, "sales-dec.csv", V2)

    assert (sales.version, sales.row_count, sales.source_filename) == (2, 3, "sales-dec.csv")
    assert db.get(Dataset, sales.id).table_name == "sales"  # same dataset: tiles and History keep working
    assert len(rows(db, sales)) == 3
    assert (changes.old_rows, changes.new_rows, changes.added, changes.removed) == (2, 3, ["City"], [])

    listed = versions.list_versions(db, sales)
    assert [(v.version, v.row_count, v.archive_table is not None) for v in listed] == [(2, 3, False), (1, 2, True)]
    old, preview = versions.preview(db, sales, listed[1].id)
    assert [r["branch"] for r in preview] == ["Bole", "Piassa"] and "city" not in preview[0]

    # the AI's read-only role can't reach the earlier data
    role, history = org_reader_role(org["org"].id), org_history_schema_name(org["org"].id)
    assert db.execute(text("SELECT has_schema_privilege(:r, :s, 'USAGE')"), {"r": role, "s": history}).scalar() is False
    assert db.execute(text("SELECT has_table_privilege(:r, :t, 'SELECT')"),
                      {"r": role, "t": f'"{history}"."{old.archive_table}"'}).scalar() is False


def test_missing_columns_need_confirmation_and_name_the_tiles(db, org):
    sales = org["sales"]
    db.add(DashboardTile(organization_id=org["org"].id, title="Discounts", question="q",
                         sql="SELECT SUM(discount) FROM sales", dataset_ids=[str(sales.id)]))
    db.add(DashboardTile(organization_id=org["org"].id, title="Revenue", question="q",
                         sql="SELECT SUM(total_etb) FROM sales", dataset_ids=[str(sales.id)]))
    db.commit()
    access.set_restricted_columns(db, org["owner"], sales, {"discount": []})

    changes = versions.check_upload(db, sales, "x.csv", NO_DISCOUNT)
    assert changes.removed == ["Discount"] and changes.affected_tiles == ["Discounts"]
    with pytest.raises(versions.VersionError) as exc:
        versions.replace_data(db, org["owner"], sales, "x.csv", NO_DISCOUNT)
    assert exc.value.status == 409 and sales.version == 1

    versions.replace_data(db, org["owner"], sales, "x.csv", NO_DISCOUNT, allow_removed=True)
    assert sales.version == 2 and sales.restricted_columns == {}  # the hidden column is gone


def test_column_type_changes_are_reported():
    sales = Dataset(row_count=1, organization_id=uuid.uuid4(), table_name="t", columns=[
        {"name": "a", "type": "integer"}, {"name": "b", "type": "text", "original_name": "B"}])
    changes = versions.compare(None, sales, [{"name": "a", "type": "number"}, {"name": "b", "type": "date"}], 1)
    assert changes.retyped == [{"column": "B", "old": "text", "new": "date"}]  # integer -> number is fine


def test_restore_brings_old_data_back_as_a_new_version(db, org):
    sales = org["sales"]
    versions.replace_data(db, org["owner"], sales, "dec.csv", V2)
    first = next(v for v in versions.list_versions(db, sales) if v.version == 1)
    restored = versions.restore(db, org["owner"], sales, first.id)

    assert (restored.version, restored.restored_from, sales.version, sales.row_count) == (3, 1, 3, 2)
    assert [r.branch for r in rows(db, sales)] == ["Bole", "Piassa"]
    assert [c["name"] for c in sales.columns] == ["branch", "total_etb", "discount"]
    assert sales.columns[0]["values"] == ["Bole", "Piassa"]  # profiled again for the AI
    assert [v.version for v in versions.list_versions(db, sales) if v.archive_table] == [2, 1]  # nothing lost

    with pytest.raises(versions.VersionError, match="already the current"):
        versions.restore(db, org["owner"], sales, restored.id)


def test_only_the_latest_versions_keep_their_rows(db, org):
    sales = org["sales"]
    for i in range(versions.MAX_KEPT_VERSIONS + 2):
        versions.replace_data(db, org["owner"], sales, f"v{i + 2}.csv", V2)
    listed = versions.list_versions(db, sales)
    assert len(listed) == versions.MAX_KEPT_VERSIONS + 3
    assert [v.version for v in listed if v.archive_table] == list(range(sales.version - 1, 2, -1))
    with pytest.raises(versions.VersionError) as exc:
        versions.restore(db, org["owner"], sales, listed[-1].id)
    assert exc.value.status == 410


def test_deleting_the_dataset_drops_its_earlier_data(db, org):
    sales = org["sales"]
    versions.replace_data(db, org["owner"], sales, "dec.csv", V2)
    archive = next(v.archive_table for v in versions.list_versions(db, sales) if v.archive_table)
    history = org_history_schema_name(org["org"].id)
    delete_dataset(db, sales)
    assert db.execute(text("SELECT to_regclass(:t)"), {"t": f'"{history}"."{archive}"'}).scalar() is None
    assert db.scalar(select(DatasetVersion).where(DatasetVersion.dataset_id == sales.id)) is None


def test_database_imports_are_refreshed_by_sync_not_by_upload(db, org):
    org["sales"].connection_id = uuid.uuid4()
    with pytest.raises(versions.VersionError, match="Sync"):
        versions.check_upload(db, org["sales"], "x.csv", V2)


@pytest.fixture
def client(db, org):
    acting = {"as": org["owner"]}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: acting["as"]
    c = TestClient(app)
    c.acting = acting
    yield c
    app.dependency_overrides.clear()


def test_api_check_replace_list_preview_restore(client, db, org):
    base = f"/api/datasets/{org['sales'].id}"
    file = {"file": ("sales-dec.csv", V2, "text/csv")}

    r = client.post(f"{base}/versions/check", files=file)
    assert r.status_code == 200 and r.json()["added"] == ["City"]
    assert db.get(Dataset, org["sales"].id).version == 1  # a check writes nothing

    r = client.post(f"{base}/versions", files=file)
    assert r.status_code == 201, r.text
    assert r.json()["dataset"]["version"] == 2 and r.json()["dataset"]["row_count"] == 3

    r = client.post(f"{base}/versions", files={"file": ("x.csv", NO_DISCOUNT, "text/csv")})
    assert r.status_code == 409 and "Discount" in r.json()["detail"]

    listed = client.get(f"{base}/versions").json()
    assert [(v["version"], v["current"], v["kept"], v["created_by"]) for v in listed] == [
        (2, True, True, "Owner"), (1, False, True, "Owner")]
    preview = client.get(f"{base}/versions/{listed[1]['id']}/preview").json()
    assert len(preview["rows"]) == 2 and preview["version"]["column_count"] == 3

    r = client.post(f"{base}/versions/{listed[1]['id']}/restore")
    assert r.status_code == 200 and r.json()["version"] == 3 and r.json()["row_count"] == 2

    actions = db.scalars(select(AuditEvent.action).where(AuditEvent.organization_id == org["org"].id)).all()
    assert actions.count("dataset.replaced") == 1 and actions.count("dataset.restored") == 1

    client.acting["as"] = org["member"]  # members can't change or browse the data's versions
    assert client.post(f"{base}/versions", files=file).status_code == 403
    assert client.get(f"{base}/versions").status_code == 403
