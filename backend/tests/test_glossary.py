"""Business glossary: managing terms, finding them by words and by meaning, and the AI following them."""

import json
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai import prompts
from app.ai.embeddings import DIMENSIONS, EmbeddingClient
from app.api.deps import get_current_membership, get_current_user
from app.db.session import engine, get_db
from app.main import app
from app.models import Membership, Organization, Role, User
from app.services import ask, glossary
from tests.test_ask_lanes import SALES, ScriptedLLM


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
    o = Organization(name="Glossary Co", slug=f"glossary-co-{uuid.uuid4().hex[:6]}")
    db.add(o)
    db.flush()
    people = {}
    for name, role in (("owner", Role.owner), ("member", Role.member)):
        user = User(email=f"{name}-{uuid.uuid4().hex[:6]}@example.com", full_name=name.title(), hashed_password="x",
                    email_verified_at=datetime.now(UTC))
        db.add(user)
        db.flush()
        people[name] = Membership(user_id=user.id, organization_id=o.id, role=role)
        db.add(people[name])
    db.commit()
    return {"org": o, **people}


# A fake embedding model: each text points along the axis of the first concept it mentions,
# so "income" lands on "Net revenue" (distance 0) and is far from everything else (distance 1).
CONCEPTS = [("revenue", "income", "sales money"), ("customer", "client", "buyer"), ("margin", "profit")]


def _vector(text: str) -> list[float]:
    vector = [0.0] * DIMENSIONS
    axis = next((i for i, words in enumerate(CONCEPTS) if any(w in text.lower() for w in words)), len(CONCEPTS))
    vector[axis] = 1.0
    return vector


def fake_embedder(fail: bool = False, calls: list | None = None) -> EmbeddingClient:
    def handle(request: httpx.Request) -> httpx.Response:
        if fail:
            return httpx.Response(503)
        texts = json.loads(request.content)["input"]
        if calls is not None:
            calls.append(texts)
        return httpx.Response(200, json={"data": [{"index": i, "embedding": _vector(t)} for i, t in enumerate(texts)]})

    return EmbeddingClient("http://embeddings.test/v1", "fake", "key", transport=httpx.MockTransport(handle))


def add(db, membership, term, definition="d", synonyms=(), calculation=None, embedder=None):
    return glossary.save_term(db, membership, term=term, definition=definition, calculation=calculation,
                              synonyms=list(synonyms), embedder=embedder)


# ---------- managing terms ----------

def test_save_cleans_input_and_duplicates_are_rejected(db, org):
    t = add(db, org["owner"], "  Net   revenue ", "  After discounts ", synonyms=["NR", " nr ", "net revenue", ""])
    assert t.term == "Net revenue" and t.definition == "After discounts"
    assert t.synonyms == ["NR"]  # duplicates, blanks and the term itself removed
    assert t.embedding is None  # no embedding model configured

    with pytest.raises(glossary.GlossaryError) as exc:
        add(db, org["owner"], "NET REVENUE")
    assert exc.value.status == 409


def test_too_many_synonyms_and_empty_definition_are_rejected(db, org):
    with pytest.raises(glossary.GlossaryError):
        add(db, org["owner"], "X", synonyms=[f"s{i}" for i in range(glossary.MAX_SYNONYMS + 1)])
    with pytest.raises(glossary.GlossaryError):
        add(db, org["owner"], "X", definition="   ")


def test_saving_with_an_embedder_stores_the_meaning(db, org):
    t = add(db, org["owner"], "Net revenue", "Income after discounts", embedder=fake_embedder())
    assert t.embedding is not None and len(t.embedding) == DIMENSIONS


def test_saving_survives_an_embedding_outage(db, org):
    t = add(db, org["owner"], "Net revenue", embedder=fake_embedder(fail=True))
    assert t.id and t.embedding is None  # saved; embedded later when the model is back


# ---------- finding the terms a question needs ----------

@pytest.mark.parametrize("question, expected", [
    ("What was net revenue last month?", True),
    ("NET REVENUE by branch", True),
    ("Show NR by branch", True),  # synonym
    ("revenue by branch", False),  # only part of the term
    ("net revenues per year", True),  # plural
    ("internet revenue", False),  # whole words only
])
def test_words_match_term_and_synonyms(db, org, question, expected):
    t = add(db, org["owner"], "Net revenue", synonyms=["NR"])
    assert glossary.mentioned(t, question) is expected


