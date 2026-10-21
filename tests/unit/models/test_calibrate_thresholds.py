import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from rcm.models.calibrate import Calibrators, cross_fit_scores
from rcm.models.metrics import expected_calibration_error
from rcm.models.thresholds import (
    CostConfig,
    choose_p_cut_min,
    choose_thresholds,
    evaluate_policy,
    should_alert,
)


@pytest.fixture(scope="module")
def calibrators():
    rng = np.random.default_rng(0)
    raw = rng.random(5000)
    y_cut = (rng.random(5000) < raw ** 2).astype(int)
    y_rej = ((rng.random(5000) < raw ** 3) & (y_cut == 1)).astype(int)
    return Calibrators().fit(raw, y_cut, raw, y_rej), raw, y_cut


def test_monotone_in_raw_score(calibrators):
    cal, _, _ = calibrators
    grid = np.linspace(0, 1, 200)
    assert (np.diff(cal.apply(grid, grid)["p_cut"].to_numpy()) >= -1e-12).all()


def test_ece_not_worse_after_calibration(calibrators):
    cal, raw, y = calibrators
    after = cal.apply(raw, raw)["p_cut"]
    assert expected_calibration_error(y, after) <= expected_calibration_error(y, raw) + 1e-9


@settings(max_examples=50, deadline=None)
@given(st.lists(st.floats(-5, 6, allow_nan=False), min_size=1, max_size=200))
def test_probabilities_valid_for_any_score(scores):
    rng = np.random.default_rng(1)
    raw = rng.random(300)
    cal = Calibrators().fit(raw, (rng.random(300) < raw).astype(int), raw, (rng.random(300) < raw / 3).astype(int))
    out = cal.apply(np.array(scores), np.array(scores))
    three = out[["p_approved", "p_partial", "p_reject"]]
    assert np.allclose(three.sum(axis=1), 1.0, atol=1e-9)
    assert ((three >= -1e-12) & (three <= 1 + 1e-12)).all().all()
    assert (out["p_reject"] <= out["p_cut"] + 1e-12).all()


def test_empty_and_unfitted():
    with pytest.raises(RuntimeError):
        Calibrators().apply(np.array([0.5]), np.array([0.5]))
    with pytest.raises(ValueError):
        Calibrators().fit(np.array([]), np.array([]), np.array([]), np.array([]))
    cal = Calibrators().fit(np.array([0.1, 0.9]), np.array([0, 1]), np.array([0.1, 0.9]), np.array([0, 1]))
    out = cal.apply(np.array([]), np.array([]), index=pd.Index([]))
    assert len(out) == 0 and "p_cut" in out.columns


def test_amount_matters_for_alert():
    cfg = CostConfig(alert_cost_sar=5.0, recovery_rate=0.5, min_precision_yellow=0.5)
    flags = should_alert(np.array([0.6, 0.6]), np.array([10.0, 1000.0]), 0.5, cfg)
    assert flags.tolist() == [False, True]


def test_nan_amount_treated_as_zero():
    cfg = CostConfig()
    assert should_alert(np.array([0.9]), np.array([np.nan]), 0.1, cfg).tolist() == [False]


def test_amount_floor():
    cfg = CostConfig(amount_floor_sar=500.0)
    assert should_alert(np.array([0.9, 0.9]), np.array([400.0, 600.0]), 0.1, cfg).tolist() == [False, True]


def test_threshold_precision_floor_hand_example():
    cfg = CostConfig(min_precision_yellow=0.75, max_alert_share=1.0)
    y = np.array([1, 1, 1, 0, 0])
    p = np.array([0.9, 0.8, 0.7, 0.6, 0.5])
    assert choose_p_cut_min(y, p, cfg) == 0.6


def test_threshold_ties_are_not_split():
    cfg = CostConfig(min_precision_yellow=0.9, max_alert_share=1.0)
    y = np.array([1, 0, 1, 1])
    p = np.array([0.9, 0.9, 0.5, 0.5])
    assert choose_p_cut_min(y, p, cfg) == 1.01


def test_threshold_extremes():
    cfg = CostConfig()
    assert choose_p_cut_min(np.array([]), np.array([]), cfg) == 1.01
    assert choose_p_cut_min(np.zeros(5), np.linspace(0, 1, 5), cfg) == 1.01
    assert choose_p_cut_min(np.ones(5), np.linspace(0, 1, 5), CostConfig(max_alert_share=1.0)) == 0.0


def test_choose_thresholds_signature_takes_calibration_arrays_only():
    import inspect

    assert list(inspect.signature(choose_thresholds).parameters) == ["y_calib", "p_calib", "cfg", "payers"]  # calibration data only


def test_evaluate_policy_numbers():
    cfg = CostConfig(alert_cost_sar=1.0, recovery_rate=1.0)
    y = np.array([1, 0, 1, 0])
    p = np.array([0.9, 0.8, 0.2, 0.1])
    amt = np.array([100.0, 100.0, 100.0, 100.0])
    out = evaluate_policy(y, p, amt, cfg, {"p_cut_min": 0.5})
    assert out["alerts_per_1000"] == 500.0 and out["precision"] == 0.5 and out["recall"] == 0.5
    assert out["money_share"] == 0.5
    assert out["net_benefit_per_1000"] == 1000 * ((0.9 * 100 + 0.8 * 100) - 2) / 4


