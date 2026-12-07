"""Scheduled email reports: schedule math, recipients, email content, sending, unsubscribe, cron."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai.executor import QueryResult
from app.api.deps import get_current_membership
from app.core.config import get_settings
from app.db.session import engine, get_db
from app.main import app
from app.models import DashboardTile, Dataset, Membership, Organization, ReportSchedule, Role, User
from app.services import dashboard, reports
from app.services.reports import ScheduleSpec, next_run

ADDIS = "Africa/Addis_Ababa"  # UTC+3, no daylight saving


# ---------- when to send ----------

def utc(*args):
    return datetime(*args, tzinfo=UTC)


def test_daily_is_local_time_and_strictly_after_now():
    spec = ScheduleSpec("daily", hour=8, timezone=ADDIS)
    assert next_run(spec, utc(2026, 12, 7, 4, 59)) == utc(2026, 12, 7, 5)  # 07:59 local -> 08:00 today
    assert next_run(spec, utc(2026, 12, 7, 5, 0)) == utc(2026, 12, 8, 5)  # exactly 08:00 -> tomorrow


def test_weekly_and_monthly():
    monday = ScheduleSpec("weekly", hour=8, weekday=0, timezone=ADDIS)
    assert next_run(monday, utc(2026, 12, 9, 12)) == utc(2026, 12, 14, 5)  # Wed -> next Mon
    monthly = ScheduleSpec("monthly", hour=8, day_of_month=1, timezone=ADDIS)
    assert next_run(monthly, utc(2026, 12, 7, 12)) == utc(2027, 1, 1, 5)  # across the year end


def test_invalid_schedules_are_explained():
    with pytest.raises(reports.ReportError, match="day of the week"):
        reports.validate_spec(ScheduleSpec("weekly", hour=8))
    with pytest.raises(reports.ReportError, match="time zone"):
        reports.validate_spec(ScheduleSpec("daily", hour=8, timezone="Mars/Olympus"))


# ---------- with a database ----------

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
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(reports, "send_email", lambda to, subject, text, html: sent.append((to, subject, text, html)))
    monkeypatch.setattr(
        dashboard, "execute_readonly",
        lambda org_id, sql, max_rows, timeout: QueryResult(
            columns=["branch", "total_revenue"], rows=[["Bole <b>", 8330254.45], ["Piassa", 6567588.75]], truncated=False
        ),
    )
    return sent


@pytest.fixture
def org(db):
    """An organization with a dashboard tile, a verified owner, a member and an unverified member."""
    o = Organization(name="Report Co", slug=f"rep-co-{uuid.uuid4().hex[:6]}")
    now = datetime.now(UTC)
    owner = User(email=f"own-{uuid.uuid4().hex[:6]}@example.com", full_name="Owner", hashed_password="x", email_verified_at=now)
    member = User(email=f"mem-{uuid.uuid4().hex[:6]}@example.com", full_name="Member", hashed_password="x", email_verified_at=now)
    unverified = User(email=f"unv-{uuid.uuid4().hex[:6]}@example.com", full_name="New", hashed_password="x")
    outsider = User(email=f"out-{uuid.uuid4().hex[:6]}@example.com", full_name="Outsider", hashed_password="x", email_verified_at=now)
    db.add_all([o, owner, member, unverified, outsider])
    db.flush()
    db.add_all([
        Membership(user_id=owner.id, organization_id=o.id, role=Role.owner),
        Membership(user_id=member.id, organization_id=o.id, role=Role.member),
        Membership(user_id=unverified.id, organization_id=o.id, role=Role.member),
        Dataset(organization_id=o.id, name="Sales", schema_name="s", table_name="sales",
                source_filename="sales.csv", row_count=2, columns=[]),
    ])
    tile = DashboardTile(organization_id=o.id, title="Revenue by branch", question="Revenue by branch?",
                         sql="SELECT branch, SUM(total) AS total_revenue FROM sales GROUP BY 1", dataset_ids=[], position=0)
    db.add(tile)
    db.commit()
    memberships = {m.user_id: m for m in db.query(Membership).filter_by(organization_id=o.id)}
    return {"org": o, "owner": memberships[owner.id], "member": memberships[member.id],
            "users": {"owner": owner, "member": member, "unverified": unverified, "outsider": outsider}, "tile": tile}


def make(db, org, recipients=("owner", "member"), **kwargs):
    return reports.save_report(
        db, org["owner"], name="Weekly sales", spec=ScheduleSpec("weekly", 8, weekday=0, timezone=ADDIS),
        tile_ids=[org["tile"].id], recipient_ids=[org["users"][r].id for r in recipients], **kwargs,
    )


def test_recipients_must_be_members(db, org):
    with pytest.raises(reports.ReportError, match="members of your organization"):
        make(db, org, recipients=("owner", "outsider"))


def test_email_has_fresh_numbers_escaped_values_and_an_unsubscribe_link(db, org, outbox):
    report = make(db, org, recipients=("owner", "member", "unverified"))
    assert report.next_run_at > datetime.now(UTC)
    sent, errors = reports.send_now(db, report)
    assert (sent, errors) == (2, [])  # the unverified address is skipped
    to, subject, text, body = outbox[0]
    assert subject.startswith("Weekly sales: Report Co")
    assert "8,330,254.45" in body and "Bole &lt;b&gt;" in body and "<b>" not in body.split("<h2")[1]
    assert "/unsubscribe?token=" in body and "Revenue by branch" in text

    with pytest.raises(reports.ReportError, match="just sent"):  # Send now cooldown
        reports.send_now(db, report)


def test_unsubscribe_removes_only_that_recipient(db, org, outbox):
    report = make(db, org)
    reports.send_now(db, report)
    member_email = org["users"]["member"].email
    body = next(b for to, _, _, b in outbox if to == member_email)
    token = body.split("/unsubscribe?token=")[1].split('"')[0]
    reports.unsubscribe(db, token)
    reports.unsubscribe(db, token)  # twice is fine
    db.refresh(report)
    assert report.recipient_ids == [str(org["users"]["owner"].id)]
    with pytest.raises(reports.ReportError, match="invalid"):
        reports.unsubscribe(db, "not-a-token")


def test_run_due_sends_once_then_schedules_the_next(db, org, outbox):
    report = make(db, org)
    report.next_run_at = datetime.now(UTC) - timedelta(days=3)  # missed while the server slept
    db.commit()
    assert reports.run_due_reports(db) == 1
    assert len(outbox) == 2  # one email per recipient, no backlog burst
    db.refresh(report)
    assert report.next_run_at > datetime.now(UTC) and report.last_sent_at is not None
    assert reports.run_due_reports(db) == 0


def test_disabled_reports_are_not_sent(db, org, outbox):
    report = make(db, org, enabled=False)
    assert report.next_run_at is None
    assert reports.run_due_reports(db) == 0 and outbox == []


def test_a_deleted_dataset_is_reported_not_crashing(db, org, outbox):
    report = make(db, org)
    db.query(Dataset).filter_by(organization_id=org["org"].id).delete()
    db.commit()
    reports.send_now(db, report)
    assert "Not available" in outbox[0][3]


# ---------- API ----------

@pytest.fixture
def client(db, org):
    acting = {"as": org["owner"]}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: acting["as"]
    c = TestClient(app)
    c.acting = acting
    yield c
    app.dependency_overrides.clear()


def test_api_create_list_and_member_forbidden(client, org):
    body = {"name": "Daily KPIs", "frequency": "daily", "hour": 8, "timezone": ADDIS,
            "recipient_ids": [str(org["users"]["member"].id)]}
    r = client.post("/api/reports", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["schedule"] == f"Every day at 08:00 ({ADDIS})"
    assert [x["full_name"] for x in r.json()["recipients"]] == ["Member"]
    assert len(client.get("/api/reports").json()) == 1

    client.acting["as"] = org["member"]
    assert client.get("/api/reports").status_code == 403


def test_cron_endpoint_needs_the_secret(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "cron_secret", "")
    assert client.post("/api/reports/run-due").status_code == 404  # disabled without a secret
    monkeypatch.setattr(get_settings(), "cron_secret", "s3cret-value")
    assert client.post("/api/reports/run-due", headers={"X-Cron-Secret": "wrong"}).status_code == 404
    r = client.post("/api/reports/run-due", headers={"X-Cron-Secret": "s3cret-value"})
    assert r.status_code == 200 and r.json() == {"sent": 0, "alerts_checked": 0}
