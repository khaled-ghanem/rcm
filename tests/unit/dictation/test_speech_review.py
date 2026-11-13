"""Speech in a mixed Arabic and English clinic: the prompt the recognizer is given, the words it was unsure of, and
the corrections made after it (certain ones only; a drug name is never changed)."""

import sys
import types

import pytest

from rcm.dictation import engine, review
from rcm.dictation.lexicon import (
    ABBREVIATIONS,
    MAX_PROMPT_WORDS,
    SPECIALTY_TERMS,
    department_key,
    speech_prompt,
)


class RecordingModel:
    """faster-whisper's model, recording what it was asked and giving words with their probabilities."""

    seen: dict = {}

    def __init__(self, path, device, compute_type):
        pass

    def transcribe(self, path, **options):
        RecordingModel.seen = options
        word = types.SimpleNamespace
        words = [word(word=" المريض", start=0.0, end=0.4, probability=0.98),
                 word(word=" chest", start=0.4, end=0.7, probability=0.03),
                 word(word=" pain", start=0.7, end=1.0, probability=0.41),
                 word(word=" 300mg", start=1.2, end=1.6, probability=0.92)]
        segment = types.SimpleNamespace(text=" المريض chest pain 300mg ", words=words)
        return iter([segment]), types.SimpleNamespace(language="ar", duration=1.64)


@pytest.fixture()
def whisper(monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=RecordingModel))
    monkeypatch.setattr(engine.Transcriber, "_shared", {})
    monkeypatch.setattr(engine.Transcriber, "_on_cpu", set())


def test_the_recognizer_gets_the_clinic_prompt_never_a_forced_language_and_returns_word_probabilities(whisper):
    prompt, hotwords = speech_prompt("CARDIOLOGY")
    out = engine.Transcriber("models/x", "cpu", "int8").transcribe("a.webm", prompt=prompt, hotwords=hotwords)
    seen = RecordingModel.seen
    assert seen["language"] is None and seen["initial_prompt"] == prompt and seen["hotwords"] == hotwords
    assert seen["condition_on_previous_text"] is False and seen["word_timestamps"] is True
    assert seen["vad_filter"] is True and "vad_parameters" not in seen  # faster-whisper's own silence settings
    assert out["text"] == "المريض chest pain 300mg" and out["language"] == "ar"
    assert out["words"][1] == {"text": "chest", "start": 0.4, "end": 0.7, "probability": 0.03}
    engine.Transcriber("models/x", "cpu", "int8").transcribe("b.webm", language="en")
    assert RecordingModel.seen["language"] == "en" and RecordingModel.seen["initial_prompt"] is None


def test_the_prompt_is_mixed_short_and_follows_the_department():
    prompt, hotwords = speech_prompt(None)
    assert any("؀" <= c <= "ۿ" for c in prompt) and any(c.isascii() and c.isalpha() for c in prompt)
    assert "BID" in hotwords and "HbA1c" in hotwords and "echocardiography" not in hotwords
    for department in [None, *SPECIALTY_TERMS]:
        p, h = speech_prompt(department)
        assert len(p.split()) + len(h.split()) <= MAX_PROMPT_WORDS, department
    assert "echocardiography" in speech_prompt("Cardiology Clinic")[1]
    assert department_key("قسم الأطفال") == "pediatric" and department_key("طب الأسنان") == "dental"
    assert department_key("Finance") is None and department_key(None) is None


def test_no_drug_name_is_in_the_vocabulary():
    """Without the SFDA list a drug list would come from memory and bend the transcript toward drugs nobody said."""
    vocabulary = {*ABBREVIATIONS, *(t for terms in SPECIALTY_TERMS.values() for t in terms)}
    for drug in ("Celecoxib", "Gabapentin", "Augmentin", "Omeprazole", "Paracetamol", "Metformin", "Aspirin"):
        assert drug not in vocabulary and drug.lower() not in speech_prompt(None)[0].lower()


