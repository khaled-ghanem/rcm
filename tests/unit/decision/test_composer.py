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
