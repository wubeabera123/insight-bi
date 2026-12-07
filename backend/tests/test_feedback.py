"""Answer feedback: rating answers, filtering History by rating, and learning from liked answers."""

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai.executor import QueryResult
from app.ai.llm import LLMResponse
from app.api.deps import get_current_membership
from app.db.session import engine, get_db
from app.main import app
from app.models import Dataset, Membership, Organization, QueryLog, Role, User
from app.services import ask, feedback


@pytest.fixture
def db():
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
    yield session
    session.close()
    transaction.rollback()
    connection.close()


def _log(org_id, question, sql="SELECT branch, SUM(total_etb) FROM sales GROUP BY 1", status="success"):
    return QueryLog(organization_id=org_id, question=question, sql=sql, status=status,
                    attempts=1, duration_ms=5, model="m", dataset_ids=[])


@pytest.fixture
def org(db):
    o = Organization(name="Feedback Co", slug=f"fb-co-{uuid.uuid4().hex[:6]}")
    user = User(email=f"fb-{uuid.uuid4().hex[:6]}@example.com", full_name="Member", hashed_password="x")
    db.add_all([o, user])
    db.flush()
    membership = Membership(user_id=user.id, organization_id=o.id, role=Role.member)
    answer = _log(o.id, "Revenue by branch?")
    db.add_all([membership, answer])
    db.commit()
    return {"org": o, "member": membership, "answer": answer}


@pytest.fixture
def client(db, org):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: org["member"]
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---------- rating answers ----------

def test_any_member_can_rate_and_history_filters_by_rating(client, org):
    answer = org["answer"]
    r = client.put(f"/api/ask/{answer.id}/feedback", json={"rating": "up", "note": "ignored on a thumbs-up"})
    assert r.status_code == 200 and r.json()["feedback"] == "up" and r.json()["feedback_note"] is None

    liked = client.get("/api/ask/history?feedback=up").json()
    assert [log["id"] for log in liked] == [str(answer.id)]
    assert client.get("/api/ask/history?feedback=down").json() == []


def test_thumbs_down_keeps_the_note_and_clearing_removes_everything(client, org, db):
    answer = org["answer"]
    r = client.put(f"/api/ask/{answer.id}/feedback", json={"rating": "down", "note": "  Should exclude refunds  "})
    assert r.json() == {"id": str(answer.id), "feedback": "down", "feedback_note": "Should exclude refunds"}
    db.refresh(answer)
    assert answer.feedback_by_id == org["member"].user_id and answer.feedback_at is not None

    client.put(f"/api/ask/{answer.id}/feedback", json={"rating": None})
    db.refresh(answer)
    assert (answer.feedback, answer.feedback_note, answer.feedback_by_id, answer.feedback_at) == (None, None, None, None)


def test_invalid_rating_is_rejected(client, org):
    assert client.put(f"/api/ask/{org['answer'].id}/feedback", json={"rating": "meh"}).status_code == 422


def test_other_organizations_answers_cannot_be_rated(client, db):
    other = Organization(name="Other", slug=f"other-{uuid.uuid4().hex[:6]}")
    db.add(other)
    db.flush()
    foreign = _log(other.id, "Their question")
    db.add(foreign)
    db.commit()
    assert client.put(f"/api/ask/{foreign.id}/feedback", json={"rating": "up"}).status_code == 404


# ---------- learning from liked answers ----------

def test_similarity_ignores_filler_words():
    assert feedback.similarity("What is the revenue by branch?", "Show revenue per branch") == 1.0
    assert feedback.similarity("Revenue by branch", "Top 5 products") == 0.0


def test_only_similar_liked_answers_on_allowed_tables_are_examples(db, org):
    o = org["org"].id
    liked_similar = _log(o, "Total revenue by branch last month")
    liked_other_table = _log(o, "Revenue by branch from products", sql="SELECT name FROM products")
    liked_unrelated = _log(o, "How many employees joined?")
    disliked_similar = _log(o, "Revenue by branch this year")
    for log in (liked_similar, liked_other_table, liked_unrelated):
        log.feedback = "up"
    disliked_similar.feedback = "down"
    db.add_all([liked_similar, liked_other_table, liked_unrelated, disliked_similar])
    db.commit()

    examples = feedback.verified_examples(db, o, "What was revenue by branch?", {"sales"})
    assert [e.question for e in examples] == ["Total revenue by branch last month"]


def test_liked_answers_reach_the_prompt(db, org, monkeypatch):
    """End to end: thumbs-up an answer, ask a similar question, the AI sees the verified SQL."""
    o = org["org"]
    liked = org["answer"]
    liked.feedback = "up"
    dataset = Dataset(organization_id=o.id, name="Sales", schema_name="s", table_name="sales",
                      source_filename="sales.csv", row_count=3,
                      columns=[{"name": "branch", "original_name": "Branch", "type": "text", "profiled": True}])
    db.add(dataset)
    db.commit()
    monkeypatch.setattr(ask, "execute_readonly",
                        lambda *args: QueryResult(columns=["branch", "sum"], rows=[["Bole", 1]], truncated=False))

    class RecordingLLM:
        model = "fake"
        calls: list = []

        def chat(self, messages, temperature=0.0, max_tokens=800):
            self.calls.append(messages)
            return LLMResponse(text="```sql\nSELECT branch, SUM(total_etb) FROM sales GROUP BY 1\n```", model="fake")

    llm = RecordingLLM()
    result = ask.ask_question(db, org["member"], "Revenue by branch please", explain=False, llm=llm,
                              today=date(2026, 12, 7), log=False)
    assert result.status == "success" and result.examples_used == 1
    system = llm.calls[0][0]["content"]
    assert "Verified examples" in system and "Question: Revenue by branch?" in system

    llm.calls.clear()
    ask.ask_question(db, org["member"], "Revenue by branch please", explain=False, llm=llm, log=False, learn=False)
    assert "Verified examples" not in llm.calls[0][0]["content"]  # evals measure the model alone
