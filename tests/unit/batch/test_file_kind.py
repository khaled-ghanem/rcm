import pandas as pd

from rcm.batch.report import detect_file_kind


def frame(**cols):
    return pd.DataFrame(cols, dtype=object)


def test_a_file_without_response_columns_is_a_submission():
    out = detect_file_kind(frame(ServiceCode=["A", "B"]))
    assert out["kind"] == "submission" and out["response_columns"] == [] and out["status_share"] == 0.0


def test_a_file_with_payer_statuses_is_adjudicated_and_lists_the_response_columns():
    out = detect_file_kind(frame(LastStatus=["APPROVED", "REJECTED"], ApprovedAmount=["1", "0"], rejection_reason=["", "MN-1-1"]))
    assert out["kind"] == "adjudicated" and out["status_share"] == 1.0
    assert set(out["response_columns"]) == {"LastStatus", "ApprovedAmount", "rejection_reason"}


def test_empty_response_columns_do_not_count():
    out = detect_file_kind(frame(LastStatus=["", " "], ApprovedAmount=["", ""]))
    assert out["kind"] == "submission" and out["response_columns"] == [] and out["status_share"] == 0.0


def test_a_mostly_empty_status_column_stays_a_submission_but_names_the_column():
    out = detect_file_kind(frame(LastStatus=["APPROVED", "", "", ""]))
    assert out["kind"] == "submission" and out["response_columns"] == ["LastStatus"]


def test_empty_file():
    assert detect_file_kind(frame(LastStatus=[]))["kind"] == "submission"


def test_clinical_columns_say_which_are_missing_and_how_full_the_others_are():
    out = detect_file_kind(frame(ICDCODE=["E11", "", None, "I10"], Age=["30", "40", "50", "60"]))["clinical_columns"]
    assert out["ChiefComplains"] == {"present": False, "filled_share": 0.0}
    assert out["ICDCODE"] == {"present": True, "filled_share": 0.5}
    assert out["Age"]["filled_share"] == 1.0
