import numpy as np
import pandas as pd

from rcm.data.claims_parser import LEAKY_COLUMNS
from rcm.data.schema import SchemaError
from rcm.features.pipeline import FeaturePipeline
from rcm.features.spec import FEATURES, feature_names

FORBIDDEN_COLUMNS = {"train_eligible", "exclude_reason", "split", "outcome", "y3", "y_cut", "y_rej"}


def test_spec_sources_disjoint_from_leaky_columns():
    for spec in FEATURES:
        assert not set(spec.sources) & set(LEAKY_COLUMNS), spec.name


def test_feature_names_exclude_labels_and_bookkeeping():
    assert not set(feature_names()) & (FORBIDDEN_COLUMNS | set(LEAKY_COLUMNS))


def test_matrix_unchanged_when_every_leaky_column_is_scrambled(partitions):
    train = partitions.fit
    pipeline = FeaturePipeline().fit(train, train["y_cut"])
    before = pipeline.transform(partitions.valid)
    scrambled = partitions.valid.copy()
    rng = np.random.default_rng(0)
    for col in LEAKY_COLUMNS:
        if col in scrambled.columns:
            scrambled[col] = rng.permutation(scrambled[col].to_numpy())
    pd.testing.assert_frame_equal(before, pipeline.transform(scrambled))


def test_matrix_unchanged_when_leaky_columns_are_dropped(partitions):
    train = partitions.fit
    pipeline = FeaturePipeline().fit(train, train["y_cut"])
    before = pipeline.transform(partitions.valid)
    stripped = partitions.valid.drop(columns=[c for c in LEAKY_COLUMNS if c in partitions.valid.columns])
    pd.testing.assert_frame_equal(before, pipeline.transform(stripped))


def test_matrix_has_no_bookkeeping_columns(partitions):
    matrix = FeaturePipeline().fit_transform(partitions.fit, partitions.fit["y_cut"])
    assert not set(matrix.columns) & FORBIDDEN_COLUMNS


def test_schema_error_type_is_exported():
    assert issubclass(SchemaError, ValueError)
