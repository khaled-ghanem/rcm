import pandas as pd

from rcm.decision.composer import compose
from rcm.rules.engine import Condition, Rule, RuleSet


def preds(p, model="full", quality="ok"):
    return pd.DataFrame({"p_cut": p, "model_used": model, "clinical_quality": quality})


SOFT = Rule("S", "t", "AD", "soft", "m", (Condition("x", "eq", 1),))
HARD = Rule("H", "t", "MN", "hard", "m", (Condition("x", "eq", 1),), stats={"precision": 0.99, "support": 500})


def run(p, alert, fired_cols, rules, **kw):
    fired = pd.DataFrame(fired_cols, dtype=bool)
    return compose(preds(p, **kw), pd.Series(alert), fired, RuleSet(rules), {"full": 0.4, "no_clinical": 0.4})


def test_green_yellow_red():
    out = run([0.1, 0.5, 0.2], [False, True, False], {"S": [False, False, True], "H": [False, False, False]}, [SOFT, HARD])
    assert out["light"].tolist() == ["green", "yellow", "yellow"]
    out = run([0.1], [False], {"S": [True], "H": [True]}, [SOFT, HARD])
    assert out["light"].tolist() == ["red"] and out["rules_fired"].iloc[0] == ["S", "H"]


def test_soft_rule_never_gives_red():
    assert run([0.9], [True], {"S": [True]}, [SOFT])["light"].iloc[0] == "yellow"


def test_no_rules():
    out = run([0.1, 0.2], [False, True], {}, [])
    assert out["light"].tolist() == ["green", "yellow"] and out["rules_fired"].tolist() == [[], []]


def test_confidence():
    assert run([0.05], [False], {}, [])["confidence"].iloc[0] == "high"
    assert run([0.4], [False], {}, [])["confidence"].iloc[0] == "medium"
    assert run([0.9], [True], {}, [], model="no_clinical")["confidence"].iloc[0] == "low"
    assert run([0.9], [True], {}, [], quality="defect_month")["confidence"].iloc[0] == "low"


def checks(novel=False, outlier=False):
    return pd.DataFrame({"novel_any": [novel], "outlier_any": [outlier]})


def test_implausible_value_makes_a_green_line_yellow():
    fired = pd.DataFrame({"S": [False]}, dtype=bool)
    out = compose(preds([0.05]), pd.Series([False]), fired, RuleSet([SOFT]), {"full": 0.4}, checks(outlier=True))
    assert out["light"].iloc[0] == "yellow"


def test_unseen_name_lowers_confidence_but_not_the_light():
    fired = pd.DataFrame({"S": [False]}, dtype=bool)
    out = compose(preds([0.05]), pd.Series([False]), fired, RuleSet([SOFT]), {"full": 0.4}, checks(novel=True))
    assert out["light"].iloc[0] == "green" and out["confidence"].iloc[0] == "low"


def test_outlier_never_makes_red():
    fired = pd.DataFrame({"S": [False]}, dtype=bool)
    out = compose(preds([0.9]), pd.Series([True]), fired, RuleSet([SOFT]), {"full": 0.4}, checks(outlier=True))
    assert out["light"].iloc[0] == "yellow"


def flags(**kw):
    base = {"novel_any": False, "outlier_any": False, "novel_service": False, "novel_payer": False}
    return pd.DataFrame({k: [kw.get(k, v)] for k, v in base.items()})


def one(p, fired=None, alert=False, check=None, model="full"):
    fired_frame = pd.DataFrame({"S": [bool(fired)], "H": [False]}, dtype=bool)
    return compose(preds([p], model=model), pd.Series([alert]), fired_frame, RuleSet([SOFT, HARD]), {"full": 0.4, "no_clinical": 0.4}, check).iloc[0]


def test_unseen_service_or_payer_is_not_assessed():
    for column in ("novel_service", "novel_payer"):
        row = one(0.9, alert=True, check=flags(novel_any=True, **{column: True}))
        assert row["light"] == "grey" and row["assessment"] == "not_assessed" and row["confidence"] == "low"
        assert not row["borderline"]


