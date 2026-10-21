import dataclasses
import shutil
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from rcm.adapters.canonical import CanonicalLine, CanonicalRequest
from rcm.data.dataset import Partitions
from rcm.models.reason import (
    FAMILIES,
    GROUP_FOR_FAMILY,
    REASON_MIN_P,
    ReasonTrainingError,
    cut_reason_shares,
    evaluate_reason,
    load_reason,
    reason_rows,
    save_reason,
    train_reason,
)
from rcm.models.registry import Registry, RegistryError
from rcm.models.service import ScoringService

FAMILY_BY_CATEGORY = {"INVESTIGATIONS": "MN", "PHARMACY": "CV", "OTHER PROCEDURES": "BE"}


def with_families(frame: pd.DataFrame, seed: int) -> pd.DataFrame:
    """Give every cut line a family that depends on its service category 80% of the time."""
    rng = np.random.default_rng(seed)
    out = frame.copy()
    base = out["service_category"].map(FAMILY_BY_CATEGORY).fillna("MN")
    noise = pd.Series(rng.choice(["SE", "AD"], len(out)), index=out.index)
    chosen = base.where(rng.random(len(out)) < 0.8, noise)
    out["chi_family"] = chosen.where(out["y_cut"] == 1)
    # MN has two frequent sub-codes and one rare one; every other family has a single frequent code
    sub = pd.Series(rng.choice(["1", "2", "9"], len(out), p=[0.55, 0.40, 0.05]), index=out.index)
    out["chi_code"] = (chosen + "-1-" + sub.where(chosen == "MN", "1")).where(out["y_cut"] == 1)
    out["reason_group"] = out["chi_family"].map(GROUP_FOR_FAMILY).where(out["y_cut"] == 1, "not_cut")
    # 15% of the cut lines carry a history-dependent code: they must never be trained on
    history = (out["y_cut"] == 1) & (rng.random(len(out)) < 0.15)
    out.loc[history, "reason_group"] = "history_dependent"
    return out


@pytest.fixture(scope="module")
def labelled(partitions):
    return Partitions(**{f.name: with_families(getattr(partitions, f.name), i) for i, f in enumerate(dataclasses.fields(partitions))})


@pytest.fixture(scope="module")
def trained(labelled):
    return train_reason(labelled, {"max_rounds": 60, "min_data_in_leaf": 20}, seeds=(1, 2), min_subcode_support=30)


def test_only_cut_lines_with_a_known_family_are_used(labelled):
    rows = reason_rows(labelled.fit)
    assert (rows["y_cut"] == 1).all() and rows["chi_family"].isin(FAMILIES).all()
    other = labelled.fit.assign(chi_family="ZZ")
    assert reason_rows(other).empty


def test_model_beats_the_majority_baseline(trained):
    metrics = trained[1]
    assert metrics["n"] > 50 and metrics["accuracy"] > metrics["majority_accuracy"]
    assert 0 <= metrics["macro_f1"] <= 1 and metrics["train_rows"]["fit"] >= 200


def test_probabilities_cover_all_classes_and_families_and_sum_to_one(trained, labelled):
    model = trained[0]
    sample = labelled.valid.head(40)
    proba, families = model.predict_proba(sample), model.family_proba(sample)
    assert list(proba.columns) == list(model.classes) and np.allclose(proba.sum(axis=1), 1.0)
    assert list(families.columns) == list(FAMILIES) and np.allclose(families.sum(axis=1), 1.0)
    assert model.predict_proba(labelled.valid.iloc[0:0]).empty and model.family_proba(labelled.valid.iloc[0:0]).empty


def test_frequent_subcodes_get_a_class_and_rare_ones_fall_into_other(trained):
    classes = set(trained[0].classes)
    assert {"MN-1-1", "MN-1-2", "MN-other"} <= classes  # MN-1-9 is rare: it must not have its own class
    assert "MN-1-9" not in classes and {"CV-1-1", "SE-1-1", "AD-1-1"} & classes
    assert trained[0].kept_codes == frozenset(c for c in classes if not c.endswith("-other"))


