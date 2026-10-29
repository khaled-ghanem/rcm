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


def test_multi_hot_uses_every_diagnosis_not_only_the_primary():
    from rcm.features.spec import TOP_ICD_SLOTS

    rows = [{"icd_categories": "E11|I10"}] * 6 + [{"icd_categories": "J18"}] * 3 + [{"icd_categories": "I10"}] * 2
    df = make_frame(rows)
    block = block_for("clinical").fit(df, pd.Series([0] * len(df)))
    assert block.top_categories[:3] == ["I10", "E11", "J18"]  # by frequency over all codes (I10: 8, E11: 6, J18: 3)
    out = block.transform(make_frame([{"icd_categories": "E11|I10"}, {"icd_categories": "J18"}, {"icd_categories": None}]))
    assert out["icd_top_01"].tolist() == [True, False, False]  # I10
    assert out["icd_top_02"].tolist() == [True, False, False]  # E11
    assert out["icd_top_03"].tolist() == [False, True, False]  # J18
    assert out.filter(like="icd_top_").shape[1] == TOP_ICD_SLOTS
    assert not out.loc[2].filter(like="icd_top_").any()


def test_multi_hot_is_off_in_defect_months_and_ignores_category_look_alikes():
    df = make_frame([{"icd_categories": "E11"}] * 5 + [{"icd_categories": "E110"}])
    block = block_for("clinical").fit(df, pd.Series([0] * len(df)))
    out = block.transform(make_frame([{"icd_categories": "E11", "clinical_defect": True}, {"icd_categories": "XE11"},
                                      {"icd_categories": "E11"}]))
    assert out["icd_top_01"].tolist() == [False, False, True]


def test_multi_hot_slot_order_is_reproducible_and_state_round_trips():
    df = make_frame([{"icd_categories": "B20|A10"}] * 4)
    first = block_for("clinical").fit(df, pd.Series([0] * 4))
    assert first.top_categories == ["A10", "B20"]  # ties: alphabetical
    second = block_for("clinical")
    second.set_state(first.get_state())
    pd.testing.assert_frame_equal(first.transform(df), second.transform(df))


def test_clinical_block_without_any_diagnosis_still_works():
    df = make_frame([{"icd_categories": None, "icd_category": None}] * 3)
    block = block_for("clinical").fit(df, pd.Series([0] * 3))
    assert block.top_categories == [] and not block.transform(df).filter(like="icd_top_").any().any()


class TestAgeImputation:
    def fitted(self, ages, departments, defect=None):
        df = make_frame([{"age": a, "department": d, "clinical_defect": bool(defect and defect[i])}
                         for i, (a, d) in enumerate(zip(ages, departments, strict=True))])
        block = block_for("clinical")
        block.fit(df, pd.Series(0, index=df.index))
        return block

    def test_a_missing_age_gets_the_department_median_and_the_flag_still_says_it_was_missing(self):
        block = self.fitted([10.0] * 30 + [60.0] * 30 + [40.0] * 5, ["PED"] * 30 + ["CARD"] * 30 + ["IM"] * 5)
        df = make_frame([{"age": np.nan, "has_age": False, "department": "PED"}, {"age": np.nan, "has_age": False, "department": "CARD"}])
        out = block.transform(df)
        assert list(out["age"]) == [10.0, 60.0]
        assert not out["age_present"].any()

    def test_a_small_or_unknown_department_falls_back_to_the_overall_median(self):
        block = self.fitted([10.0] * 30 + [60.0] * 30 + [40.0] * 5, ["PED"] * 30 + ["CARD"] * 30 + ["IM"] * 5)
        out = block.transform(make_frame([{"age": np.nan, "department": "IM"}, {"age": np.nan, "department": "NEW"}]))
        assert out["age"].notna().all() and out["age"].iloc[0] == out["age"].iloc[1] == block.age_median

    def test_a_known_age_is_never_replaced(self):
        block = self.fitted([10.0] * 40, ["PED"] * 40)
        assert block.transform(make_frame([{"age": 33.0, "department": "PED"}]))["age"].iloc[0] == 33.0

    def test_defect_months_stay_empty_and_are_not_used_for_the_medians(self):
        block = self.fitted([10.0] * 40 + [90.0] * 40, ["PED"] * 80, defect=[False] * 40 + [True] * 40)
        assert block.age_median == 10.0
        assert pd.isna(block.transform(make_frame([{"age": np.nan, "clinical_defect": True}]))["age"].iloc[0])

    def test_no_known_ages_means_no_imputation_and_no_crash(self):
        block = self.fitted([np.nan] * 10, ["PED"] * 10)
        assert block.age_median is None
        assert pd.isna(block.transform(make_frame([{"age": np.nan}]))["age"].iloc[0])

    def test_state_round_trips_and_an_old_state_without_medians_still_loads(self):
        block = self.fitted([10.0] * 40, ["PED"] * 40)
        copy = block_for("clinical").__class__()
        copy.set_state(block.get_state())
        assert copy.age_median == 10.0 and copy.age_median_by_department == {"PED": 10.0}
        old = block_for("clinical").__class__()
        old.set_state({"top_categories": ["E11"]})
        assert old.age_median is None
        assert pd.isna(old.transform(make_frame([{"age": np.nan}]))["age"].iloc[0])
