"""The clinical form a dictation becomes, and the checks that keep it faithful to what the doctor said.

The form has five English sections (what NPHIES reviewers read). A section the doctor did not dictate is exactly
`NOT_DOCUMENTED`: never a stock sentence. A model writing "examination performed" or "workup ordered as clinically
indicated" when nobody said so is false documentation sent to a payer, so `verify_form`:

* removes stock sentences (`BOILERPLATE`, the fillers fine-tuning data taught models to write) and marks the section;
* flags every number in a section (vital signs, doses, durations, ages) that the dictation does not contain, after
  reading Arabic digits and common Arabic number words ("ساعتين" is 2 hours);
* flags a dose (mg, mcg, ml, units...) that is not in the dictation, and text that is not English.

Flags never block: they are shown on the section for the doctor, who signs the form. `documentation_gaps` lists what a
reviewer would look for and the form does not say (duration of the complaint, examination findings, the reason for an
investigation), as tasks for the doctor in English and Arabic; the system never writes those facts itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SECTIONS = ("chief_complaint", "history_of_present_illness", "physical_examination", "investigations_and_labs",
            "treatment_plan")
NOT_DOCUMENTED = "Not documented"
SECTION_LABELS = {
    "chief_complaint": ("Chief complaint", "الشكوى الرئيسية"),
    "history_of_present_illness": ("History of present illness", "تاريخ المرض الحالي"),
    "physical_examination": ("Physical examination", "الفحص السريري"),
    "investigations_and_labs": ("Investigations and labs", "الفحوصات والتحاليل"),
    "treatment_plan": ("Treatment plan", "الخطة العلاجية"),
}
BOILERPLATE = [re.compile(p, re.IGNORECASE) for p in (
    r"documented per (?:the )?clinical encounter", r"ordered as clinically indicated", r"per clinical (?:assessment|protocol)",
    r"targeted clinical examination performed", r"diagnostic workup (?:documented|ordered)", r"assessment and management plan initiated",
    r"follow[- ]up and management per", r"clinical examination findings documented by", r"as dictated\.?$",
    r"clinical encounter regarding", r"meets? (?:chi|nphies) medical necessity", r"justif(?:y|ies|ication) for nphies",
)]
NON_LATIN = re.compile(r"[^\x00-\x7F\u00B0-\u00FF\u2013\u2014\u2018\u2019\u201C\u201D]")  # Arabic, Chinese... in an English form
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
DOSE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(mg|mcg|µg|g|ml|iu|units?|puffs?|drops?)\b", re.IGNORECASE)
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")  # and the Arabic decimal separator
# Arabic number words and dual forms a doctor says instead of digits (Gulf and Egyptian spellings)
ARABIC_NUMBERS = {
    "واحد": 1, "واحدة": 1, "اثنين": 2, "اتنين": 2, "ثنين": 2, "ثلاث": 3, "ثلاثة": 3, "تلاتة": 3, "تلات": 3, "أربع": 4,
    "اربع": 4, "أربعة": 4, "اربعة": 4, "خمس": 5, "خمسة": 5, "ست": 6, "ستة": 6, "سبع": 7, "سبعة": 7, "ثمان": 8, "ثمانية": 8,
    "تمانية": 8, "تسع": 9, "تسعة": 9, "عشر": 10, "عشرة": 10, "يومين": 2, "ساعتين": 2, "أسبوعين": 2, "اسبوعين": 2,
    "شهرين": 2, "سنتين": 2, "مرتين": 2, "حبتين": 2, "دقيقتين": 2, "نص": 0.5, "نصف": 0.5,
}
ENGLISH_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                   "ten": 10, "twice": 2, "once": 1, "half": 0.5, "single": 1, "double": 2}


@dataclass
class Flag:
    section: str
    kind: str  # boilerplate_removed | unsupported_number | unsupported_dose | not_english
    text: str

    def as_dict(self) -> dict:
        return {"section": self.section, "kind": self.kind, "text": self.text}


@dataclass
class Verified:
    form: dict[str, str]
    flags: list[Flag] = field(default_factory=list)

    @property
    def needs_review(self) -> list[str]:
        return sorted({f.section for f in self.flags}, key=SECTIONS.index)


def numbers_in(text: str) -> set[float]:
    """Every number a text states: digits (Arabic or Latin) and number words."""
    text = text.translate(ARABIC_DIGITS)
    out = {float(n.replace(",", ".")) for n in NUMBER.findall(text)}
    for word in re.findall(r"[\u0621-\u064A]+|[A-Za-z]+", text):  # letters only: the Arabic comma is in the same block
        bare = re.sub(r"^(?:ال|و|ب|ل)", "", word)
        for key in (word, bare, word.lower()):
            if key in ARABIC_NUMBERS:
                out.add(float(ARABIC_NUMBERS[key]))
            if key in ENGLISH_NUMBERS:
                out.add(float(ENGLISH_NUMBERS[key]))
    return out


def blank_form() -> dict[str, str]:
    return {s: NOT_DOCUMENTED for s in SECTIONS}


def clean_section(value: object) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text or text.lower().rstrip(".") in ("not documented", "n/a", "none", "not mentioned", "not stated", "null"):
        return NOT_DOCUMENTED
    return text


def verify_form(form: dict, transcript: str) -> Verified:
    """The form with stock sentences removed and every unsupported number or dose flagged."""
    said = numbers_in(transcript)
    said_text = transcript.lower()
    out: dict[str, str] = {}
    flags: list[Flag] = []
    for section in SECTIONS:
        text = clean_section(form.get(section))
        kept = []
        for sentence in re.split(r"(?<=[.;])\s+", text) if text != NOT_DOCUMENTED else []:
            if any(rx.search(sentence) for rx in BOILERPLATE):
                flags.append(Flag(section, "boilerplate_removed", sentence))
                continue
            kept.append(sentence)
        text = " ".join(kept).strip() or NOT_DOCUMENTED
        out[section] = text
        if text == NOT_DOCUMENTED:
            continue
        foreign = NON_LATIN.search(text)
        if foreign:  # NPHIES reads English: the doctor translates or rewrites it
            flags.append(Flag(section, "not_english", foreign.group(0)))
        for value in sorted(numbers_in(text) - said):
            if value not in (0.0,):  # "0" rarely matters ("no fever 0") and would flag ranges like 0-10
                flags.append(Flag(section, "unsupported_number", f"{value:g}"))
        for amount, unit in DOSE.findall(text):
            if float(amount) in said and unit.lower() in said_text:
                continue
            if float(amount) in said:  # the number was said, the unit may be implied ("Aspirin 300")
                continue
            flags.append(Flag(section, "unsupported_dose", f"{amount} {unit}"))
    return Verified(out, _unique(flags))


def _unique(flags: list[Flag]) -> list[Flag]:
    seen, out = set(), []
    for f in flags:
        key = (f.section, f.kind, f.text)
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


DURATION = re.compile(r"\b(\d+|one|two|three|four|five|six|seven|several|few)\s*(?:-\s*)?(minute|hour|day|week|month|year)s?\b"
                      r"|\bsince\b|\bfor (?:the )?(?:past|last)\b", re.IGNORECASE)
GAPS = {
    "complaint_duration": ("State how long the complaint has lasted (duration and onset).",
                           "اذكر مدة الشكوى وبدايتها."),
    "examination": ("Document the examination findings that support the diagnosis.",
                    "وثّق نتائج الفحص السريري التي تدعم التشخيص."),
    "investigation_reason": ("Say why each investigation is needed (the finding or question it answers).",
                             "اذكر سبب طلب كل فحص (العرض أو السؤال الذي يجيب عنه)."),
    "diagnosis": ("State the working diagnosis so it can be coded.", "اذكر التشخيص المبدئي ليمكن ترميزه."),
    "plan": ("Document the treatment plan (medicines with dose and frequency, or the procedure).",
             "وثّق الخطة العلاجية (الدواء بالجرعة وعدد المرات، أو الإجراء)."),
}


def documentation_gaps(form: dict[str, str], diagnoses: list) -> list[dict]:
    """What a medical-necessity reviewer will look for and the form does not say: tasks for the doctor."""
    gaps = []
    complaint = f"{form.get('chief_complaint', '')} {form.get('history_of_present_illness', '')}"
    if not DURATION.search(complaint):
        gaps.append("complaint_duration")
    if form.get("physical_examination") == NOT_DOCUMENTED:
        gaps.append("examination")
    investigations = form.get("investigations_and_labs", NOT_DOCUMENTED)
    if investigations != NOT_DOCUMENTED and form.get("history_of_present_illness") == NOT_DOCUMENTED:
        gaps.append("investigation_reason")
    if not diagnoses:
        gaps.append("diagnosis")
    if form.get("treatment_plan") == NOT_DOCUMENTED:
        gaps.append("plan")
    return [{"key": g, "text_en": GAPS[g][0], "text_ar": GAPS[g][1]} for g in gaps]
