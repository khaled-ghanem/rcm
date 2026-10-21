import numpy as np
import pandas as pd

from helpers import make_frame
from rcm.features.blocks import block_for
from rcm.features.blocks.target_enc import SMOOTHING, smoothed_rate


def frame(n_a, pos_a, n_b=0, pos_b=0):
    rows = [{"service_key": "A", "request_key": f"a{i}"} for i in range(n_a)]
    rows += [{"service_key": "B", "request_key": f"b{i}"} for i in range(n_b)]
    y = [1] * pos_a + [0] * (n_a - pos_a) + [1] * pos_b + [0] * (n_b - pos_b)
    return make_frame(rows), pd.Series(y)


def test_smoothing_formula_exact():
    df, y = frame(100, 30, 100, 10)
    prior = y.mean()
    block = block_for("target_enc").fit(df, y)
    out = block.transform(make_frame([{"service_key": "A"}, {"service_key": "B"}]))
    assert np.isclose(out["te_service"].iloc[0], (30 + SMOOTHING * prior) / (100 + SMOOTHING))
    assert np.isclose(out["te_service"].iloc[1], (10 + SMOOTHING * prior) / (100 + SMOOTHING))
    assert out["n_service"].tolist() == [100, 100]


def test_smoothed_rate_helper():
    got = smoothed_rate(pd.Series([3.0]), pd.Series([10.0]), prior=0.5, m=10)
    assert got.iloc[0] == (3 + 5) / 20


def test_unseen_key_uses_prior_and_zero_count():
    df, y = frame(60, 30)
    block = block_for("target_enc").fit(df, y)
    out = block.transform(make_frame([{"service_key": "NEW"}]))
    assert np.isclose(out["te_service"].iloc[0], y.mean())
    assert out["n_service"].iloc[0] == 0


def test_missing_icd_uses_prior():
    df, y = frame(60, 30)
    block = block_for("target_enc").fit(df, y)
    out = block.transform(make_frame([{"icd_category": np.nan}]))
    assert np.isclose(out["te_icd_service"].iloc[0], y.mean()) and out["n_icd_service"].iloc[0] == 0


def test_count_is_capped():
    df, y = frame(10_050, 100)
    out = block_for("target_enc").fit(df, y).transform(make_frame([{"service_key": "A"}]))
    assert out["n_service"].iloc[0] == 10_000


def test_oof_never_uses_own_label():
    df = make_frame([{"service_key": "A", "request_key": f"r{i}"} for i in range(6)])
    y = pd.Series([1, 0, 0, 0, 0, 0])
    folds = np.array([0, 1, 2, 3, 4, 5])
    block = block_for("target_enc").fit(df, y)
    oof = block.transform_oof(df, y, folds)
    flipped = y.copy()
    flipped.iloc[0] = 0
    oof_flipped = block.transform_oof(df, flipped, folds)
    assert oof["te_service"].iloc[0] == oof_flipped["te_service"].iloc[0]
    assert oof["te_service"].iloc[1] != oof_flipped["te_service"].iloc[1]


def test_oof_aligned_with_input_index():
    df, y = frame(40, 10)
    df.index = df.index + 1000
    folds = np.arange(len(df)) % 4
    out = block_for("target_enc").fit(df, y).transform_oof(df, y, folds)
    assert out.index.equals(df.index)


def test_state_roundtrip_and_empty_fit():
    df, y = frame(50, 5)
    a = block_for("target_enc").fit(df, y)
    b = block_for("target_enc")
    b.set_state(a.get_state())
    pd.testing.assert_frame_equal(a.transform(df), b.transform(df))
    empty = block_for("target_enc").fit(df.iloc[:0], y.iloc[:0])
    assert empty.prior == 0.0


def test_single_class_training():
    df, y = frame(60, 0)
    out = block_for("target_enc").fit(df, y).transform(df)
    assert (out["te_service"] == 0).all()


def icd_frame(rows):
    return make_frame([{"service_key": "S", **r} for r in rows])


def test_any_diagnosis_encoding_picks_the_most_favourable_code():
    rows = [{"icd_categories": "E11", "request_key": f"e{i}"} for i in range(100)]  # E11|S: never cut
    rows += [{"icd_categories": "I10", "request_key": f"i{i}"} for i in range(100)]  # I10|S: always cut
    df = icd_frame(rows)
    y = pd.Series([0] * 100 + [1] * 100)
    block = block_for("target_enc").fit(df, y)
    out = block.transform(icd_frame([{"icd_categories": "E11|I10"}, {"icd_categories": "I10"}, {"icd_categories": None}]))
    prior = 0.5
    low, high = (0 + SMOOTHING * prior) / (100 + SMOOTHING), (100 + SMOOTHING * prior) / (100 + SMOOTHING)
    assert np.isclose(out["te_icd_any_min"].iloc[0], low) and np.isclose(out["te_icd_any_mean"].iloc[0], (low + high) / 2)
    assert np.isclose(out["te_icd_any_min"].iloc[1], high)
    assert out["te_icd_any_min"].iloc[2] != out["te_icd_any_min"].iloc[2]  # NaN without diagnosis


def test_any_diagnosis_unseen_pair_falls_back_to_the_prior():
    df = icd_frame([{"icd_categories": "E11", "request_key": f"e{i}"} for i in range(40)])
    block = block_for("target_enc").fit(df, pd.Series([1] * 20 + [0] * 20))
    out = block.transform(icd_frame([{"icd_categories": "Z99"}]))
    assert np.isclose(out["te_icd_any_min"].iloc[0], 0.5) and np.isclose(out["te_icd_any_mean"].iloc[0], 0.5)


def test_any_diagnosis_oof_never_uses_the_rows_own_label():
    rows = [{"icd_categories": "E11", "request_key": f"r{i}"} for i in range(60)]
    df = icd_frame(rows)
    y = pd.Series([1] + [0] * 59)  # only row 0 is cut
    folds = np.arange(60) % 3
    block = block_for("target_enc").fit(df, y)
    oof = block.transform_oof(df, y, folds)["te_icd_any_min"]
    in_sample = block.transform(df)["te_icd_any_min"]
    assert oof.iloc[0] < in_sample.iloc[0]  # its own cut label is hidden from its own encoding


def test_a_line_is_counted_once_per_category_so_duplicates_do_not_inflate_counts():
    df = icd_frame([{"icd_categories": "E11|E11", "request_key": f"r{i}"} for i in range(30)])
    block = block_for("target_enc").fit(df, pd.Series([1] * 30))
    table = block.tables["te_icd_any"]
    assert table.count == {"E11|S": 30}
