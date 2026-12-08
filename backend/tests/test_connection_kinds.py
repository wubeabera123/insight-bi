"""MySQL / MariaDB and SQL Server connections: what each driver is asked to do, without a server.
(A real PostgreSQL import + sync is tested in test_connections.py.)"""

import sys
import types
from datetime import date
from decimal import Decimal

import pytest

from app.services import connections as svc

MYSQL = svc.ConnectionParams("db.example.com", 3306, "shop", "reader", "pw", "require", "mysql")
MSSQL = svc.ConnectionParams("sql.example.com", 1433, "Sales", "reader", "pw", "require", "sqlserver")


@pytest.fixture(autouse=True)
def public_host(monkeypatch):
    monkeypatch.setattr(svc, "resolve_public_host", lambda host, port: "203.0.113.7")  # TEST-NET-3


class FakeCursor:
    def __init__(self, conn):
        self.conn, self.description = conn, None

    def execute(self, statement, args=None):
        self.conn.executed.append((statement, args))
        if "information_schema.tables" in str(statement) or "sys.objects" in str(statement):
            self.rows = self.conn.tables
        elif str(statement).startswith("SELECT"):
            self.rows, self.description = self.conn.data, [("id",), ("branch",), ("amount",), ("day",)]
        else:
            self.rows = []
        if "MAX_EXECUTION_TIME" in str(statement) and self.conn.mariadb:
            raise self.conn.error("unknown variable")

    def fetchall(self):
        return self.rows

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConn:
    def __init__(self, kwargs, tables, error, mariadb=False):
        self.kwargs, self.tables, self.error, self.mariadb = kwargs, tables, error, mariadb
        self.executed, self.data = [], [(1, "Bole", Decimal("10.50"), date(2026, 10, 1))]

    def cursor(self):
        return FakeCursor(self)

    def rollback(self):
        self.executed.append(("ROLLBACK", None))

    def close(self):
        pass


@pytest.fixture
def drivers(monkeypatch):
    """Fake pymysql and pymssql modules that record how they were called."""
    made = []

    class MySQLError(Exception):
        pass

    class OperationalError(MySQLError):
        pass

    def mysql_connect(**kwargs):
        if kwargs.get("password") == "wrong":
            raise OperationalError(1045, "Access denied for user 'reader'@'10.0.0.1' (using password: YES)")
        conn = FakeConn(kwargs, [("shop", "orders", 120), ("shop", "order`s", None)], MySQLError,
                        mariadb=kwargs.get("database") == "maria")
        made.append(conn)
        return conn

    def mssql_connect(**kwargs):
        if kwargs.get("password") == "wrong":
            raise Exception("(18456, b\"Login failed for user 'reader'.DB-Lib error message 20018\")")
        conn = FakeConn(kwargs, [("dbo", "Orders", 120), ("sales", "Weird]Name", None)], Exception)
        made.append(conn)
        return conn

    err = types.SimpleNamespace(OperationalError=OperationalError, MySQLError=MySQLError)
    monkeypatch.setitem(sys.modules, "pymysql", types.SimpleNamespace(connect=mysql_connect, err=err))
    monkeypatch.setitem(sys.modules, "pymssql", types.SimpleNamespace(connect=mssql_connect))
    return made


def test_mysql_is_read_only_with_a_timeout_and_tls(drivers):
    tables = svc.list_tables(MYSQL)
    assert [t.qualified for t in tables] == ["shop.orders", "shop.order`s"]
    conn = drivers[0]
    assert conn.kwargs["host"] == "203.0.113.7"  # the checked IP, never the name again (DNS rebinding)
    assert conn.kwargs["ssl"] is not None and conn.kwargs["ssl"].check_hostname is False
    statements = [s for s, _ in conn.executed]
    assert statements[:2] == ["SET SESSION TRANSACTION READ ONLY", "SET SESSION MAX_EXECUTION_TIME = 60000"]
    assert "table_schema = DATABASE()" in statements[2] and statements[-1] == "ROLLBACK"


def test_mariadb_gets_its_own_timeout_setting(drivers):
    svc.list_tables(svc.ConnectionParams(**{**MYSQL.__dict__, "database": "maria"}))
    assert "SET SESSION max_statement_time = 60" in [s for s, _ in drivers[0].executed]


def test_tables_are_read_with_quoted_names(drivers):
    df = svc.read_table(MYSQL, "shop.order`s")
    statement, args = drivers[-1].executed[-2]
    assert statement == "SELECT * FROM `shop`.`order``s` LIMIT %s" and args == (svc.MAX_ROWS + 1,)
    assert list(df.columns) == ["id", "branch", "amount", "day"] and df.iloc[0]["branch"] == "Bole"

    svc.read_table(MSSQL, "sales.Weird]Name")
    statement, args = drivers[-1].executed[-2]
    assert statement == "SELECT TOP (%d) * FROM [sales].[Weird]]Name]" and args == (svc.MAX_ROWS + 1,)

    with pytest.raises(svc.ConnectionError_, match="not found"):
        svc.read_table(MYSQL, "shop.orders; DROP TABLE users")  # only names the database listed


def test_sql_server_connects_with_encryption_and_read_intent(drivers):
    assert [t.qualified for t in svc.list_tables(MSSQL)] == ["dbo.Orders", "sales.Weird]Name"]
    kwargs = drivers[0].kwargs
    assert kwargs["server"] == "203.0.113.7" and kwargs["port"] == "1433"
    assert kwargs["encryption"] == "require" and kwargs["read_only"] is True and kwargs["timeout"] == 60
    assert "sys.objects" in drivers[0].executed[0][0] and drivers[0].executed[0][1] == (svc.MAX_TABLES_LISTED,)


def test_wrong_passwords_are_explained_for_every_database(drivers):
    for params in (MYSQL, MSSQL):
        with pytest.raises(svc.ConnectionError_, match="Wrong username or password"):
            svc.list_tables(svc.ConnectionParams(**{**params.__dict__, "password": "wrong"}))


def test_ssl_modes_each_database_supports():
    with pytest.raises(svc.ConnectionError_, match="SSL mode for SQL Server"):
        svc.list_tables(svc.ConnectionParams(**{**MSSQL.__dict__, "ssl_mode": "verify-full"}))
    with pytest.raises(svc.ConnectionError_, match="SSL mode for MySQL"):
        svc.list_tables(svc.ConnectionParams(**{**MYSQL.__dict__, "ssl_mode": "verify-full"}))
    with pytest.raises(svc.ConnectionError_, match="Database type"):
        svc.list_tables(svc.ConnectionParams(**{**MYSQL.__dict__, "kind": "oracle"}))


def test_dataset_names_skip_the_default_schema():
    assert svc.dataset_name("postgresql", "x", "public.orders") == "orders"
    assert svc.dataset_name("mysql", "shop", "shop.orders") == "orders"
    assert svc.dataset_name("sqlserver", "Sales", "dbo.Orders") == "Orders"
    assert svc.dataset_name("sqlserver", "Sales", "sales.Orders") == "sales Orders"


def test_error_messages_from_each_driver():
    assert svc._friendly(Exception("(2003, \"Can't connect to MySQL server on '1.2.3.4' (timed out)\")")).startswith(
        "The database did not answer")
    assert svc._friendly(Exception("(1049, \"Unknown database 'shopp'\")")).startswith("That database does not exist")
    assert svc._friendly(Exception("Cannot open database \"Sales\" requested by the login")).startswith(
        "That database does not exist")
    assert svc._friendly(Exception("Adaptive Server is unavailable or does not exist (1.2.3.4)")).startswith(
        "The database did not answer")
