import json
from importlib import resources

import pytest

from rcm.explain.nphies import known_codes, reason_name
from rcm.explain.templates import explain_line


def test_known_code_has_both_languages():
    assert reason_name("MN-1-1", "en")
    assert reason_name("MN-1-1", "ar")
    assert reason_name("MN-1-1", "en") != reason_name("MN-1-1", "ar")


def test_lookup_is_case_and_space_insensitive():
    assert reason_name(" mn-1-1 ", "en") == reason_name("MN-1-1", "en")


@pytest.mark.parametrize("code", [None, "", "XX-9-9", "MN"])
def test_unknown_or_empty_code_returns_none(code):
    assert reason_name(code, "en") is None


def test_unknown_language_falls_back_to_english():
    assert reason_name("MN-1-1", "fr") == reason_name("MN-1-1", "en")


def test_every_code_has_an_arabic_name_and_family_prefix():
    raw = json.loads(resources.files("rcm.explain").joinpath("data/nphies_reasons.json").read_text(encoding="utf-8"))
    assert set(raw) == set(known_codes())
    for code, names in raw.items():
        assert names["en"] and names["ar"], code
        assert code.split("-")[0] in {"AD", "BE", "CV", "SE", "MN"}, code


def test_explanation_uses_official_name_when_no_handwritten_sentence():
    code = next(c for c in sorted(known_codes()) if c.startswith("BE-"))
    for lang in ("en", "ar"):
        text = explain_line("yellow", 0.4, reason_family="BE", reason_code=code, lang=lang).bullets[0]
        assert code in text and reason_name(code, lang) in text


def test_handwritten_sentence_wins_and_family_is_last_resort():
    handwritten = explain_line("yellow", 0.4, reason_family="MN", reason_code="MN-1-1").bullets[0]
    assert "clinical" in handwritten
    family_only = explain_line("yellow", 0.4, reason_family="BE", reason_code="BE-9-9").bullets[0]
    assert "Billing" in family_only
