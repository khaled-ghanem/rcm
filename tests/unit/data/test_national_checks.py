import pandas as pd

from rcm.data.national_checks import add_national_checks, apply_payer_thresholds


def frame():
    return pd.DataFrame({
        "request_key": ["A", "A", "B", "C"], "payer": ["BUPA", "BUPA", "BUPA", "TAWUNIYA"],
        "service_name": ["CONSULTATION", "CBC", "MRI LUMBAR SPINE", "CBC"],
        "service_category": ["OTHER PROCEDURES", "INVESTIGATIONS", "INVESTIGATIONS", "INVESTIGATIONS"],
        "department": ["FAMILY MEDICINE"] * 4, "request_qty": [1, 1, 1, 1], "request_amount": [150, 40, 1500, 40],
        "service_code": ["INT-1", "73100-00-90", "90901-03-79", "909010370"],
        "event_dt": pd.to_datetime(["2026-03-01", "2026-03-01", "2026-03-01", "2025-06-01"])})


def test_prior_authorization_not_required_only_when_the_threshold_is_known():
    out = add_national_checks(frame(), {"BUPA": 300.0})
    assert out["pa_not_required"].tolist() == [True, True, False, False]  # MRI is a national category; no TAWUNIYA threshold
    assert out.loc[2, "pa_category"] == "advanced_imaging" and out["request_total"].tolist() == [190.0, 190.0, 1500.0, 40.0]
    unknown = add_national_checks(frame())
    assert not unknown["pa_not_required"].any() and unknown["payer_pa_threshold"].isna().all()
    again = apply_payer_thresholds(unknown, {"TAWUNIYA": 100.0})
    assert again["pa_not_required"].tolist() == [False, False, False, True]


def test_sbs_codes_are_checked_from_2026_only():
    out = add_national_checks(frame())
    assert out["sbs_code"].tolist() == [None, "73100-00-90", "90901-03-79", "90901-03-70"]
    assert out["chk_sbs_not_active"].tolist() == [False, False, True, False]  # the last one is a 2025 service (V2 era)