def test_subcode_support_threshold_is_respected(labelled):
    model, metrics = train_reason(labelled, {"max_rounds": 30}, seeds=(1,), min_subcode_support=10**9)
    assert all(c.endswith("-other") for c in model.classes) and metrics["min_subcode_support"] == 10**9


def test_labels_fall_back_to_family_without_a_chi_code_column(labelled):
    from rcm.models.reason import reason_labels

    rows = reason_rows(labelled.fit).drop(columns=["chi_code"])
    assert reason_labels(rows, frozenset({"MN-1-1"})).str.endswith("-other").all()


def test_family_is_reported_only_when_confident(trained, labelled):
    top = trained[0].top(labelled.valid.head(200))
    reported = top["reason_family"].notna()
    assert (top.loc[reported, "reason_p"] >= REASON_MIN_P).all() and (top.loc[~reported, "reason_p"] < REASON_MIN_P).all()
    assert top["reason_family"].dropna().isin(FAMILIES).all()
    assert trained[0].top(labelled.valid.iloc[0:0]).empty


def test_subcode_is_reported_only_for_a_reported_family_and_only_when_it_is_clear(trained, labelled):
    top = trained[0].top(labelled.valid.head(400))
    coded = top["reason_code"].notna()
    assert top.loc[coded, "reason_family"].notna().all() and (top.loc[coded, "reason_code_p"] >= REASON_MIN_P).all()
    assert not top["reason_code"].dropna().str.endswith("-other").any()
    assert (top.loc[coded, "reason_code"].str.split("-").str[0] == top.loc[coded, "reason_family"]).all()
    assert top.loc[~coded, "reason_code_p"].isna().all()


def test_a_family_never_seen_in_training_gets_zero(labelled):
    only_three = Partitions(**{f.name: _drop_families(getattr(labelled, f.name)) for f in dataclasses.fields(labelled)})
    model, _ = train_reason(only_three, {"max_rounds": 30}, seeds=(1,))
    proba = model.family_proba(only_three.valid.head(5))
    assert (proba[["SE", "AD"]] == 0).all().all() and {c.split("-")[0] for c in model.classes} == {"MN", "CV", "BE"}


def _drop_families(frame):
    return frame.assign(chi_family=frame["chi_family"].where(~frame["chi_family"].isin(["SE", "AD"])))


def test_training_refuses_too_little_or_single_class_data(labelled):
    tiny = dataclasses.replace(labelled, fit=labelled.fit.head(300))
    with pytest.raises(ReasonTrainingError):
        train_reason(tiny)
    single = Partitions(**{f.name: getattr(labelled, f.name).assign(chi_family="MN") for f in dataclasses.fields(labelled)})
    with pytest.raises(ReasonTrainingError):
        train_reason(single)


def test_evaluate_reason_on_empty_frame(trained, labelled):
    assert evaluate_reason(trained[0], labelled.valid.iloc[0:0]) == {"n": 0}


def test_save_and_load_give_identical_predictions(trained, labelled, tmp_path):
    registry = Registry(tmp_path)
    version = save_reason(registry, *trained)
    registry.set_alias("reason", version, "production")
    loaded = load_reason(registry, "production")
    sample = labelled.valid.head(30)
    pd.testing.assert_frame_equal(trained[0].predict_proba(sample), loaded.predict_proba(sample))
    assert loaded.classes == trained[0].classes


def test_loading_without_a_reason_model_raises_registry_error(tmp_path):
    with pytest.raises(RegistryError):
        load_reason(Registry(tmp_path))


@pytest.fixture(scope="module")
def service_with_reason(registry_with_models, trained, tmp_path_factory):
    root = tmp_path_factory.mktemp("reg") / "r"
    shutil.copytree(registry_with_models.root, root)
    registry = Registry(root)
    save_reason(registry, *trained)
    return ScoringService(registry, None, alias="latest")


