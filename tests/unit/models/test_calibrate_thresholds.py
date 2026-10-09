import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from rcm.models.calibrate import Calibrators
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
    cfg = CostConfig(min_precision_yellow=0.75)
    y = np.array([1, 1, 1, 0, 0])
    p = np.array([0.9, 0.8, 0.7, 0.6, 0.5])
    assert choose_p_cut_min(y, p, cfg) == 0.6


def test_threshold_ties_are_not_split():
    cfg = CostConfig(min_precision_yellow=0.9)
    y = np.array([1, 0, 1, 1])
    p = np.array([0.9, 0.9, 0.5, 0.5])
    assert choose_p_cut_min(y, p, cfg) == 1.01


def test_threshold_extremes():
    cfg = CostConfig()
    assert choose_p_cut_min(np.array([]), np.array([]), cfg) == 1.01
    assert choose_p_cut_min(np.zeros(5), np.linspace(0, 1, 5), cfg) == 1.01
    assert choose_p_cut_min(np.ones(5), np.linspace(0, 1, 5), cfg) == 0.0


def test_choose_thresholds_signature_takes_calibration_arrays_only():
    import inspect

    assert list(inspect.signature(choose_thresholds).parameters) == ["y_calib", "p_calib", "cfg"]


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
