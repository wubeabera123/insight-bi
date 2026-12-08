"""Amharic support: which language to answer in, and Ethiopian-calendar dates in questions.

Business data in Ethiopia is usually stored with Gregorian dates, but people say
"መስከረም 2017" (Ethiopian calendar). Models are unreliable at that conversion, so it is
done here, exactly, and handed to the model as a note.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta

LANGUAGES = {"en": "English", "am": "Amharic"}
ETHIOPIC = re.compile(r"[ሀ-፿]")  # Ge'ez script (Amharic, Tigrinya...)

# Ethiopian months with common spellings (ኅ/ህ/ሕ, ሠ/ሰ, ሐ/ሀ are written interchangeably).
MONTHS = [
    ("መስከረም",), ("ጥቅምት",), ("ኅዳር", "ህዳር", "ሕዳር"), ("ታኅሣሥ", "ታህሳስ", "ታኅሳስ", "ታሕሳስ"), ("ጥር",),
    ("የካቲት",), ("መጋቢት",), ("ሚያዝያ", "ሚያዚያ"), ("ግንቦት",), ("ሰኔ",), ("ሐምሌ", "ሀምሌ"),
    ("ነሐሴ", "ነሀሴ"), ("ጳጉሜ", "ጳጉሜን"),
]
_MONTH_INDEX = {name: i + 1 for i, names in enumerate(MONTHS) for name in names}
_MONTH = "|".join(sorted(_MONTH_INDEX, key=len, reverse=True))
# A month name as a word of its own: "ጥር" (Tir) must not match inside "ቁጥር" (number).
# Amharic joins prepositions to the word (በጥር "in Tir", የጥር, ከጥር, ለጥር, እስከ) and may add ን.
_PREFIX = r"(?<![ሀ-፿])(?:እስከ|በ|የ|ከ|ለ)?"
_END = r"ን?(?![ሀ-፿])"
# "መስከረም 2017", "በ2017 መስከረም", "2017 ዓ.ም" (a whole Ethiopian year)
_MONTH_YEAR = re.compile(rf"{_PREFIX}({_MONTH}){_END}(?:\s*(?:ወር)?\s*(?:,\s*)?(\d{{4}}))?")
_YEAR_MONTH = re.compile(rf"(\d{{4}})\s*(?:ዓ\.?\s*ም\.?)?\s*(?:ዓመት)?\s*{_PREFIX}({_MONTH}){_END}")
_YEAR_ONLY = re.compile(r"(\d{4})\s*ዓ\.?\s*ም\.?")

AM_MONTHS = ["ጃንዋሪ", "ፌብሩዋሪ", "ማርች", "ኤፕሪል", "ሜይ", "ጁን", "ጁላይ", "ኦገስት", "ሴፕቴምበር", "ኦክቶበር",
             "ኖቬምበር", "ዲሴምበር"]  # Gregorian month names, as written in Amharic


def detect(text: str) -> str:
    """'am' when the text is written in Ge'ez script, else 'en'."""
    return "am" if ETHIOPIC.search(text or "") else "en"


def resolve(requested: str | None, question: str) -> str:
    """The answer language: the one asked for, or (auto) the question's own."""
    return requested if requested in LANGUAGES else detect(question)


# ---------- Ethiopian calendar ----------

_EPOCH = 1724221 - 1721425  # Ethiopian epoch (Amete Mihret) as a proleptic Gregorian ordinal offset


def to_gregorian(year: int, month: int, day: int = 1) -> date:
    """Ethiopian date -> Gregorian. 13 months: 12 x 30 days, then Pagume (5, or 6 in a leap year)."""
    return date.fromordinal(_EPOCH + 365 * (year - 1) + year // 4 + 30 * (month - 1) + day - 1)


def ethiopian_year(today: date) -> int:
    """The Ethiopian year `today` falls in (it starts on 11 or 12 September)."""
    return today.year - 7 if today >= to_gregorian(today.year - 7, 1, 1) else today.year - 8


def _month_range(year: int, month: int) -> tuple[date, date]:
    start = to_gregorian(year, month)
    end = to_gregorian(year + 1, 1) if month == 13 else to_gregorian(year, month + 1)
    return start, end


@dataclass
class CalendarNote:
    said: str  # as written in the question
    start: date  # inclusive
    end: date  # exclusive

    def text(self) -> str:
        last = self.end - timedelta(days=1)
        return (f'"{self.said}" is an Ethiopian-calendar date: {self.start.isoformat()} to {last.isoformat()} '
                f"(filter with >= '{self.start.isoformat()}' AND < '{self.end.isoformat()}').")


def calendar_notes(question: str, today: date) -> list[CalendarNote]:
    """Ethiopian months and years named in the question, as Gregorian date ranges."""
    notes: list[CalendarNote] = []
    taken: list[tuple[int, int]] = []

    def add(said: str, span: tuple[int, int], start: date, end: date) -> None:
        if not any(a < span[1] and span[0] < b for a, b in taken):
            taken.append(span)
            notes.append(CalendarNote(said.strip(), start, end))

    current = ethiopian_year(today)
    for m in _YEAR_MONTH.finditer(question):
        add(m.group(0), m.span(), *_month_range(int(m.group(1)), _MONTH_INDEX[m.group(2)]))
    for m in _MONTH_YEAR.finditer(question):
        month = _MONTH_INDEX[m.group(1)]
        if m.group(2):
            year = int(m.group(2))
        else:  # no year: the latest such month that has started
            year = current if to_gregorian(current, month) <= today else current - 1
        add(m.group(0), m.span(), *_month_range(year, month))
    for m in _YEAR_ONLY.finditer(question):
        year = int(m.group(1))
        add(m.group(0), m.span(), to_gregorian(year, 1), to_gregorian(year + 1, 1))
    return sorted(notes, key=lambda n: question.find(n.said))
