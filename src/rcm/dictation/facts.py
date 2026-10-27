"""Facts read from the dictation itself, without a model: the vital signs and the patient's known conditions.

A small local model drops what it should copy: in the 2026-10-27 review a Gulf Arabic-English dictation said "الضغط
160/95 والنبض 108", the form came back with the examination "Not documented", and a gap asked the doctor to document
it; the hypertension and type 2 diabetes in the history were never offered for coding. Both are plain patterns, so they
are read here and added to whatever the model wrote:

* `with_vitals` adds the vital signs the section does not already state (numbers exactly as said, units by convention),
  so `verify_form` never flags them;
* `known_conditions` names the chronic conditions the doctor said the patient has (not when the sentence negates them:
  "no history of diabetes", "ما عنده سكر"), as English phrases matched to ICD-10-AM like any diagnosis. They stay
  suggestions a doctor ticks, and they are not the working diagnosis (a gap still asks for one).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rcm.dictation.form import ARABIC_DIGITS, NOT_DOCUMENTED, numbers_in

# words between the name and the number: "الضغط كان 160/95", "الضغط مرتفع 160/95", "BP was 160/95", "HR: 108"
_SAID = r"(?:\s*(?:كانت|كان|مرتفعة|مرتفع|عالية|عالي|منخفضة|منخفض|جداً|جدا|شوية|تقريبا|حوالي|was|is|of|at|very|high|elevated|low|=|:))*\s*"


@dataclass(frozen=True)
class Vital:
    name: str
    text: str  # as written in the form: "blood pressure 160/95 mmHg"
    numbers: tuple[float, ...]


# (name, pattern, form text, sane range of each number)
VITALS: tuple[tuple[str, re.Pattern, str, tuple[tuple[float, float], ...]], ...] = (
    ("blood_pressure", re.compile(r"(?:\bBP\b|blood pressure|ضغط الدم|الضغط|ضغطه|ضغطها)" + _SAID
                                  + r"(\d{2,3})\s*(?:/|على|over|\\)\s*(\d{2,3})", re.I),
     "blood pressure {0}/{1} mmHg", ((50, 260), (20, 160))),
    ("pulse", re.compile(r"(?:\bpulse(?: rate)?\b|\bHR\b|heart rate|النبض|نبضه|نبضها|ضربات القلب)" + _SAID + r"(\d{2,3})\b",
                         re.I),
     "pulse {0} beats/min", ((20, 250),)),
    ("temperature", re.compile(r"(?:\btemp(?:erature)?\b|درجة الحرارة|الحرارة|حرارته|حرارتها)" + _SAID
                               + r"(\d{2}(?:\.\d)?)\b", re.I),
     "temperature {0} °C", ((34, 43),)),
    ("oxygen_saturation", re.compile(r"(?:\bSpO2\b|\bO2 sat(?:uration)?\b|oxygen saturation|\bsats?\b|pulse ox(?:imetry)?|نسبة الأكسجين|"
                                     r"الأكسجين|الاكسجين|التشبع)" + _SAID + r"(\d{2,3})\s*%?", re.I),
     "SpO2 {0}%", ((50, 100),)),
    ("respiratory_rate", re.compile(r"(?:respiratory rate|\bRR\b|\bresp rate\b|معدل التنفس|التنفس)" + _SAID + r"(\d{1,2})\b",
                                    re.I),
     "respiratory rate {0} breaths/min", ((5, 80),)),
)

# an Arabic word starts here: no letter before it but a joined "و", "ف", "ب" or "ل" ("وسكري" is diabetes, "عسكري" is not)
AR = r"(?<![\u0621-\u064A])(?:و|ف|ب|ل)?"
# (English phrase for coding, how the dictation says the patient has it)
CONDITIONS: tuple[tuple[str, re.Pattern], ...] = (
    ("Type 2 diabetes mellitus", re.compile(
        r"type (?:2|ii|two) diabet\w*|diabet\w* (?:mellitus )?type (?:2|ii)\b|\bT2DM\b|\bDM ?(?:type )?(?:2|II)\b|"
        + AR + r"(?:ال)?سكري? (?:من )?النوع الثاني|" + AR + r"(?:ال)?سكر (?:تاني|ثاني|نوع ثاني)", re.I)),
    ("Type 1 diabetes mellitus", re.compile(
        r"type (?:1|i|one) diabet\w*|diabet\w* (?:mellitus )?type (?:1|i)\b|\bT1DM\b|\bDM ?(?:type )?1\b|"
        + AR + r"(?:ال)?سكري? (?:من )?النوع الأول|" + AR + r"(?:ال)?سكر (?:أول|اول|نوع أول)", re.I)),
    ("Diabetes mellitus", re.compile(  # not gestational diabetes or prediabetes: other codes
        r"(?<!pre-)(?<!gestational )\bdiabet(?:es|ic)\b|\bDM\b|" + AR + r"مريض(?:ة)? (?:ال)?سكر|"
        + AR + r"(?:عنده|عندها|يعاني من|تعاني من) (?:ال)?سكر|" + AR + r"(?:ال)?سكري\b", re.I)),
    ("Hypertension", re.compile(  # a raised reading today ("الضغط مرتفع 160/95") is a vital sign, not the condition
        r"\bhypertension\b|\bhypertensive\b|\bHTN\b|" + AR + r"ارتفاع (?:في )?ضغط الدم|" + AR + r"مريض(?:ة)? (?:ال)?ضغط|"
        + AR + r"(?:عنده|عندها|يعاني من|تعاني من) (?:ارتفاع )?(?:ال)?ضغط(?! ?\d)", re.I)),
    ("Bronchial asthma", re.compile(r"\basthma\b|\basthmatic\b|" + AR + r"(?:ال)?ربو\b|" + AR + r"حساسية (?:ال)?صدر", re.I)),
    ("Dyslipidaemia", re.compile(r"\bdyslipid(?:a)?emia\b|\bhyperlipid(?:a)?emia\b|high cholesterol|"
                                 + AR + r"(?:ال)?كوليسترول (?:عالي|مرتفع)|" + AR + r"ارتفاع (?:ال)?كوليسترول", re.I)),
    ("Hypothyroidism", re.compile(r"\bhypothyroid(?:ism)?\b|" + AR + r"خمول (?:في )?(?:ال)?غدة|" + AR + r"قصور (?:ال)?غدة", re.I)),
    ("Chronic kidney disease", re.compile(r"\bCKD\b|chronic kidney disease|chronic renal (?:failure|disease)|"
                                          + AR + r"(?:فشل|قصور) كلوي مزمن", re.I)),
)
# the diabetes types are specific forms of the general one: the general phrase is dropped when a type was said
SPECIFIC = {"Diabetes mellitus": ("Type 2 diabetes mellitus", "Type 1 diabetes mellitus")}
CONCEPT = {  # a model's own phrase already names the condition when it contains one of these
    "Type 2 diabetes mellitus": ("diabet",), "Type 1 diabetes mellitus": ("diabet",), "Diabetes mellitus": ("diabet",),
    "Hypertension": ("hypertens",), "Bronchial asthma": ("asthma",), "Dyslipidaemia": ("lipid", "cholesterol"),
    "Hypothyroidism": ("hypothyroid",), "Chronic kidney disease": ("kidney", "renal"),
}
NEGATION = re.compile(r"(?:\bno\b|\bnot\b|\bnon-?|\bdenies\b|\bdenied\b|\bwithout\b|\bnegative for\b|\bfree of\b|"
                      r"(?:^|\s)(?:ما|مش|مو|ليس|لا|بدون|ماعنده|ماعندها|مافيه|مافي|ينفي|تنفي|نفى)(?:\s|$))", re.I)
NEGATION_WORDS = 4  # how far back a negation reaches ("no known history of diabetes")
CLAUSE = re.compile(r"[.;,،؛\n]|\bو(?=\S)|\band\b|\bbut\b|\bلكن\b")  # a negation does not cross into the next clause


def _plain(transcript: str) -> str:
    return transcript.translate(ARABIC_DIGITS).replace("ـ", "")  # Arabic digits; "الـ BP" keeps its tatweel out


def vital_signs(transcript: str) -> list[Vital]:
    """The vital signs the dictation states, the first of each kind, numbers within a sane range only."""
    text = _plain(transcript)
    out: list[Vital] = []
    for name, rx, template, ranges in VITALS:
        for m in rx.finditer(text):
            values = tuple(float(v) for v in m.groups())
            if not all(lo <= v <= hi for v, (lo, hi) in zip(values, ranges, strict=True)):
                continue
            if name == "blood_pressure" and values[0] <= values[1]:
                continue
            out.append(Vital(name, template.format(*m.groups()), values))
            break
    return out


def with_vitals(section: str, transcript: str) -> str:
    """The examination section with the dictated vital signs it does not already state."""
    stated = numbers_in(section) if section != NOT_DOCUMENTED else set()
    missing = [v for v in vital_signs(transcript) if not set(v.numbers) <= stated]
    if not missing:
        return section
    sentence = "Vital signs: " + ", ".join(v.text for v in missing) + "."
    return sentence if section == NOT_DOCUMENTED else f"{section.rstrip()} {sentence}"


def _negated(text: str, start: int) -> bool:
    before = CLAUSE.split(text[:start])[-1]
    return bool(NEGATION.search(" ".join(before.split()[-NEGATION_WORDS:])))


def known_conditions(transcript: str, already: list[str] | tuple[str, ...] = ()) -> list[str]:
    """The chronic conditions the dictation says the patient has, as English phrases, leaving out what `already` (the
    model's diagnoses) names and anything negated."""
    text = _plain(transcript)
    found: list[str] = []
    for phrase, rx in CONDITIONS:
        if any(not _negated(text, m.start()) for m in rx.finditer(text)):
            found.append(phrase)
    found = [p for p in found if not any(s in found for s in SPECIFIC.get(p, ()))]
    named = " ".join(a.lower() for a in already)
    return [p for p in found if not any(word in named for word in CONCEPT[p])]
