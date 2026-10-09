import numpy as np
import pandas as pd
import pytest

from helpers import big_request, make_frame
from rcm.features.blocks import block_for, registered_groups
from rcm.features.blocks.base import FeatureBlock, register_block
from rcm.features.spec import feature_names


def run(group, df):
    return block_for(group).transform(df)


def test_every_group_block_returns_exact_spec_columns():
    df = make_frame([{}, {"request_key": "R2"}])
    for group in registered_groups():
        if group in ("price", "target_enc"):
            continue
        assert list(run(group, df).columns) == feature_names([group])


def test_duplicate_registration_rejected():
    with pytest.raises(ValueError):
        @register_block
        class Again(FeatureBlock):
            group = "core"

            def transform(self, df):
                return df


def test_core_unit_price_and_zero_quantity():
    df = make_frame([{"request_qty": 4.0, "request_amount": 100.0}, {"request_qty": 0.0}, {"request_qty": -1.0}])
    out = run("core", df)
    assert out["unit_price"].iloc[0] == 25.0
    assert out["unit_price"].iloc[1:].isna().all()
    assert not np.isinf(out["unit_price"].astype(float)).any()


def test_core_known_flags():
    df = make_frame([{"copay_pct": np.nan, "cap_sar": 50.0}])
    out = run("core", df)
    assert not out["copay_known"].iloc[0] and out["cap_known"].iloc[0]


def test_core_time_parts():
    df = make_frame([{"service_dt": pd.Timestamp("2025-03-05 17:30")}])
    out = run("core", df)
    assert out["request_hour"].iloc[0] == 17 and out["request_weekday"].iloc[0] == 2


def test_clinical_defect_month_masks_everything():
    df = make_frame([{"clinical_defect": True}, {"clinical_defect": False}])
    out = run("clinical", df)
    assert not out["icd_present"].iloc[0] and out["icd_present"].iloc[1]
    assert out.loc[out.index[0], ["age", "n_icd", "chief_len"]].isna().all()
    assert pd.isna(out["icd_category"].iloc[0]) and pd.isna(out["icd_block"].iloc[0])


def test_clinical_block_letter():
    out = run("clinical", make_frame([{"icd_category": "e11"}, {"icd_category": np.nan}]))
    assert out["icd_block"].iloc[0] == "E" and pd.isna(out["icd_block"].iloc[1])


def test_request_single_line():
    out = run("request", make_frame([{}]))
    row = out.iloc[0]
    assert (row["n_lines_in_request"], row["line_position"], row["dup_position"]) == (1, 1, 0)
    assert row["share_of_request_amount"] == 1.0


def test_request_duplicates_pattern():
    df = make_frame([
        {"service_key": "A", "request_amount": 10.0}, {"service_key": "B", "request_amount": 30.0},
        {"service_key": "A", "request_amount": 60.0},
    ])
    out = run("request", df)
    assert out["dup_position"].tolist() == [1, 0, 2]
    assert out["dup_service_in_request"].tolist() == [True, False, True]
    assert out["n_distinct_services_in_request"].tolist() == [2, 2, 2]
    assert out["request_total_amount"].tolist() == [100.0] * 3
    assert out["share_of_request_amount"].round(2).tolist() == [0.1, 0.3, 0.6]


def test_request_order_follows_service_time_not_row_order():
    t = pd.Timestamp("2025-01-01 10:00")
    df = make_frame([
        {"service_dt": t + pd.Timedelta(minutes=5)}, {"service_dt": t}, {"service_dt": t + pd.Timedelta(minutes=2)},
    ])
    assert run("request", df)["line_position"].tolist() == [3, 1, 2]


def test_request_nan_key_is_own_request():
    df = make_frame([{"request_key": np.nan}, {"request_key": np.nan}, {"request_key": "R"}])
    out = run("request", df)
    assert out["n_lines_in_request"].tolist() == [1, 1, 1]
    assert out["line_position"].tolist() == [1, 1, 1]
    assert out["dup_position"].tolist() == [0, 0, 0]


def test_request_zero_total_amount_gives_nan_share():
    out = run("request", make_frame([{"request_amount": 0.0}]))
    assert out["share_of_request_amount"].isna().all()


def test_request_large_request_is_fast():
    import time

    df = big_request(1000)
    start = time.time()
    out = run("request", df)
    assert time.time() - start < 1.0
    assert (out["n_lines_in_request"] == 1000).all()
    assert sorted(out["line_position"]) == list(range(1, 1001))


def test_request_block_is_idempotent():
    df = make_frame([{"service_key": "A"}, {"service_key": "A"}, {"request_key": "R2"}])
    pd.testing.assert_frame_equal(run("request", df), run("request", df))


def test_price_ratio_and_fallbacks():
    train = make_frame([{"request_amount": a, "payer": "P"} for a in [100.0] * 30])
    block = block_for("price").fit(train, pd.Series([0] * 30))
    test = make_frame([
        {"request_amount": 200.0, "payer": "P"},
        {"request_amount": 200.0, "payer": "OTHERPAYER"},
        {"request_amount": 200.0, "service_key": "UNSEEN"},
        {"request_amount": 0.0, "request_qty": 0.0},
    ])
    out = block.transform(test)
    assert out["price_ratio_service"].tolist()[:3] == [2.0, 2.0, 1.0]
    assert out["price_ratio_payer_service"].iloc[0] == 2.0
    assert out["price_ratio_payer_service"].iloc[1] == out["price_ratio_service"].iloc[1]
    assert out["price_ratio_service"].isna().iloc[3]


def test_price_pair_needs_enough_rows():
    train = make_frame([{"payer": "P", "request_amount": 100.0}] * 5 + [{"payer": "Q", "request_amount": 300.0}] * 40)
    block = block_for("price").fit(train, pd.Series([0] * 45))
    assert "P|S1" not in block.pair_median and "Q|S1" in block.pair_median


def test_price_state_roundtrip():
    train = make_frame([{"request_amount": 100.0}] * 30)
    a = block_for("price").fit(train, pd.Series([0] * 30))
    b = block_for("price")
    b.set_state(a.get_state())
    pd.testing.assert_frame_equal(a.transform(train), b.transform(train))
