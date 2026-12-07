"""Exports: chart choice, Excel/PDF/PowerPoint files, and the API (permissions, audit)."""

import io
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pptx import Presentation
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.executor import QueryResult
from app.api.deps import get_current_membership
from app.db.session import engine, get_db
from app.main import app
from app.models import AuditEvent, DashboardTile, Dataset, Membership, Organization, QueryLog, Role, User
from app.services import access, dashboard, exports
from app.services.exports import Section, chart_spec

BRANCHES = Section("Revenue by branch", "What was revenue by branch?", "Bole led.", "SELECT branch, SUM(total) ...",
                   ["branch", "total_revenue"], [["Bole", 8330254.45], ["Piassa", 6567588.75], ["=HYPERLINK(1)", 3]])
MONTHS = Section("Monthly revenue", sql="SELECT month ...", columns=["month", "revenue"],
                 rows=[[date(2026, m, 1), 1000 * m] for m in range(1, 13)])
TOTAL = Section("Orders", columns=["total_orders"], rows=[[11044]])
BROKEN = Section("Payroll", error="This tile uses columns you don't have access to")


# ---------- chart choice (same rules as the web app) ----------

def test_chart_choice():
    assert chart_spec(BRANCHES.columns, BRANCHES.rows).kind == "bar"
    line = chart_spec(MONTHS.columns, MONTHS.rows)
    assert line.kind == "line" and line.labels[:2] == ["2026-01", "2026-02"]  # month buckets
    stat = chart_spec(["branch", "orders", "revenue"], [["Bole", 12, Decimal("99.5")]])
    assert stat.kind == "stat" and stat.labels == ["Orders", "Revenue"] and stat.context == "Bole"
    assert chart_spec(["year", "revenue"], [[2025, 1.0], [2026, 2.0]]).kind == "line"  # all numeric, time first
    assert chart_spec(["a", "b"], [[1, 2], [3, 4]]) is None  # all numeric, no axis
    assert chart_spec(["name"], [["x"], ["y"]]) is None  # nothing to plot
    assert chart_spec(["branch", "flag"], [["a", True], ["b", False]]) is None  # booleans aren't numbers
    assert chart_spec(["b", "n"], [[str(i), i] for i in range(31)]) is None  # too many bars


def test_values_are_shown_like_the_app():
    assert [exports.fmt(v) for v in (11044, 8330254.45, 3.0, None, True, date(2026, 10, 1))] == [
        "11,044", "8,330,254.45", "3", "", "Yes", "2026-10-01"]
    assert [exports.compact(v) for v in (8_330_254, 850_000, 12_000, 999)] == ["8.3M", "850K", "12K", "999"]
    assert exports.clean(Decimal("12.00")) == 12 and exports.clean(Decimal("1.5")) == 1.5
    assert exports.clean(datetime(2026, 1, 1, 9, tzinfo=UTC)).tzinfo is None


# ---------- files ----------

def test_excel_has_formatted_data_a_native_chart_and_the_sql():
    wb = load_workbook(io.BytesIO(exports.to_xlsx("Dashboard", "Co", [BRANCHES, MONTHS, TOTAL, BROKEN,
                                                                       Section("Revenue by branch")])))
    assert wb.sheetnames == ["Revenue by branch", "Monthly revenue", "Orders", "Payroll", "Revenue by branch (2)",
                             "About"]
    ws = wb["Revenue by branch"]
    header = next(r for r in range(1, 10) if ws.cell(r, 1).value == "Branch")
    assert ws.cell(header, 2).value == "Total revenue"
    assert ws.cell(header + 1, 2).value == 8330254.45 and ws.cell(header + 1, 2).number_format == "#,##0.00"
    injected = ws.cell(header + 3, 1)
    assert injected.value == "=HYPERLINK(1)" and injected.data_type == "s"  # text, never a formula
    assert len(ws._charts) == 1 and ws.freeze_panes == f"A{header + 1}"
    assert wb["Monthly revenue"].cell(4, 1).number_format == "yyyy-mm-dd"  # title, header, data
    assert "don't have access" in str(wb["Payroll"]["A3"].value)
    assert wb["About"]["B5"].value.startswith("SELECT branch")


def test_pdf_is_a_valid_document():
    pdf = exports.to_pdf("Dashboard", "Co", [BRANCHES, MONTHS, TOTAL, BROKEN])
    assert pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF")
    wide = Section("Wide", columns=[f"c{i}" for i in range(9)], rows=[list(range(9))] * 150)
    assert exports.to_pdf("Wide", "Co", [wide]).startswith(b"%PDF-")  # landscape, rows capped


def test_powerpoint_has_editable_charts_tables_and_notes():
    prs = Presentation(io.BytesIO(exports.to_pptx("Dashboard", "Co", [BRANCHES, MONTHS, TOTAL, BROKEN])))
    shapes = [shape for slide in prs.slides for shape in slide.shapes]
    charts = [s.chart for s in shapes if s.has_chart]
    assert len(prs.slides) == 1 + 2 + 2 + 1 + 1  # cover, chart+data x2, the number, the error
    assert [c.chart_type for c in charts] == [51, 4]  # clustered column, line: real charts, not pictures
    tables = [s.table for s in shapes if s.has_table]
    assert tables[0].cell(1, 1).text == "8,330,254.45"
    assert prs.slides[1].notes_slide.notes_text_frame.text == "Bole led."
    big = Section("Big", columns=[f"c{i}" for i in range(10)], rows=[list(range(10))] * 20)
    prs = Presentation(io.BytesIO(exports.to_pptx("Big", "Co", [big])))
    assert len(prs.slides) == 2  # no chart fits: the table is on the answer's own slide
    table = next(s.table for s in prs.slides[1].shapes if s.has_table)
    assert len(table.rows) == exports.PPT_MAX_ROWS + 1 and len(table.columns) == exports.PPT_MAX_COLUMNS


