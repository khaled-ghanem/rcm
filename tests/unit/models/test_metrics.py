import numpy as np

from rcm.models import metrics as m


def test_pr_auc_perfect_and_degenerate():
    assert m.pr_auc([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9]) == 1.0
    assert np.isnan(m.pr_auc([1, 1], [0.2, 0.3]))
    assert np.isnan(m.pr_auc([], []))


def test_ece_perfectly_calibrated_and_worst():
    assert m.expected_calibration_error([0, 1], [0.0, 1.0]) == 0.0
    assert m.expected_calibration_error([1, 1], [0.0, 0.0]) == 1.0
    assert np.isnan(m.expected_calibration_error([], []))


def test_recall_at_precision_hand_example():
    y = [1, 1, 0, 1, 0, 0]
    p = [0.9, 0.8, 0.7, 0.6, 0.5, 0.4]
    assert m.recall_at_precision(y, p, 1.0) == 2 / 3
    assert m.recall_at_precision(y, p, 0.75) == 1.0
    assert m.recall_at_precision([0, 0, 1], [0.9, 0.8, 0.1], 0.9) == 0.0
    assert np.isnan(m.recall_at_precision([0, 0], [0.1, 0.2], 0.5))


def test_lift_top_decile():
    y = np.array([1] * 10 + [0] * 90)
    p = np.array([1.0] * 10 + [0.0] * 90)
    assert m.lift_at_top(y, p, 0.1) == 10.0
    assert np.isnan(m.lift_at_top([0, 0], [0.1, 0.2]))


def test_calibration_table_counts():
    t = m.calibration_table([0, 1, 1, 0], [0.05, 0.95, 0.9, 0.1], bins=10)
    assert t["n"].sum() == 4


def test_logloss_and_brier_clip_extremes():
    assert np.isfinite(m.logloss([0, 1], [0.0, 1.0]))
    assert m.brier([0, 1], [0.0, 1.0]) == 0.0
    assert np.isnan(m.brier([], []))


def test_grouped_bootstrap_is_deterministic_and_ordered():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 400)
    p = np.clip(y * 0.3 + rng.random(400) * 0.7, 0, 1)
    groups = np.repeat(np.arange(100), 4)
    a = m.grouped_bootstrap_ci(y, p, groups, m.pr_auc, n_boot=50)
    assert a == m.grouped_bootstrap_ci(y, p, groups, m.pr_auc, n_boot=50)
    assert a[0] <= m.pr_auc(y, p) <= a[1] or abs(a[0] - a[1]) < 0.2
    assert all(np.isnan(v) for v in m.grouped_bootstrap_ci([], [], [], m.pr_auc))


def test_evaluate_binary_keys():
    out = m.evaluate_binary([0, 1, 0, 1], [0.1, 0.9, 0.2, 0.8])
    assert {"pr_auc", "ece", "recall_at_p70", "lift_top_decile", "n"} <= set(out)
