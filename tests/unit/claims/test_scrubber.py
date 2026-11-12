import pytest

from rcm.claims.context import ItemContext
from rcm.claims.scrubber import HIGH, INFO, MEDIUM, scrub


def ctx(**over) -> ItemContext:
    base = dict(claim_ref="C1", seq=1, service_code="S1", amount=100.0, emergency=False, pa_category=None, pa_needed=None,
                pa_linked=False, pa_unlinked=False, pa_expired=False, pa_qty_short=False, price_known=False, price_ratio=None,
                price_changed=None, days_since_service=3, filing_window=30, filing_window_known=True, days_left_to_file=27,
                member_covered=None, excluded=None, not_covered_rate=None, duplicate_same_day=False,
                repeat_within_days=False, followup_within_window=False)
    return ItemContext(**(base | over))


def codes(c: ItemContext) -> list[tuple[str, str]]:
    return [(p.code, p.severity) for p in scrub([c])]


def test_clean_or_unknown_raises_nothing():
    """Unknown facts (no contract, no threshold, no coverage on file) are not problems."""
    assert scrub([ctx()]) == []


@pytest.mark.parametrize(("over", "expected"), [
    (dict(pa_unlinked=True, pa_available=["PA-9"]), ("BE-1-4", HIGH)),
    (dict(pa_expired=True), ("AD-2-6", HIGH)),
    (dict(pa_needed=True), ("BE-1-4", HIGH)),
    (dict(pa_linked=True, pa_qty_short=True), ("BE-1-5", MEDIUM)),
    (dict(price_known=True, price_ratio=1.2), ("BE-1-3", HIGH)),
    (dict(price_known=True, price_ratio=0.8), ("BE-1-3", INFO)),
    (dict(price_known=True, price_ratio=1.0, price_changed=True), ("BE-1-3", INFO)),
    (dict(days_left_to_file=-1), ("AD-2-5", HIGH)),
    (dict(days_left_to_file=3), ("AD-2-5", MEDIUM)),
    (dict(member_covered=False), ("CV-2-1", HIGH)),
    (dict(excluded=True), ("CV-1-4", HIGH)),
    (dict(duplicate_same_day=True), ("AD-2-4", HIGH)),
    (dict(followup_within_window=True), ("CV-1-9", MEDIUM)),
    (dict(required_docs=["treatment_plan"], required_docs_missing=1), ("SE-1-6", MEDIUM)),
    (dict(mn_rate=0.4), ("MN-1-1", MEDIUM)),
])
def test_each_check(over, expected):
    assert codes(ctx(**over)) == [expected]


def test_unlinked_approval_is_named():
    p = scrub([ctx(pa_unlinked=True, pa_available=["PA-77", "PA-78"])])[0]
    assert "PA-77, PA-78" in p.text and "PA-77" in p.text_ar


def test_linked_approval_or_justification_silences():
    assert scrub([ctx(pa_needed=True, pa_linked=True)]) == []
    assert scrub([ctx(mn_rate=0.4, justified_in_attachments=True)]) == []
    assert scrub([ctx(mn_rate=0.1)]) == []  # below the alert rate
    record = scrub([ctx(mn_rate=0.4, justified_in_record=True)])[0]
    assert record.code == "MN-1-1" and "attach" in record.text


def test_every_problem_has_both_languages():
    every = ctx(pa_unlinked=True, pa_qty_short=True, price_known=True, price_ratio=1.5, days_left_to_file=-2,
                member_covered=False, excluded=True, duplicate_same_day=True, followup_within_window=True,
                required_docs=["x"], required_docs_missing=1, mn_rate=0.5)
    problems = scrub([every])
    assert len(problems) == 10
    assert all(p.text and p.text_ar and p.text != p.text_ar for p in problems)


def test_the_fix_names_the_missing_documents_in_both_languages():
    p = scrub([ctx(required_docs=["lab_result", "treatment_plan"], required_docs_missing=1, missing_docs=["treatment_plan"])])[0]
    assert p.code == "SE-1-6" and p.text.endswith("requires: treatment plan.") and p.text_ar.endswith("العقد: خطة العلاج.")
    assert "laboratory" not in p.text and "التحاليل" not in p.text_ar  # attached already: not asked for again


def test_dental_charting_problems_are_coding_checks_in_both_languages():
    from rcm.claims.scrubber import CODING
    from rcm.codes import dental

    found = [{"kind": f.kind, **f.values} for f in (
        *dental.check("19", "OX"), *dental.check("11", "MO"), *dental.check("36", "I"),
        *dental.check("36", "MOD", "Adhesive restoration, each additional surface, direct", 3))]
    problems = scrub([ctx(dental=found)])
    assert [(p.code, p.severity) for p in problems] == [(CODING, MEDIUM)] * 5
    assert problems[0].text.startswith("19 is not an FDI tooth number") and "51 إلى 85" in problems[0].text_ar
    assert "3 additional surface(s)" in problems[4].text and "at most 2 more" in problems[4].text
    assert all(p.text and p.text_ar and "{" not in p.text + p.text_ar for p in problems)
    assert ctx(dental=found).as_row()["dental"].startswith("bad_tooth|bad_surface|")