def test_a_mixed_sentence_keeps_every_drug_and_dose_and_fixes_only_the_abbreviation():
    said = ("المريض بيعاني من severe lower back pain مع L4-L5 disc prolapse في الـ MRI، هنمشيه على Celecoxib 200mg bid "
            "و Gabapentin 300mg قبل النوم")
    text, corrections = review.normalize(said)
    assert text == said.replace(" bid ", " BID ")
    assert corrections == [{"kind": "abbreviation_case", "from": "bid", "to": "BID"}]
    assert review.normalize("Omeprazol 20 mg po od") == (
        "Omeprazol 20 mg PO OD", [{"kind": "abbreviation_case", "from": "po", "to": "PO"},
                                  {"kind": "abbreviation_case", "from": "od", "to": "OD"}])
    assert review.normalize("2 hr ago, mg and ML")[0] == "2 hr ago, mg and ML"  # "hr" is hours; units keep their case


def test_a_drug_said_in_arabic_letters_is_left_as_said_and_listed_for_the_doctor():
    assert review.normalize("أوجمنتين 1 جرام مرتين") == (
        "أوجمنتين 1 جرام مرتين", [{"kind": "drug_in_arabic_script", "from": "أوجمنتين"}])
    assert review.normalize("وفلاجيل 500 ملغ")[1] == [{"kind": "drug_in_arabic_script", "from": "وفلاجيل"}]
    for plain in ("الضغط 160/95 وأعطيناه 500 mg", "هنمشيه على 500 mg", "بجرعة 20 mg", "هنديله 500 mg",
                  "كتبتله 20 mg", "حبة 500 mg"):
        assert review.normalize(plain) == (plain, []), plain


@pytest.mark.parametrize(("said", "written", "kind"), [
    ("سن ستة عشر محتاج حشو", "سن 16 محتاج حشو", "tooth_number"),
    ("السن رقم ستاشر، وفيه ألم", "السن رقم 16، وفيه ألم", "tooth_number"),
    ("ضرس ستة وثلاثين فيه تسوس", "ضرس 36 فيه تسوس", "tooth_number"),
    ("ضرس خمسة وخمسين", "ضرس 55", "tooth_number"),
    ("الضرس السادس فوق يمين فيه تسوس", "الضرس السادس فوق يمين (16) فيه تسوس", "tooth_from_position"),
    ("الضرس السابع تحت شمال", "الضرس السابع تحت شمال (37)", "tooth_from_position"),
])
def test_a_tooth_said_in_words_becomes_its_fdi_number(said, written, kind):
    text, corrections = review.normalize(said)
    assert text == written and [c["kind"] for c in corrections] == [kind]


def test_a_number_that_names_no_tooth_stays_as_said_and_is_listed():
    for said in ("سن تسعة عشر فيه تسوس", "ضرس عشرين", "سن 19 مكسور"):
        text, corrections = review.normalize(said)
        assert text == said and [c["kind"] for c in corrections] == ["tooth_not_fdi"], said
    assert review.normalize("سن 36 و سن المريض كبير") == ("سن 36 و سن المريض كبير", [])
    assert review.normalize("الأسنان كويسة") == ("الأسنان كويسة", [])


def test_only_unsure_english_terms_numbers_and_doses_are_marked_and_neighbours_merge():
    words = [{"text": "على", "start": 0.0, "end": 0.2, "probability": 0.2},
             {"text": "chest", "start": 0.4, "end": 0.7, "probability": 0.03},
             {"text": "pain", "start": 0.7, "end": 1.0, "probability": 0.41},
             {"text": "و", "start": 1.0, "end": 1.1, "probability": 0.1},
             {"text": "300mg", "start": 1.2, "end": 1.6, "probability": 0.3},
             {"text": "BID", "start": 1.6, "end": 1.8, "probability": 0.95}]
    assert review.low_confidence(words) == [
        {"text": "chest pain", "start": 0.4, "end": 1.0, "probability": 0.03},
        {"text": "300mg", "start": 1.2, "end": 1.6, "probability": 0.3}]
    assert review.low_confidence(None) == [] and review.low_confidence([{"text": "chest", "probability": None}]) == []
