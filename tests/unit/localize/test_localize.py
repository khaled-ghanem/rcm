import json

import pandas as pd
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from rcm.batch.report import add_arabic_names, names_to_localize
from rcm.db.models import Base, NameTranslation
from rcm.db.session import make_engine
from rcm.localize.glossary import GLOSSARY_AR
from rcm.localize.translator import GoogleBatchTranslator, NameLocalizer


class FakeBackend:
    """Mimics deep_translator: the whole text in, the whole text out, one translated line per input line."""

    def __init__(self, drop_a_line_when_over=None, fail=False):
        self.calls, self.limit, self.fail = [], drop_a_line_when_over, fail

    def translate(self, text):
        self.calls.append(text)
        if self.fail:
            raise RuntimeError("blocked")
        lines = text.split("\n")
        if self.limit and len(lines) > self.limit:  # the service merged two lines: the count no longer matches
            lines = lines[:-1]
        return "\n".join(f"ع:{line}" for line in lines)


class FakeTranslator:
    def __init__(self):
        self.seen = []

    def translate_many(self, texts):
        self.seen.append(list(texts))
        return [f"ع:{t}" for t in texts]


@pytest.fixture()
def sessions(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'l.db'}")
    Base.metadata.create_all(engine)
    return sessionmaker(engine)


class TestGoogleBatchTranslator:
    def test_one_request_for_many_names(self):
        backend = FakeBackend()
        out = GoogleBatchTranslator(backend=backend).translate_many(["CBC", "TSH", "UREA"])
        assert out == ["ع:CBC", "ع:TSH", "ع:UREA"] and len(backend.calls) == 1

    def test_a_chunk_that_comes_back_with_the_wrong_line_count_is_split_until_it_matches(self):
        backend = FakeBackend(drop_a_line_when_over=2)
        out = GoogleBatchTranslator(backend=backend).translate_many(["A", "B", "C", "D", "E"])
        assert out == ["ع:A", "ع:B", "ع:C", "ع:D", "ع:E"]

    def test_empty_input_and_an_empty_answer(self):
        assert GoogleBatchTranslator(backend=FakeBackend()).translate_many([]) == []

        class Empty:
            def translate(self, text):
                return ""

        with pytest.raises(ValueError):
            GoogleBatchTranslator(backend=Empty()).translate_many(["A"])

    def test_a_very_long_list_is_not_sent_in_one_request(self):
        backend = FakeBackend()
        names = [f"SERVICE NUMBER {i:04d} WITH A LONG NAME" for i in range(300)]
        out = GoogleBatchTranslator(backend=backend).translate_many(names)
        assert len(out) == 300 and len(backend.calls) > 1 and all(len(c) <= 4000 for c in backend.calls)


class TestNameLocalizer:
    def test_glossary_wins_and_is_not_sent_to_the_translator(self, sessions):
        fake = FakeTranslator()
        out = NameLocalizer(sessions, fake).map(["BUPA", "Internal  Medicine", "INVESTIGATIONS"])
        assert out == {"BUPA": GLOSSARY_AR["BUPA"], "Internal  Medicine": "الباطنة", "INVESTIGATIONS": "الفحوصات"} and fake.seen == []

    def test_unknown_names_are_translated_once_and_remembered(self, sessions):
        fake = FakeTranslator()
        localizer = NameLocalizer(sessions, fake)
        assert localizer.map(["MRI BRAIN"]) == {"MRI BRAIN": "ع:MRI BRAIN"}
        assert localizer.map(["MRI BRAIN", "mri  brain"]) == {"MRI BRAIN": "ع:MRI BRAIN", "mri  brain": "ع:MRI BRAIN"}
        assert fake.seen == [["MRI BRAIN"]]  # the second call, and the other spelling, came from the database
        with sessions() as db:
            assert db.scalar(select(NameTranslation.origin)) == "machine"

    def test_a_failed_translation_leaves_the_name_out_and_does_not_poison_the_cache(self, sessions):
        class Boom:
            def translate_many(self, texts):
                raise ConnectionError("no route")

        assert NameLocalizer(sessions, Boom()).map(["MRI BRAIN"]) == {}
        assert NameLocalizer(sessions, FakeTranslator()).map(["MRI BRAIN"]) == {"MRI BRAIN": "ع:MRI BRAIN"}

    def test_no_translator_still_uses_glossary_and_memory(self, sessions):
        NameLocalizer(sessions, FakeTranslator()).map(["MRI BRAIN"])
        out = NameLocalizer(sessions, None).map(["MRI BRAIN", "TAWUNIYA", "NEW SERVICE"])
        assert out == {"MRI BRAIN": "ع:MRI BRAIN", "TAWUNIYA": "التعاونية"}

    def test_the_budget_stops_translating_but_keeps_what_was_done(self, sessions):
        ticks = iter([0.0, 0.0, 100.0, 100.0, 100.0])
        fake = FakeTranslator()
        names = [f"NAME {i}" for i in range(130)]  # three calls of 60
        out = NameLocalizer(sessions, fake, budget_seconds=10, clock=lambda: next(ticks)).map(names)
        assert len(fake.seen) == 1 and len(out) == 60

    def test_blank_non_latin_and_odd_inputs_are_ignored(self, sessions):
        fake = FakeTranslator()
        assert NameLocalizer(sessions, fake).map(["", "  ", "الباطنة", "123", None, 5]) == {}  # type: ignore[list-item]
        assert fake.seen == []  # "123" has no letters, so there is nothing to translate

    def test_a_manual_correction_beats_the_machine(self, sessions):
        with sessions() as db:
            db.add(NameTranslation(key="MRI BRAIN", source="MRI BRAIN", text="رنين الدماغ", origin="manual"))
            db.commit()
        fake = FakeTranslator()
        assert NameLocalizer(sessions, fake).map(["MRI BRAIN"]) == {"MRI BRAIN": "رنين الدماغ"} and fake.seen == []


