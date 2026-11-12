import csv
import gzip
import json
from pathlib import Path

import pytest

from rcm.codes import search
from rcm.codes.icd import (
    BAD_FORMAT,
    NOT_ASSIGNABLE,
    UNKNOWN,
    VALID,
    IcdCatalog,
    IcdMatcher,
    icd_matcher,
    normalize,
)
from rcm.config.settings import Settings

CODES = [
    {"code": "E11", "description": "Type 2 diabetes mellitus", "parent": None, "assignable": False},
    {"code": "E11.0", "description": "Type 2 diabetes mellitus with hyperosmolarity", "parent": "E11", "assignable": True},
    {"code": "E11.9", "description": "Type 2 diabetes mellitus without complication", "parent": "E11", "assignable": True},
    {"code": "I10", "description": "Essential (primary) hypertension", "parent": None, "assignable": True},
    {"code": "I15.8", "description": "Other secondary hypertension", "parent": "I15", "assignable": True},
    {"code": "U82.3", "description": "Hypertension", "parent": "U82", "assignable": True},
    {"code": "R07.3", "description": "Other chest pain", "parent": "R07", "assignable": True},
    {"code": "R07.4", "description": "Chest pain, unspecified", "parent": "R07", "assignable": True},
    {"code": "N39.0", "description": "Urinary tract infection, site not specified", "parent": "N39", "assignable": True},
    {"code": "P39.3", "description": "Neonatal urinary tract infection", "parent": "P39", "assignable": True},
]
REAL = Path(Settings(_env_file=None).icd_catalog_path)


@pytest.fixture()
def catalogue(tmp_path):
    path = tmp_path / "icd.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump({"meta": {"origin": "test", "edition": "test"}, "codes": CODES}, f)
    return path


def test_codes_are_normalized_and_validated(catalogue):
    icd = IcdCatalog.load(catalogue)
    assert normalize("e119") == "E11.9" and normalize(" I10 ") == "I10" and normalize("11.9") is None
    assert icd.validate("E119")["status"] == VALID
    category = icd.validate("E11")
    assert category["status"] == NOT_ASSIGNABLE and [s["code"] for s in category["suggestions"]] == ["E11.0", "E11.9"]
    assert icd.validate("E11.7")["status"] == UNKNOWN and icd.validate("E11.7")["suggestions"]
    assert icd.validate("hello")["status"] == BAD_FORMAT


def test_the_matcher_prefers_the_unspecified_code_and_never_a_supplementary_one(catalogue):
    m = IcdMatcher(IcdCatalog.load(catalogue))
    assert m.search("T2DM", 1)[0].code == "E11.9"  # nothing more said: no complication
    assert m.search("HTN", 1)[0].code == "I10"  # never the U8x supplementary code, never "secondary"
    assert m.search("chest pain", 1)[0].code == "R07.4"  # "unspecified" before "other"
    assert m.search("UTI", 1)[0].code == "N39.0"  # not the neonatal one
    assert m.search("", 3) == [] and m.search("zzz", 3) == []


def test_suggestions_have_the_shape_doctors_approve(catalogue):
    out = search.suggest("T2DM", "icd10am", catalogue, k=2)
    first = out["suggestions"][0]
    assert set(first) >= {"code", "code_type", "official_english_description", "confidence", "score", "doctor_approved"}
    assert first["code_type"] == "ICD-10-AM" and first["doctor_approved"] is False
    assert out["catalog"]["origin"] == "test" and out["suggestions"][1]["confidence"] != "high"
    sbs = search.suggest("COMPLETE BLOOD COUNT", "sbs", catalogue, k=2)
    assert sbs["code_type"] == "SBS" and sbs["suggestions"][0]["official_english_description"]
    with pytest.raises(search.CatalogMissing):
        search.suggest("x", "icd10am", catalogue.parent / "missing.json.gz")


@pytest.mark.skipif(not REAL.is_file(), reason="the ICD-10-AM catalogue is built locally (ml/build_icd10am.py)")
def test_labelled_phrases_on_the_built_catalogue():
    m = icd_matcher(REAL)
    rows = list(csv.DictReader(open(Path(__file__).parents[2] / "data" / "icd_gold.csv", encoding="utf-8")))
    top1 = sum(m.search(r["phrase"], 1)[0].code == r["code"] for r in rows) / len(rows)
    top3 = sum(r["code"] in [c.code for c in m.search(r["phrase"], 3)] for r in rows) / len(rows)
    assert top1 >= 0.9 and top3 >= 0.95, (top1, top3)


def test_a_prolapsed_disc_is_a_disc_displacement_not_an_injury():
    codes = [
        {"code": "M51.2", "description": "Other specified intervertebral disc displacement", "parent": "M51", "assignable": True},
        {"code": "S33.0", "description": "Traumatic rupture of lumbar intervertebral disc", "parent": "S33", "assignable": True},
        {"code": "M46.36", "description": "Infection of intervertebral disc (pyogenic), lumbar region", "parent": "M46", "assignable": True},
    ]
    matcher = IcdMatcher(IcdCatalog(codes, {"origin": "test"}))
    for phrase in ("Lumbar disc prolapse", "herniated lumbar disc", "slipped disc"):
        assert matcher.search(phrase)[0].code == "M51.2", phrase
    assert matcher.search("traumatic rupture of lumbar disc")[0].code == "S33.0"  # an injury said as one stays one
