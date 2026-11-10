import numpy as np
import pandas as pd
import pytest

from rcm.data.dataset import Partitions
from rcm.models.text_supervised import (
    COLUMNS,
    N_FOLDS,
    build_doc_table,
    documents,
    targets,
    text_scores,
    time_folds,
)

ICD = ["R50.9 fever", "M54.5 low back pain", "J06.9 sore throat", "K29.7 gastritis", "N39.0 urinary infection"]


def make_frame(n, start="2025-01-01", seed=0, defect=False, start_id=0):
    rng = np.random.default_rng(seed)
    icd = rng.integers(0, len(ICD), n)
    service = rng.integers(0, 6, n)
    # service 0 with fever is cut for medical necessity; the rest is mostly fine
    cut = ((icd == 0) & (service == 0) & (rng.uniform(size=n) < 0.9)) | (rng.uniform(size=n) < 0.05)
    frame = pd.DataFrame({
        "icd_text": [ICD[i] for i in icd], "chief_complains": "pain for two days", "service_name": [f"service {s}" for s in service],
        "clinical_defect": defect, "y_cut": cut.astype(int),
        "chi_family": np.where(cut & (icd == 0) & (service == 0), "MN", np.where(cut, "CV", None)),
        "event_dt": pd.Timestamp(start) + pd.to_timedelta(np.arange(n) // 10, unit="h"),
        "request_key": [f"r{start_id + i // 3}" for i in range(n)],
    }, index=pd.RangeIndex(start_id, start_id + n))
    return frame


@pytest.fixture(scope="module")
def parts():
    fit, calib, valid = make_frame(3000, seed=1), make_frame(600, "2025-03-01", 2, start_id=10_000), make_frame(600, "2025-04-01", 3, start_id=20_000)
    return Partitions(fit=fit, calib=calib, valid=valid, test_no_clinical=valid.iloc[0:0])


def test_document_joins_the_three_fields_and_is_empty_for_unreliable_or_missing_clinical_text():
    df = pd.DataFrame({"icd_text": ["R50.9", "", "R50.9"], "chief_complains": ["Fever", None, "Fever"], "service_name": ["CBC", "CBC", "CBC"],
                       "clinical_defect": [False, False, True]})
    docs = documents(df)
    assert docs.iloc[0] == "r50.9 | fever | cbc"
    assert docs.iloc[1] == "" and docs.iloc[2] == ""  # nothing clinical / defect month: the service name alone is not a signal


def test_targets_mn_is_a_subset_of_cut():
    t = targets(make_frame(500))
    assert (t["mn"] <= t["cut"]).all() and t["mn"].sum() > 0


def test_time_folds_keep_requests_whole_and_are_ordered_in_time():
    df = make_frame(1000)
    folds = time_folds(df)
    assert set(folds) == set(range(N_FOLDS))
    assert (df.groupby("request_key").apply(lambda g: folds[df.index.get_indexer(g.index)].min() == folds[df.index.get_indexer(g.index)].max())).all()
    first_time = pd.Series(df["event_dt"].to_numpy()).groupby(folds).min().to_numpy()
    assert list(first_time) == sorted(first_time)


def test_scores_cover_every_row_with_text_and_are_probabilities(parts):
    scores = text_scores(parts)
    assert list(scores.columns) == list(COLUMNS.values())
    assert len(scores) == len(parts.fit) + len(parts.calib) + len(parts.valid)
    assert scores.notna().all().all() and scores.min().min() >= 0 and scores.max().max() <= 1


def test_scores_find_the_planted_pattern_on_unseen_rows(parts):
    scores = text_scores(parts).loc[parts.valid.index]
    planted = ((parts.valid["icd_text"] == ICD[0]) & (parts.valid["service_name"] == "service 0")).to_numpy()
    assert scores.loc[planted, COLUMNS["mn"]].mean() > 3 * scores.loc[~planted, COLUMNS["mn"]].mean()


def test_fit_scores_are_out_of_fold(parts):
    """A line's own label must not shape its score: flip every label of one fold and that fold's scores must not move."""
    folds = time_folds(parts.fit)
    base = text_scores(parts).loc[parts.fit.index, COLUMNS["cut"]].to_numpy()
    flipped_fit = parts.fit.copy()
    flipped_fit.loc[folds == 0, "y_cut"] = 1 - flipped_fit.loc[folds == 0, "y_cut"]
    changed = text_scores(Partitions(flipped_fit, parts.calib, parts.valid, parts.test_no_clinical)).loc[parts.fit.index, COLUMNS["cut"]].to_numpy()
    assert np.allclose(base[folds == 0], changed[folds == 0])  # fold 0 is scored by models that never saw fold 0's labels
    assert not np.allclose(base[folds != 0], changed[folds != 0])  # other folds learn from the flipped labels


def test_too_little_text_gives_all_nan(parts):
    bare = Partitions(*(f.assign(icd_text="", chief_complains="") for f in (parts.fit, parts.calib, parts.valid)), parts.test_no_clinical)
    assert build_doc_table({"fit": bare.fit, "calib": bare.calib, "valid": bare.valid}) is None
    assert text_scores(bare).isna().all().all()


def test_rows_without_text_get_nan_but_others_do_not(parts):
    valid = parts.valid.copy()
    valid.iloc[:5, valid.columns.get_loc("icd_text")] = ""
    valid.iloc[:5, valid.columns.get_loc("chief_complains")] = ""
    scores = text_scores(Partitions(parts.fit, parts.calib, valid, parts.test_no_clinical)).loc[valid.index]
    assert scores.iloc[:5].isna().all().all() and scores.iloc[5:].notna().all().all()


def test_unseen_document_in_valid_still_gets_a_score(parts):
    valid = parts.valid.copy()
    valid.iloc[0, valid.columns.get_loc("icd_text")] = "Z99.9 brand new diagnosis"
    assert text_scores(Partitions(parts.fit, parts.calib, valid, parts.test_no_clinical)).loc[valid.index[0]].notna().all()


def test_verdict_rules():
    from ml.experiment_text_supervised import verdict

    def gain(delta, low, mn_n=500, mn_delta=0.0):
        return {"pr_auc": {"delta": delta, "ci95": [low, low + 0.01]}, "subsets": {"mn_cuts": {"n": mn_n, "delta": mn_delta}}}

    assert verdict(gain(0.01, 0.005)).startswith("accept")
    assert verdict(gain(0.0, -0.001, mn_delta=0.03)).startswith("accept")  # MN recall up, overall not hurt
    assert verdict(gain(-0.01, -0.02, mn_delta=0.05)).startswith("reject")  # overall PR-AUC hurt
    assert verdict(gain(0.0, -0.001, mn_n=50, mn_delta=0.05)).startswith("reject")  # too few MN lines to trust
    assert verdict(gain(0.001, 0.0005)).startswith("statistically")


def test_extra_subsets_are_reported_by_the_gain_evaluation(partitions):
    from rcm.models.pseudo_member import evaluate_feature_gain

    valid = partitions.valid
    junk = pd.DataFrame({"junk": 0.0}, index=pd.concat([partitions.fit, partitions.calib, valid]).index)
    mask = (valid["y_cut"] == 1).to_numpy()
    result = evaluate_feature_gain(partitions, junk, {"max_rounds": 30, "min_data_in_leaf": 30}, seeds=(1,), n_boot=10,
                                   extra_subsets={"all_cuts": mask})
    assert result["subsets"]["all_cuts"]["n"] == int(mask.sum())


@pytest.mark.slow
def test_experiment_script_runs_end_to_end(synthetic_csv, tmp_path, monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3]))
    from ml.experiment_text_supervised import main

    from rcm.data.clean_cli import main as clean_main

    clean = tmp_path / "c.parquet"
    clean_main(["--raw", str(synthetic_csv), "--out", str(clean)])
    out = tmp_path / "t.md"
    assert main(["--clean", str(clean), "--out", str(out), "--boot", "10"]) == 0
    assert "Verdict" in out.read_text(encoding="utf-8")


