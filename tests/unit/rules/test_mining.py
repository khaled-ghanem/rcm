import pandas as pd
import pytest
import yaml

from rcm.rules.engine import RuleSet
from rcm.rules.mining import (
    candidates_yaml,
    evaluate_rules,
    mine_candidates,
    render_report,
    rule_stats,
    wilson_lower,
)


def frame(rows):
    return pd.DataFrame(rows, columns=["payer", "service_key", "department", "y_cut"])


def many(payer, service, n, pos, dept="D"):
    return [(payer, service, dept, 1 if i < pos else 0) for i in range(n)]


def test_wilson_and_rule_stats_edges():
    assert wilson_lower(0, 0) == 0.0
    assert 0.9 < wilson_lower(300, 300) < 1.0
    assert wilson_lower(5, 10) < 0.5
    y = pd.Series([1, 0, 1, 1])
    s = rule_stats(pd.Series([True, True, False, False]), y)
    assert s["support"] == 2 and s["precision"] == 0.5 and s["lift"] == pytest.approx(0.5 / 0.75)
    empty = rule_stats(pd.Series([False] * 4), y)
    assert empty["support"] == 0 and empty["precision"] == 0.0 and empty["lift"] == 0.0
    assert rule_stats(pd.Series([], dtype=bool), pd.Series([], dtype=int))["base_rate"] == 0.0


def test_mining_validates_on_valid_and_marks_hard_only_when_bar_cleared():
    fit = frame(many("A", "S1", 300, 297) + many("B", "S2", 300, 290) + many("C", "S3", 1000, 100) + many("D", "S4", 20, 20))
    valid = frame(many("A", "S1", 250, 249) + many("B", "S2", 100, 99) + many("C", "S3", 500, 50))
    found = {tuple(c["conditions"][i]["value"] for i in range(len(c["conditions"]))): c
             for c in mine_candidates(fit, valid, dimensions=[("payer", "service_key")])}
    assert found[("A", "S1")]["hard_eligible"] is True
    assert found[("B", "S2")]["hard_eligible"] is False  # precision fine, valid support 100 < 200
    assert ("C", "S3") not in found and ("D", "S4") not in found  # low precision / too few fit lines


def test_group_unseen_in_valid_is_soft_and_empty_names_ignored():
    fit = frame(many("A", "S1", 100, 100) + many("", "S1", 100, 100) + many("unknown", "S9", 100, 100) + many("N", "S0", 3000, 0))
    found = mine_candidates(fit, frame(many("Z", "S", 5, 0)), dimensions=[("payer", "service_key")])
    assert len(found) == 1 and found[0]["valid"]["support"] == 0 and not found[0]["hard_eligible"]


def test_missing_dimension_and_empty_input():
    assert mine_candidates(frame([]), frame([]), dimensions=[("payer", "nope")]) == []
    assert mine_candidates(frame([]), frame([])) == []


def test_candidates_yaml_is_not_loadable_as_rules_and_report_renders(tmp_path):
    fit = frame(many("A", "S1", 300, 297) + many("X", "S0", 2000, 100))
    found = mine_candidates(fit, frame(many("A", "S1", 250, 249)), dimensions=[("payer", "service_key")])
    parsed = yaml.safe_load(candidates_yaml(found))["candidates"]
    assert parsed[0]["family"] == "TBD" and parsed[0]["needs_approval_for_hard"] is True
    path = tmp_path / "c.yaml"
    path.write_text(candidates_yaml(found))
    assert RuleSet.from_yaml(path).all_rules == []  # the engine reads only the "rules" key, so candidates can never fire
    assert "CAND-001" in render_report([], found)


def test_evaluate_rules_includes_disabled(tmp_path):
    text = """
rules:
  - {id: AD-ON, title: t, family: AD, action: soft, message: m, when: {all: [{field: payer, op: eq, value: A}]}}
  - {id: AD-OFF, title: t, family: AD, action: soft, enabled: false, message: m, when: {all: [{field: payer, op: eq, value: B}]}}
"""
    p = tmp_path / "r.yaml"
    p.write_text(text)
    out = {r["id"]: r for r in evaluate_rules(RuleSet.from_yaml(p), frame(many("A", "S", 4, 4) + many("B", "S", 4, 0)))}
    assert out["AD-ON"]["precision"] == 1.0 and out["AD-OFF"]["support"] == 4 and out["AD-OFF"]["enabled"] is False


def test_overlap_with_model_alerts_counts_only_lines_the_model_misses():
    from rcm.rules.mining import annotate_overlap, candidate_mask

    valid = frame(many("A", "S1", 10, 8) + many("B", "S2", 10, 5))
    cand = [{"conditions": [{"field": "payer", "op": "eq", "value": "A"}]}]
    assert int(candidate_mask(cand[0], valid).sum()) == 10
    alerted = pd.Series([i < 4 for i in range(10)] + [False] * 10, index=valid.index)  # 4 of A's 10 lines alerted
    ov = annotate_overlap(cand, valid, alerted)[0]["overlap"]
    assert ov["lines"] == 10 and ov["alerted_share"] == pytest.approx(0.4)
    assert ov["new_lines"] == 6 and ov["new_positives"] == 4 and ov["new_precision"] == pytest.approx(4 / 6)  # lines 4..7 of A are cut


def test_overlap_edges_candidate_without_lines_and_no_alerts_series_gaps():
    from rcm.rules.mining import annotate_overlap

    valid = frame(many("A", "S1", 4, 2))
    none = [{"conditions": [{"field": "payer", "op": "eq", "value": "Z"}]}]
    ov = annotate_overlap(none, valid, pd.Series(dtype=bool))[0]["overlap"]
    assert ov == {"lines": 0, "alerted_share": 0.0, "new_lines": 0, "new_positives": 0, "new_precision": 0.0}
    some = [{"conditions": [{"field": "payer", "op": "eq", "value": "A"}, {"field": "service_key", "op": "eq", "value": "S1"}]}]
    assert annotate_overlap(some, valid, pd.Series(dtype=bool))[0]["overlap"]["alerted_share"] == 0.0  # missing flags = not alerted


def test_report_shows_overlap_columns_only_when_present():
    cand = {"conditions": [{"field": "payer", "op": "eq", "value": "A"}], "hard_eligible": False,
            "fit": {"support": 60, "positives": 50, "precision": 0.83},
            "valid": {"support": 10, "positives": 8, "precision": 0.8, "precision_lower95": 0.5, "lift": 3.0}}
    assert "model alerts it" not in render_report([], [cand])
    with_ov = {**cand, "overlap": {"lines": 10, "alerted_share": 0.4, "new_lines": 6, "new_positives": 4, "new_precision": 0.667}}
    text = render_report([], [with_ov])
    assert "model alerts it" in text and "40%" in text and "0.667" in text
