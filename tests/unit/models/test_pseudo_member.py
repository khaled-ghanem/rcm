import numpy as np
import pandas as pd
import pytest

from rcm.models import metrics as M
from rcm.models.pseudo_member import (
    KEY_COLUMNS,
    evaluate_feature_gain,
    key_diagnostics,
    pseudo_member_key,
    repeat_features,
)


def visits(rows):
    frame = pd.DataFrame(rows, columns=["person", "when", "request"])
    frame["event_dt"] = pd.to_datetime(frame["when"])
    frame["request_key"] = frame["request"]
    return frame


def features(rows):
    frame = visits(rows)
    out = repeat_features(frame, frame["person"].where(frame["person"].notna()))
    return out


def test_key_is_stable_and_missing_when_any_part_is_missing():
    frame = pd.DataFrame({"company_name": ["A", "A", "A"], "grade_key": ["g", "g", "g"], "age": [30.0, 30.0, np.nan],
                          "department": ["d", "d", "d"]})
    key = pseudo_member_key(frame)
    assert key.iloc[0] == key.iloc[1] and key.iloc[2] is np.nan or pd.isna(key.iloc[2])
    assert pseudo_member_key(frame.assign(age=[31.0, 30.0, 30.0])).iloc[0] != key.iloc[0]


def test_key_needs_its_columns():
    with pytest.raises(KeyError):
        pseudo_member_key(pd.DataFrame({"company_name": ["A"]}))


def test_only_strictly_earlier_requests_count():
    out = features([
        ("p", "2025-01-01 10:00", "R1"),
        ("p", "2025-01-01 10:00", "R1"),  # same request: lines never count for each other
        ("p", "2025-01-05 09:00", "R2"),
        ("p", "2025-01-30 09:00", "R3"),  # R1 and R2 are both more than 14 days old
    ])
    assert out["pm_prior_requests_14d"].tolist() == [0, 0, 1, 0]
    assert out["pm_prior_lines_14d"].tolist() == [0, 0, 2, 0]
    assert out["pm_days_since_last"].iloc[0] != out["pm_days_since_last"].iloc[0]  # NaN: no earlier request
    assert out["pm_days_since_last"].iloc[2] == pytest.approx(3 + 23 / 24)
    assert out["pm_days_since_last"].iloc[3] == pytest.approx(25.0)


def test_window_edge_is_inclusive_and_future_never_leaks():
    out = features([("p", "2025-01-01 00:00", "R1"), ("p", "2025-01-15 00:00", "R2"), ("p", "2025-01-15 00:01", "R3")])
    # R2 is exactly 14 days after R1: counted. R3 is one minute later: R1 has just left the window, R2 is in.
    assert out["pm_prior_requests_14d"].tolist() == [0, 1, 1]
    reversed_order = features([("p", "2025-01-15 00:01", "R3"), ("p", "2025-01-15 00:00", "R2"), ("p", "2025-01-01 00:00", "R1")])
    assert reversed_order["pm_prior_requests_14d"].tolist() == [1, 1, 0]  # input order does not matter, time does


def test_different_people_do_not_mix():
    out = features([("a", "2025-01-01", "R1"), ("b", "2025-01-02", "R2"), ("a", "2025-01-03", "R3")])
    assert out["pm_prior_requests_14d"].tolist() == [0, 0, 1]


def test_rows_without_key_or_time_get_no_history():
    frame = visits([("a", "2025-01-01", "R1"), (None, "2025-01-02", "R2"), ("a", None, "R3")])
    out = repeat_features(frame, frame["person"])
    assert out["pm_key_known"].tolist() == [1, 0, 1]
    assert out["pm_prior_requests_14d"].tolist() == [0, 0, 0]
    assert out["pm_days_since_last"].isna().all()


def test_empty_input():
    frame = visits([("a", "2025-01-01", "R1")]).iloc[0:0]
    assert repeat_features(frame, frame["person"]).empty


def test_scales_to_many_lines_quickly():
    rng = np.random.default_rng(0)
    n = 200_000
    frame = pd.DataFrame({"event_dt": pd.Timestamp("2025-01-01") + pd.to_timedelta(rng.integers(0, 300 * 1440, n), unit="m"),
                          "request_key": rng.integers(0, 80_000, n).astype(str)})
    key = pd.Series(rng.integers(0, 2_000, n).astype(str))
    out = repeat_features(frame, key)
    assert len(out) == n and out["pm_prior_requests_14d"].max() >= 0


def test_key_diagnostics_show_collisions():
    frame = visits([("a", "2025-01-01", f"R{i}") for i in range(30)] + [("b", "2025-01-01", "S1")])
    diag = key_diagnostics(frame, frame["person"])
    assert diag["n_keys"] == 2 and diag["requests_per_key_p95"] > 20 and diag["share_of_keys_with_one_request"] == 0.5
    assert key_diagnostics(frame, pd.Series(np.nan, index=frame.index)) == {"key_coverage": 0.0}