# ---------- API ----------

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
    o = Organization(name="Export Co", slug=f"export-co-{uuid.uuid4().hex[:6]}")
    db.add(o)
    db.flush()
    people = {}
    for name, role in (("owner", Role.owner), ("member", Role.member)):
        user = User(email=f"{name}-{uuid.uuid4().hex[:6]}@example.com", full_name=name.title(), hashed_password="x")
        db.add(user)
        db.flush()
        people[name] = Membership(user_id=user.id, organization_id=o.id, role=role)
        db.add(people[name])
    sales = Dataset(organization_id=o.id, name="Sales", schema_name="s", table_name="sales", source_filename="s.csv",
                    row_count=2, columns=[{"name": "branch", "type": "text"}, {"name": "total", "type": "number"},
                                          {"name": "cost", "type": "number"}])
    log = QueryLog(organization_id=o.id, user_id=people["owner"].user_id, question="Revenue by branch?",
                   sql="SELECT branch, SUM(total) AS revenue FROM sales GROUP BY 1", status="success",
                   explanation="Bole led.", attempts=1, duration_ms=1, model="m", dataset_ids=[])
    secret = QueryLog(organization_id=o.id, user_id=people["owner"].user_id, question="Cost?",
                      sql="SELECT SUM(cost) FROM sales", status="success", attempts=1, duration_ms=1, model="m",
                      dataset_ids=[])
    db.add_all([sales, log, secret])
    db.commit()
    access.set_restricted_columns(db, people["owner"], sales, {"cost": []})
    return {"org": o, "log": log, "secret": secret, **people}


@pytest.fixture
def client(db, org, monkeypatch):
    executed = []

    def fake(org_id, sql, max_rows, timeout):
        executed.append(sql)
        return QueryResult(columns=["branch", "revenue"], rows=[["Bole", Decimal("10.5")], ["Piassa", 7]],
                           truncated=False)

    monkeypatch.setattr(exports, "execute_readonly", fake)
    monkeypatch.setattr(dashboard, "execute_readonly", fake)
    acting = {"as": org["owner"]}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: acting["as"]
    c = TestClient(app)
    c.acting, c.executed = acting, executed
    yield c
    app.dependency_overrides.clear()


def test_api_exports_an_answer_in_every_format(client, db, org):
    for fmt, magic in (("xlsx", b"PK"), ("pdf", b"%PDF"), ("pptx", b"PK")):
        r = client.get(f"/api/export/answer/{org['log'].id}", params={"format": fmt})
        assert r.status_code == 200 and r.content.startswith(magic), fmt
        assert r.headers["content-type"] == exports.FORMATS[fmt]
        assert r.headers["content-disposition"] == (
            f'attachment; filename="insightbi-revenue-by-branch-{date.today().isoformat()}.{fmt}"')
    assert client.get(f"/api/export/answer/{org['log'].id}", params={"format": "docx"}).status_code == 422
    events = db.scalars(select(AuditEvent).where(AuditEvent.organization_id == org["org"].id)).all()
    assert [(e.action, e.details["format"]) for e in events] == [
        ("export.answer", "xlsx"), ("export.answer", "pdf"), ("export.answer", "pptx")]


def test_api_respects_column_permissions(client, org):
    client.acting["as"] = org["member"]
    assert client.get(f"/api/export/answer/{org['secret'].id}", params={"format": "xlsx"}).status_code == 404
    assert client.get(f"/api/export/answer/{org['log'].id}", params={"format": "xlsx"}).status_code == 200
    assert '(SELECT "branch", "total" FROM "sales")' in client.executed[-1]  # re-run without hidden columns

    other = Membership(user_id=org["member"].user_id, organization_id=uuid.uuid4(), role=Role.owner)
    client.acting["as"] = other
    assert client.get(f"/api/export/answer/{org['log'].id}", params={"format": "pdf"}).status_code == 404


def test_api_exports_the_dashboard(client, db, org):
    assert client.get("/api/export/dashboard", params={"format": "pptx"}).status_code == 404  # empty dashboard
    for i, sql in enumerate(("SELECT branch, SUM(total) FROM sales GROUP BY 1", "SELECT SUM(cost) FROM sales")):
        db.add(DashboardTile(organization_id=org["org"].id, created_by_id=org["owner"].user_id, title=f"Tile {i}",
                             question="q", sql=sql, dataset_ids=[], position=i))
    db.commit()
    client.acting["as"] = org["member"]
    r = client.get("/api/export/dashboard", params={"format": "xlsx"})
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Tile 0", "Tile 1", "About"]
    assert any("don't have access" in str(c.value) for c in wb["Tile 1"]["A"])  # the member's copy leaves the cost out
