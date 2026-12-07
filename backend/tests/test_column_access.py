"""Column-level permissions: restricted columns are hidden from members everywhere data leaves the database."""

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ai.executor import QueryExecutionError, QueryResult, ensure_reader_role, execute_readonly
from app.ai.sql_guard import UnsafeSQLError, restrict_columns, uses_hidden
from app.api.deps import get_current_membership
from app.core.identifiers import org_reader_role, org_schema_name
from app.db.session import engine, get_db
from app.main import app
from app.models import Alert, DashboardTile, Dataset, Membership, Organization, QueryLog, ReportSchedule, Role, User
from app.services import access, alerts, ask, dashboard, reports
from app.services.feedback import verified_examples
from tests.test_ask_lanes import ScriptedLLM

COLUMNS = [
    {"name": "name", "original_name": "Name", "type": "text", "profiled": True},
    {"name": "branch", "original_name": "Branch", "type": "text", "values": ["Bole", "Piassa"], "profiled": True},
    {"name": "salary_etb", "original_name": "Salary (ETB)", "type": "number", "min": 9000, "max": 41000,
     "profiled": True},
]
VISIBLE = {"staff": ["name", "branch"]}


# ---------- the SQL rewrite ----------

@pytest.mark.parametrize("sql, expected", [
    ("SELECT * FROM staff", 'SELECT * FROM (SELECT "name", "branch" FROM "staff") AS staff'),
    ("SELECT s.name FROM staff s", 'SELECT s.name FROM (SELECT "name", "branch" FROM "staff") AS s'),
    ("SELECT name FROM staff WHERE branch IN (SELECT branch FROM staff)",
     'SELECT name FROM (SELECT "name", "branch" FROM "staff") AS staff WHERE branch IN '
     '(SELECT branch FROM (SELECT "name", "branch" FROM "staff") AS staff)'),
    ("SELECT * FROM products", "SELECT * FROM products"),  # unrestricted tables are untouched
])
def test_restricted_tables_only_offer_visible_columns(sql, expected):
    assert restrict_columns(sql, VISIBLE) == expected


def test_a_with_name_cannot_shadow_a_restricted_table():
    with pytest.raises(UnsafeSQLError):
        restrict_columns("WITH staff AS (SELECT salary_etb FROM staff) SELECT * FROM staff", VISIBLE)


@pytest.mark.parametrize("sql, star, expected", [
    ("SELECT AVG(salary_etb) FROM staff", True, True),
    ("SELECT s.salary_etb FROM staff s", True, True),
    ("SELECT * FROM staff", True, True),  # its saved answer included salaries
    ("SELECT * FROM staff", False, False),  # a tile: re-run rewritten, so fine
    ("SELECT COUNT(*) FROM staff", True, False),
    ("SELECT branch, COUNT(*) FROM staff GROUP BY 1", True, False),
    ("SELECT salary_etb FROM payroll_other", True, False),  # another table's column of the same name
    ("WITH staff AS (SELECT 1) SELECT * FROM staff", True, True),  # can't tell: fail closed
    ("not sql at all (", True, True),
])
def test_uses_hidden(sql, star, expected):
    assert uses_hidden(sql, {"staff": {"salary_etb"}}, star) is expected


# ---------- on a real database ----------

@pytest.fixture
def real_org():
    """A committed org schema with a staff table and its read-only role, as an upload creates."""
    org_id = uuid.uuid4()
    schema, role = org_schema_name(org_id), org_reader_role(org_id)
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(text(f'CREATE TABLE "{schema}".staff (name text, branch text, salary_etb numeric)'))
        conn.execute(text(f"INSERT INTO \"{schema}\".staff VALUES ('Abebe', 'Bole', 41000), ('Sara', 'Piassa', 9000)"))
        ensure_reader_role(conn, org_id)
    yield org_id
    with engine.begin() as conn:
        conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))


def run(org_id, sql, visible=VISIBLE):
    return execute_readonly(org_id, restrict_columns(sql, visible), 100, 5000)


def test_postgres_never_returns_a_hidden_column(real_org):
    assert run(real_org, "SELECT * FROM staff ORDER BY name").columns == ["name", "branch"]
    whole_rows = run(real_org, "SELECT row_to_json(s) AS r FROM staff s").rows
    assert all("salary_etb" not in row[0] for row in whole_rows)
    with pytest.raises(QueryExecutionError, match="salary_etb"):
        run(real_org, "SELECT AVG(salary_etb) FROM staff")
    with pytest.raises(QueryExecutionError):
        run(real_org, "SELECT name FROM staff ORDER BY salary_etb DESC")  # not even to sort by
    # without restrictions (owners and admins) everything works
    assert run(real_org, "SELECT MAX(salary_etb) FROM staff", visible={}).rows == [[41000]]