def test_paired_delta_is_zero_for_identical_models_and_positive_for_better_one():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 600)
    good = y * 0.6 + rng.random(600) * 0.5
    noise = rng.random(600)
    groups = np.arange(600) // 2
    same = M.paired_bootstrap_delta(y, good, good, groups, M.pr_auc, n_boot=50)
    assert same == (0.0, 0.0, 0.0)
    delta, low, high = M.paired_bootstrap_delta(y, good, noise, groups, M.pr_auc, n_boot=50)
    assert delta > 0 and low > 0 and high >= delta - 1e-9
    assert all(np.isnan(v) for v in M.paired_bootstrap_delta([], [], [], [], M.pr_auc))


def test_feature_gain_runs_end_to_end_and_a_useless_feature_does_not_help(partitions, clean_synth):
    junk = pd.DataFrame({"pm_noise": np.random.default_rng(0).random(len(clean_synth))}, index=clean_synth.index)
    result = evaluate_feature_gain(partitions, junk, {"max_rounds": 40, "min_data_in_leaf": 30}, seeds=(1,), n_boot=30)
    assert result["extra_columns"] == ["pm_noise"] and result["valid_rows_with_feature"] == 1.0
    low, high = result["pr_auc"]["ci95"]
    assert low <= result["pr_auc"]["delta"] <= high and low < 0.02


def test_key_columns_exist_in_the_cleaned_frame(clean_synth):
    assert set(KEY_COLUMNS) <= set(clean_synth.columns)


def test_threshold_at_precision():
    y, p = [1, 1, 0, 1, 0, 0], [0.9, 0.8, 0.7, 0.6, 0.5, 0.1]
    assert M.threshold_at_precision(y, p, 0.7) == 0.6  # top-4 has precision 0.75, top-5 has 0.6
    assert np.isnan(M.threshold_at_precision([0, 0], [0.5, 0.4], 0.7)) and np.isnan(M.threshold_at_precision([], [], 0.7))
    assert np.isnan(M.threshold_at_precision([0, 1], [0.9, 0.1], 0.99))


def test_subset_recall_uses_one_operating_point_for_both_models():
    from rcm.models.pseudo_member import subset_recalls

    valid = pd.DataFrame({"y_cut": [1, 1, 1, 1, 0, 0, 0, 0],
                          "reason_group": ["history_dependent", "history_dependent", "medical_necessity", "medical_necessity",
                                           "not_cut", "not_cut", "not_cut", "not_cut"]})
    base = np.array([0.9, 0.1, 0.8, 0.7, 0.3, 0.2, 0.2, 0.1])
    better = np.array([0.9, 0.85, 0.8, 0.7, 0.3, 0.2, 0.2, 0.1])  # the feature rescues the second history line
    out = subset_recalls(valid, base, better, has_key=np.ones(8, dtype=bool))
    assert out["history_dependent"]["recall_base"] == 0.5 and out["history_dependent"]["recall_with_feature"] == 1.0
    assert out["history_dependent"]["delta"] == 0.5 and out["key_available"]["n"] == 4


def test_subset_recall_without_reason_group_or_positives():
    from rcm.models.pseudo_member import subset_recalls

    valid = pd.DataFrame({"y_cut": [0, 0, 0]})
    out = subset_recalls(valid, np.array([0.1, 0.2, 0.3]), np.array([0.1, 0.2, 0.3]), np.ones(3, dtype=bool))
    assert "history_dependent" not in out and out["key_available"]["n"] == 0
    assert np.isnan(out["key_available"]["recall_base"])


def gain(delta, low, history_delta=0.0, history_n=1000):
    return {"pr_auc": {"delta": delta, "ci95": [low, delta + 0.001]},
            "subsets": {"history_dependent": {"n": history_n, "delta": history_delta}}}


def test_verdict_needs_practical_size_not_only_significance():
    from rcm.models.pseudo_member import verdict

    assert verdict(gain(0.0013, 0.0005)) == "statistically positive but too small to justify a history store"  # the real result
    assert verdict(gain(0.02, 0.01)) == "worth a history store"
    assert verdict(gain(-0.001, -0.003)) == "not shown to help on the later months"
    assert "history-dependent cuts only" in verdict(gain(0.001, 0.0002, history_delta=0.2))
    assert verdict(gain(0.001, 0.0002, history_delta=0.2, history_n=50)).startswith("statistically positive")
    assert verdict({"pr_auc": {"delta": 0.0, "ci95": [-0.1, 0.1]}}) == "not shown to help on the later months"
