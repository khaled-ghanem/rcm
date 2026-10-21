import numpy as np
import pandas as pd
import pytest

from rcm.data.file_checks import FILE_CHECK_COLUMNS, add_file_checks

TODAY = pd.Timestamp("2026-03-01")


def line(**kw):
    base = {"payer": "BUPA", "service_code": "S1", "service_category": "LAB", "request_qty": 1.0, "request_amount": 50.0,
            "event_dt": pd.Timestamp("2026-02-20 10:00"), "visit_to_request_hours": 0.5, "has_icd": True, "icd_format_ok": True}
    base.update(kw)
    return base


def checks(**kw) -> pd.Series:
    return add_file_checks(pd.DataFrame([line(**kw)]), TODAY).iloc[0]


def test_a_clean_line_passes_every_check():
    assert not checks()[list(FILE_CHECK_COLUMNS)].any()


@pytest.mark.parametrize("field,value", [
    ("payer", ""), ("payer", None), ("service_code", "  "), ("service_category", ""), ("request_qty", np.nan),
    ("request_amount", np.nan), ("event_dt", pd.NaT),
])
def test_missing_required_field(field, value):
    assert checks(**{field: value})["chk_missing_field"]


def test_quantity_and_amount_rules():
    assert checks(request_qty=0.0)["chk_bad_quantity"] and checks(request_qty=-1.0)["chk_bad_quantity"]
    assert not checks(request_qty=np.nan)["chk_bad_quantity"]  # missing is reported by chk_missing_field, not here
    assert checks(request_amount=-5.0)["chk_bad_amount"]
    assert not checks(request_amount=0.0)["chk_bad_amount"]  # a zero price can be a legitimate package component


def test_date_checks_only_flag_clear_mistakes():
    assert checks(visit_to_request_hours=-30.0)["chk_date_inconsistent"]
    assert not checks(visit_to_request_hours=-3.0)["chk_date_inconsistent"]
    assert checks(event_dt=pd.Timestamp("2026-04-01"))["chk_date_inconsistent"]
    assert not checks(event_dt=pd.Timestamp("2026-03-02"))["chk_date_inconsistent"]  # one day ahead is tolerated
    assert not checks(visit_to_request_hours=np.nan)["chk_date_inconsistent"]


def test_icd_format_is_checked_only_when_an_icd_is_present():
    assert checks(icd_format_ok=False)["chk_icd_format_invalid"]
    assert not checks(has_icd=False, icd_format_ok=False)["chk_icd_format_invalid"]


def test_a_frame_without_the_columns_does_not_crash_and_flags_missing_fields():
    out = add_file_checks(pd.DataFrame({"payer": ["BUPA"]}), TODAY)
    assert out["chk_missing_field"].iloc[0] and not out["chk_bad_quantity"].iloc[0]
    assert out[list(FILE_CHECK_COLUMNS)].dtypes.eq(bool).all()


def test_input_is_not_modified_and_empty_frame_works():
    frame = pd.DataFrame([line()])
    add_file_checks(frame, TODAY)
    assert "chk_missing_field" not in frame
    assert len(add_file_checks(frame.iloc[0:0], TODAY)) == 0
