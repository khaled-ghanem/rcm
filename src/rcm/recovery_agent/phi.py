"""What leaves the server for a model is the clinical content, never the patient (docs/recovery_change_plan.md C28).

Before a clinical note is sent to a language model (the clinical reviewer, C33) this scrubber takes out what names a
person: national ID and iqama numbers, phone numbers and e-mail addresses, the hospital's own patient and visit numbers,
the values of labelled name / address lines ("Patient name: ...", "الاسم: ..."), names after a courtesy title, and exact
dates, which are shifted by the same number of days through the whole case so intervals stay true. Ages become a
five-year band. Diagnoses, findings, results and treatments stay.

Every replacement is unique and kept (`Scrubbed.replacements`), so what the model quotes from the scrubbed text is checked
word for word against that text and then put back into the hospital's own words (`restore`) on the server: the letter is
always rebuilt locally. De-identification lowers the risk; it does not answer the data-protection question for free-text
notes, which is why the model and where it runs are the owner's decision (C28).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

NATIONAL_ID = re.compile(r"(?<![\d.])[12]\d{9}(?![\d.])")  # Saudi national ID (1...) and iqama (2...)
PHONE = re.compile(r"(?<!\d)(?:\+?966|00966|0)\s?5\d(?:[\s-]?\d){7}(?!\d)|(?<!\d)\+\d{1,3}[\s-]?\d(?:[\s-]?\d){6,12}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
LABELLED = re.compile(
    r"(?im)(?P<label>\b(?:patient(?:'s)?\s+name|full\s+name|name|address|national\s+id|iqama(?:\s+no)?|id\s+no|"
    r"mobile|phone|tel|guardian|next\s+of\s+kin)\s*[:：]\s*|(?:اسم المريض|الاسم|العنوان|رقم الهوية|الجوال|الهاتف|ولي الأمر)"
    r"\s*[:：]\s*)(?P<value>[^\n;]{2,80})")
COURTESY = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Mstr|Master)\.?\s+[A-Z][a-zA-Z'-]+(?:\s+[A-Z][a-zA-Z'-]+){0,3}")
AGE = re.compile(r"(?i)\b(?P<n>\d{1,3})\s*(?:-|\s)?(?:years?|yrs?|y)(?:\s*|-)(?:old|/o)?\b|\b(?P<m>\d{1,3})\s*(?:سنة|عام|عامًا|عاما)")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
DATES = (  # (pattern, how to read it, how to write it back)
    (re.compile(r"\b(?P<y>20\d{2}|19\d{2})-(?P<m>\d{1,2})-(?P<d>\d{1,2})\b"), "ymd"),
    (re.compile(r"\b(?P<d>\d{1,2})[/.](?P<m>\d{1,2})[/.](?P<y>20\d{2}|19\d{2})\b"), "dmy"),
    (re.compile(r"\b(?P<d>\d{1,2})\s+(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+(?P<y>20\d{2}|19\d{2})\b",
                re.I), "d mon y"),
)


@dataclass
class Scrubbed:
    text: str
    replacements: list[tuple[str, str]] = field(default_factory=list)  # (what the model sees, the hospital's words)


def _band(n: int) -> str:
    if n >= 90:
        return "90+"
    low = n - n % 5
    return f"{low}-{low + 4}"


def _shifted(m: re.Match, how: str, days: int) -> str | None:
    try:
        if how == "d mon y":
            day = date(int(m["y"]), MONTHS.index(m["mon"][:3].lower()) + 1, int(m["d"]))
        else:
            day = date(int(m["y"]), int(m["m"]), int(m["d"]))
    except ValueError:
        return None
    moved = day + timedelta(days=days)
    if how == "ymd":
        return moved.isoformat()
    if how == "dmy":
        return f"{moved.day:02d}/{moved.month:02d}/{moved.year}"
    return f"{moved.day} {MONTHS[moved.month - 1].capitalize()} {moved.year}"


class Scrubber:
    """One case's scrubber: the same shift for every date of the case, unique placeholders, and the way back."""

    def __init__(self, shift_days: int, identifiers: dict[str, str] | None = None) -> None:
        self.shift = shift_days
        self.identifiers = {k: v for k, v in (identifiers or {}).items() if v and len(str(v)) >= 3}
        self.replacements: dict[str, str] = {}  # what the model sees -> the hospital's words
        self._counts: dict[str, int] = {}

    def _token(self, kind: str, original: str) -> str:
        for seen, back in self.replacements.items():
            if back == original and seen.startswith(f"[{kind}"):
                return seen
        self._counts[kind] = self._counts.get(kind, 0) + 1
        token = f"[{kind}-{self._counts[kind]}]"
        self.replacements[token] = original
        return token

    def scrub(self, text: str) -> str:
        out = text or ""
        for kind, value in self.identifiers.items():  # the hospital's own numbers for this patient and visit
            pattern = re.compile(rf"(?<![\w-]){re.escape(str(value))}(?![\w-])", re.I)
            if pattern.search(out):
                out = pattern.sub(self._token(kind.upper(), str(value)).replace("\\", r"\\"), out)
        out = LABELLED.sub(lambda m: m["label"] + self._token("REDACTED", m["value"].strip()), out)
        out = EMAIL.sub(lambda m: self._token("EMAIL", m.group(0)), out)
        out = PHONE.sub(lambda m: self._token("PHONE", m.group(0)), out)
        out = NATIONAL_ID.sub(lambda m: self._token("ID", m.group(0)), out)
        out = COURTESY.sub(lambda m: self._token("NAME", m.group(0)), out)
        for rx, how in DATES:
            def move(m: re.Match, how: str = how) -> str:
                moved = _shifted(m, how, self.shift)
                if moved is None:
                    return m.group(0)
                if moved != m.group(0):
                    self.replacements.setdefault(moved, m.group(0))
                return moved
            out = rx.sub(move, out)
        out = AGE.sub(lambda m: self._age(m), out)
        return out

    def _age(self, m: re.Match) -> str:
        n = int(m["n"] or m["m"])
        if n > 120:
            return m.group(0)
        return self._token(f"AGE {_band(n)}", m.group(0))

    def restore(self, text: str) -> str:
        """The model's words with the hospital's own put back, in one pass (a date put back is never moved again;
        longest first, so [ID-10] is not read as [ID-1])."""
        if not text or not self.replacements:
            return text or ""
        pattern = re.compile("|".join(re.escape(k) for k in sorted(self.replacements, key=len, reverse=True)))
        return pattern.sub(lambda m: self.replacements[m.group(0)], text)


def case_shift(claim_ref: str, secret: str) -> int:
    """A shift of 20 to 80 days back, the same every time for the same case, unknown without the server's secret."""
    import hashlib

    digest = hashlib.sha256(f"{secret}:phi-shift:{claim_ref}".encode()).digest()
    return -(20 + digest[0] % 61)
