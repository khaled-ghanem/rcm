"""After the speech model: what it was unsure of, and the few corrections that are certain.

**Unsure words.** faster-whisper gives each word a probability. The ones that matter in a clinic note are the English
terms, the numbers and the doses; `low_confidence` returns those under `LOW_CONFIDENCE`, neighbours merged into one
span, so the page can mark them for the doctor. An unsure Arabic word ("و", "بس") is not worth a look.

**Corrections** (`normalize`), each listed with what it was, so the doctor sees every change:

* an abbreviation in another letter case: "bid" to "BID", "hba1c" to "HbA1c" (the closed list of
  `rcm.dictation.lexicon.ABBREVIATIONS`; units keep their own case, and "hr" is left alone: it is also "hour");
* a tooth said in Arabic words after "سن" or "ضرس": "سن ستة عشر" to "سن 16", kept only when the number is a tooth in
  FDI numbering (`rcm.codes.dental`); "سن تسعة عشر" stays as said and is listed as `tooth_not_fdi`;
* a tooth said by its place ("الضرس السادس فوق يمين") gets its FDI number after the words, "(16)", the patient's
  right and left as FDI counts them; the words stay, so nothing said is lost.

**Drug names are never changed.** No spelling fix, no brand to generic, no strength added: "Omeprazol" stays, and a
drug name written in Arabic letters before a dose ("أوجمنتين 1 جرام") is listed as `drug_in_arabic_script` for the
doctor to check. A drug list to suggest from needs the SFDA list, which is not in the repository.
"""

from __future__ import annotations

import re
from typing import Any

from rcm.codes import dental
from rcm.dictation.lexicon import ABBREVIATIONS

LOW_CONFIDENCE = 0.5
MATTERS = re.compile(r"[A-Za-z0-9٠-٩]")  # an English term, a number, a dose
UNITS = {"mg", "mcg", "g", "ml", "IU", "mmHg", "bpm"}
NOT_CASED = {"HR"}  # "hr" is also "hour" ("2 hr"): its case is left as said
CASED = {a.lower(): a for a in ABBREVIATIONS if a not in UNITS and a not in NOT_CASED}
LATIN_TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9\-]*(?![A-Za-z0-9])")

_FOLD = str.maketrans("أإآةى", "اااهي")
# a number said in words, as heard in Saudi and Egyptian clinics (folded: no hamza, taa marbuta as haa)
NUMBER_UNITS = {"واحد": 1, "واحده": 1, "احد": 1, "اثنين": 2, "اتنين": 2, "اثنان": 2, "اثنا": 2, "ثلاثه": 3, "ثلاث": 3,
                "تلاته": 3, "تلات": 3, "اربعه": 4, "اربع": 4, "خمسه": 5, "خمس": 5, "سته": 6, "ست": 6, "سبعه": 7,
                "سبع": 7, "ثمانيه": 8, "ثماني": 8, "ثمان": 8, "تمانيه": 8, "تمن": 8, "تسعه": 9, "تسع": 9}
TEENS = {"حداشر": 11, "احداشر": 11, "اتناشر": 12, "اطناشر": 12, "تلتاشر": 13, "تلطاشر": 13, "اربعتاشر": 14,
         "اربعطاشر": 14, "خمستاشر": 15, "خمسطاشر": 15, "ستاشر": 16, "سطاشر": 16, "سبعتاشر": 17, "سبعطاشر": 17,
         "تمنتاشر": 18, "طمنطاشر": 18, "تمانتاشر": 18, "تسعتاشر": 19, "تسعطاشر": 19}
TENS = {"عشرين": 20, "ثلاثين": 30, "تلاتين": 30, "اربعين": 40, "خمسين": 50, "ستين": 60, "سبعين": 70, "ثمانين": 80,
        "تمانين": 80}
TEN = {"عشر", "عشره"}
ORDINALS = {"الاول": 1, "الثاني": 2, "التاني": 2, "الثالث": 3, "التالت": 3, "الرابع": 4, "الخامس": 5, "السادس": 6,
            "السابع": 7, "الثامن": 8, "التامن": 8}
