import json
import struct
import wave

import pytest

from rcm.advice.llm import LlmError
from rcm.dictation.engine import STRUCTURE_SCHEMA, structure, suggest_codes
from rcm.dictation.form import NOT_DOCUMENTED, SECTIONS, documentation_gaps, numbers_in, verify_form
from rcm.dictation.synthetic import VARIANTS, samples

TRANSCRIPT = ("المريض عمره 54 سنة جانا الطوارئ بـ severe chest pain من ساعتين، الـ BP كان 160/95 والـ heart rate 108، "
              "سوينا له ECG، التشخيص unstable angina، أعطيناه Aspirin 300mg.")


class FakeClient:
    model = "fake-qwen"

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def generate_json(self, system, prompt, schema=None):
        self.calls.append((system, prompt, schema))
        if isinstance(self.answer, Exception):
            raise self.answer
        return json.dumps(self.answer)


def form(**sections):
    return {s: sections.get(s, NOT_DOCUMENTED) for s in SECTIONS}


def test_numbers_are_read_from_digits_and_arabic_words():
    assert {54.0, 2.0, 160.0, 95.0, 108.0, 300.0} <= numbers_in(TRANSCRIPT)  # "ساعتين" is 2
    assert numbers_in("٣٧٫١ درجة") == {37.1} and 3.0 in numbers_in("من ثلاثة أيام")  # Arabic digits and decimal point


def test_stock_sentences_are_removed_and_invented_numbers_flagged():
    verified = verify_form(form(
        chief_complaint="Severe chest pain for 2 hours.",
        physical_examination="BP 160/95, HR 108, SpO2 94%. Targeted clinical examination performed.",
        investigations_and_labs="Diagnostic workup ordered as clinically indicated.",
        treatment_plan="Aspirin 300 mg and Clopidogrel 75 mg."), TRANSCRIPT)
    assert verified.form["investigations_and_labs"] == NOT_DOCUMENTED  # nothing but a stock sentence: nothing said
    assert "Targeted clinical examination performed" not in verified.form["physical_examination"]
    kinds = {(f.section, f.kind, f.text) for f in verified.flags}
    assert ("physical_examination", "unsupported_number", "94") in kinds  # SpO2 was never said
    assert ("treatment_plan", "unsupported_dose", "75 mg") in kinds
    assert not any(f.text in ("2", "160", "108", "300") for f in verified.flags)  # all said (2 = "ساعتين")
    assert verified.needs_review == ["physical_examination", "investigations_and_labs", "treatment_plan"]


def test_non_english_text_is_flagged_for_the_doctor():
    verified = verify_form(form(chief_complaint="Chest pain for 两个小时"), TRANSCRIPT)
    assert [f.kind for f in verified.flags] == ["not_english"] and verified.form["chief_complaint"] != NOT_DOCUMENTED


def test_gaps_name_what_a_reviewer_needs_and_never_fill_it():
    gaps = documentation_gaps(form(chief_complaint="Chest pain.", investigations_and_labs="ECG."), [])
    assert [g["key"] for g in gaps] == ["complaint_duration", "examination", "investigation_reason", "diagnosis", "plan"]
    assert all(g["text_ar"] and g["text_en"] for g in gaps)
    full = form(chief_complaint="Chest pain for 2 hours.", history_of_present_illness="Since this morning.",
                physical_examination="BP 160/95.", investigations_and_labs="ECG.", treatment_plan="Aspirin 300 mg.")
    assert documentation_gaps(full, [{"code": "I20.0"}]) == []


def test_the_model_fills_the_schema_and_without_one_nothing_is_written():
    client = FakeClient({"clinical_form": form(chief_complaint="Severe chest pain for 2 hours."),
                         "diagnoses": ["Unstable angina", "Unstable angina", "ذبحة"], "procedures": ["Electrocardiogram"]})
    out = structure(TRANSCRIPT, client)
    assert out["structured_by"] == "fake-qwen" and out["diagnoses"] == ["Unstable angina"]  # deduplicated, English only
    assert client.calls[0][2] is STRUCTURE_SCHEMA
    assert out["clinical_form"]["physical_examination"] == "Vital signs: blood pressure 160/95 mmHg, pulse 108 beats/min."
    fallback = structure(TRANSCRIPT, FakeClient(LlmError("down")))
    # without a model only what plain patterns read for sure is written: the dictated vital signs
    assert fallback["structured_by"] == "none" and fallback["clinical_form"] == {
        **{s: NOT_DOCUMENTED for s in SECTIONS},
        "physical_examination": "Vital signs: blood pressure 160/95 mmHg, pulse 108 beats/min."}
    assert "unstable angina" in [t.lower() for t in fallback["terms"]]
    assert structure(TRANSCRIPT, None)["structured_by"] == "none"