def risky_line():
    return CanonicalLine(line_id="L1", request_id="R1", request_datetime=datetime(2025, 5, 3, 10, 0), payer="BUPA ARABIA - NCCI",
                         service_category="Investigations", service_code="FMLAB-2023", service_name="CREATININE ( SERUM )",
                         quantity=1, amount=900_000.0)


def test_service_reports_a_family_for_flagged_lines(service_with_reason):
    result = service_with_reason.score_request(CanonicalRequest(tenant_id="t", lines=[risky_line()])).lines[0]
    assert result.light in {"yellow", "red"}
    assert result.reason_family in FAMILIES and 0 <= result.reason_p <= 1


def test_service_without_reason_model_leaves_family_empty(registry_with_models):
    svc = ScoringService(registry_with_models, None, alias="latest")
    result = svc.score_request(CanonicalRequest(tenant_id="t", lines=[risky_line()])).lines[0]
    assert svc.reason is None and result.reason_family is None and result.reason_p is None


def test_green_lines_get_no_family(service_with_reason):
    line = risky_line().model_copy(update={"amount": 67.25})
    result = service_with_reason.score_request(CanonicalRequest(tenant_id="t", lines=[line])).lines[0]
    if result.light == "green":
        assert result.reason_family is None


def test_history_dependent_and_mismatched_lines_are_never_trained_on(labelled):
    rows = reason_rows(labelled.fit)
    assert (rows["reason_group"] != "history_dependent").all()
    assert (rows["chi_family"].map(GROUP_FOR_FAMILY) == rows["reason_group"]).all()
    mixed = labelled.fit.assign(reason_group="medical_necessity", chi_family="CV")  # first code CV but group says MN
    assert reason_rows(mixed).empty
    free_text = labelled.fit.assign(reason_group="free_text_only")
    assert reason_rows(free_text).empty


def test_report_states_how_much_history_dependent_cuts_limit_the_model(trained):
    metrics = trained[1]
    assert 0.05 < metrics["history_dependent_share_of_coded_cuts"] < 0.30
    assert metrics["cut_reason_shares"]["history_dependent"] > 0.05
    assert abs(sum(metrics["cut_reason_shares"].values()) - 1.0) < 1e-9


def test_per_code_metrics_cover_every_class(trained):
    rows = {r["code"]: r for r in trained[1]["per_code"]}
    assert set(rows) == set(trained[0].classes)
    assert all(0 <= r["precision"] <= 1 and 0 <= r["recall"] <= 1 for r in rows.values())
    assert 0 <= trained[1]["code_accuracy"] <= 1 and 0 <= trained[1]["code_reported_share"] <= 1


def test_per_family_metrics_cover_every_trained_family(trained):
    rows = {r["family"]: r for r in trained[1]["per_family"]}
    assert set(rows) == {c.split("-")[0] for c in trained[0].classes}
    assert all(0 <= r["precision"] <= 1 and 0 <= r["recall"] <= 1 and r["support"] > 0 for r in rows.values())


def test_cut_reason_shares_edge_cases():
    import pandas as pd

    assert cut_reason_shares(pd.DataFrame({"y_cut": [0, 0], "reason_group": ["not_cut", "not_cut"]})) == {}
    out = cut_reason_shares(pd.DataFrame({"y_cut": [1, 1, 1, 0], "reason_group": ["a", "a", "b", "not_cut"]}))
    assert out == {"a": 2 / 3, "b": 1 / 3}


def test_report_section_renders_ceiling_and_families(trained):
    from rcm.models.evaluation import render_reason_section

    text = render_reason_section(trained[1])
    assert "History-dependent codes are" in text and "Per family" in text and "MN" in text
    assert "Per sub-code" in text and "MN-1-1" in text
    assert "no evaluable lines" in render_reason_section({"n": 0})


