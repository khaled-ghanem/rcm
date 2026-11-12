"""The tooth by its FDI number and its surfaces: what names a tooth, what names none, and the surfaces a tooth has."""

import pytest

from rcm.codes import dental
from rcm.codes.sbs import catalog


@pytest.mark.parametrize("value", ["11", "18", "21", "36", "48", "51", "55", "65", "75", "85", "36.0", "#36", "Tooth 36"])
def test_fdi_numbers_name_a_tooth(value):
    assert dental.teeth(value) == ([value.replace("#", "").replace("Tooth ", "").replace(".0", "")], [])


@pytest.mark.parametrize("value", ["19", "29", "50", "99", "10", "49", "56", "66", "67", "86", "88", "3", "365", "UR6"])
def test_numbers_outside_the_two_dentitions_name_no_tooth(value):
    assert dental.teeth(value) == ([], [value])


def test_a_cell_may_list_several_teeth_and_an_arabic_label_is_not_a_tooth():
    assert dental.teeth("36, 37 / 19") == (["36", "37"], ["19"])
    assert dental.teeth("السن رقم 85") == (["85"], [])
    assert dental.teeth(None) == ([], []) and dental.teeth("") == ([], [])


def test_surfaces_are_read_as_faces_once_each():
    assert dental.surfaces("MOD") == (["M", "O", "D"], []) and dental.surfaces("m-o-d") == (["M", "O", "D"], [])
    assert dental.surfaces("BF") == (["B"], [])  # facial and buccal are the same face
    assert dental.surfaces("MP") == (["M", "L"], [])  # palatal is the lingual face of an upper tooth
    assert dental.surfaces("MX2") == (["M"], ["X", "2"])


def test_a_front_tooth_has_no_occlusal_surface_and_a_back_tooth_no_incisal_edge():
    assert [f.kind for f in dental.check("11", "MO")] == [dental.FRONT_OCCLUSAL]
    assert [f.kind for f in dental.check("53", "O")] == [dental.FRONT_OCCLUSAL]  # a primary canine
    assert [f.kind for f in dental.check("36", "MI")] == [dental.BACK_INCISAL]
    assert dental.check("11", "MI") == [] and dental.check("36", "MOD") == [] and dental.check("54", "DO") == []
    assert dental.check(None, None) == [] and dental.check("36", None) == []


def test_bad_charting_is_named_and_surfaces_are_not_judged_against_a_tooth_that_is_none():
    found = dental.check("19", "OX")
    assert [(f.kind, f.values) for f in found] == [(dental.BAD_TOOTH, {"value": "19"}), (dental.BAD_SURFACE, {"value": "X"})]


def test_additional_surfaces_cannot_exceed_the_surfaces_on_record_less_the_first():
    """The wording is the SBS V3 catalogue's own: one code for the first surface, one for each additional surface."""
    additional = catalog().get("97521-02-00")["description"]
    first = catalog().get("97521-01-00")["description"]
    assert "each additional surface" in additional.lower() and "one surface" in first.lower()
    over = dental.check("36", "MOD", additional, 3)
    assert [(f.kind, f.values) for f in over] == [
        (dental.EXTRA_SURFACES, {"tooth": "36", "billed": 3, "recorded": 3, "allowed": 2})]
    assert dental.check("36", "MOD", additional, 2) == []  # three surfaces: the first and two more
    assert [f.kind for f in dental.check("36", "O", additional, 1)] == [dental.EXTRA_SURFACES]  # one surface has no more
    assert dental.check("36", "MOD", first, 3) == []  # only the additional-surface code is counted
    assert dental.check("36, 37", "MOD", additional, 5) == []  # two teeth on one line: not judged