def test_codes_are_suggested_from_both_catalogues(tmp_path):
    import gzip

    icd = tmp_path / "icd.json.gz"
    with gzip.open(icd, "wt", encoding="utf-8") as f:
        json.dump({"meta": {"origin": "test"}, "codes": [
            {"code": "I20.0", "description": "Unstable angina", "parent": "I20", "assignable": True},
            {"code": "I10", "description": "Essential (primary) hypertension", "parent": None, "assignable": True}]}, f)
    codes = suggest_codes({"diagnoses": ["Unstable angina"], "procedures": ["Electrocardiogram"]}, icd)
    first = codes["diagnoses"][0]["suggestions"][0]
    assert first["code"] == "I20.0" and first["doctor_approved"] is False and first["official_english_description"]
    assert codes["procedures"][0]["suggestions"][0]["code_type"] == "SBS"
    fallback = suggest_codes({"terms": ["unstable angina", "with"]}, icd)
    assert [d["phrase"] for d in fallback["diagnoses"]] == ["unstable angina"]  # only a full match becomes a code
    assert suggest_codes({"diagnoses": ["x"]}, tmp_path / "none.gz")["diagnoses"] == []  # no catalogue: no ICD guess


def test_synthetic_dictations_cover_every_scenario_and_variant():
    items = samples()
    assert len(items) == 54 and len({s["ref"] for s in items}) == 54
    assert {s["variant"] for s in items} == set(VARIANTS)
    no_exam = [s for s in items if s["variant"] == "no_exam"]
    assert all("physical_examination" in s["missing"] and "وفي الفحص" not in s["transcript"] for s in no_exam)
    assert all(f in s["transcript"] for s in items for f in s["facts"])
    assert samples() == items  # deterministic for a seed


def test_the_evaluation_rewards_faithful_forms_and_catches_invented_sections():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[3] / "ml" / "evaluate_dictation.py"
    spec = importlib.util.spec_from_file_location("evaluate_dictation", path)
    evaluate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(evaluate)
    sample = next(s for s in samples() if s["ref"] == "SYN-DICT-acs-no_exam")
    codes = {"diagnoses": [{"suggestions": [{"code": "I20.0"}, {"code": "I10"}]}], "procedures": []}
    faithful = {"form": form(chief_complaint="Chest pain.", investigations_and_labs="ECG and troponin.",
                             treatment_plan="Aspirin 300mg."),
                "flags": [], "codes": codes, "gaps": [{"key": "examination"}], "seconds": 1.0, "structured_by": "m"}
    row = evaluate.score(sample, faithful)
    assert row["missing_ok"] and row["documented_ok"] and row["icd_hit1"] and row["facts_kept"] == 1.0
    invented = {**faithful, "form": {**faithful["form"], "physical_examination": "Chest clear, BP normal."}}
    assert evaluate.score(sample, invented)["missing_ok"] is False  # an examination nobody dictated
    summary = evaluate.summary([row, evaluate.score(sample, invented)])
    assert summary["missing_ok"] == 0.5 and summary["samples"] == 2


def test_without_a_model_history_means_the_condition_and_drugs_are_not_diagnoses():
    from rcm.dictation.engine import fallback_terms

    terms = fallback_terms("عنده history of hypertension و known type 2 diabetes، أعطيناه Aspirin 300mg و ECG")
    assert terms == ["hypertension", "type 2 diabetes", "ECG"]



def test_recordings_decode_with_the_installed_audio_library(tmp_path):
    """faster-whisper decodes every upload through PyAV; a PyAV release that breaks it fails here, not on a doctor."""
    audio = pytest.importorskip("faster_whisper.audio")
    path = tmp_path / "silence.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(struct.pack("<h", 0) * 8000)
    samples = audio.decode_audio(str(path), sampling_rate=16000)
    assert len(samples) == 8000
