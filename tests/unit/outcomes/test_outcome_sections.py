import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from rcm.advice.llm import LlmError
from rcm.outcomes.appeal import AppealService, letter_evidence, template_letter
from rcm.outcomes.ingest import OUTCOME_COLUMNS, amount_denied
from rcm.outcomes.intelligence import backtest, build_intelligence, wilson
from rcm.outcomes.recovery import age_in_days, build_cases, filter_cases, late_approval_evidence, sort_cases
from rcm.outcomes.store import dedupe_lines
from rcm.outcomes.words import WORDS


def lines(n, payer="A", denied=0, group="documentation", amount=100.0, month="2026-01", start=0, **extra):
    rows = []
    for i in range(n):
        d = i < denied
        rows.append({
            "batch_id": "b1", "row": start + i + 2, "request_id": str(start + i), "request_key": f"{start + i}|k", "service_date": f"{month}-10",
            "month": month, "decision_date": f"{month}-12", "payer": payer, "department": "D", "service_category": "LAB",
            "service_code": "S1", "service_name": "CBC", "quantity": 1.0, "amount": amount, "approved_amount": 0.0 if d else amount,
            "outcome": "rejected" if d else "approved_full", "denied": d, "amount_denied": amount if d else 0.0,
            "reason_group": group if d else "not_cut", "reason_text": "SE-1-2 missing" if d else None,
            "chi_codes": "SE-1-2" if d else None, "payer_remark": None, "stale_denial": False, "stale_text": False, "stale_group": "",
            "auditor_light": "red" if d and i % 2 == 0 else "green", "auditor_p_cut": 0.5, "auditor_assessed": True,
            "payer_ar": "", "service_name_ar": "", "reason_text_ar": "", **extra,
        })
    return pd.DataFrame(rows)


def test_outcome_columns_hold_no_patient_field():
    assert not {"age", "icd_text", "chief_complains", "member_key", "patient_id"} & set(OUTCOME_COLUMNS)


def test_amount_denied_counts_rejections_and_partial_shortfalls_but_never_a_copay():
    out = pd.Series(["rejected", "approved_partial", "approved_full", "unknown", "approved_partial"])
    amount = pd.Series([100.0, 100.0, 100.0, 100.0, 100.0])
    approved = pd.Series([0.0, 40.0, 80.0, np.nan, np.nan])
    assert amount_denied(out, amount, approved).tolist() == [100.0, 60.0, 0.0, 0.0, 0.0]


def test_wilson_interval_brackets_the_rate_and_shrinks_with_data():
    low, high = wilson(10, 100)
    assert low < 0.1 < high and wilson(100, 1000)[1] - wilson(100, 1000)[0] < high - low
    assert wilson(0, 0) == (0.0, 0.0)
    assert wilson(0, 50)[0] == 0.0 and wilson(50, 50)[1] == 1.0


def test_a_segment_must_be_big_and_clearly_above_average_to_be_ranked():
    frame = pd.concat([
        lines(400, "BIG", denied=120, start=0), lines(400, "OK", denied=20, start=1000),
        lines(8, "TINY", denied=8, start=2000),            # 100% denied but only 8 lines
        lines(60, "NOISE", denied=12, start=3000),         # 20% vs ~19% average: not clearly above
    ], ignore_index=True)
    result = build_intelligence(frame, min_lines=30)
    named = [r["value"] for r in result["hotspots"] if r["dim"] == "payer"]
    assert named == ["BIG"]
    assert result["hidden_segments"] >= 1
    top = result["hotspots"][0]
    assert top["what_if"] == pytest.approx(top["amount_denied"] - result["kpis"]["amount_rate"] * top["amount"])
    assert top["owner"] == "clinical_documentation" and top["fixability"] == "high"


def test_unknown_outcomes_are_not_part_of_any_rate():
    frame = pd.concat([lines(100, denied=10), lines(100, start=500).assign(outcome="unknown", denied=False)], ignore_index=True)
    assert build_intelligence(frame)["kpis"]["lines"] == 100


def test_trend_marks_the_cut_off_edge_month_and_filters_apply():
    frame = pd.concat([lines(200, denied=20, month="2026-01"), lines(200, denied=40, month="2026-02", start=1000),
                       lines(10, denied=1, month="2026-03", start=2000)], ignore_index=True)
    trend = build_intelligence(frame)["trend"]
    assert [t["partial_month"] for t in trend] == [False, False, True]
    assert trend[1]["rate"] == pytest.approx(0.2)
    assert build_intelligence(frame, from_month="2026-02", to_month="2026-02")["kpis"]["lines"] == 200


def test_backtest_reports_how_much_of_the_loss_the_auditor_would_have_flagged():
    result = backtest(lines(100, denied=40))
    assert result["denied_lines"] == 40 and result["caught_lines"] == 20 and result["caught_share"] == 0.5
    assert result["false_alarm_share"] == 0.0


def test_empty_input_is_reported_as_empty():
    assert build_intelligence(pd.DataFrame()) == {"empty": True}


