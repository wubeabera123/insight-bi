"""Follow-up questions: "now only for Hawassa" builds on the earlier answer and its SQL."""

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai import prompts
from app.ai.executor import QueryResult
from app.ai.llm import LLMResponse
from app.api.deps import get_current_membership
from app.db.session import engine, get_db
from app.main import app
from app.models import Dataset, Membership, Organization, QueryLog, Role, User
from app.services import access, ask
from app.services.feedback import verified_examples

BY_BRANCH = "SELECT branch, SUM(total) AS revenue FROM sales GROUP BY branch"
HAWASSA = "SELECT branch, SUM(total) AS revenue FROM sales WHERE branch = 'Hawassa' GROUP BY branch"


class ScriptedLLM:
    model = "fake-model"

    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.calls: list[list[dict]] = []

    def chat(self, messages, temperature=0.0, max_tokens=800):
        self.calls.append(messages)
        return LLMResponse(text=self.replies.pop(0), model=self.model)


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
def org(db, monkeypatch):
    monkeypatch.setattr(ask, "execute_readonly", lambda *a, **k: QueryResult(
        columns=["branch", "revenue"], rows=[["Hawassa", 10]], truncated=False))
    o = Organization(name="Follow Co", slug=f"follow-co-{uuid.uuid4().hex[:6]}")
    db.add(o)
    db.flush()
    people = {}
    for name, role in (("owner", Role.owner), ("member", Role.member)):
        user = User(email=f"{name}-{uuid.uuid4().hex[:6]}@example.com", full_name=name, hashed_password="x")
        db.add(user)
        db.flush()
        people[name] = Membership(user_id=user.id, organization_id=o.id, role=role)
        db.add(people[name])
    columns = [{"name": c, "original_name": c, "type": t, "profiled": True}
               for c, t in (("branch", "text"), ("total", "number"), ("cost", "number"))]
    sales = Dataset(organization_id=o.id, name="Sales", schema_name="s", table_name="sales",
                    source_filename="s.csv", row_count=2, columns=columns)
    db.add(sales)
    db.commit()
    return {"org": o, "sales": sales, **people}


def log(db, org, question, sql=BY_BRANCH, status="success", parent=None, **extra):
    entry = QueryLog(organization_id=org["org"].id, user_id=org["owner"].user_id, question=question, sql=sql,
                     status=status, attempts=1, duration_ms=1, model="m", dataset_ids=[],
                     follow_up_of_id=parent.id if parent else None,
                     context=parent.full_question if parent else None, **extra)
    db.add(entry)
    db.commit()
    return entry


def follow_up(db, membership, parent, question="Now only for Hawassa", reply=f"```sql\n{HAWASSA}\n```"):
    llm = ScriptedLLM(reply)
    result = ask.ask_question(db, membership, question, explain=False, llm=llm, learn=False,
                              follow_up_of=parent.id)
    return result, llm.calls[0]


def test_follow_up_sees_the_earlier_question_and_its_sql(db, org):
    first = log(db, org, "What was revenue by branch?")
    result, messages = follow_up(db, org["owner"], first)

    assert "This is a conversation" in messages[0]["content"]
    assert [(m["role"], m["content"]) for m in messages[1:]] == [
        ("user", "What was revenue by branch?"),
        ("assistant", f"```sql\n{BY_BRANCH}\n```"),
        ("user", "Now only for Hawassa"),
    ]
    assert result.status == "success" and result.follow_up_of == first.id
    saved = db.get(QueryLog, result.id)
    assert saved.follow_up_of_id == first.id and saved.question == "Now only for Hawassa"
    assert saved.full_question == "What was revenue by branch? → Now only for Hawassa"


def test_a_longer_conversation_keeps_the_last_answers_in_order(db, org):
    a = log(db, org, "Revenue by branch?")
    b = log(db, org, "Only October", sql="SELECT 2", parent=a)
    c = log(db, org, "And the top product?", sql=None, status="cannot_answer", parent=b)
    d = log(db, org, "Split by payment method", sql="SELECT 4", parent=c)
    e = log(db, org, "Only cash", sql="SELECT 5", parent=d)
    result, messages = follow_up(db, org["owner"], e, "Now for Bole")

    asked = [m["content"] for m in messages if m["role"] == "user"]
    # the 3 latest answers with a query, oldest first; the unanswerable turn has no SQL to build on
    assert asked == ["Only October", "Split by payment method", "Only cash", "Now for Bole"]
    assert result.context == "Revenue by branch? → Only October → And the top product? → Split by payment method → Only cash"


def test_a_question_without_follow_up_has_no_conversation(db, org):
    llm = ScriptedLLM(f"```sql\n{BY_BRANCH}\n```")
    result = ask.ask_question(db, org["owner"], "Revenue by branch?", explain=False, llm=llm, learn=False)
    assert len(llm.calls[0]) == 2 and "This is a conversation" not in llm.calls[0][0]["content"]
    assert result.follow_up_of is None and db.get(QueryLog, result.id).context is None


def test_follow_up_respects_column_permissions_and_organizations(db, org):
    secret = log(db, org, "Cost by branch?", sql="SELECT branch, SUM(cost) FROM sales GROUP BY branch")
    access.set_restricted_columns(db, org["owner"], org["sales"], {"cost": []})
    with pytest.raises(ask.PreviousAnswerNotFound):  # its SQL reads a column the member can't see
        follow_up(db, org["member"], secret)
    follow_up(db, org["owner"], secret)  # owners see everything

    elsewhere = Membership(user_id=org["owner"].user_id, organization_id=uuid.uuid4(), role=Role.owner)
    with pytest.raises(ask.PreviousAnswerNotFound):
        ask.load_conversation(db, elsewhere, secret.id)


def test_api_follow_up_and_unknown_answer(db, org, monkeypatch):
    first = log(db, org, "What was revenue by branch?")
    llm = ScriptedLLM(f"```sql\n{HAWASSA}\n```")
    monkeypatch.setattr(ask.LLMClient, "from_settings", classmethod(lambda cls: llm))
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: org["owner"]
    try:
        client = TestClient(app)
        body = {"question": "Now only for Hawassa", "explain": False, "follow_up_of": str(first.id)}
        r = client.post("/api/ask", json=body)
        assert r.status_code == 200, r.text
        assert r.json()["follow_up_of"] == str(first.id)
        assert r.json()["context"] == "What was revenue by branch?"
        history = {h["id"]: h for h in client.get("/api/ask/history").json()}
        assert history[r.json()["id"]]["context"] == "What was revenue by branch?"

        r = client.post("/api/ask", json={**body, "follow_up_of": str(uuid.uuid4())})
        assert r.status_code == 404 and "full question" in r.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_a_verified_follow_up_teaches_with_its_full_question(db, org):
    first = log(db, org, "What was revenue by branch?")
    log(db, org, "Now only for Hawassa", sql=HAWASSA, parent=first, feedback="up", feedback_at=datetime.now(UTC))
    examples = verified_examples(db, org["org"].id, "revenue by branch for Hawassa", {"sales"})
    assert [e.question for e in examples] == ["What was revenue by branch? → Now only for Hawassa"]


def test_explanation_knows_the_earlier_questions():
    content = prompts.explain_messages("Only Hawassa", ["revenue"], [[10]], 1, context="Revenue by branch?")[1]
    assert content["content"].startswith("Earlier questions: Revenue by branch?\nFollow-up question: Only Hawassa")
