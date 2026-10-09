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
    rs = RuleSet.from_yaml("rules/rules.yaml")
    out = rs.evaluate(clean_synth)
    assert out.shape[0] == len(clean_synth) and out.dtypes.eq(bool).all()
