import itertools
import re

from hypothesis import given, settings
from hypothesis import strategies as st

from rcm.explain import strings_en as S
from rcm.explain.templates import MAX_BULLETS, MAX_NEXT_STEPS, explain_line

FORBIDDEN = re.compile(r"\b[A-TV-Z]\d{2}(\.\d+)?\b|add diagnosis|use code", re.I)
FACTORS = [{"label": "Price compared with the usual price", "direction": "up"}] * 8


def all_text(e):
    return " ".join([e.headline, *e.bullets, *e.next_steps, *e.caveats, e.footer])


def test_every_combination_is_well_formed():
    for light, fam, conf, q in itertools.product(S.HEADLINES, [None, *S.FAMILY_SENTENCES], ["high", "low"], ["ok", "missing_fields"]):
        e = explain_line(light, 0.62, FACTORS, [{"message": "r", "family": "MN"}] * 3, fam, conf, q)
        assert e.headline and len(e.bullets) <= MAX_BULLETS and len(e.next_steps) <= MAX_NEXT_STEPS
        assert e.footer == S.FOOTER and not FORBIDDEN.search(all_text(e))


def test_percentage_rounded_and_deterministic():
    a = explain_line("yellow", 0.624, reason_family="MN")
    assert "62%" in " ".join(a.bullets) and a == explain_line("yellow", 0.624, reason_family="MN")


def test_caveat_rules():
    assert explain_line("yellow", 0.5, confidence="low").caveats
    assert explain_line("green", 0.1, clinical_quality="missing_fields").caveats
    assert not explain_line("grey", None, confidence="low").caveats
    assert not explain_line("green", 0.1).caveats


def test_green_has_no_probability_bullet_or_steps():
    e = explain_line("green", 0.05)
    assert e.bullets == [] and e.next_steps == []


def test_yellow_without_reason_gets_generic_step():
    assert explain_line("yellow", 0.5).next_steps == [S.GENERIC_NEXT_STEP]


@settings(max_examples=60, deadline=None)
@given(st.sampled_from(list(S.HEADLINES)), st.one_of(st.none(), st.floats(0, 1)), st.sampled_from([None, *S.FAMILY_SENTENCES]))
def test_property_never_forbidden(light, p, fam):
    assert not FORBIDDEN.search(all_text(explain_line(light, p, reason_family=fam)))


def test_strings_have_a_translation_for_every_family():
    assert set(S.FAMILY_SENTENCES) == set(S.NEXT_STEPS)