def test_meaning_finds_terms_the_question_does_not_name(db, org):
    add(db, org["owner"], "Net revenue", "Money from sales after discounts")
    add(db, org["owner"], "Active customer", "A client who ordered in the last 90 days")
    matches = glossary.relevant_terms(db, org["org"].id, "How much income did Bole make?", embedder=fake_embedder())
    assert [(m.term.term, m.reason) for m in matches] == [("Net revenue", "meaning")]  # backfilled, then found


def test_words_come_first_and_are_not_repeated_by_meaning(db, org):
    e = fake_embedder()
    add(db, org["owner"], "Net revenue", "Money from sales after discounts", synonyms=["NR"], embedder=e)
    add(db, org["owner"], "Gross margin", "Profit before overheads", embedder=e)
    matches = glossary.relevant_terms(db, org["org"].id, "NR and profit by branch", embedder=e)
    assert [(m.term.term, m.reason) for m in matches] == [("Net revenue", "words"), ("Gross margin", "meaning")]


def test_embedding_failure_falls_back_to_words(db, org):
    add(db, org["owner"], "Net revenue")
    matches = glossary.relevant_terms(db, org["org"].id, "net revenue and income", embedder=fake_embedder(fail=True))
    assert [m.term.term for m in matches] == ["Net revenue"]


def test_other_organizations_terms_are_never_used(db, org):
    other = Organization(name="Other", slug=f"other-{uuid.uuid4().hex[:6]}")
    db.add(other)
    db.flush()
    add(db, Membership(organization_id=other.id, user_id=org["owner"].user_id), "Net revenue")
    assert glossary.relevant_terms(db, org["org"].id, "net revenue") == []


# ---------- the AI follows them ----------

def test_definitions_reach_the_prompt(db, org, monkeypatch):
    add(db, org["owner"], "Net revenue", "Revenue after discounts", calculation="sum(total_etb - discount_etb)")
    monkeypatch.setattr(ask, "_load_datasets", lambda db, membership, dataset_id=None: [SALES])
    monkeypatch.setattr(ask, "verified_examples", lambda *args, **kwargs: [])
    llm = ScriptedLLM("ABOUT_DATA", "It is sales data.")
    result = ask.ask_question(db, org["member"], "What does net revenue mean here?", explain=False, llm=llm, log=False)
    assert result.glossary_terms == ["Net revenue"]
    for call in llm.calls:  # both the lane choice and the description see the definition
        assert "Net revenue: Revenue after discounts. Calculation: sum(total_etb - discount_etb)" in call[0]["content"]

    llm = ScriptedLLM("ABOUT_DATA", "It is sales data.")
    result = ask.ask_question(db, org["member"], "What does net revenue mean here?", explain=False, llm=llm,
                              log=False, learn=False)  # evals measure the bare model
    assert result.glossary_terms == [] and "Company definitions" not in llm.calls[0][0]["content"]


def test_no_definitions_no_prompt_section():
    system = prompts.sql_messages("Table sales", "q", datetime.now().date(), [], [])[0]["content"]
    assert "Company definitions" not in system


# ---------- API ----------

@pytest.fixture
def client(db, org):
    acting = {"as": org["owner"]}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_membership] = lambda: acting["as"]
    app.dependency_overrides[get_current_user] = lambda: db.get(User, acting["as"].user_id)
    c = TestClient(app)
    c.acting = acting
    yield c
    app.dependency_overrides.clear()


def test_api_owner_manages_member_reads(client, org):
    created = client.post("/api/glossary", json={"term": "Active customer", "definition": "Ordered in 90 days",
                                                 "synonyms": ["active client"]})
    assert created.status_code == 201, created.text
    term_id = created.json()["id"]
    assert client.post("/api/glossary", json={"term": "active customer", "definition": "x"}).status_code == 409
    updated = client.put(f"/api/glossary/{term_id}", json={"term": "Active customer", "definition": "Ordered in 60 days"})
    assert updated.json()["definition"] == "Ordered in 60 days" and updated.json()["synonyms"] == []

    client.acting["as"] = org["member"]
    assert [t["term"] for t in client.get("/api/glossary").json()] == ["Active customer"]
    assert client.get("/api/glossary/match", params={"question": "How many active customers?"}).json() == [
        {"term": "Active customer", "reason": "words"}]
    assert client.post("/api/glossary", json={"term": "X", "definition": "y"}).status_code == 403
    assert client.delete(f"/api/glossary/{term_id}").status_code == 403

    client.acting["as"] = org["owner"]
    assert client.delete(f"/api/glossary/{term_id}").status_code == 204
    assert client.get("/api/glossary").json() == []