def scored_frame():
    factors = json.dumps([
        {"feature": "payer", "label": "جهة الدفع", "detail": "BUPA", "direction": "up", "kind": "context"},
        {"feature": "request_amount", "label": "المبلغ", "detail": "100 ر.س", "direction": "up", "kind": "actionable"},
        {"feature": "icd_category", "label": "التشخيص", "detail": "E11", "direction": "up", "kind": "context"},
    ], ensure_ascii=False)
    return pd.DataFrame({
        "payer": ["BUPA", "TAWUNIYA"], "department": ["INTERNAL MEDICINE", "ENT"], "service_name": ["CBC", None],
        "service_category": ["Investigations", "Pharmacy"], "factors_ar": [factors, "[]"],
    })


def test_names_to_localize_collects_names_and_only_the_names_inside_factors():
    names = names_to_localize(scored_frame())
    assert {"BUPA", "TAWUNIYA", "INTERNAL MEDICINE", "ENT", "CBC", "Investigations", "Pharmacy"} <= names
    assert "E11" not in names and "100 ر.س" not in names  # a diagnosis code and an amount are not names


def test_add_arabic_names_adds_twins_and_translates_factor_names_but_not_codes():
    out = add_arabic_names(scored_frame(), {"BUPA": "بوبا", "INTERNAL MEDICINE": "الباطنة"})
    assert list(out["payer_ar"]) == ["بوبا", ""] and list(out["department_ar"]) == ["الباطنة", ""]
    details = [f["detail"] for f in json.loads(out["factors_ar"].iloc[0])]
    assert details == ["بوبا", "100 ر.س", "E11"]


def test_add_arabic_names_with_no_labels_changes_nothing_visible():
    out = add_arabic_names(scored_frame(), {})
    assert (out["payer_ar"] == "").all() and json.loads(out["factors_ar"].iloc[0])[0]["detail"] == "BUPA"


def test_department_spellings_of_hospital_exports_have_arabic_names():
    from rcm.localize.glossary import arabic_name, document_name

    assert arabic_name("OBSTETRICS & GYNE") == arabic_name("ob & gyne") == "النساء والولادة"
    assert arabic_name("UROLOGY CLINIC") == "المسالك البولية" and arabic_name("FAMILY MEDICINE DEPT") == "طب الأسرة"
    assert arabic_name("JEDDAH ER - NU") == "الطوارئ (جدة)"  # the branch's city stays, in Arabic
    assert arabic_name("JEDDAH ENDOCRAINOLOGY") == "الغدد الصماء (جدة)"  # spelled as it arrives
    assert arabic_name("SAUDI ARABIAN COOPERATIVE") == "العربية السعودية للتأمين التعاوني"
    assert arabic_name("RIYADH 2ND. FLOOR NS2") is None and arabic_name("CLINIC") is None and arabic_name("") is None
    assert document_name("lab_result") == "laboratory results" and document_name("lab_result", "ar") == "نتائج التحاليل"
    assert document_name("odd_paper", "ar") == "odd paper"  # unknown: the words, never an empty name
