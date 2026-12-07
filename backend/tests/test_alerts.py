"""Alerts: rules, notify-once behaviour, history, unsubscribe, scheduling and the API."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai.executor import QueryResult
from app.api.deps import get_current_membership
from app.db.session import engine, get_db
from app.main import app
from app.models import Alert, AlertEvent, DashboardTile, Dataset, Membership, Organization, Role, User
from app.services import alerts, dashboard, reports
from app.services.alerts import evaluate

# ---------- the rules ----------


def test_rules():
    assert evaluate("above", 100, 101, None) and not evaluate("above", 100, 100, None)
    assert evaluate("below", 100, 99, None)
    assert evaluate("drops_by", 20, 80, 100) and not evaluate("drops_by", 20, 81, 100)
    assert not evaluate("drops_by", 20, 50, None)  # nothing to compare with on the first check
    assert not evaluate("drops_by", 20, 120, 100)  # a rise is not a drop
    assert evaluate("rises_by", 50, 150, 100) and not evaluate("rises_by", 50, 50, 100)


def test_hourly_checks_on_the_hour():
    alert = Alert(frequency="hourly", timezone="UTC")
    assert alerts.next_check(alert, datetime(2026, 12, 7, 9, 41, tzinfo=UTC)) == datetime(2026, 12, 7, 10, tzinfo=UTC)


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


class FakeData:
    """What the watched tile returns; tests change `value` between checks."""

    def __init__(self):
        self.value = 1000.0
        self.rows = None  # override the whole result

    def __call__(self, org_id, sql, max_rows, timeout):
        rows = self.rows if self.rows is not None else [["2026-12-06", self.value, 42]]
        return QueryResult(columns=["day", "revenue", "orders"], rows=rows, truncated=False)


@pytest.fixture
def data(monkeypatch):
    fake = FakeData()
    monkeypatch.setattr(dashboard, "execute_readonly", fake)
    return fake


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "send_email", lambda to, subject, text, html: sent.append((to, subject, text, html)))
    return sent


@pytest.fixture
def org(db):
    o = Organization(name="Alert Co", slug=f"alert-co-{uuid.uuid4().hex[:6]}")
    now = datetime.now(UTC)
    owner = User(email=f"own-{uuid.uuid4().hex[:6]}@example.com", full_name="Owner", hashed_password="x", email_verified_at=now)
    outsider = User(email=f"out-{uuid.uuid4().hex[:6]}@example.com", full_name="Out", hashed_password="x", email_verified_at=now)
    db.add_all([o, owner, outsider])
    db.flush()
    membership = Membership(user_id=owner.id, organization_id=o.id, role=Role.owner)
    tile = DashboardTile(organization_id=o.id, title="Revenue yesterday", question="Revenue yesterday?",
                         sql="SELECT day, SUM(total) AS revenue, COUNT(*) AS orders FROM sales GROUP BY 1",
                         dataset_ids=[], position=0)
    db.add_all([membership, tile, Dataset(organization_id=o.id, name="Sales", schema_name="s", table_name="sales",
                                          source_filename="sales.csv", row_count=2, columns=[])])
    db.commit()
    return {"org": o, "owner": membership, "user": owner, "outsider": outsider, "tile": tile}


def make(db, org, condition="drops_by", threshold=20.0, column=None, **kwargs):
    return alerts.save_alert(
        db, org["owner"], name="Revenue watch", tile_id=org["tile"].id, column=column, condition=condition,
        threshold=threshold, frequency="daily", hour=8, timezone="Africa/Addis_Ababa",
        recipient_ids=[org["user"].id], **kwargs,
    )


def check(db, alert):
    result = alerts.check_alert(db, alert)
    db.commit()
    return result


def test_drop_fires_after_a_big_fall_and_is_recorded(db, org, data, outbox):
    alert = make(db, org)
    assert not check(db, alert).fired  # first check only records the value
    data.value = 900.0
    assert not check(db, alert).fired  # -10%: under the limit
    data.value = 600.0
    result = check(db, alert)  # -33%
    assert result.fired and "dropped 33.3%, from 900 to 600" in result.message
    assert len(outbox) == 1 and outbox[0][1].startswith("Alert: Revenue watch")
    events = alerts.recent_events(db, alert)
    assert [(e.value, e.previous_value, e.notified) for e in events] == [(600.0, 900.0, 1)]


def test_above_notifies_once_until_it_recovers(db, org, data, outbox):
    alert = make(db, org, condition="below", threshold=500.0)
    data.value = 400.0
    assert check(db, alert).fired
    assert not check(db, alert).fired  # still below: no second email
    data.value = 700.0
    assert not check(db, alert).fired and not alert.triggered  # recovered: re-armed
    data.value = 300.0
    assert check(db, alert).fired
    assert len(outbox) == 2


def test_a_chosen_column_is_watched(db, org, data, outbox):
    alert = make(db, org, condition="above", threshold=40.0, column="orders")
    result = check(db, alert)
    assert result.fired and result.value == 42 and "is 42, above your limit of 40" in result.message


def test_a_broken_check_keeps_state_and_says_why(db, org, data, outbox):
    alert = make(db, org, condition="below", threshold=500.0)
    data.value = 400.0
    check(db, alert)
    data.rows = []  # e.g. the data for yesterday isn't there yet
    result = check(db, alert)
    assert not result.fired and "no number" in result.error
    assert alert.triggered and alert.last_value == 400.0  # nothing forgotten, nothing re-sent
    assert len(outbox) == 1


def test_recipients_must_be_members_and_tile_ours(db, org, data):
    with pytest.raises(alerts.AlertError, match="members"):
        alerts.save_alert(db, org["owner"], name="x", tile_id=org["tile"].id, column=None, condition="above",
                          threshold=1, frequency="hourly", hour=None, timezone="UTC",
                          recipient_ids=[org["outsider"].id])
    with pytest.raises(alerts.AlertError, match="not on your dashboard"):
        alerts.save_alert(db, org["owner"], name="x", tile_id=uuid.uuid4(), column=None, condition="above",
                          threshold=1, frequency="hourly", hour=None, timezone="UTC",
                          recipient_ids=[org["user"].id])


def test_unsubscribe_link_in_an_alert_email(db, org, data, outbox):
    alert = make(db, org, condition="above", threshold=1.0)
    check(db, alert)
    token = outbox[0][3].split("/unsubscribe?token=")[1].split('"')[0]
    assert reports.unsubscribe(db, token).name == "Revenue watch"
    db.refresh(alert)
    assert alert.recipient_ids == []


def test_due_alerts_are_checked_and_rescheduled(db, org, data, outbox):
    alert = make(db, org, condition="above", threshold=1.0)
    alert.next_check_at = datetime.now(UTC) - timedelta(minutes=5)
    db.commit()
    assert alerts.run_due_alerts(db) == 1 and len(outbox) == 1
    assert alert.next_check_at > datetime.now(UTC)
    assert alerts.run_due_alerts(db) == 0


def test_removing_the_tile_removes_its_alerts(db, org, data):
    alert = make(db, org)
    alert_id = alert.id
    db.add(AlertEvent(alert_id=alert_id, value=1, message="m"))
    db.commit()
    db.delete(org["tile"])
    db.commit()
    db.expire_all()
    assert db.get(Alert, alert_id) is None


# ---------- API ----------

@pytest.fixture
def client(db, org):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: org["owner"]
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_api_numbers_create_check_and_list(client, org, data, outbox):
    numbers = client.get(f"/api/alerts/tiles/{org['tile'].id}/numbers").json()
    assert numbers == [{"column": "revenue", "value": 1000.0}, {"column": "orders", "value": 42.0}]

    body = {"name": "Big day", "tile_id": str(org["tile"].id), "condition": "above", "threshold": 500,
            "frequency": "daily", "hour": 8, "recipient_ids": [str(org["user"].id)]}
    r = client.post("/api/alerts", json=body)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["rule"] == "goes above 500" and created["tile_title"] == "Revenue yesterday"

    r = client.post(f"/api/alerts/{created['id']}/check")
    assert r.json()["fired"] is True
    assert client.post(f"/api/alerts/{created['id']}/check").status_code == 429  # cooldown

    listed = client.get("/api/alerts").json()
    assert listed[0]["triggered"] is True and len(listed[0]["events"]) == 1


def test_question_titles_read_naturally():
    alert = Alert(condition="above", threshold=10000)
    message = alerts.message_for(alert, "How many orders were placed in total?", 11044, None)
    assert message == 'The answer to "How many orders were placed in total?" is 11,044, above your limit of 10,000.'
