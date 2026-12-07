"""The two-lane Ask pipeline: data questions -> SQL; questions ABOUT the data -> described."""

import uuid

import pytest

from app.ai.llm import LLMResponse
from app.models import Dataset, Membership
from app.services import ask

SALES = Dataset(
    id=uuid.uuid4(), name="Sales", table_name="sales", schema_name="s", source_filename="sales.csv",
    row_count=11044,
    columns=[
        {"name": "branch", "original_name": "Branch", "type": "text", "values": ["Bole", "Piassa"], "profiled": True},
        {"name": "total_etb", "original_name": "Total (ETB)", "type": "number", "min": 85, "max": 37000, "profiled": True},
    ],
)


class ScriptedLLM:
    """Returns the given replies in order and records what it was asked."""

    model = "fake-model"

    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.calls: list[list[dict]] = []

    def chat(self, messages, temperature=0.0, max_tokens=800):
        self.calls.append(messages)
        return LLMResponse(text=self.replies.pop(0), model=self.model)


@pytest.fixture(autouse=True)
def no_database(monkeypatch):
    monkeypatch.setattr(ask, "_load_datasets", lambda db, membership, dataset_id=None: [SALES])
    monkeypatch.setattr(ask, "verified_examples", lambda *args, **kwargs: [])
    monkeypatch.setattr(ask, "relevant_terms", lambda *args, **kwargs: [])


def run(llm, question="q", dataset_id=None):
    membership = Membership(user_id=uuid.uuid4(), organization_id=uuid.uuid4())
    return ask.ask_question(None, membership, question, explain=False, llm=llm, log=False, dataset_id=dataset_id)


def test_question_about_the_data_is_described_not_queried():
    llm = ScriptedLLM("ABOUT_DATA", "This is **sales** data with branch and total.\nYou could ask:\n- Total by branch?")
    result = run(llm, "What type of data is this?")
    assert result.status == "about_data"
    assert result.sql is None and result.rows == []  # nothing was queried
    assert result.explanation.startswith("This is sales data")  # Markdown bold removed
    # the second call got the table description, never any query results
    assert "Table sales" in llm.calls[1][0]["content"]


def test_unrelated_question_is_declined_without_a_second_call():
    llm = ScriptedLLM("OFF_TOPIC")
    result = run(llm, "Write me a poem")
    assert result.status == "off_topic"
    assert "only answer questions about your data" in result.error
    assert len(llm.calls) == 1


def test_lane_marker_tolerates_code_fences_and_case():
    assert ask._lane("```\nabout_data\n```") == "about_data"
    assert ask._lane(" OFF_TOPIC ") == "off_topic"
    assert ask._lane("```sql\nSELECT 1\n```") == "sql"
    assert ask._lane("CANNOT_ANSWER: no cost data") == "sql"  # handled by the data lane


def test_missing_data_is_still_cannot_answer():
    result = run(ScriptedLLM("CANNOT_ANSWER: there is no profit data"))
    assert result.status == "cannot_answer"
    assert result.error == "there is no profit data"


def test_prompt_offers_both_lanes():
    llm = ScriptedLLM("OFF_TOPIC")
    run(llm)
    system = llm.calls[0][0]["content"]
    assert "ABOUT_DATA" in system and "OFF_TOPIC" in system and "CANNOT_ANSWER" in system


# ---------- which datasets a question belongs to (History filter) ----------

PRODUCTS = Dataset(id=uuid.uuid4(), name="Products", table_name="products", schema_name="s",
                   source_filename="products.xlsx", row_count=20, columns=[])


def test_referenced_tables_reads_real_tables_not_ctes():
    from app.ai.sql_guard import referenced_tables

    sql = "WITH m AS (SELECT * FROM sales) SELECT p.name FROM m JOIN products p ON p.name = m.product"
    assert referenced_tables(sql) == {"sales", "products"}
    assert referenced_tables("not sql at all ((") == set()


def test_a_join_belongs_to_both_datasets():
    result = ask.AskResult(question="q", status="success", sql="SELECT * FROM sales s JOIN products p ON p.id = s.pid")
    assert set(ask._datasets_used(result, [SALES, PRODUCTS], None)) == {str(SALES.id), str(PRODUCTS.id)}


def test_chosen_dataset_wins_even_without_sql():
    result = ask.AskResult(question="q", status="cannot_answer")
    assert ask._datasets_used(result, [SALES, PRODUCTS], SALES.id) == [str(SALES.id)]


def test_about_data_belongs_to_every_described_dataset_and_off_topic_to_none():
    about = ask.AskResult(question="q", status="about_data")
    assert len(ask._datasets_used(about, [SALES, PRODUCTS], None)) == 2
    off = ask.AskResult(question="q", status="off_topic")
    assert ask._datasets_used(off, [SALES, PRODUCTS], None) == []


def test_scoped_question_records_its_dataset():
    result = run(ScriptedLLM("OFF_TOPIC"), dataset_id=SALES.id)
    assert result.dataset_ids == [str(SALES.id)]
