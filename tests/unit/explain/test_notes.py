import pandas as pd
import pytest

from rcm.explain.notes import build_notes
from rcm.explain.strings_ar import DATA_NOTE_TEXT as AR
from rcm.explain.strings_en import DATA_NOTE_TEXT as EN
from rcm.models.reference import CHECK_COLUMNS, ReferenceProfile

REFERENCE = ReferenceProfile(known={"payer": ["BUPA"], "department": ["CARDIOLOGY"], "service": ["CREATININE SERUM"]})
LINE = pd.Series({"payer": "BUPAA", "department": "CARDIOLOGY", "service_key": "CREATININE SERRUM"})


def flags(**on):
    return pd.Series({c: on.get(c, False) for c in CHECK_COLUMNS})


def test_arabic_and_english_cover_the_same_codes():
    assert set(AR) == set(EN)
    for code in EN:
        assert ("{value}" in EN[code]) == ("{value}" in AR[code])


def test_unseen_names_come_with_suggestions_but_nothing_is_changed():
    notes = build_notes(LINE, flags(novel_payer=True, novel_service=True), REFERENCE)
    assert [n.code for n in notes] == ["unseen_payer", "unseen_service"]
    assert notes[0].suggestions == ["BUPA"] and "BUPA" in notes[0].message and "BUPAA" in notes[0].message
    assert notes[1].suggestions == ["CREATININE SERUM"] and notes[1].value == "CREATININE SERRUM"


def test_no_suggestion_text_when_nothing_is_close():
    notes = build_notes(pd.Series({"payer": "ZZZZ", "department": "x", "service_key": "y"}), flags(novel_payer=True), REFERENCE)
    assert notes[0].suggestions == [] and "?" not in notes[0].message


def test_outlier_notes_and_order():
    notes = build_notes(LINE, flags(novel_payer=True, implausible_qty=True, implausible_amount=True), REFERENCE)
    assert [n.code for n in notes] == ["unseen_payer", "implausible_qty", "implausible_amount"]


def test_clean_line_has_no_notes():
    assert build_notes(LINE, flags(), REFERENCE) == []


@pytest.mark.parametrize("lang,marker", [("ar", "هل تقصد"), ("en", "Did you mean")])
def test_language(lang, marker):
    assert marker in build_notes(LINE, flags(novel_payer=True), REFERENCE, lang)[0].message
