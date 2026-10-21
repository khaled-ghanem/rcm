import json

import numpy as np
import pandas as pd
import pytest

from rcm.features.spec import feature_names
from rcm.models.explain_model import (
    DISPLAY_FEATURES,
    FEATURE_LABELS,
    contributions,
    label_for,
    missing_labels,
    top_factors,
)
from rcm.models.predict import OUTPUT_COLUMNS, Predictor, route_lines
from rcm.models.registry import REQUIRED_METADATA_KEYS, Registry, RegistryError


def test_registry_roundtrip_and_metadata(registry_with_models):
    loaded = registry_with_models.load("full")
    assert set(REQUIRED_METADATA_KEYS) <= set(loaded.metadata)
    assert len(loaded.metadata["p_cut_histogram"]) == 20
    assert loaded.model.pipeline.columns == loaded.metadata["feature_names"]
    assert "p_cut_min" in loaded.thresholds
    assert loaded.service_code_map == {"X": "Y"}
    assert set(registry_with_models.list_models()) == {"full", "no_clinical"}


def test_alias_and_unknown(registry_with_models):
    version = registry_with_models.resolve("full", "latest")
    registry_with_models.set_alias("full", version, "production")
    assert registry_with_models.resolve("full", "production") == version
    with pytest.raises(RegistryError):
        registry_with_models.set_alias("full", "nope", "x")
    with pytest.raises(RegistryError):
        registry_with_models.resolve("full", "nope")
    with pytest.raises(RegistryError):
        registry_with_models.resolve("ghost")


def test_load_rejects_changed_feature_list(registry_with_models):
    version = registry_with_models.resolve("no_clinical")
    path = registry_with_models.root / "no_clinical" / version / "metadata.json"
    original = path.read_text()
    meta = json.loads(original)
    meta["feature_names"] = meta["feature_names"][:-1]
    path.write_text(json.dumps(meta))
    try:
        with pytest.raises(RegistryError, match="feature list"):
            registry_with_models.load("no_clinical", version)
    finally:
        path.write_text(original)


def test_empty_registry(tmp_path):
    assert Registry(tmp_path / "none").list_models() == {}


def test_routing_four_combinations():
    df = pd.DataFrame({
        "has_icd": [True, False, True, False], "has_text": [False, True, False, False],
        "clinical_defect": [False, False, True, False],
    })
    use_full, quality = route_lines(df)
    assert use_full.tolist() == [True, True, False, False]
    assert quality.tolist() == ["ok", "ok", "defect_month", "missing_fields"]


def test_predictor_output_shape_and_probabilities(predictor, partitions):
    out = predictor.predict_frame(partitions.valid)
    assert list(out.columns) == OUTPUT_COLUMNS and out.index.equals(partitions.valid.index)
    three = out[["p_approved", "p_partial", "p_reject"]]
    assert np.allclose(three.sum(axis=1), 1.0) and out["p_cut"].between(0, 1).all()
    assert set(out["model_used"]) <= {"full", "no_clinical"}


def test_predictor_parity_single_request_vs_batch(predictor, partitions):
    frame = partitions.valid
    batch = predictor.predict_frame(frame)
    key = frame["request_key"].dropna().iloc[10]
    alone = predictor.predict_frame(frame.loc[frame["request_key"] == key])
    pd.testing.assert_frame_equal(alone, batch.loc[alone.index], atol=1e-9, rtol=0)


def test_predictor_chunked_equals_unchunked(registry_with_models, partitions):
    frame = partitions.valid.head(800)
    big = Predictor(registry_with_models.load("full"), registry_with_models.load("no_clinical"), chunk_rows=10_000)
    small = Predictor(registry_with_models.load("full"), registry_with_models.load("no_clinical"), chunk_rows=50)
    pd.testing.assert_frame_equal(big.predict_frame(frame), small.predict_frame(frame), atol=1e-9, rtol=0)


def test_predictor_empty_frame(predictor, partitions):
    out = predictor.predict_frame(partitions.valid.iloc[:0])
    assert len(out) == 0 and list(out.columns) == OUTPUT_COLUMNS


def test_no_clinical_rows_use_the_reduced_model(predictor, partitions):
    frame = partitions.test_no_clinical
    assert (predictor.predict_frame(frame)["model_used"] == "no_clinical").all()


def test_alert_flags_are_boolean_and_aligned(predictor, partitions):
    frame = partitions.valid.head(300)
    flags = predictor.alert_flags(frame, predictor.predict_frame(frame))
    assert flags.dtype == bool and flags.index.equals(frame.index)


def test_labels_exist_for_every_feature():
    assert missing_labels() == [] and missing_labels("ar") == []
    assert DISPLAY_FEATURES and set(DISPLAY_FEATURES) <= set(feature_names())
    assert label_for("te_service", "ar") != label_for("te_service", "en")
    assert set(feature_names()) <= set(FEATURE_LABELS)


def test_contributions_sum_to_margin(registry_with_models, partitions):
    loaded = registry_with_models.load("full")
    features = loaded.model.pipeline.transform(partitions.valid.head(50))
    booster = loaded.model.boosters["cut"][0]
    contrib = booster.predict(features, num_iteration=booster.best_iteration, pred_contrib=True)
    margin = booster.predict(features, num_iteration=booster.best_iteration, raw_score=True)
    assert np.allclose(contrib.sum(axis=1), margin, atol=1e-6)
    assert list(contributions(loaded.model, features).columns) == list(features.columns)


def test_top_factors_shape(registry_with_models, partitions):
    loaded = registry_with_models.load("full")
    features = loaded.model.pipeline.transform(partitions.valid.head(5))
    factors = top_factors(loaded.model, features, k=3)
    assert len(factors) == 5 and all(len(f) <= 3 for f in factors)
    assert all({"label", "direction"} <= set(item) for f in factors for item in f)
    assert top_factors(loaded.model, features.iloc[:0]) == []


def test_top_factors_show_only_displayable_features_with_details(registry_with_models, partitions):
    loaded = registry_with_models.load("full")
    frame = partitions.valid.head(40)
    features = loaded.model.pipeline.transform(frame)
    factors = top_factors(loaded.model, features, k=3, lang="en", context=frame)
    flat = [f for row in factors for f in row]
    assert flat and all(f["feature"] in DISPLAY_FEATURES for f in flat)
    assert any(f["detail"] for f in flat)
    ar = top_factors(loaded.model, features, k=3, lang="ar", context=frame)
    assert {f["label"] for row in ar for f in row}.isdisjoint({f["label"] for row in factors for f in row})