def test_same_line_in_two_files_counts_once_from_the_newest():
    first, second = lines(3), lines(3).assign(batch_id="b2", outcome="approved_full", denied=False)
    kept = dedupe_lines(pd.concat([first, second], ignore_index=True))
    assert len(kept) == 3 and set(kept["batch_id"]) == {"b2"}
    unkeyed = pd.concat([lines(2).assign(request_key=""), lines(2).assign(request_key="", batch_id="b2")], ignore_index=True)
    assert len(dedupe_lines(unkeyed)) == 4


def test_cases_are_one_per_request_and_reason():
    frame = pd.concat([lines(3, denied=3, group="documentation"), lines(2, denied=2, group="medical_necessity", start=10)], ignore_index=True)
    frame["request_id"] = ["1", "1", "2", "9", "9"]
    frame["chi_codes"] = ["SE-1-2", "SE-1-2", "SE-1-3", "MN-1-1", "MN-1-1"]
    cases = build_cases(frame, as_of=date(2026, 1, 22))
    assert sorted(cases["case_id"]) == ["1|SE-1-2", "2|SE-1-3", "9|MN-1-1"]
    one = cases[cases["case_id"].eq("1|SE-1-2")].iloc[0]
    assert one["lines"] == 2 and one["amount_denied"] == 200.0 and one["age_days"] == 10 and one["checklist"]


def test_cases_without_codes_use_the_reason_group_and_requests_without_ids_stay_apart():
    frame = lines(2, denied=2, group="free_text_only").assign(request_id="", chi_codes=None)
    cases = build_cases(frame)
    assert len(cases) == 2 and set(cases["reason_code"]) == {""} and all(c.endswith("|free_text_only") for c in cases["case_id"])
    assert (cases["request_id"] == "").all()


def test_nothing_denied_gives_no_cases_and_age_handles_bad_dates():
    assert build_cases(lines(5)).empty
    assert age_in_days("", "", date(2026, 1, 1)) is None and age_in_days("garbage", "2026-01-01", date(2026, 1, 11)) == 10
    assert age_in_days("2026-02-01", None, date(2026, 1, 1)) == 0


def test_filter_and_sort_cases():
    frame = pd.concat([lines(2, "A", denied=2), lines(2, "B", denied=2, amount=500.0, start=10)], ignore_index=True)
    cases = build_cases(frame)
    assert set(filter_cases(cases, payer="B")["payer"]) == {"B"}
    assert len(filter_cases(cases, q="SE-1-2")) == 4 and filter_cases(cases, q="zzz").empty
    assert sort_cases(cases, "amount", "desc")["amount_denied"].iloc[0] == 500.0


def test_late_approval_evidence_needs_enough_lines():
    late = lines(25, "A", start=100).assign(stale_denial=True, stale_group="documentation")
    frame = pd.concat([lines(25, "A", denied=25), late], ignore_index=True)
    evidence = late_approval_evidence(frame, "A", "documentation")
    assert evidence == {"late_approved": 25, "denied": 25, "share": 0.5}
    assert late_approval_evidence(frame.head(10), "A", "documentation") is None


# ---- appeal letters ------------------------------------------------------------------------------------------------

def a_case(lang_ar=False):
    frame = lines(2, "Bupa", denied=2).assign(request_id="555", payer_ar="بوبا", service_name_ar="تحليل دم", reason_text_ar="نقص في التقرير")
    return build_cases(frame, as_of=date(2026, 1, 22)).iloc[0].to_dict()


class FakeClient:
    model = "fake"

    def __init__(self, answer):
        self.answer = answer

    def generate_json(self, system, prompt):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_template_letter_has_every_fact_and_placeholders_for_the_signature():
    letter = template_letter(letter_evidence(a_case(), "en"))
    assert "555" in letter.body and "200" in letter.body and "Bupa" in letter.body and "[Name and title]" in letter.body and letter.source == "template"


def test_arabic_template_letter_uses_arabic_names_and_no_english_words():
    letter = template_letter(letter_evidence(a_case(), "ar"))
    assert "بوبا" in letter.body and "تحليل دم" in letter.body and WORDS["ar"]["currency"] in letter.body
    assert not any("a" <= c.lower() <= "z" for c in letter.subject + letter.body.replace("SE-1-2", ""))


def draft(answer, lang="en"):
    return AppealService(FakeClient(answer)).draft(a_case(), lang)


def good(lang="en"):
    ev = letter_evidence(a_case(), lang)
    body = ("Dear Bupa Team,\n\nWe request reconsideration of claim 555 with a rejected amount of 200 SAR (reason SE-1-2).\n\nSincerely,\n[Name and title]"
            if lang == "en" else "السادة بوبا،\n\nنطلب إعادة النظر في المطالبة 555 والمبلغ المرفوض 200 ريال.\n\nوتفضلوا بقبول الاحترام،\n[الاسم والمسمى الوظيفي]")
    return json.dumps({"subject": "Reconsideration 555" if lang == "en" else "إعادة نظر 555", "body": body}), ev


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_a_grounded_letter_is_used(lang):
    answer, _ = good(lang)
    letter = draft(answer, lang)
    assert letter.source == "llm" and letter.model == "fake" and letter.fallback_reason is None


