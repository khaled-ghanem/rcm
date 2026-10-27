from rcm.models.measured import holdout, measured_for


def test_the_hold_out_is_read_from_the_model_metrics():
    metrics = {"valid": {"cut": {"n": 319483}, "policy": {"precision": 0.736257, "recall": 0.459943, "alerts_per_1000": 159.04}}}
    assert holdout(metrics) == {"lines": 319483, "precision": 0.7363, "recall": 0.4599, "alert_share": 0.159}
    assert holdout({}) is None and holdout(None) is None and holdout({"valid": {"cut": {"n": 5}}}) is None
    assert measured_for(None, "demo") is None  # no model loaded: nothing to show
    nan = {"valid": {"cut": {"n": 10}, "policy": {"precision": float("nan"), "recall": 0.0, "alerts_per_1000": 0.0}}}
    assert holdout(nan) is None  # no alerts at the policy: not a number to show (nor to send as JSON)