# ---------- who sees what ----------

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
    """An owner, an admin, an HR member allowed to see salaries and a plain member."""
    o = Organization(name="Access Co", slug=f"access-co-{uuid.uuid4().hex[:6]}")
    db.add(o)
    db.flush()
    people = {}
    for name, role in (("owner", Role.owner), ("admin", Role.admin), ("hr", Role.member), ("member", Role.member)):
        user = User(email=f"{name}-{uuid.uuid4().hex[:6]}@example.com", full_name=name.title(), hashed_password="x",
                    email_verified_at=datetime.now(UTC))
        db.add(user)
        db.flush()
        people[name] = Membership(user_id=user.id, organization_id=o.id, role=role)
        db.add(people[name])
    staff = Dataset(organization_id=o.id, name="Staff", schema_name="s", table_name="staff",
                    source_filename="staff.csv", row_count=2, columns=COLUMNS)
    db.add(staff)
    db.commit()
    access.set_restricted_columns(db, people["owner"], staff, {"salary_etb": [people["hr"].user_id]})
    return {"org": o, "staff": staff, **people}


def test_owners_admins_and_listed_members_see_restricted_columns(org):
    staff = org["staff"]
    assert [access.hidden_columns(org[p], staff) for p in ("owner", "admin", "hr")] == [set(), set(), set()]
    assert access.hidden_columns(org["member"], staff) == {"salary_etb"}


def test_a_view_is_a_copy_that_is_never_saved(db, org):
    view = access.view_of(org["member"], org["staff"])
    assert [c["name"] for c in view.columns] == ["name", "branch"]
    assert view not in db and len(org["staff"].columns) == 3


def test_saving_access_is_validated(db, org):
    owner, staff = org["owner"], org["staff"]
    with pytest.raises(access.AccessError, match="Unknown column"):
        access.set_restricted_columns(db, owner, staff, {"bonus": []})
    with pytest.raises(access.AccessError, match="at least one column"):
        access.set_restricted_columns(db, owner, staff, {c["name"]: [] for c in COLUMNS})
    with pytest.raises(access.AccessError, match="members of this organization"):
        access.set_restricted_columns(db, owner, staff, {"salary_etb": [uuid.uuid4()]})
    # owners and admins see everything anyway, so they aren't stored
    access.set_restricted_columns(db, owner, staff, {"salary_etb": [org["admin"].user_id, org["hr"].user_id]})
    assert staff.restricted_columns == {"salary_etb": [str(org["hr"].user_id)]}


# ---------- Ask ----------

def test_ask_hides_the_column_from_the_ai_and_the_query(db, org, monkeypatch):
    executed = []
    monkeypatch.setattr(ask, "execute_readonly", lambda org_id, sql, max_rows, timeout: executed.append(sql)
                        or QueryResult(columns=["name"], rows=[["Abebe"]], truncated=False))
    llm = ScriptedLLM("```sql\nSELECT * FROM staff\n```")
    result = ask.ask_question(db, org["member"], "Show the staff", explain=False, llm=llm, log=False)
    assert result.status == "success"
    assert "salary_etb" not in llm.calls[0][0]["content"]  # the AI was never told about it
    assert "salary_etb" not in executed[0] and '(SELECT "name", "branch" FROM "staff")' in executed[0]
    assert result.sql == "SELECT * FROM staff LIMIT 1000"  # the SQL shown is the one the AI wrote

    executed.clear()
    llm = ScriptedLLM("```sql\nSELECT AVG(salary_etb) FROM staff\n```")
    ask.ask_question(db, org["hr"], "Average salary?", explain=False, llm=llm, log=False)
    assert "salary_etb" in llm.calls[0][0]["content"] and executed == ["SELECT AVG(salary_etb) FROM staff LIMIT 1000"]


def _log(db, org, sql, question="q", feedback=None):
    entry = QueryLog(organization_id=org["org"].id, user_id=org["owner"].user_id, question=question, sql=sql,
                     status="success", explanation="The average salary is 25,000 ETB", attempts=1, duration_ms=1,
                     model="m", dataset_ids=[], feedback=feedback, feedback_at=datetime.now(UTC) if feedback else None)
    db.add(entry)
    db.commit()
    return entry


def test_history_hides_answers_that_read_hidden_columns(db, org):
    _log(db, org, "SELECT AVG(salary_etb) FROM staff")
    _log(db, org, "SELECT branch, COUNT(*) FROM staff GROUP BY 1")
    client = TestClient(app)
    app.dependency_overrides[get_db] = lambda: db
    try:
        for person, expected in (("member", 1), ("hr", 2), ("admin", 2)):
            app.dependency_overrides[get_current_membership] = lambda p=person: org[p]
            assert len(client.get("/api/ask/history").json()) == expected, person
    finally:
        app.dependency_overrides.clear()


