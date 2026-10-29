import numpy as np
import pandas as pd
import pytest

from rcm.rules import measure as m
from rcm.rules.engine import Condition, Rule, RuleSet


def history(n_rule=400, rule_cut=0.5, overlap=0.25):
    """1000 lines, base cut rate 0.2. The rule fires on the first `n_rule`; the first `overlap` share of those is already flagged."""
    n = 1000
    rng = np.random.default_rng(0)
    fire = np.zeros(n, dtype=bool)
    fire[:n_rule] = True
    y = np.zeros(n, dtype=bool)
    y[:n_rule] = rng.random(n_rule) < rule_cut
    rest = np.flatnonzero(~fire)
    y[rest] = rng.random(len(rest)) < (0.2 * n - y[:n_rule].sum()) / len(rest)
    flagged = np.zeros(n, dtype=bool)
    flagged[: int(n_rule * overlap)] = True
    frame = pd.DataFrame({"x": fire, "other": False, "payer": np.where(np.arange(n) % 2 == 0, "BUPA", "TAWUNIYA"),
                          "department": "IM"})
    return m.History(frame=frame, y=y, flagged=flagged, months=["2025-11", "2026-01"])


RULE = Rule("AD-X", "t", "AD", "soft", "m", (Condition("x", "is_true"),))


def test_numbers_are_measured_on_the_same_lines():
    h = history()
    stats = m.measure_rule(RULE, h, RuleSet.empty())
    assert stats["support"] == 400 and stats["share"] == pytest.approx(0.4)
    assert stats["precision"] == pytest.approx(h.y[:400].mean())
    assert stats["overlap"]["lines"] == 100 and stats["added"]["lines"] == 300
    assert stats["added"]["precision"] == pytest.approx(h.y[100:400].mean())
    sim = stats["simulation"]
    assert sim["current"]["alerted_lines"] == 100 and sim["warning"]["alerted_lines"] == 400
    assert sim["note"]["alerted_lines"] == 100 and sim["note"]["noted_share"] == pytest.approx(0.4)
    assert stats["history"] == {"lines": 1000, "months": ["2025-11", "2026-01"], "label": "1,000 lines, 2025-11 .. 2026-01"}
    assert {g["name"] for g in stats["by_payer"]} == {"BUPA", "TAWUNIYA"}  # 200 fired lines each
    assert stats["verdict"] == m.VERDICT_WARNING


def test_other_active_soft_rules_are_part_of_the_baseline_but_info_rules_are_not():
    h = history()
    h.frame["other"] = np.arange(1000) < 400  # another rule already flags every line this one fires on
    soft_other = Rule("AD-O", "t", "AD", "soft", "m", (Condition("other", "is_true"),))
    info_other = Rule("AD-I", "t", "AD", "info", "m", (Condition("other", "is_true"),))
    assert m.measure_rule(RULE, h, RuleSet([soft_other]))["verdict"] == m.VERDICT_REDUNDANT
    assert m.measure_rule(RULE, h, RuleSet([info_other]))["added"]["lines"] == 300
    assert m.measure_rule(RULE, h, RuleSet([RULE]))["added"]["lines"] == 300  # its own older version is not "other"


def test_verdicts():
    assert m.measure_rule(Rule("AD-N", "t", "AD", "soft", "m", (Condition("other", "is_true"),)), history(), RuleSet.empty())["verdict"] == m.VERDICT_NEVER
    assert m.measure_rule(RULE, history(rule_cut=0.22), RuleSet.empty())["verdict"] == m.VERDICT_NOTE
    assert m.measure_rule(RULE, history(n_rule=300, rule_cut=1.0, overlap=0.0), RuleSet.empty())["verdict"] == m.VERDICT_HARD


def test_small_groups_are_not_shown():
    stats = m.measure_rule(RULE, history(n_rule=300), RuleSet.empty())  # 150 fired lines per payer, under MIN_GROUP_LINES
    assert stats["by_payer"] == [] and stats["by_department"][0]["lines"] == 300


def test_measurer_builds_history_once_and_caches_the_model_part(predictor, clean_synth, tmp_path, monkeypatch):
    from rcm.data.claims_parser import save_clean

    path = save_clean(clean_synth, str(tmp_path / "clean.parquet"))

    class FakeService:  # what RuleMeasurer reads from a ScoringService
        reference = predictor.full.reference
        outlier_cut_boost = 0.25
        model_info = type("Info", (), {"version": predictor.full.version})()

    FakeService.predictor = predictor
    calls = []
    real = m.model_flags
    monkeypatch.setattr(m, "model_flags", lambda svc, frame: calls.append(1) or real(svc, frame))
    measurer = m.RuleMeasurer(path, tmp_path / "cache")
    rule = Rule("AD-DUP", "t", "AD", "soft", "m", (Condition("dup_service_in_request", "is_true"),))
    first = measurer.measure(FakeService, rule, RuleSet.empty())
    measurer.measure(FakeService, rule, RuleSet.empty())
    assert calls == [1] and first["history"]["lines"] > 0 and set(first["history"]["months"]) <= set(clean_synth["event_month"])
    assert list((tmp_path / "cache").glob("history_flags_*.npy"))
    m.RuleMeasurer(path, tmp_path / "cache").measure(FakeService, rule, RuleSet.empty())  # a new process: read from disk
    assert calls == [1]


def test_missing_history_is_explained(tmp_path):
    with pytest.raises(m.HistoryUnavailable):
        m.RuleMeasurer(None, tmp_path).history(object())
    with pytest.raises(m.HistoryUnavailable):
        m.RuleMeasurer(tmp_path / "nope.parquet", tmp_path).history(object())