UPPER = {"فوق", "العلوي", "علوي", "الفوقاني", "فوقاني", "اللي فوق"}
LOWER = {"تحت", "السفلي", "سفلي", "التحتاني", "تحتاني"}
RIGHT = {"يمين", "اليمين", "الايمن", "ايمن"}
LEFT = {"شمال", "الشمال", "يسار", "اليسار", "الايسر", "ايسر"}
QUADRANT = {("upper", "right"): 1, ("upper", "left"): 2, ("lower", "left"): 3, ("lower", "right"): 4}
TOOTH_WORD = re.compile(r"(?<![ء-ي])(?:و|ف|ب)?(?:ال)?(?:سن|ضرس)(?:ه)?(?![ء-ي])")
AFTER_TOOTH = re.compile(r"\s+(?:رقم\s+)?")
WORD = re.compile(r"\S+")
INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
# a drug name in Arabic letters right before a dose: the word, a number, a unit (English or Arabic)
DOSE_AFTER_ARABIC = re.compile(r"(?<![ء-ي])([ء-ي]{3,})\s+[0-9٠-٩]+(?:[.,٫][0-9٠-٩]+)?\s*"
                               r"(?:mg|mcg|g|gm|ml|iu|ملغ|ملجم|مجم|جرام|غرام|جم|مل|وحده|وحدة)(?![A-Za-zء-ي])",
                               re.I)
# a verb before the dose, not a drug: the future "هن"/"حن" ("هنديله"), an object pronoun at the end ("اديناه",
# "كتبتله"), or a dose form ending in taa marbuta ("حبة", "كبسولة"), checked on the folded word
VERB_LIKE = re.compile(r"^(?:هن|حن)|(?:ه|ها|هم)$")
NOT_A_DRUG = {"على", "علي", "من", "الى", "إلى", "في", "مع", "جرعه", "جرعة", "بجرعه", "بجرعة", "تقريبا", "حوالي",
              "مقدار", "كميه", "كمية", "عيار", "بعيار", "ياخد", "ياخذ", "يأخذ", "اعطيناه", "أعطيناه", "اديناه"}


def fold(word: str) -> str:
    return word.translate(_FOLD)


def low_confidence(words: list[dict[str, Any]] | None, threshold: float = LOW_CONFIDENCE) -> list[dict[str, Any]]:
    """The unsure English terms, numbers and doses, adjacent ones merged: [{text, start, end, probability}]."""
    spans: list[dict[str, Any]] = []
    last = -2
    for i, w in enumerate(words or []):
        p, text = w.get("probability"), str(w.get("text") or "").strip()
        if p is None or p >= threshold or not MATTERS.search(text):
            continue
        if spans and i == last + 1:
            span = spans[-1]
            span.update(text=f"{span['text']} {text}", end=w.get("end"), probability=min(span["probability"], p))
        else:
            spans.append({"text": text, "start": w.get("start"), "end": w.get("end"), "probability": p})
        last = i
    return spans


def _number(tokens: list[str]) -> tuple[int, int] | None:
    """(value, tokens used) of a number said in Arabic words at the start of `tokens`, or None."""
    if not tokens:
        return None
    first = fold(tokens[0])
    second = fold(tokens[1]) if len(tokens) > 1 else ""
    if first in TEENS:
        return TEENS[first], 1
    if first in NUMBER_UNITS and second in TEN:
        return 10 + NUMBER_UNITS[first], 2
    if first in NUMBER_UNITS and second.startswith("و") and second[1:] in TENS:
        return TENS[second[1:]] + NUMBER_UNITS[first], 2
    if first in TENS:
        return TENS[first], 1
    if first in NUMBER_UNITS:
        return NUMBER_UNITS[first], 1
    return None


