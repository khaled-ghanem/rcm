from datetime import date

from rcm.codes.sbs import (
    ACTIVE,
    BAD_FORMAT,
    NOT_ACTIVE,
    NOT_CHECKED,
    SbsCatalog,
    catalog,
    hyphenate,
    looks_like_sbs,
)
from rcm.codes.sbs_parse import parse_tabular

BOOK = """
                1           Procedures on nervous system
                20          Imaging services

                                     SBS TABULAR LIST - CHAPTER 1 (1 - 86)
                   19         Ventriculostomy

                  40012-00-00        Endoscopic third ventriculostomy
                                      Includes: Septum pellucidotomy

                  40000-00-00       Ventriculocisternostomy
                                    Torkildsen's procedure

                  39646-00-00      Removal of lesion involving anterior cranial fossa with radical clearance of paranasal sinus and
                  orbital fossa extensions
                                     Includes:

                                     - dural repair
                                     Excludes: that with:

                                     - intracranial decompression (40106-00-00 [9])

                                     SBS TABULAR LIST - CHAPTER 20 (1940 - 2016)
                   2015         Magnetic resonance imaging
90901-03-70   Magnetic resonance imaging of lumbar spine, without contrast medium ¢

Appendix A: SBS Code List
       SBS Code              Block
      40012-00-00            19
      40000-00-00            19
      39646-00-00            17
      90901-03-70            2015
      90901-03-60            2015
Appendix B: Billing Instructions
"""


def test_the_book_is_read_into_codes():
    codes, meta = parse_tabular(BOOK)
    by = {c.code: c for c in codes}
    assert meta["codes"] == 5 and set(by) == {"40012-00-00", "40000-00-00", "39646-00-00", "90901-03-70", "90901-03-60"}
    assert by["40012-00-00"].terms == ["Septum pellucidotomy"] and by["40012-00-00"].block_title == "Ventriculostomy"
    assert by["40000-00-00"].terms == ["Torkildsen's procedure"]  # a capitalised line under a code is a synonym
    assert by["39646-00-00"].description.endswith("paranasal sinus and orbital fossa extensions")  # wrapped line joined
    assert "dural repair" in by["39646-00-00"].terms
    assert not any("decompression" in t for t in by["39646-00-00"].terms)  # exclusions are not the code's terms
    mri = by["90901-03-70"]
    assert mri.chapter == 20 and mri.explanation and "¢" not in mri.description
    assert by["90901-03-60"].partial and by["90901-03-60"].description == ""  # listed, not described in the body
    assert meta["chapters"]["1"] == "Procedures on nervous system"


def test_validity_on_a_service_date():
    sbs = SbsCatalog([{"code": "90901-03-70", "description": "MRI lumbar", "chapter": 20, "block": 2015, "block_title": "MRI",
                       "terms": []},
                      {"code": "90901-03-60", "description": "MRI lumbar with contrast", "chapter": 20, "block": 2015,
                       "block_title": "MRI", "terms": []}], {})
    assert sbs.validate("909010370", date(2026, 3, 1))["status"] == ACTIVE
    retired = sbs.validate("90901-03-71", date(2026, 3, 1))
    assert retired["status"] == NOT_ACTIVE and [s["code"] for s in retired["suggestions"]][0] == "90901-03-70"
    assert sbs.validate("FMLAB-2019", date(2026, 3, 1))["status"] == BAD_FORMAT
    assert sbs.validate("90901-03-71", date(2025, 12, 31))["status"] == NOT_CHECKED  # V2 era: not guessed
    assert hyphenate("909010370") == "90901-03-70" and looks_like_sbs("90901-03-70") and not looks_like_sbs("P09METF")


def test_the_packaged_catalogue_is_the_official_count():
    sbs = catalog()
    assert len(sbs) == 9937 and sbs.meta["effective"] == "2026-01-01" and "Council of Health Insurance" in sbs.meta["attribution"]
    assert sbs.get("90901-03-70")["description"] == "Magnetic resonance imaging of lumbar spine, without contrast medium"