def test_liked_answers_reading_hidden_columns_are_not_examples(db, org):
    _log(db, org, "SELECT AVG(salary_etb) FROM staff", "average salary by branch", feedback="up")
    member = access.restrictions_for(org["member"], [org["staff"]])
    assert verified_examples(db, org["org"].id, "average salary by branch", {"staff"}, member) == []
    assert len(verified_examples(db, org["org"].id, "average salary by branch", {"staff"})) == 1


# ---------- dashboard, reports, alerts ----------

def _tile(db, org, sql, title="Tile"):
    tile = DashboardTile(organization_id=org["org"].id, created_by_id=org["owner"].user_id, title=title,
                         question=title, sql=sql, dataset_ids=[], position=0)
    db.add(tile)
    db.commit()
    return tile


@pytest.fixture
def executed(monkeypatch):
    runs = []

    def fake(org_id, sql, max_rows, timeout):
        runs.append(sql)
        cols = ["name", "branch"] if "SELECT \"name\", \"branch\"" in sql else ["name", "branch", "salary_etb"]
        return QueryResult(columns=cols, rows=[["Abebe", "Bole", 41000][:len(cols)]], truncated=False)

    monkeypatch.setattr(dashboard, "execute_readonly", fake)
    return runs


def test_tiles_show_members_only_what_they_may_see(db, org, executed):
    everything = _tile(db, org, "SELECT * FROM staff")
    salaries = _tile(db, org, "SELECT AVG(salary_etb) FROM staff")
    assert dashboard.run_tile(db, org["member"], everything).columns == ["name", "branch"]
    assert dashboard.run_tile(db, org["owner"], everything).columns == ["name", "branch", "salary_etb"]
    with pytest.raises(dashboard.TileError) as exc:
        dashboard.run_tile(db, org["member"], salaries)
    assert exc.value.status == 403
    assert dashboard.run_tile(db, org["hr"], salaries).columns  # HR may see it


def test_a_report_is_built_per_access_group(db, org, executed, monkeypatch):
    sent = []
    monkeypatch.setattr(reports, "send_email", lambda to, subject, text_, html: sent.append((to, html)))
    _tile(db, org, "SELECT * FROM staff", "Staff list")
    report = ReportSchedule(organization_id=org["org"].id, created_by_id=org["owner"].user_id, name="Weekly",
                            frequency="daily", hour=8, timezone="UTC", tile_ids=[], enabled=True,
                            recipient_ids=[str(org[p].user_id) for p in ("owner", "admin", "hr", "member")])
    db.add(report)
    db.flush()
    assert reports.deliver(db, report)[0] == 4
    assert len(executed) == 2  # owner, admin and HR share one version; the member gets their own
    emails = {to.split("-")[0]: html for to, html in sent}
    assert "41,000" in emails["hr"] and "41,000" not in emails["member"]


def test_alerts_skip_recipients_who_cannot_see_the_number(db, org, monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "send_email", lambda to, subject, text_, html: sent.append(to))
    tile = _tile(db, org, "SELECT AVG(salary_etb) FROM staff")
    alert = Alert(organization_id=org["org"].id, created_by_id=org["owner"].user_id, name="Payroll",
                  tile_id=tile.id, condition="above", threshold=1, frequency="daily", hour=8, timezone="UTC",
                  recipient_ids=[str(org[p].user_id) for p in ("hr", "member")], enabled=True)
    db.add(alert)
    db.flush()
    count, errors = alerts._notify(db, alert, "Payroll is above 1", tile)
    assert count == 1 and not errors and sent[0].startswith("hr-")


# ---------- API ----------

def test_api_set_access_and_member_view(db, org, monkeypatch):
    from app.api.routes import datasets as routes
    monkeypatch.setattr(routes, "preview_rows", lambda db_, dataset, limit: [
        {"name": "Abebe", "branch": "Bole", "salary_etb": 41000}])
    acting = {"as": org["owner"]}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: acting["as"]
    client = TestClient(app)
    url = f"/api/datasets/{org['staff'].id}"
    try:
        r = client.put(f"{url}/access", json={"restricted_columns": {"salary_etb": [], "branch": []}})
        assert r.status_code == 200 and set(r.json()["restricted_columns"]) == {"salary_etb", "branch"}

        acting["as"] = org["hr"]  # HR lost salary access in that save (an empty list)
        preview = client.get(f"{url}/preview").json()
        assert preview["rows"] == [{"name": "Abebe"}]
        assert [c["name"] for c in preview["dataset"]["columns"]] == ["name"]
        assert preview["dataset"]["hidden_column_count"] == 2 and preview["dataset"]["restricted_columns"] == {}
        assert client.put(f"{url}/access", json={"restricted_columns": {}}).status_code == 403
    finally:
        app.dependency_overrides.clear()
