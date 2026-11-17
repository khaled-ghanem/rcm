"""Vital signs and known conditions read from the dictation without a model (the 2026-10-27 review's findings)."""

import gzip
import json

import pytest

from rcm.dictation.engine import structure, suggest_codes
from rcm.dictation.facts import known_conditions, vital_signs, with_vitals
from rcm.dictation.form import NOT_DOCUMENTED, documentation_gaps, verify_form

REVIEW = ("مريض 58 سنة جا الطوارئ بألم في الصدر من ساعتين، وعنده history of hypertension و type 2 diabetes. "
          "الـ BP كان 160/95 والـ heart rate 108. سوينا ECG، التشخيص unstable angina.")


def texts(transcript):
    return [v.text for v in vital_signs(transcript)]


def test_vital_signs_in_arabic_english_and_arabic_digits():
    assert texts(REVIEW) == ["blood pressure 160/95 mmHg", "pulse 108 beats/min"]
    assert texts("الضغط ١٦٠/٩٥ والنبض ١٠٨ والحرارة ٣٧٫١ والـ SpO2 كان 91% على room air") == [
        "blood pressure 160/95 mmHg", "pulse 108 beats/min", "temperature 37.1 °C", "SpO2 91%"]
    assert texts("ضغط الدم 150 على 90 والحرارة 38.6 والـ respiratory rate 26") == [
        "blood pressure 150/90 mmHg", "temperature 38.6 °C", "respiratory rate 26 breaths/min"]
    assert texts("الضغط كان مرتفع جدا 170/100") == ["blood pressure 170/100 mmHg"]


@pytest.mark.parametrize("said", ["pulse oximetry done", "BP 80/120", "temperature 98", "ECG 12 lead", "النبض منتظم"])
def test_no_vital_sign_is_made_up(said):
    assert texts(said) == []  # no number, a diastolic above the systolic, Fahrenheit, a lead count, a description


def test_the_examination_gets_only_the_vitals_it_lacks():
    assert with_vitals(NOT_DOCUMENTED, REVIEW) == "Vital signs: blood pressure 160/95 mmHg, pulse 108 beats/min."
    assert with_vitals("BP 160/95, chest clear.", REVIEW) == "BP 160/95, chest clear. Vital signs: pulse 108 beats/min."
    assert with_vitals("BP 160/95, HR 108.", REVIEW) == "BP 160/95, HR 108."
    assert with_vitals(NOT_DOCUMENTED, "no numbers said") == NOT_DOCUMENTED


def test_vitals_are_never_flagged_and_end_the_false_examination_gap():
    form = {"chief_complaint": "Chest pain for 2 hours.", "history_of_present_illness": "Chest pain for 2 hours.",
            "physical_examination": with_vitals(NOT_DOCUMENTED, REVIEW), "investigations_and_labs": "ECG.",
            "treatment_plan": "Aspirin."}
    verified = verify_form(form, REVIEW)
    assert not [f for f in verified.flags if f.section == "physical_examination"]
    assert "examination" not in {g["key"] for g in documentation_gaps(verified.form, ["I20.0"])}


@pytest.mark.parametrize(("said", "expected"), [
    (REVIEW, ["Type 2 diabetes mellitus", "Hypertension"]),
    ("مريضة سكر تاني ومريضة ضغط", ["Type 2 diabetes mellitus", "Hypertension"]),
    ("عنده ارتفاع ضغط الدم ومريض ربو", ["Hypertension", "Bronchial asthma"]),
    ("known case of HTN, DM2 and hypothyroidism", ["Type 2 diabetes mellitus", "Hypertension", "Hypothyroidism"]),
    ("مريض عسكري عنده ضغط", ["Hypertension"]),  # "عسكري" (military) holds the letters of "سكري"
    ("ما عنده سكر ولا ضغط", []),
    ("no history of diabetes, known case of HTN", ["Hypertension"]),
    ("not diabetic", []), ("pre-diabetes", []), ("gestational diabetes at 28 weeks", []),
    ("الضغط مرتفع 160/95", []),  # a raised reading today is a vital sign, not the condition
])
def test_known_conditions(said, expected):
    assert known_conditions(said) == expected


def test_a_condition_the_model_named_is_not_offered_twice():
    assert known_conditions(REVIEW, ["Unstable angina", "Essential hypertension"]) == ["Type 2 diabetes mellitus"]


def test_conditions_are_coded_but_are_not_the_working_diagnosis(tmp_path):
    icd = tmp_path / "icd.json.gz"
    with gzip.open(icd, "wt", encoding="utf-8") as f:
        json.dump({"meta": {"origin": "test"}, "codes": [
            {"code": "I20.0", "description": "Unstable angina", "parent": "I20", "assignable": True},
            {"code": "I10", "description": "Essential (primary) hypertension", "parent": None, "assignable": True},
            {"code": "E11.9", "description": "Type 2 diabetes mellitus without complication", "parent": "E11",
             "assignable": True}]}, f)
    structured = structure(REVIEW, None)  # no model: the terms of the dictation, plus what the patterns read
    assert structured["conditions"] == ["Type 2 diabetes mellitus", "Hypertension"]
    assert not [t for t in structured["terms"] if "diabet" in t.lower() or "hypertens" in t.lower()]  # coded once
    codes = suggest_codes(structured, icd)
    by_phrase = {d["phrase"]: d for d in codes["diagnoses"]}
    assert by_phrase["Hypertension"]["source"] == "history" and by_phrase["Hypertension"]["suggestions"][0]["code"] == "I10"
    assert by_phrase["Type 2 diabetes mellitus"]["suggestions"][0]["code"] == "E11.9"
    assert all(not s["doctor_approved"] for d in codes["diagnoses"] for s in d["suggestions"])


def test_the_diagnosis_as_said_reaches_the_code_search_once(tmp_path):
    from rcm.dictation.engine import said_diagnoses

    assert said_diagnoses(REVIEW) == ["unstable angina"]
    assert said_diagnoses("الـ impression: acute otitis media، والتشخيص المبدئي هو GERD") == ["acute otitis media", "GERD"]
    assert said_diagnoses("صرفنا Amoxicillin 500mg") == []  # no marker, and a dose is a drug
    icd = tmp_path / "icd.json.gz"
    with gzip.open(icd, "wt", encoding="utf-8") as f:
        json.dump({"meta": {"origin": "test"}, "codes": [
            {"code": "H66.0", "description": "Acute suppurative otitis media", "parent": "H66", "assignable": True},
            {"code": "H66.9", "description": "Otitis media, unspecified", "parent": "H66", "assignable": True}]}, f)
    # the model wrote it its own way; the doctor's words find the same code, so it is listed once, in those words
    codes = suggest_codes({"diagnoses": ["Ear infection, possibly otitis media"], "said": ["acute otitis media"],
                           "conditions": [], "procedures": []}, icd)
    assert [(d["phrase"], d["suggestions"][0]["code"]) for d in codes["diagnoses"]] == [("acute otitis media", "H66.9")]
    assert [s["code"] for s in codes["diagnoses"][0]["specify"]] == ["H66.0"]