@pytest.mark.parametrize("bad, reason", [
    ("not json", "not json"),
    (json.dumps({"subject": "x"}), "bad shape"),
    (json.dumps({"subject": "x", "body": "y" * 3000}), "too long"),
    (json.dumps({"subject": "Re 555", "body": "We were charged 9999 SAR"}), "number not in the evidence"),
    (json.dumps({"subject": "Re 555", "body": "Code ZZ-9-9 applies"}), "unknown reason code"),
    (json.dumps({"subject": "Re 555", "body": "The claim will be approved, guaranteed"}), "promises an insurer decision"),
    (json.dumps({"subject": "Re 555", "body": "see https://x.example"}), "link or contact detail"),
    (json.dumps({"subject": "إعادة", "body": "This is English text only"}), "wrong language"),
    (LlmError("http 500"), "http 500"),
])
def test_a_bad_letter_falls_back_to_the_template_with_the_reason(bad, reason):
    letter = draft(bad, "ar" if reason == "wrong language" else "en")
    assert letter.source == "template" and letter.fallback_reason == reason and letter.body


def test_without_a_client_the_template_is_used():
    letter = AppealService(None).draft(a_case(), "en")
    assert letter.source == "template" and letter.fallback_reason == "llm_disabled"


def test_every_key_has_words_in_both_languages_and_arabic_has_no_latin():
    assert WORDS["en"].keys() == WORDS["ar"].keys()
    for category, table in WORDS["en"].items():
        if isinstance(table, dict):
            assert table.keys() == WORDS["ar"][category].keys(), category
            assert all(not any("a" <= c.lower() <= "z" for c in text) for text in WORDS["ar"][category].values()), category


def test_every_reason_key_is_worded_in_both_languages():
    from rcm.outcomes.reasons import INFO, REASON_GROUPS

    assert set(REASON_GROUPS) == set(INFO)
    for lang in ("en", "ar"):
        words = WORDS[lang]
        for group, info in INFO.items():
            assert group in words["reason_group"] and info.owner in words["owner"] and info.fixability in words["fixability"]
            assert info.action in words["action"] and all(k in words["checklist"] for k in info.checklist)


def test_segment_filters_and_the_breakdown_show_only_groups_big_enough():
    from rcm.outcomes.intelligence import MIN_CELL, apply_filters, breakdown, denied_lines

    df = pd.concat([lines(60, payer="A", denied=30, amount=100.0), lines(30, payer="B", denied=3, start=100, amount=50.0),
                    lines(MIN_CELL - 1, payer="C", denied=MIN_CELL - 1, start=200, amount=1000.0)], ignore_index=True)
    by_payer = breakdown(df, "payer")
    assert [r["value"] for r in by_payer["rows"]] == ["A", "B"] and by_payer["hidden"] == 1  # C is too small to show
    a = by_payer["rows"][0]
    assert a["amount_denied"] == 3000.0 and a["rate"] == 0.5 and a["top_reason"] == "documentation"
    assert a["share"] == pytest.approx(3000.0 / (3000.0 + 150.0 + 19_000.0))
    by_reason = apply_filters(df, reason_group="documentation")
    assert len(by_reason) == len(df) and int(by_reason["denied"].sum()) == 52  # every line stays: "denied for this reason"
    late = df.assign(stale_denial=[True] + [False] * (len(df) - 1), stale_group=["documentation"] + [""] * (len(df) - 1))
    assert apply_filters(late, reason_group="documentation")["stale_denial"].sum() == 1
    assert apply_filters(late, reason_group="medical_necessity")["stale_denial"].sum() == 0
    other = apply_filters(df, reason_group="coverage_billing_admin")
    assert int(other["denied"].sum()) == 0 and float(other["amount_denied"].sum()) == 0.0
    assert len(apply_filters(df, service_name="X")) == 0
    with pytest.raises(KeyError):
        apply_filters(df, payer_remark="x")
    picked = denied_lines(df)
    assert picked["amount_denied"].is_monotonic_decreasing and "payer_remark" not in picked.columns
    assert len(picked) == 52


def test_the_trend_keeps_every_month_while_the_rest_follows_the_month_filter():
    df = pd.concat([lines(40, denied=4, month="2026-01"), lines(40, denied=20, month="2026-02", start=100)], ignore_index=True)
    out = build_intelligence(df, min_lines=5, from_month="2026-02", to_month="2026-02")
    assert [p["month"] for p in out["trend"]] == ["2026-01", "2026-02"]
    assert out["kpis"]["lines"] == 40 and out["kpis"]["denied_lines"] == 20
    assert set(out["breakdowns"]) == {"payer", "service_name", "department", "service_category"}
