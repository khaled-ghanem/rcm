import pytest

from rcm.data.claims_parser import LEAKY_COLUMNS
from rcm.features.spec import ALL_GROUPS, FEATURES, feature_names, get_features, names_of_kind


def test_no_duplicate_names():
    names = [f.name for f in FEATURES]
    assert len(names) == len(set(names))


def test_groups_are_known():
    assert {f.group for f in FEATURES} <= set(ALL_GROUPS)


def test_no_feature_reads_a_leaky_column():
    for spec in FEATURES:
        assert not set(spec.sources) & set(LEAKY_COLUMNS), spec.name


def test_get_features_filters_and_preserves_order():
    assert feature_names(["request"])[0] == "n_lines_in_request"
    assert all(f.group == "price" for f in get_features(["price"]))


def test_unknown_group_raises():
    with pytest.raises(ValueError):
        get_features(["nope"])


def test_names_of_kind():
    assert "payer" in names_of_kind("cat")
    assert "payer" not in names_of_kind("num")