def test_evaluate_policy_empty_and_no_alerts():
    cfg = CostConfig()
    assert np.isnan(evaluate_policy(np.array([]), np.array([]), np.array([]), cfg, {"p_cut_min": 0.5})["precision"])
    out = evaluate_policy(np.array([1, 0]), np.array([0.1, 0.1]), np.array([1.0, 1.0]), cfg, {"p_cut_min": 0.9})
    assert out["alerts_per_1000"] == 0.0 and np.isnan(out["precision"])


def test_cost_config_yaml_roundtrip(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text("alert_cost_sar: 7\nrecovery_rate: 0.3\nmin_precision_yellow: 0.6\namount_floor_sar: 1\n")
    assert CostConfig.from_yaml(path).alert_cost_sar == 7


def test_alert_share_cap_limits_threshold():
    y = np.ones(100)
    p = np.linspace(0, 1, 100)
    t = choose_p_cut_min(y, p, CostConfig(min_precision_yellow=0.5, max_alert_share=0.2))
    assert np.mean(p >= t) <= 0.2 and np.mean(p >= t) > 0.15


def test_cap_with_all_equal_scores_never_alerts():
    p = np.full(50, 0.5)
    assert choose_p_cut_min(np.ones(50), p, CostConfig(max_alert_share=0.25)) == 1.01


def test_default_policy_values():
    cfg = CostConfig()
    assert cfg.min_precision_yellow == 0.6 and cfg.max_alert_share == 0.25


def test_cross_fit_scores_are_out_of_fold():
    rng = np.random.default_rng(3)
    n = 400
    groups = np.repeat(np.arange(n // 2), 2)
    raw = rng.random(n)
    y = (rng.random(n) < 0.1).astype(int)
    scores = cross_fit_scores(raw, y, raw, y, groups)
    assert len(scores) == n and scores["p_cut"].between(0, 1).all()
    # an isotonic fit on its own noisy labels would reach ECE well below the cross-fitted one
    in_sample = Calibrators().fit(raw, y, raw, y).apply(raw, raw)["p_cut"]
    assert expected_calibration_error(y, in_sample) <= expected_calibration_error(y, scores["p_cut"]) + 1e-9


def test_cross_fit_falls_back_when_one_group():
    raw = np.array([0.1, 0.9, 0.5, 0.2])
    y = np.array([0, 1, 1, 0])
    out = cross_fit_scores(raw, y, raw, y, np.zeros(4))
    assert len(out) == 4


# ---- per-payer thresholds ---------------------------------------------------------------------------------------

from rcm.models.thresholds import (  # noqa: E402
    NEVER_ALERT,
    choose_payer_p_cut_min,
    per_line_p_cut_min,
)


def _two_payers(n=4000, seed=0):
    rng = np.random.default_rng(seed)
    n_bad = n * 5 // 8
    p = rng.uniform(0, 1, n + n_bad)
    good = (rng.uniform(size=n) < p[:n]).astype(float)  # calibrated payer
    bad = (rng.uniform(size=n_bad) < 0.3 * p[n:]).astype(float)  # the model over-predicts this payer
    return pd.Series(["GOOD"] * n + ["BAD"] * n_bad), np.concatenate([good, bad]), p


CFG_P = CostConfig(min_precision_yellow=0.7, max_alert_share=1.0)


def test_payer_threshold_is_stricter_only_for_the_payer_that_misses_the_floor():
    payers, y, p = _two_payers()
    glob = choose_thresholds(y, p, CFG_P)["p_cut_min"]
    out = choose_payer_p_cut_min(payers, y, p, glob, CFG_P)
    assert "GOOD" not in out or out["GOOD"] >= glob
    assert out["BAD"] > glob


def test_payer_threshold_is_never_looser_than_global():
    payers, y, p = _two_payers()
    glob = 0.9
    assert all(v >= glob for v in choose_payer_p_cut_min(payers, y, p, glob, CFG_P).values())


def test_unreachable_payer_is_never_alerted():
    payers, y, p = _two_payers()
    y = np.where(payers == "BAD", 0.0, y)
    assert choose_payer_p_cut_min(payers, y, p, 0.5, CFG_P)["BAD"] == NEVER_ALERT


def test_small_payers_keep_the_global_threshold():
    payers, y, p = _two_payers(n=1500)
    assert choose_payer_p_cut_min(payers, y, p, 0.5, CFG_P) == {}


def test_per_line_threshold_falls_back_for_unknown_payer_and_missing_map():
    payers = pd.Series(["A", "B", "NEW"])
    assert list(per_line_p_cut_min(payers, 0.5, {"A": 0.8})) == [0.8, 0.5, 0.5]
    assert per_line_p_cut_min(payers, 0.5, {}) == 0.5
    assert per_line_p_cut_min(None, 0.5, {"A": 0.8}) == 0.5


def test_evaluate_policy_uses_payer_thresholds():
    payers = pd.Series(["A", "B"] * 50)
    y, p, amt = np.ones(100), np.full(100, 0.7), np.full(100, 1000.0)
    base = evaluate_policy(y, p, amt, CFG_P, {"p_cut_min": 0.5}, payers=payers)
    strict = evaluate_policy(y, p, amt, CFG_P, {"p_cut_min": 0.5, "payer_p_cut_min": {"B": 0.9}}, payers=payers)
    assert base["alerts_per_1000"] == 1000.0 and strict["alerts_per_1000"] == 500.0


def test_old_thresholds_without_payer_map_still_work():
    out = evaluate_policy(np.ones(10), np.full(10, 0.7), np.full(10, 1000.0), CFG_P, {"p_cut_min": 0.5})
    assert out["alerts_per_1000"] == 1000.0
