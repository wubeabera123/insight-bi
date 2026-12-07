"""Database connections: SSRF guard, encryption, and a real import + sync from a Postgres source.

The 'company database' is the dev Postgres itself (host `db`), with a throwaway schema.
"""

import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_current_membership
from app.core import network
from app.core.config import get_settings
from app.core.crypto import DecryptionError, decrypt, encrypt
from app.core.network import BlockedHostError, resolve_public_host
from app.db.session import engine, get_db
from app.main import app
from app.models import Membership, Organization, Role, User
from app.services import connections as svc

SOURCE = svc.ConnectionParams(host="db", port=5432, database="insight", username="insight",
                              password="insight", ssl_mode="disable")


# ---------- SSRF guard ----------

@pytest.fixture
def production_rules(monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_private_db_hosts", False)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "10.1.2.3", "192.168.1.10", "169.254.169.254", "db"])
def test_private_and_internal_hosts_are_blocked_in_production(production_rules, host):
    with pytest.raises(BlockedHostError):
        resolve_public_host(host, 5432)


def test_public_host_is_allowed_and_pinned_to_the_checked_ip(production_rules, monkeypatch):
    monkeypatch.setattr(network.socket, "getaddrinfo",
                        lambda host, port, type: [(None, None, None, None, ("93.184.216.34", port))])
    assert resolve_public_host("db.example.com", 5432) == "93.184.216.34"


def test_unknown_host_has_a_clear_message():
    with pytest.raises(BlockedHostError, match="could not be found"):
        resolve_public_host("no-such-host.invalid", 5432)


# ---------- encryption ----------

def test_password_is_encrypted_and_tampering_is_detected():
    token = encrypt("s3cret!")
    assert "s3cret" not in token and decrypt(token) == "s3cret!"
    with pytest.raises(DecryptionError):
        decrypt(token[:-4] + "AAAA")


# ---------- real source database ----------

@pytest.fixture
def source_schema():
    """A committed throwaway schema in the dev Postgres, playing the company's database."""
    schema = f"src_{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(text(f'CREATE TABLE "{schema}".orders (id int, branch text, amount numeric(12,2), ordered_on date)'))
        conn.execute(text(f"""INSERT INTO "{schema}".orders VALUES
            (1, 'Bole', 100.50, '2026-10-01'), (2, 'Piassa', 80.00, '2026-10-02'), (3, 'Bole', 20.25, '2026-10-03')"""))
    yield schema
    with engine.begin() as conn:
        conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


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
def owner(db):
    org = Organization(name="Conn Co", slug=f"conn-co-{uuid.uuid4().hex[:6]}")
    user = User(email=f"c-{uuid.uuid4().hex[:6]}@example.com", full_name="Owner", hashed_password="x")
    db.add_all([org, user])
    db.flush()
    membership = Membership(user_id=user.id, organization_id=org.id, role=Role.owner)
    db.add(membership)
    db.commit()
    return membership


def test_lists_tables_of_the_source(source_schema):
    tables = {t.qualified for t in svc.list_tables(SOURCE)}
    assert f"{source_schema}.orders" in tables


def test_source_session_is_read_only(source_schema):
    with svc._connect(SOURCE) as conn, conn.cursor() as cur, pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        cur.execute(f'DELETE FROM "{source_schema}".orders')


def test_only_listed_tables_can_be_read(source_schema):
    with pytest.raises(svc.ConnectionError_, match="not found"):
        svc.read_table(SOURCE, f'{source_schema}.orders; DROP TABLE users; --')


def test_wrong_password_is_explained():
    bad = svc.ConnectionParams(**{**SOURCE.__dict__, "password": "wrong"})
    with pytest.raises(svc.ConnectionError_, match="Wrong username or password"):
        svc.list_tables(bad)


def test_import_then_sync_keeps_the_same_dataset(db, owner, source_schema):
    connection = svc.create_connection(db, owner, "Company DB", SOURCE)
    assert connection.password_encrypted != "insight"  # stored encrypted

    datasets, errors = svc.import_tables(db, owner, connection, [f"{source_schema}.orders"])
    assert errors == [] and len(datasets) == 1
    dataset = datasets[0]
    assert dataset.row_count == 3 and dataset.connection_id == connection.id
    types = {c["name"]: c["type"] for c in dataset.columns}
    assert types["amount"] == "number" and types["ordered_on"] == "date" and types["branch"] == "text"

    # the company adds a row; sync picks it up into the SAME dataset (tiles keep working)
    with engine.begin() as conn:
        conn.execute(text(f"""INSERT INTO "{source_schema}".orders VALUES (4, 'Adama', 50, '2026-10-04')"""))
    synced, errors = svc.sync_connection(db, owner, connection)
    db.refresh(dataset)
    assert (synced, errors) == (1, []) and dataset.row_count == 4
    total = db.execute(text(f'SELECT SUM(amount) FROM "{dataset.schema_name}"."{dataset.table_name}"')).scalar()
    assert float(total) == 250.75


def test_members_cannot_manage_connections(db, owner):
    member = Membership(user_id=uuid.uuid4(), organization_id=owner.organization_id, role=Role.member)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: member
    try:
        assert TestClient(app).get("/api/connections").status_code == 403
    finally:
        app.dependency_overrides.clear()
