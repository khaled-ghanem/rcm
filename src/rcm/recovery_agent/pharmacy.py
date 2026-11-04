"""The pharmacy path (docs/recovery_change_plan.md C25): the arithmetic a pharmacist does on a denied medicine line, and
the place where the SFDA product list will answer whether a medicine is registered for its use.

**Quantity.** A prescription says how much is taken each time, how often and for how long ("1 tab BID x 10 days",
"قرص مرتين يوميا لمدة 10 أيام"); dose x times a day x days is what the prescription covers. The line's quantity is
compared with it, and with the days' supply the sheet gives: covered (equal, or within one pack), more than the
prescription (the payer is right unless another prescription covers the rest), or not readable (nothing is claimed).
The sentence the numbers came from is kept word for word, like any quote.

**SFDA.** Whether a medicine is registered by the Saudi FDA for an indication needs the SFDA's product list, which is not
public in a form we can load. `SfdaSource` is the seam: today `NotConfigured` answers "not checked" for every line, and
the line says so; a loaded list replaces it without touching the callers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol

from rcm.recovery_agent import sufficiency

UNIT = (r"(tab(let)?s?|caps?(ule)?s?|pills?|puffs?|sachets?|amp(oule)?s?|vials?|units?|drops?|ml|قرص|أقراص|اقراص|"
        r"كبسولة|كبسولات|حبة|حبات|بخة|بخات)")
DOSE = re.compile(rf"(?<![\d.])(\d+(?:\.\d+)?|half|one|two|three|نصف|واحد|اثنين|ثلاث)\s*{UNIT}\b", re.I)
DOSE_AFTER = re.compile(rf"{UNIT}\s*(\d+(?:\.\d+)?|واحدة|واحد|اثنين|اثنان|ثلاث|نصف)(?![\d.])", re.I)  # "قرص واحد"
WORDS = {"half": 0.5, "one": 1, "two": 2, "three": 3, "نصف": 0.5, "واحد": 1, "واحدة": 1, "اثنين": 2, "اثنان": 2,
         "ثلاث": 3}
FREQUENCY = (  # (pattern, times a day); the longer forms first
    (r"\b(qid|qds|four times (a|per) day|four times daily|every 6 ?h(ours|rs)?|q6h)\b|أربع مرات", 4.0),
    (r"\b(tid|tds|three times (a|per) day|three times daily|every 8 ?h(ours|rs)?|q8h)\b|ثلاث مرات", 3.0),
    (r"\b(bid|bd|twice (a|per) day|twice daily|every 12 ?h(ours|rs)?|q12h)\b|مرتين", 2.0),
    (r"\b(od|qd|once (a|per) day|once daily|daily|every 24 ?h(ours|rs)?|q24h|at night|nocte|hs|qhs|mane)\b|مرة "
     r"(واحدة )?(يوميا|يوميًا|في اليوم)|يوميا|يوميًا|قبل النوم", 1.0),
    (r"\b(weekly|once a week|every week)\b|أسبوعيا|أسبوعيًا|مرة في الأسبوع", 1 / 7),
)
DURATION = re.compile(r"(?:x|for|×|لمدة|مدة)\s*(\d+)\s*(days?|d\b|weeks?|wks?|months?|يوم|أيام|ايام|أسبوع|أسابيع|اسبوع|"
                      r"اسابيع|شهر|أشهر|شهور)", re.I)
PER = {"d": 1, "day": 1, "days": 1, "يوم": 1, "أيام": 1, "ايام": 1, "week": 7, "weeks": 7, "wk": 7, "wks": 7, "أسبوع": 7,
       "أسابيع": 7, "اسبوع": 7, "اسابيع": 7, "month": 30, "months": 30, "شهر": 30, "أشهر": 30, "شهور": 30}
COVERED, MORE, UNREADABLE = "covered", "more_than_prescribed", "not_readable"


@dataclass(frozen=True)
class Sig:
    """How a prescription is taken: units each time, times a day, days, and the sentence it was read from."""

    dose: float
    per_day: float
    days: int
    sentence: str
    section: str

    @property
    def covers(self) -> float:
        return round(self.dose * self.per_day * self.days, 2)


def _number(text: str) -> float:
    return WORDS.get(text.lower(), 0.0) if not re.match(r"\d", text) else float(text)


def read_sig(sentence: str, section: str = "p1") -> Sig | None:
    """The sig of one sentence, when the dose, how often and how long are all in it."""
    dose = DOSE.search(sentence)
    after = DOSE_AFTER.search(sentence) if dose is None else None
    duration = DURATION.search(sentence)
    per_day = next((times for rx, times in FREQUENCY if re.search(rx, sentence, re.I)), None)
    if (dose is None and after is None) or duration is None or per_day is None:
        return None
    unit = duration.group(2).lower().rstrip(".")
    days = int(duration.group(1)) * PER.get(unit, PER.get(unit.rstrip("s"), 1))
    hit = dose or after
    assert hit is not None  # one of the two matched (checked above)
    amount = _number(hit.group(1) if hit is dose else hit.group(hit.lastindex or 0))
    if amount <= 0 or days <= 0:
        return None
    return Sig(amount, per_day, days, sentence, section)


def sigs(sections: list[tuple[str, str]]) -> list[Sig]:
    return [s for ref, text in sufficiency.sentences(sections) if (s := read_sig(text, ref)) is not None]


def check(quantity: float, sections: list[tuple[str, str]], pack: float | None = None) -> dict[str, Any]:
    """The line's quantity against what the prescription covers: covered | more_than_prescribed | not_readable, with
    the sentence the numbers came from. Up to one pack over is covered (a pack is not split)."""
    found = sigs(sections)
    if not found or quantity <= 0:
        return {"status": UNREADABLE, "quantity": quantity, "covers": None, "quote": None, "section": None}
    best = max(found, key=lambda s: s.covers)  # several lines of a prescription: the one that covers most
    slack = pack or 0.0
    status = COVERED if quantity <= best.covers + slack else MORE
    return {"status": status, "quantity": quantity, "covers": best.covers, "dose": best.dose, "per_day": best.per_day,
            "days": best.days, "quote": best.sentence[:sufficiency.QUOTE_CHARS], "section": best.section}


def supply(quantity: float, days_supply: float | None) -> dict[str, Any] | None:
    """Units a day from the sheet's days' supply (shown on the line, so the refill date and the dose can be judged)."""
    if not days_supply or days_supply <= 0 or quantity <= 0:
        return None
    return {"quantity": quantity, "days_supply": days_supply, "per_day": round(quantity / days_supply, 2)}


@dataclass(frozen=True)
class SfdaAnswer:
    status: str  # registered | not_registered | not_checked
    en: str
    ar: str


class SfdaSource(Protocol):
    def check(self, service_code: str | None, service_name: str, indication_codes: list[str]) -> SfdaAnswer: ...


class NotConfigured:
    """No SFDA list is loaded: every medicine is "not checked", and the line says so (never a guess)."""

    def check(self, service_code: str | None, service_name: str, indication_codes: list[str]) -> SfdaAnswer:
        return SfdaAnswer("not_checked", "Not checked against the SFDA product list: the list is not loaded yet. Check "
                          "the registration and its indications on the SFDA site before you answer.",
                          "لم يُفحص مقابل قائمة منتجات هيئة الغذاء والدواء: القائمة غير محمّلة بعد. تحقّق من التسجيل "
                          "والاستطبابات في موقع الهيئة قبل الرد.")


SFDA: SfdaSource = NotConfigured()
