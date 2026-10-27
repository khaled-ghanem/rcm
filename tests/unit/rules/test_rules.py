from dataclasses import replace

import pandas as pd
import pytest

from helpers import make_frame
from rcm.rules.engine import Condition, Rule, RuleError, RuleSet, validate_rule
from rcm.rules.operators import get_operator, operator_names, register_operator

RULES = """
rules:
  - id: R1
    title: t
    family: MN
    action: soft
    message: m
    when: {all: [{field: request_amount, op: gt, value: 50}, {field: payer, op: in, value: [A, B]}]}
  - id: R2
    title: t
    family: AD
    action: soft
    enabled: false
    message: m
    when: {all: [{field: payer, op: eq, value: A}]}
"""


def write(tmp_path, text):
    p = tmp_path / "r.yaml"
    p.write_text(text)
    return p


def test_evaluate_and_disabled(tmp_path):
    rs = RuleSet.from_yaml(write(tmp_path, RULES))
    df = make_frame([{"payer": "A", "request_amount": 100.0}, {"payer": "C", "request_amount": 100.0},
                     {"payer": "B", "request_amount": 10.0}])
    out = rs.evaluate(df)
    assert list(out.columns) == ["R1"] and out["R1"].tolist() == [True, False, False]
    assert len(rs.all_rules) == 2 and rs.version != "empty"


def test_missing_values_never_fire(tmp_path):
    rs = RuleSet.from_yaml(write(tmp_path, RULES))
    df = make_frame([{"payer": "A", "request_amount": float("nan")}])
    assert not rs.evaluate(df)["R1"].iloc[0]


def test_empty_ruleset_and_frame():
    assert RuleSet.empty().evaluate(make_frame([{}])).shape == (1, 0)


def test_unknown_column_raises(tmp_path):
    rs = RuleSet.from_yaml(write(tmp_path, RULES))
    with pytest.raises(RuleError):
        rs.evaluate(pd.DataFrame({"payer": ["A"]}))


@pytest.mark.parametrize("patch", [
    ("family: MN", "family: XX"), ("action: soft\n    message: m\n    when: {all: [{field: request_amount", "action: nope\n    message: m\n    when: {all: [{field: request_amount"),
    ("op: gt", "op: nonsense"), ("field: request_amount", "field: approved_amount"),
])
def test_invalid_rules_rejected(tmp_path, patch):
    with pytest.raises((RuleError, KeyError)):
        RuleSet.from_yaml(write(tmp_path, RULES.replace(*patch, 1)))


def test_hard_rule_needs_measured_precision():
    base = dict(id="H", title="t", family="MN", message="m", all_of=(Condition("payer", "eq", "A"),))
    with pytest.raises(RuleError):
        validate_rule(Rule(action="hard", stats={"precision": 0.9, "support": 1000}, **base))
    with pytest.raises(RuleError):
        validate_rule(Rule(action="hard", stats={"precision": 0.99, "support": 10}, **base))
    validate_rule(Rule(action="hard", stats={"precision": 0.99, "support": 1000}, **base))


def test_duplicate_ids_and_malformed():
    r = Rule("X", "t", "MN", "soft", "m", (Condition("payer", "eq", "A"),))
    with pytest.raises(RuleError):
        RuleSet([r, r])


def test_malformed_yaml_rule(tmp_path):
    with pytest.raises(RuleError):
        RuleSet.from_yaml(write(tmp_path, "rules:\n  - id: X\n"))


def test_operator_registry():
    assert {"eq", "in", "gt", "is_true"} <= set(operator_names())
    with pytest.raises(KeyError):
        get_operator("zzz")
    with pytest.raises(ValueError):
        register_operator("eq")(lambda s, v: s)


def test_shipped_rules_file_is_valid_and_fires(clean_synth):
    from rcm.rules.measure import prepare_lines

    # prepare_lines adds what serving adds: file and national checks, repeat features
    rs = RuleSet.from_yaml("rules/rules.yaml")
    out = rs.evaluate(prepare_lines(clean_synth))
    assert out.shape[0] == len(clean_synth) and out.dtypes.eq(bool).all()


def test_no_clinical_documentation_rule_fires_on_cleaned_lab_lines(clean_synth):
    """Rule values must match the cleaned frame (upper-cased categories), not the raw export."""
    from rcm.data.file_checks import add_file_checks
    from rcm.data.member_key import add_repeat_features

    frame = clean_synth.copy()
    frame[["has_icd", "has_text", "clinical_defect"]] = False
    lab = frame["service_category"].eq("INVESTIGATIONS")
    assert lab.any()
    shipped = RuleSet.from_yaml("rules/rules.yaml").all_rules
    rule = next(r for r in shipped if r.id == "SE-NO-CLINICAL-DOCUMENTATION")
    out = RuleSet([replace(rule, enabled=True)]).evaluate(add_repeat_features(add_file_checks(frame)))  # checked even while disabled
    assert out["SE-NO-CLINICAL-DOCUMENTATION"].tolist() == lab.tolist()


def test_every_shipped_rule_has_both_languages_and_a_valid_chi_code():
    import re

    import yaml

    raw = yaml.safe_load(open("rules/rules.yaml", encoding="utf-8"))["rules"]
    assert len({r["id"] for r in raw}) == len(raw)
    for r in raw:
        assert r.get("message_ar"), r["id"]
        assert r["id"].startswith(r["family"] + "-"), r["id"]
        if r.get("chi_code"):
            assert re.fullmatch(r"[A-Z]{2,3}-\d{1,2}-\d{1,2}", r["chi_code"]) and r["chi_code"].startswith(r["family"]), r["id"]
        if r["action"] == "hard":
            assert r["stats"]["precision"] >= 0.98 and r["stats"]["support"] >= 200, r["id"]


def test_new_operators_contains_and_has_token():
    from rcm.rules.operators import get_operator

    text = pd.Series(["I10 Z51.5", None, "e11"])
    assert get_operator("contains")(text, "z51.5").tolist() == [True, False, False]
    assert get_operator("contains")(text, "E1").tolist() == [False, False, True]  # case-insensitive substring, no regex
    assert get_operator("contains")(pd.Series(["a.b", "axb"]), ".").tolist() == [True, False]
    tokens = pd.Series(["I10|E11", "I1", None, ""])
    assert get_operator("has_token")(tokens, "I10").tolist() == [True, False, False, False]
    assert get_operator("has_token")(tokens, "I1").tolist() == [False, True, False, False]
