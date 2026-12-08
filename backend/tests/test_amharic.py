"""Amharic: questions and answers in Amharic, Ethiopian-calendar dates, suggestions and PDF font."""

import uuid
from datetime import date
from pathlib import Path

import pytest

from app.ai import language, prompts
from app.ai.llm import LLMResponse
from app.models import Dataset, Membership
from app.services import ask, exports
from app.services.exports import Section
from app.services.suggestions import suggest_for_dataset

TODAY = date(2026, 12, 8)  # Ethiopian year 2019 started on 2026-09-11

SALES = Dataset(
    id=uuid.uuid4(), name="Sales", table_name="sales", schema_name="s", source_filename="sales.csv", row_count=100,
    columns=[
        {"name": "branch", "original_name": "Branch", "type": "text", "values": ["Bole", "Piassa", "Adama"],
         "profiled": True},
        {"name": "total_etb", "original_name": "Total (ETB)", "type": "number", "min": 85, "max": 37000,
         "profiled": True},
        {"name": "order_date", "original_name": "Order date", "type": "date", "min": "2025-01-01",
         "max": "2026-11-30", "profiled": True},
    ],
)


# ---------- language and calendar ----------

def test_amharic_is_detected_by_its_script():
    assert language.detect("ባለፈው ወር ሽያጭ ስንት ነበር?") == "am"
    assert language.detect("Revenue in Bole") == "en"
    assert language.resolve(None, "ሽያጭ") == "am" and language.resolve("en", "ሽያጭ") == "en"
    assert language.resolve("am", "Revenue by branch") == "am"


def test_ethiopian_dates_convert_exactly():
    assert language.to_gregorian(2016, 1, 1) == date(2023, 9, 12)  # after a Gregorian leap year: 12 September
    assert language.to_gregorian(2017, 1, 1) == date(2024, 9, 11)
    assert language.to_gregorian(2018, 3, 1) == date(2025, 11, 10)  # 1 Hidar
    assert language.to_gregorian(2015, 13, 6) == date(2023, 9, 11)  # Pagume 6 of a leap year
    assert language.ethiopian_year(date(2026, 9, 10)) == 2018 and language.ethiopian_year(TODAY) == 2019


def notes(question: str) -> list[tuple[str, str, str]]:
    return [(n.said, n.start.isoformat(), n.end.isoformat()) for n in language.calendar_notes(question, TODAY)]


def test_ethiopian_months_and_years_in_questions():
    assert notes("በመስከረም 2019 ሽያጭ ስንት ነበር?") == [("በመስከረም 2019", "2026-09-11", "2026-10-11")]
    assert notes("በ2018 ዓ.ም ጠቅላላ ሽያጭ") == [("2018 ዓ.ም", "2025-09-11", "2026-09-11")]
    assert notes("ከጥቅምት እስከ ህዳር 2019") == [("ከጥቅምት", "2026-10-11", "2026-11-10"),
                                             ("ህዳር 2019", "2026-11-10", "2026-12-10")]
    assert notes("በጥር ሽያጭ") == [("በጥር", "2026-01-09", "2026-02-08")]  # no year: the latest Tir that started
    assert notes("የደንበኞች ቁጥር ስንት ነው?") == []  # "ቁጥር" (number) contains ጥር but is not the month
    assert notes("Revenue in October 2026") == []


# ---------- the Ask pipeline ----------

class ScriptedLLM:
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


def run(llm, question, lang=None):
    membership = Membership(user_id=uuid.uuid4(), organization_id=uuid.uuid4())
    return ask.ask_question(None, membership, question, explain=False, llm=llm, log=False, today=TODAY,
                            language=lang)


def test_amharic_question_gets_the_calendar_note_and_value_rule():
    llm = ScriptedLLM("CANNOT_ANSWER: የወጪ መረጃ የለም")
    result = run(llm, "በመስከረም 2019 የቦሌ ሽያጭ ስንት ነበር?")
    system = llm.calls[0][0]["content"]
    assert "ቦሌ or \"bole\" -> 'Bole'" in system  # values are matched to the data's own spelling
    assert ">= '2026-09-11' AND < '2026-10-11'" in system
    assert result.language == "am" and result.error == "የወጪ መረጃ የለም"


def test_off_topic_and_about_data_answer_in_amharic():
    result = run(ScriptedLLM("OFF_TOPIC"), "ግጥም ጻፍልኝ")
    assert result.status == "off_topic" and result.error == prompts.OFF_TOPIC_MESSAGES["am"]

    llm = ScriptedLLM("ABOUT_DATA", "ይህ የሽያጭ መረጃ ነው።")
    result = run(llm, "ይህ መረጃ ስለ ምንድን ነው?")
    described = llm.calls[1][0]["content"]
    assert "Write your answer in Amharic" in described and "ሊጠይቁ የሚችሉት:" in described
    assert result.explanation == "ይህ የሽያጭ መረጃ ነው።"


def test_chosen_language_overrides_the_question():
    assert run(ScriptedLLM("OFF_TOPIC"), "ግጥም ጻፍልኝ", "en").error == prompts.OFF_TOPIC_MESSAGE
    assert run(ScriptedLLM("OFF_TOPIC"), "Write a poem", "am").error == prompts.OFF_TOPIC_MESSAGES["am"]


def test_explanation_prompt_asks_for_amharic():
    system = prompts.explain_messages("ሽያጭ በቅርንጫፍ", ["branch", "total"], [["Bole", 10]], 1, language="am")[0]
    assert "Amharic" in system["content"] and "ብር 1,234,567" in system["content"]
    assert "Amharic" not in prompts.explain_messages("q", ["a"], [[1]], 1)[0]["content"]


# ---------- suggestions ----------

def test_suggested_questions_in_amharic():
    questions = suggest_for_dataset(SALES, "am")
    assert questions[0] == "በኖቬምበር 2026 ከፍተኛ total የነበረው branch የትኛው ነው?"  # last full month, Gregorian
    assert "በ2026 የእያንዳንዱ ወር total ስንት ነበር?" in questions
    assert all(language.detect(q) == "am" for q in questions)
    assert suggest_for_dataset(SALES)[0] == "Which branch had the highest total in November 2026?"


# ---------- PDF ----------

def test_pdf_uses_an_ethiopic_font_for_amharic():
    english = Section("Revenue", columns=["branch"], rows=[["Bole"]])
    assert exports._pdf_font("Report", "Co", [english]) == ("Helvetica", "Helvetica-Bold")
    amharic = Section("ሽያጭ በቅርንጫፍ", explanation="ቦሌ ከፍተኛውን ሽያጭ አስመዝግቧል።", columns=["branch"], rows=[["Bole"]])
    if not any(Path(p).exists() for p in exports.ETHIOPIC_FONTS):
        pytest.skip("no Ethiopic font installed (it is in the Docker image)")
    assert exports._pdf_font("Report", "Co", [amharic])[0] == "Ethiopic"
    pdf = exports.to_pdf("ሪፖርት", "Co", [amharic])
    assert pdf.startswith(b"%PDF-") and b"Abyssinica" in pdf  # the font is embedded
