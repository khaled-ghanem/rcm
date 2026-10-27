import itertools
import re

from hypothesis import given, settings
from hypothesis import strategies as st

from rcm.explain import strings_en as S
from rcm.explain.lang import strings
from rcm.explain.templates import MAX_BULLETS, MAX_NEXT_STEPS, explain_line

FORBIDDEN = re.compile(r"\b[A-TV-Z]\d{2}(\.\d+)?\b|add diagnosis|use code", re.I)
FACTORS = [{"label": "Price compared with the usual price", "detail": "x2.3", "direction": "up"}] * 8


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


def test_arabic_and_english_modules_define_the_same_names():
    from rcm.explain import strings_ar, strings_en

    public = lambda m: {n for n in dir(m) if n.isupper()}  # noqa: E731
    assert public(strings_ar) == public(strings_en)
    for name in public(strings_en):
        en, ar = getattr(strings_en, name), getattr(strings_ar, name)
        if isinstance(en, dict):
            assert set(en) == set(ar), name


def test_arabic_explanation_is_arabic_and_has_no_untranslated_template():
    e = explain_line("yellow", 0.62, FACTORS[:1], reason_family="MN", confidence="low", lang="ar")
    text = all_text(e)
    assert "قد تعترض" in e.headline and "62%" in text
    assert "{" not in text and "}" not in text


def test_unknown_language_falls_back_to_english():
    assert explain_line("green", 0.1, lang="fr").headline == S.HEADLINES["green"]


def test_detail_is_shown_in_factor_bullet():
    e = explain_line("yellow", 0.5, FACTORS[:1])
    assert any("x2.3" in b for b in e.bullets)


def test_category_advice_when_no_other_step():
    assert explain_line("yellow", 0.5, service_category="Pharmacy").next_steps == [S.CATEGORY_NEXT_STEPS["pharmacy"]]
    assert explain_line("yellow", 0.5, service_category="UNKNOWN CAT").next_steps == [S.GENERIC_NEXT_STEP]
    assert explain_line("yellow", 0.5, reason_family="CV", service_category="Pharmacy").next_steps == [S.NEXT_STEPS["CV"]]


def test_category_advice_never_mentions_codes():
    for table in (S.CATEGORY_NEXT_STEPS,):
        for text in table.values():
            assert not FORBIDDEN.search(text)


def test_flagged_lines_remind_about_history_dependent_rejections_in_both_languages():
    for lang in ("en", "ar"):
        assert strings(lang).HISTORY_CAVEAT in explain_line("yellow", 0.6, lang=lang).caveats
        assert strings(lang).HISTORY_CAVEAT not in explain_line("green", 0.05, lang=lang).caveats


def test_not_assessed_line_has_no_probability_or_factors():
    from rcm.explain.templates import explain_line

    grey = explain_line("grey", None, assessment="not_assessed")
    assert grey.headline.startswith("Not assessed") and grey.next_steps and not any("%" in b for b in grey.bullets)
    flagged = explain_line(
        "yellow", 0.7, [{"label": "x", "direction": "up"}], [{"message": "Rule text", "family": "AD"}], "MN",
        assessment="not_assessed", borderline=True,
    )
    assert flagged.bullets[0] == "Rule text" and not any("%" in b for b in flagged.bullets)
    assert not any("close to the review threshold" in b for b in flagged.bullets)
    assert flagged.headline == "This line may be questioned by the payer."


def test_borderline_line_says_so_with_the_probability_and_the_factors():
    from rcm.explain.templates import explain_line

    for light in ("green", "yellow"):
        out = explain_line(light, 0.37, [{"label": "Price per unit", "direction": "up"}], borderline=True)
        assert out.headline.startswith("Borderline") and any("37%" in b for b in out.bullets)
        assert any("close to the review threshold" in b for b in out.bullets) and out.next_steps


def test_borderline_headline_and_bullets_in_arabic():
    from rcm.explain.templates import explain_line

    out = explain_line("green", 0.37, borderline=True, lang="ar")
    assert out.headline.startswith("حالة حدّية") and any("37" in b for b in out.bullets)


def test_a_known_subcode_gets_its_own_sentence_and_an_unknown_one_falls_back_to_the_family():
    specific = explain_line("yellow", 0.6, reason_family="MN", reason_code="MN-1-2")
    assert any("palliative" in b for b in specific.bullets)
    fallback = explain_line("yellow", 0.6, reason_family="MN", reason_code="MN-9-9")
    assert S.FAMILY_SENTENCES["MN"] in fallback.bullets
    arabic = explain_line("yellow", 0.6, reason_family="AD", reason_code="AD-2-4", lang="ar")
    assert any("مكررًا" in b for b in arabic.bullets)


def test_every_known_subcode_sentence_exists_in_both_languages():
    from rcm.explain import strings_ar

    assert set(S.CODE_SENTENCES) == set(strings_ar.CODE_SENTENCES)


def test_internal_account_explanation_in_both_languages():
    for lang in ("en", "ar"):
        S = strings(lang)
        green = explain_line("green", None, assessment="not_assessed", internal=True, internal_approval_rate=0.93, lang=lang)
        assert green.headline == S.INTERNAL_HEADLINE and S.INTERNAL_BULLET in green.bullets
        assert S.INTERNAL_RATE_BULLET.format(pct=93) in green.bullets
        assert not green.caveats and S.NOT_ASSESSED_BULLET not in green.bullets
        low = explain_line("yellow", None, assessment="not_assessed", internal=True, internal_approval_rate=0.8, lang=lang)
        assert S.INTERNAL_LOW_STEP in low.next_steps
        unknown = explain_line("green", None, assessment="not_assessed", internal=True, internal_approval_rate=float("nan"), lang=lang)
        assert len(unknown.bullets) == 1


def test_arabic_factor_bullets_read_right_for_masculine_and_feminine_labels():
    """A verb after the label cannot agree with both "القسم" and "شركة التأمين"; the direction is a noun phrase."""
    for label in ("القسم", "شركة التأمين"):
        e = explain_line("yellow", 0.5, [{"label": label, "direction": "up", "detail": None}], lang="ar")
        assert f"{label}: عامل يرفع احتمال الرفض." in e.bullets
    assert not any(" ترفع احتمال" in v for v in strings("ar").DIRECTION_TEXT.values())


def test_the_borderline_note_never_suggests_changing_the_amount():
    for lang in ("en", "ar"):
        e = explain_line("yellow", 0.52, borderline=True, lang=lang)
        text = " ".join(e.bullets)
        assert strings(lang).BORDERLINE_BULLET in e.bullets
        assert "amount" not in text and "المبلغ" not in text