def test_class_weights_are_balanced_by_power_and_mean_one():
    from rcm.models.reason import class_weights

    labels = pd.Series(["A"] * 90 + ["B"] * 10)
    assert class_weights(labels, 0.0) is None
    w = class_weights(labels, 0.5)
    assert w.mean() == pytest.approx(1.0) and w[95] > w[0]
    full = class_weights(labels, 1.0)
    assert full[95] / full[0] == pytest.approx(9.0) and w[95] / w[0] == pytest.approx(3.0)  # sqrt of the balanced ratio


def test_weighted_training_runs_and_keeps_probabilities_valid(labelled):
    model, metrics = train_reason(labelled, {"max_rounds": 40, "min_data_in_leaf": 20}, seeds=(1,), min_subcode_support=30, weight_power=0.5)
    assert metrics["weight_power"] == 0.5
    proba = model.predict_proba(reason_rows(labelled.valid).head(50))
    assert np.allclose(proba.sum(axis=1), 1.0)


def test_family_thresholds_gate_what_is_shown(trained, labelled):
    model, metrics = trained
    assert set(model.family_min_p) == {c.split("-", 1)[0] for c in model.classes}
    assert all(v >= 0.3 for v in model.family_min_p.values())
    assert set(metrics["family_min_p"]) == set(model.family_min_p)
    rows = reason_rows(labelled.valid).head(200)
    original = dict(model.family_min_p)
    try:
        model.family_min_p = {f: float("inf") for f in original}  # nothing is reliable: nothing is shown
        assert model.top(rows)["reason_family"].isna().all()
        model.family_min_p = {f: 0.0 for f in original}  # floor is REASON_MIN_P
        assert model.top(rows)["reason_family"].notna().any()
        assert model.threshold_for("MN") == REASON_MIN_P and model.threshold_for("NEW") == REASON_MIN_P
    finally:
        model.family_min_p = original


def test_family_thresholds_survive_save_and_load(trained, tmp_path):
    model, metrics = trained
    registry = Registry(tmp_path / "r")
    version = save_reason(registry, model, metrics)
    registry.set_alias("reason", version, "production")
    assert load_reason(registry).family_min_p == model.family_min_p


def test_code_thresholds_cover_every_code_class_and_gate_what_is_shown(trained, labelled):
    model, metrics = trained
    codes = {c for c in model.classes if not c.endswith("-other")}
    assert set(model.code_min_p) == codes and set(metrics["code_min_p"]) == codes
    rows = reason_rows(labelled.valid).head(300)
    original = dict(model.code_min_p)
    try:
        model.code_min_p = {c: float("inf") for c in codes}  # no code is reliable: families only
        out = model.top(rows)
        assert out["reason_code"].isna().all() and out["reason_family"].notna().any()
        model.code_min_p = {c: 0.0 for c in codes}  # floor is REASON_MIN_P
        assert model.top(rows)["reason_code"].notna().any()
        assert model.code_threshold_for("XX-9-9") == REASON_MIN_P
    finally:
        model.code_min_p = original


def test_a_shown_code_always_belongs_to_the_shown_family(trained, labelled):
    out = trained[0].top(reason_rows(labelled.valid).head(300))
    shown = out.dropna(subset=["reason_code"])
    assert (shown["reason_code"].str.split("-").str[0] == shown["reason_family"]).all()


def test_code_thresholds_survive_save_and_load(trained, tmp_path):
    model, metrics = trained
    registry = Registry(tmp_path / "r2")
    version = save_reason(registry, model, metrics)
    registry.set_alias("reason", version, "production")
    assert load_reason(registry).code_min_p == model.code_min_p


def test_model_saved_before_code_thresholds_still_loads(trained, tmp_path):
    import json

    model, metrics = trained
    registry = Registry(tmp_path / "r3")
    version = save_reason(registry, model, metrics)
    registry.set_alias("reason", version, "production")
    meta = registry.version_dir("reason", "production") / "metadata.json"
    data = json.loads(meta.read_text("utf-8"))
    data.pop("code_min_p")
    meta.write_text(json.dumps(data), "utf-8")
    assert load_reason(registry).code_min_p == {}
