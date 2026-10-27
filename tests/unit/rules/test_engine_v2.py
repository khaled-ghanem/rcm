from datetime import date, datetime

import pandas as pd
import pytest

from rcm.decision.composer import compose
from rcm.rules.engine import (
    Condition,
    Rule,
    RuleError,
    RuleSet,
    Scope,
    rule_from_definition,
    rule_to_definition,
)

BASE = {
    "id": "AD-T", "title": "t", "family": "AD", "action": "soft", "message": "m",
    "when": {"all": [{"field": "x", "op": "is_true"}]},
}


def frame():
    return pd.DataFrame({
        "x": [True, True, True, True],
        "payer": ["BUPA", "TAWUNIYA", "BUPA", "MEDGULF"],
        "event_dt": pd.to_datetime(["2025-12-31", "2026-01-01", "2026-02-01", None]),
    })


def test_scope_by_payer_and_dates():
    rule = rule_from_definition({**BASE, "scope": {"payers": ["BUPA"], "effective_from": "2026-01-01"}})
    assert rule.scope == Scope(("BUPA",), date(2026, 1, 1), None)
    assert RuleSet([rule]).evaluate(frame())["AD-T"].tolist() == [False, False, True, False]
    until = rule_from_definition({**BASE, "scope": {"effective_to": "2026-01-01"}})
    assert RuleSet([until]).evaluate(frame())["AD-T"].tolist() == [True, True, False, False]  # no date: outside a dated scope


def test_scope_needs_its_columns_and_valid_dates():
    rule = rule_from_definition({**BASE, "scope": {"payers": ["BUPA"]}})
    with pytest.raises(RuleError):
        RuleSet([rule]).evaluate(pd.DataFrame({"x": [True]}))
    with pytest.raises(RuleError):
        rule_from_definition({**BASE, "scope": {"effective_from": "2026-02-01", "effective_to": "2026-01-01"}})
    with pytest.raises(RuleError):
        rule_from_definition({**BASE, "scope": {"effective_from": "next week"}})
    with pytest.raises(RuleError):
        rule_from_definition({**BASE, "scope": {"payers": [""]}})


def test_definition_round_trip():
    raw = {**BASE, "title_ar": "ع", "chi_code": "AD-2-4", "pack": "national", "source": "SBS V3",
           "scope": {"payers": ["BUPA"], "effective_from": "2026-01-01", "effective_to": None}}
    again = rule_from_definition(rule_to_definition(rule_from_definition(raw)))
    assert again == rule_from_definition(raw)
    assert "scope" not in rule_to_definition(rule_from_definition(BASE))  # everywhere: no scope written


def test_hard_draft_is_allowed_without_stats_but_not_as_a_live_rule():
    hard = {**BASE, "action": "hard"}
    assert rule_from_definition(hard, require_hard_stats=False).action == "hard"
    with pytest.raises(RuleError):
        rule_from_definition(hard)
    assert rule_from_definition(hard, stats={"precision": 0.99, "support": 300}).stats["support"] == 300


def test_unknown_operator_and_pack_are_rule_errors():
    with pytest.raises(RuleError):
        rule_from_definition({**BASE, "when": {"all": [{"field": "x", "op": "nope"}]}})
    with pytest.raises(RuleError):
        rule_from_definition({**BASE, "pack": "elsewhere"})


def test_info_rule_never_changes_the_light_borderline_or_grey():
    info = Rule("AD-I", "t", "AD", "info", "m", (Condition("x", "is_true"),))
    soft = Rule("AD-S", "t", "AD", "soft", "m", (Condition("x", "is_true"),))
    preds = pd.DataFrame({"p_cut": [0.05, 0.42, 0.05], "model_used": "full", "clinical_quality": "ok"})
    checks = pd.DataFrame({"novel_any": [False, False, True], "outlier_any": False, "novel_service": [False, False, True],
                           "novel_payer": False})
    fired = pd.DataFrame({"AD-I": [True, True, True], "AD-S": [False, False, False]})
    out = compose(preds, pd.Series([False, False, False]), fired, RuleSet([info, soft]), {"full": 0.4}, checks)
    assert out["light"].tolist() == ["green", "green", "grey"]
    assert out["borderline"].tolist() == [False, True, False]  # an info note does not hide "close to the threshold"
    assert out["rules_fired"].tolist() == [["AD-I"], ["AD-I"], ["AD-I"]]  # still listed with the line
    fired["AD-S"] = True
    out = compose(preds, pd.Series([False, False, False]), fired, RuleSet([info, soft]), {"full": 0.4}, checks)
    assert out["light"].tolist() == ["yellow", "yellow", "yellow"]


def test_service_ignores_info_rules_for_light_and_reason(registry_with_models):
    from rcm.adapters.canonical import CanonicalLine, CanonicalRequest
    from rcm.models.service import ScoringService

    everything = Rule("AD-NOTE", "t", "AD", "info", "note", (Condition("request_qty", "gt", 0),))
    plain = ScoringService(registry_with_models, None, alias="latest")
    noted = ScoringService(registry_with_models, None, alias="latest", rule_source=lambda tenant: RuleSet([everything], "v"))
    lines = [CanonicalLine(line_id=str(i), request_id="R1", request_datetime=datetime(2025, 5, 3, 10, i), payer="BUPA ARABIA - NCCI",
                           service_category="Investigations", service_code=code, service_name=name, quantity=1, amount=67.25)
             for i, (code, name) in enumerate([("FMLAB-2023", "CREATININE ( SERUM )"), ("FMLAB-2040", "RANDOM BLOOD SUGAR(RBS)")])]
    request = CanonicalRequest(tenant_id="t", lines=lines)
    before, after = plain.score_request(request), noted.score_request(request)
    assert [r.light for r in after.lines] == [r.light for r in before.lines]
    assert [r.reason_family for r in after.lines] == [r.reason_family for r in before.lines]
    assert all([f.id for f in r.rules_fired] == ["AD-NOTE"] for r in after.lines)
    assert after.model.rules_version == "v" and before.model.rules_version == "empty"
    assert all("Check whether this line is repeated" not in " ".join(r.actions) for r in after.lines)


def test_failing_rule_source_falls_back_to_the_rules_file(registry_with_models):
    from rcm.models.service import ScoringService

    def broken(tenant):
        raise RuntimeError("database down")

    svc = ScoringService(registry_with_models, "rules/rules.yaml", alias="latest", rule_source=broken)
    assert svc.rules_for("t") is svc.rules and svc.rules_for("") is svc.rules