def test_fit_is_deterministic_and_needs_both_classes(parts):
    from rcm.models.text_supervised import _fit_weighted

    table = build_doc_table({"fit": parts.fit, "calib": parts.calib, "valid": parts.valid})
    y = targets(parts.fit)["cut"]
    a = _fit_weighted(table, table.codes["fit"], y)
    b = _fit_weighted(table, table.codes["fit"], y)
    assert a is not None and np.allclose(a.coef, b.coef)
    assert _fit_weighted(table, table.codes["fit"], np.zeros(len(y))) is None  # one class only: nothing to learn



def test_rare_documents_beyond_the_cap_get_no_score_but_frequent_ones_do(parts, monkeypatch):
    import rcm.models.text_supervised as module

    monkeypatch.setattr(module, "MAX_UNIQUE_DOCS", 10)  # the synthetic corpus has 30 distinct documents
    scores = text_scores(parts)
    monkeypatch.setattr(module, "MAX_UNIQUE_DOCS", None)
    assert text_scores(parts)[COLUMNS["cut"]].notna().all()  # off by default: nothing is dropped
    share = scores[COLUMNS["cut"]].notna().mean()
    assert 0.2 < share < 1.0 and scores.loc[parts.valid.index, COLUMNS["cut"]].notna().any()


def test_rows_with_identical_text_share_a_document_code(parts):
    table = build_doc_table({"fit": parts.fit, "calib": parts.calib, "valid": parts.valid})
    codes = table.codes["fit"]
    same = (parts.fit["icd_text"] + parts.fit["service_name"]).to_numpy()
    first = same == same[0]
    assert len(set(codes[first])) == 1 and codes[first][0] >= 0


def test_document_cut_is_off_by_default_and_cuts_when_enabled(monkeypatch):
    import rcm.models.text_supervised as module

    docs = pd.Series(["x" * 1000])
    assert module.MAX_DOC_CHARS is None and module._cut(docs).str.len().iloc[0] == 1000
    monkeypatch.setattr(module, "MAX_DOC_CHARS", 50)
    assert module._cut(docs).str.len().iloc[0] == 50


def test_text_partitions_match_the_main_partitions_row_for_row(synthetic_csv, tmp_path, monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3]))
    from ml.experiment_text_supervised import TRAINING_DROP, UNUSED_TEXT, load_text_partitions

    from rcm.data.clean_cli import main as clean_main
    from rcm.data.dataset import make_partitions, read_clean

    clean = tmp_path / "c.parquet"
    clean_main(["--raw", str(synthetic_csv), "--out", str(clean)])
    main = make_partitions(read_clean(str(clean), drop=(*UNUSED_TEXT, *TRAINING_DROP)))
    assert "icd_text" not in main.fit.columns and "chief_complains" not in main.fit.columns  # the heavy columns stay out
    text = load_text_partitions(str(clean), main)
    full = make_partitions(read_clean(str(clean)))
    for name in ("fit", "calib", "valid"):
        a, b, c = getattr(main, name), getattr(text, name), getattr(full, name)
        assert a.index.equals(b.index) and b["y_cut"].equals(a["y_cut"])
        assert b["icd_text"].equals(c["icd_text"]) and b["chief_complains"].equals(c["chief_complains"])
        assert b["service_name"].equals(c["service_name"])
