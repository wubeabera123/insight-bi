"""Import + sync from REAL MySQL and SQL Server servers, as a read-only user.

Skipped unless test servers are given (they are not part of the normal stack):
  SRC_MYSQL_HOST / SRC_MSSQL_HOST  host names reachable from the backend container
  SRC_ADMIN_PASSWORD               the root / sa password, used only to create the test data and user
"""

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import engine
from app.models import Membership, Organization, Role, User
from app.services import connections as svc

ADMIN_PASSWORD = os.environ.get("SRC_ADMIN_PASSWORD", "")
READER_PASSWORD = "Reader-" + uuid.uuid4().hex[:12] + "!a1"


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
    org = Organization(name="Live Co", slug=f"live-co-{uuid.uuid4().hex[:6]}")
    user = User(email=f"l-{uuid.uuid4().hex[:6]}@example.com", full_name="Owner", hashed_password="x")
    db.add_all([org, user])
    db.flush()
    membership = Membership(user_id=user.id, organization_id=org.id, role=Role.owner)
    db.add(membership)
    db.commit()
    return membership


def check_import_and_sync(db, owner, params, qualified, add_row):
    connection = svc.create_connection(db, owner, "Company DB", params)
    assert qualified in {t.qualified for t in svc.list_tables(params)}
    datasets, errors = svc.import_tables(db, owner, connection, [qualified])
    assert errors == [], errors
    dataset = datasets[0]
    assert dataset.name == "orders" and dataset.row_count == 2
    types = {c["name"]: c["type"] for c in dataset.columns}
    assert types["amount"] == "number" and types["ordered_on"] == "date" and types["branch"] == "text"
    table = f'"{dataset.schema_name}"."{dataset.table_name}"'
    assert db.execute(text(f"SELECT branch FROM {table} WHERE id = 2")).scalar() == "ሀዋሳ"  # Unicode kept

    add_row()  # the company adds a row; Sync picks it up into the same dataset
    synced, errors = svc.sync_connection(db, owner, connection)
    db.refresh(dataset)
    assert (synced, errors) == (1, []) and dataset.row_count == 3
    assert float(db.execute(text(f"SELECT SUM(amount) FROM {table}")).scalar()) == 180.75


@pytest.mark.skipif(not os.environ.get("SRC_MYSQL_HOST"), reason="no MySQL test server (SRC_MYSQL_HOST)")
def test_mysql_import_and_sync_as_a_read_only_user(db, owner):
    import pymysql

    host = os.environ["SRC_MYSQL_HOST"]
    admin = pymysql.connect(host=host, user="root", password=ADMIN_PASSWORD, database="shop", autocommit=True,
                            charset="utf8mb4")
    with admin.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS orders")
        cur.execute("CREATE TABLE orders (id INT PRIMARY KEY, branch VARCHAR(50), amount DECIMAL(12,2), ordered_on DATE)")
        cur.execute("INSERT INTO orders VALUES (1, 'Bole', 100.50, '2026-10-01'), (2, 'ሀዋሳ', 30.25, '2026-10-02')")
        cur.execute("DROP USER IF EXISTS 'reader'@'%'")
        cur.execute("CREATE USER 'reader'@'%' IDENTIFIED BY %s", (READER_PASSWORD,))
        cur.execute("GRANT SELECT ON shop.* TO 'reader'@'%'")
    params = svc.ConnectionParams(host, 3306, "shop", "reader", READER_PASSWORD, "prefer", "mysql")

    with svc._cursor(params) as cur, pytest.raises(Exception, match="READ ONLY|read-only|denied"):
        cur.execute("INSERT INTO orders VALUES (9, 'x', 1, '2026-01-01')")  # the session is read-only

    def add_row():
        with admin.cursor() as c:
            c.execute("INSERT INTO orders VALUES (3, 'Adama', 50, '2026-10-03')")

    check_import_and_sync(db, owner, params, "shop.orders", add_row)


@pytest.mark.skipif(not os.environ.get("SRC_MSSQL_HOST"), reason="no SQL Server test server (SRC_MSSQL_HOST)")
def test_sql_server_import_and_sync_as_a_reader(db, owner):
    import pymssql

    host = os.environ["SRC_MSSQL_HOST"]
    admin = pymssql.connect(server=host, user="sa", password=ADMIN_PASSWORD, autocommit=True, tds_version="7.4")
    with admin.cursor() as cur:
        cur.execute("IF DB_ID('Sales') IS NULL CREATE DATABASE Sales")
        cur.execute("USE Sales")
        cur.execute("IF OBJECT_ID('dbo.orders') IS NOT NULL DROP TABLE dbo.orders")
        cur.execute("CREATE TABLE dbo.orders (id INT PRIMARY KEY, branch NVARCHAR(50), amount DECIMAL(12,2), "
                    "ordered_on DATE)")
        cur.execute("INSERT INTO dbo.orders VALUES (1, N'Bole', 100.50, '2026-10-01'), (2, N'ሀዋሳ', 30.25, '2026-10-02')")
        cur.execute("IF EXISTS (SELECT 1 FROM sys.database_principals WHERE name = 'reader') DROP USER reader")
        cur.execute("USE master")
        cur.execute("IF EXISTS (SELECT 1 FROM sys.server_principals WHERE name = 'reader') DROP LOGIN reader")
        cur.execute(f"CREATE LOGIN reader WITH PASSWORD = '{READER_PASSWORD}', CHECK_POLICY = OFF")
        cur.execute("USE Sales")
        cur.execute("CREATE USER reader FOR LOGIN reader")
        cur.execute("ALTER ROLE db_datareader ADD MEMBER reader")
    # The dev server has a self-signed certificate: "prefer" encrypts without checking it.
    params = svc.ConnectionParams(host, 1433, "Sales", "reader", READER_PASSWORD, "prefer", "sqlserver")

    with svc._cursor(params) as cur, pytest.raises(Exception, match="permission was denied"):
        cur.execute("INSERT INTO dbo.orders VALUES (9, N'x', 1, '2026-01-01')")  # db_datareader can't write

    def add_row():
        with admin.cursor() as c:
            c.execute("USE Sales")
            c.execute("INSERT INTO dbo.orders VALUES (3, N'Adama', 50, '2026-10-03')")

    check_import_and_sync(db, owner, params, "dbo.orders", add_row)
