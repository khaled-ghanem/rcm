import pandas as pd
import pytest

from rcm.data.privacy import suppress_small_cells
from rcm.data.schema import SchemaError, assert_no_leakage, require_columns
from rcm.data.targets import build_targets
from rcm.platform.hashing import hash_identifier


def test_targets_mapping():
    df = pd.DataFrame({"outcome": ["approved_full", "approved_partial", "rejected"]})
    t = build_targets(df)
    assert t["y3"].tolist() == [0, 1, 2]
    assert t["y_cut"].tolist() == [0, 1, 1]
    assert t["y_rej"].tolist() == [0, 0, 1]


def test_targets_unknown_outcome_raises():
    with pytest.raises(SchemaError):
        build_targets(pd.DataFrame({"outcome": ["approved_full", "unknown"]}))


def test_targets_empty_frame():
    t = build_targets(pd.DataFrame({"outcome": pd.Series([], dtype=object)}))
    assert len(t) == 0


def test_require_columns_reports_missing():
    with pytest.raises(SchemaError, match="b"):
        require_columns(pd.DataFrame({"a": [1]}), ("a", "b"), "ctx")


def test_assert_no_leakage():
    assert_no_leakage(["payer", "service_key"])
    with pytest.raises(SchemaError, match="approved_amount"):
        assert_no_leakage(["payer", "approved_amount"])


def test_hash_is_stable_and_keyed():
    assert hash_identifier("a", "s1") == hash_identifier("a", "s1")
    assert hash_identifier("a", "s1") != hash_identifier("a", "s2")
    assert hash_identifier("a", "s1") != hash_identifier("b", "s1")


def test_suppress_small_cells():
    t = pd.DataFrame({"k": ["x", "y"], "n": [5, 50]})
    assert suppress_small_cells(t, "n", 20)["k"].tolist() == ["y"]
    with pytest.raises(KeyError):
        suppress_small_cells(t, "missing")
