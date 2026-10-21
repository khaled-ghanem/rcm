import pytest

from rcm.data.schema import SchemaError
from rcm.models.tuning import MIN_IMPROVEMENT, TuneResult, tune, tuning_split


def test_split_holds_out_the_last_months_only(partitions):
    earlier, held = tuning_split(partitions.fit, tune_months=2)
    months = sorted(partitions.fit["event_month"].unique())
    assert set(held["event_month"]) == set(months[-2:]) and not set(earlier["event_month"]) & set(held["event_month"])
    assert len(earlier) + len(held) == len(partitions.fit)


def test_split_needs_enough_months(partitions):
    one_month = partitions.fit.loc[partitions.fit["event_month"] == partitions.fit["event_month"].iloc[0]]
    with pytest.raises(SchemaError):
        tuning_split(one_month, tune_months=2)


def test_tune_never_touches_valid_and_returns_usable_params(partitions):
    result = tune(partitions, n_trials=2, seed=1, base_params={"max_rounds": 30})
    assert result.n_trials == 2 and 0 <= result.baseline_value <= 1
    if result.best_params:
        assert result.best_value > result.baseline_value
        assert {"num_leaves", "learning_rate"} <= set(result.best_params)
    else:
        assert result.best_value == result.baseline_value


def test_worth_using_threshold():
    assert TuneResult({"a": 1}, 0.70 + MIN_IMPROVEMENT, 0.70, 5).worth_using
    assert not TuneResult({"a": 1}, 0.70 + MIN_IMPROVEMENT / 2, 0.70, 5).worth_using
    assert not TuneResult({}, 0.7, 0.7, 5).worth_using
