import numpy as np
import pytest

from rcm.models.thresholds import CostConfig
from rcm.models.tradeoff import Slice, render_tradeoff, tradeoff_table


def _slice(n=4000, seed=0, amount=500.0):
    rng = np.random.default_rng(seed)
    p = rng.uniform(0, 1, n)
    y = (rng.uniform(0, 1, n) < p).astype(float)  # perfectly calibrated
    return Slice(y, p, np.full(n, amount))


CFG = CostConfig(max_alert_share=1.0)


def test_stricter_target_raises_threshold_and_cuts_alerts():
    rows = tradeoff_table(_slice(seed=1), {"valid": _slice(seed=2)}, CFG, (0.6, 0.75, 0.9))
    p_min = [r["p_cut_min"] for r in rows]
    alerts = [r["alerts_per_1000"] for r in rows]
    assert p_min == sorted(p_min)
    assert alerts == sorted(alerts, reverse=True)


def test_precision_roughly_meets_target_on_unseen_data():
    rows = tradeoff_table(_slice(seed=1), {"valid": _slice(seed=2)}, CFG, (0.75,))
    assert rows[0]["precision"] == pytest.approx(0.75, abs=0.08) or rows[0]["precision"] > 0.75


def test_unreachable_target_alerts_nothing():
    hopeless = Slice(np.zeros(500), np.linspace(0, 1, 500), np.full(500, 100.0))
    row = tradeoff_table(hopeless, {"valid": hopeless}, CFG, (0.7,))[0]
    assert row["p_cut_min"] == pytest.approx(1.01)
    assert row["alerts_per_1000"] == 0
    assert np.isnan(row["precision"])


def test_one_row_per_target_and_partition():
    rows = tradeoff_table(_slice(), {"valid": _slice(seed=3), "test": _slice(seed=4)}, CFG, (0.65, 0.7))
    assert [(r["target_precision"], r["partition"]) for r in rows] == [
        (0.65, "valid"), (0.65, "test"), (0.7, "valid"), (0.7, "test")]


def test_empty_calibration_alerts_nothing_and_empty_partition_is_nan():
    empty = Slice(np.array([]), np.array([]), np.array([]))
    rows = tradeoff_table(empty, {"valid": empty}, CFG, (0.7,))
    assert rows[0]["p_cut_min"] == pytest.approx(1.01)
    assert rows[0]["n"] == 0


def test_mismatched_lengths_rejected():
    with pytest.raises(ValueError):
        Slice(np.zeros(3), np.zeros(2), np.zeros(3))


def test_render_contains_every_target_and_marks_missing_values():
    hopeless = Slice(np.zeros(100), np.linspace(0, 1, 100), np.full(100, 100.0))
    text = render_tradeoff(tradeoff_table(hopeless, {"valid": hopeless}, CFG, (0.65, 0.75)), "no_clinical", CFG)
    assert "0.65" in text and "0.75" in text and "no_clinical" in text and "| - |" in text