def _place(tokens: list[str]) -> tuple[int, int] | None:
    """(FDI tooth, tokens used) of a permanent tooth said by its place: an ordinal, then up or down and a side."""
    if not tokens or fold(tokens[0]) not in ORDINALS:
        return None
    position, vertical, side, used = ORDINALS[fold(tokens[0])], None, None, 1
    for token in tokens[1:4]:
        word = fold(token)
        if word in UPPER:
            vertical = "upper"
        elif word in LOWER:
            vertical = "lower"
        elif word in RIGHT:
            side = "right"
        elif word in LEFT:
            side = "left"
        else:
            break
        used += 1
    if vertical is None or side is None:
        return None
    return QUADRANT[(vertical, side)] * 10 + position, used


def _words_after(text: str) -> list[tuple[str, int, int]]:
    """The words right after a tooth word ("رقم" skipped), at most four, as (word, start, end) in `text`, a word's
    trailing punctuation left out; empty when no word follows at once."""
    lead = AFTER_TOOTH.match(text)
    if lead is None:
        return []
    words: list[tuple[str, int, int]] = []
    for m in WORD.finditer(text, lead.end()):
        if m.start() - (words[-1][2] if words else lead.end()) > 1 or len(words) == 4:
            break
        word = m.group(0).rstrip("،,.؛;:")
        words.append((word, m.start(), m.start() + len(word)))
    return words


def _teeth(text: str, corrections: list[dict[str, Any]]) -> str:
    out, cursor = [], 0
    for trigger in TOOTH_WORD.finditer(text):
        if trigger.start() < cursor:
            continue
        found = _words_after(text[trigger.end():])
        if not found:
            continue
        words = [w for w, _s, _e in found]
        base = trigger.end()
        digits = words[0].translate(INDIC)
        if digits.isdigit():  # already a number: only checked
            if not dental.teeth(digits)[0]:
                corrections.append({"kind": "tooth_not_fdi", "from": text[trigger.start():base + found[0][2]]})
            continue
        place = _place(words)
        if place is not None:
            tooth, used = place
            end = base + found[used - 1][2]
            said = text[trigger.start():end]
            out.append(text[cursor:end] + f" ({tooth})")
            cursor = end
            corrections.append({"kind": "tooth_from_position", "from": said, "to": f"{said} ({tooth})"})
            continue
        parsed = _number(words)
        if parsed is None:
            continue
        value, used = parsed
        start, end = base + found[0][1], base + found[used - 1][2]
        said = text[trigger.start():end]
        if not dental.teeth(str(value))[0]:
            corrections.append({"kind": "tooth_not_fdi", "from": said})
            continue
        out.append(text[cursor:start] + str(value))
        cursor = end
        corrections.append({"kind": "tooth_number", "from": said, "to": text[trigger.start():start] + str(value)})
    out.append(text[cursor:])
    return "".join(out)


def _cases(text: str, corrections: list[dict[str, Any]]) -> str:
    def fix(m: re.Match) -> str:
        word = m.group(0)
        canonical = CASED.get(word.lower())
        if canonical is None or canonical == word:
            return word
        corrections.append({"kind": "abbreviation_case", "from": word, "to": canonical})
        return canonical

    return LATIN_TOKEN.sub(fix, text)


def normalize(text: str) -> tuple[str, list[dict[str, Any]]]:
    """The recognizer's text with the certain corrections made, and every correction or doubt listed."""
    corrections: list[dict[str, Any]] = []
    out = _teeth(_cases(text or "", corrections), corrections)
    plain = {fold(w) for w in NOT_A_DRUG}
    for m in DOSE_AFTER_ARABIC.finditer(out):
        word = m.group(1)
        bare = fold(word[1:]) if word[0] in "وفب" and len(word) > 3 else fold(word)  # "وأعطيناه" is "أعطيناه"
        if fold(word) not in plain and bare not in plain and not VERB_LIKE.search(bare):
            corrections.append({"kind": "drug_in_arabic_script", "from": word})
    return out, corrections
