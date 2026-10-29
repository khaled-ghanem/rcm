import csv
import json
from pathlib import Path

import pytest

from rcm.codes.matcher import default_matcher, rerank, tokens

DATA = Path(__file__).parents[2] / "data"
# floors well under the measured numbers (docs/reports/sbs_mapping.md), so a regression fails and noise does not
FLOORS = {"gold": (0.95, 0.97), "holdout": (0.88, 0.94), "test": (0.70, 0.92), "final": (0.62, 0.85)}


def rows(name):
    with open(DATA / f"sbs_{name}.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.mark.parametrize("name", list(FLOORS))
def test_labelled_names_stay_above_their_floor(name):
    matcher = default_matcher()
    top1 = top5 = 0
    data = rows(name)
    for r in data:
        gold = set(r["codes"].split(";"))
        codes = [c.code for c in matcher.search(r["name"], r["category"], k=5)]
        top1 += bool(codes) and codes[0] in gold
        top5 += bool(gold & set(codes))
    assert top1 / len(data) >= FLOORS[name][0] and top5 / len(data) >= FLOORS[name][1], (name, top1, top5, len(data))


def test_high_confidence_is_almost_always_right():
    matcher = default_matcher()
    right = total = 0
    for name in FLOORS:
        for r in rows(name):
            cands = matcher.search(r["name"], r["category"], k=5)
            if matcher.confidence(cands) == "high":
                total += 1
                right += cands[0].code in set(r["codes"].split(";"))
    assert total >= 15 and right / total >= 0.9


def test_normalisation():
    assert tokens("E.C.G.") == ["electrocardiograph"]
    assert tokens("MRI LUMBER SPINE W/O CONTRAST", query=True)[:4] == ["magnetic", "resonance", "imaging", "lumbar"]
    assert "hepatitisc" in tokens("HCV AB", query=True)  # the letter that names the virus is kept
    assert tokens("Haemoglobin") == tokens("HEMOGLOBIN")  # British and American spelling meet
    assert tokens("Vitamin K") == ["vitamin", "vitamink"]  # "K" means potassium only in a hospital's name
    assert tokens("PSYCHIATRIC", query=True) == tokens("psychiatrist")


def test_drugs_are_not_sbs_and_without_means_without():
    matcher = default_matcher()
    assert matcher.search("PANADOL 500MG TAB", "PHARMACY") == []
    assert matcher.search("CT. BRAIN WITHOUT CONTRAST", "INVESTIGATIONS")[0].code == "56001-00-00"
    assert matcher.search("CT BRAIN WITH CONTRAST", "INVESTIGATIONS")[0].code == "56007-00-00"


class FakeLlm:
    model = "fake"

    def __init__(self, answer):
        self.answer = answer

    def generate_json(self, system, prompt, schema=None):
        if isinstance(self.answer, Exception):
            raise self.answer
        return json.dumps(self.answer)


def test_rerank_only_chooses_among_the_candidates():
    cands = default_matcher().search("US PELVIS", "INVESTIGATIONS", k=5)
    inside = cands[1].code
    assert rerank("US PELVIS", cands, FakeLlm({"codes": [inside, "99999-99-99"], "confidence": 0.9})) == ([inside], 0.9)
    assert rerank("US PELVIS", cands, FakeLlm({"codes": ["99999-99-99"], "confidence": 0.99})) is None  # invented code
    assert rerank("US PELVIS", cands, FakeLlm(RuntimeError("down"))) is None
    assert rerank("US PELVIS", [], FakeLlm({"codes": [], "confidence": 1})) is None


def test_an_ecg_lead_is_an_electrode_not_the_metal():
    """From the dictation review: "12-lead ECG" was matched to the blood lead measurement."""
    m = default_matcher()
    for name in ("12-lead ECG", "ECG 12 lead", "12 LEADS E.C.G.", "EKG 12-lead", "12 lead"):
        assert m.search(name)[0].code == "11700-00-00", name
    assert m.search("blood lead level")[0].code == "73050-22-40"  # the metal, when no ECG is in the name
    assert "electrocardiograph" not in tokens("dual chamber pacemaker 2 leads", query=True)


def test_a_code_reached_only_through_what_it_includes_is_never_high():
    """"Resting ECG" is listed under the cardiovascular stress test; a resting ECG alone is not that test."""
    m = default_matcher()
    cands = m.search("ECG, 12 LEAD, RESTING")
    assert cands[0].by_inclusion_only and m.confidence(cands) != "high"
    stress = m.search("treadmill stress test")
    assert not stress[0].by_inclusion_only and m.confidence(stress) == "high"