def test_unseen_department_alone_is_still_assessed():
    row = one(0.1, check=flags(novel_any=True))
    assert row["assessment"] == "scored" and row["light"] == "green"


def test_a_fired_rule_keeps_its_light_but_the_line_is_still_not_assessed():
    row = one(0.1, fired=True, check=flags(novel_any=True, novel_service=True))
    assert row["light"] == "yellow" and row["assessment"] == "not_assessed"


def test_an_implausible_value_keeps_its_light_but_the_line_is_still_not_assessed():
    row = one(0.1, check=flags(novel_any=True, novel_service=True, outlier_any=True))
    assert row["light"] == "yellow" and row["assessment"] == "not_assessed" and not row["borderline"]


def test_borderline_is_a_band_around_the_threshold_and_keeps_the_light():
    inside_green, inside_yellow = one(0.36), one(0.44, alert=True)
    assert inside_green["borderline"] and inside_green["light"] == "green"
    assert inside_yellow["borderline"] and inside_yellow["light"] == "yellow"
    assert not one(0.30)["borderline"] and not one(0.46)["borderline"]


def test_borderline_is_off_for_rules_outliers_and_a_threshold_that_never_alerts():
    assert not one(0.4, fired=True)["borderline"]
    assert not one(0.4, check=flags(outlier_any=True))["borderline"]
    never = compose(preds([1.0]), pd.Series([False]), pd.DataFrame({"S": [False]}, dtype=bool), RuleSet([SOFT]), {"full": 1.01})
    assert not never["borderline"].iloc[0]


def test_nan_probability_is_never_borderline():
    assert not one(float("nan"))["borderline"]


def test_payer_threshold_moves_the_borderline_zone():
    fired = pd.DataFrame(index=range(2))
    line_min = pd.Series([0.4, 0.9])  # second line's payer only alerts from 0.9
    out = compose(preds([0.4, 0.4]), pd.Series([False, False]), fired, RuleSet([]), {"full": 0.4}, line_p_cut_min=line_min)
    assert out["borderline"].tolist() == [True, False]


def test_without_line_thresholds_behaviour_is_unchanged():
    fired = pd.DataFrame(index=range(1))
    a = compose(preds([0.4]), pd.Series([False]), fired, RuleSet([]), {"full": 0.4})
    b = compose(preds([0.4]), pd.Series([False]), fired, RuleSet([]), {"full": 0.4}, line_p_cut_min=pd.Series([0.4]))
    assert a.equals(b)


def _internal(flags, rates):
    return pd.DataFrame({"is_internal": flags, "approval_rate": rates})


def test_internal_account_is_green_not_scored_and_carries_its_approval_rate():
    out = compose(preds([0.9, 0.9]), pd.Series([True, True]), pd.DataFrame(index=range(2)), RuleSet([]), {"full": 0.4},
                  checks=pd.DataFrame({"novel_payer": [True, False]}), internal=_internal([True, False], [0.95, float("nan")]))
    assert out["light"].tolist() == ["green", "yellow"]  # the insured line keeps its alert
    assert out["assessment"].tolist() == ["not_assessed", "scored"] and out["internal_account"].tolist() == [True, False]
    assert out["internal_approval_rate"].iloc[0] == 0.95 and pd.isna(out["internal_approval_rate"].iloc[1])


def test_internal_account_with_a_low_past_approval_rate_is_yellow():
    out = compose(preds([0.1]), pd.Series([False]), pd.DataFrame(index=range(1)), RuleSet([]), {"full": 0.4},
                  internal=_internal([True], [0.80]))
    assert out["light"].iloc[0] == "yellow"


def test_internal_account_with_unknown_rate_is_green_and_a_rule_still_speaks():
    out = compose(preds([0.1, 0.1]), pd.Series([False, False]), pd.DataFrame({"S": [False, True]}), RuleSet([SOFT]), {"full": 0.4},
                  internal=_internal([True, True], [float("nan")] * 2))
    assert out["light"].tolist() == ["green", "yellow"]


def test_no_internal_frame_keeps_old_behaviour_and_adds_false_columns():
    out = run([0.1], [False], {}, [])
    assert out["internal_account"].tolist() == [False] and out["internal_approval_rate"].isna().all()
