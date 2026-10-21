import numpy as np
import pandas as pd

from rcm.data.member_key import REPEAT_COLUMNS, add_repeat_features, build_member_key, patient_ids


def frame(rows):
    base = {"company_name": "ACME", "grade_key": "B", "age": 30.0, "department": "X", "service_key": "S"}
    return pd.DataFrame([{**base, **r} for r in rows])


def test_pseudo_key_is_used_without_a_patient_id_and_a_missing_part_gives_no_key():
    clean = frame([{"request_key": "r1"}, {"request_key": "r2", "age": np.nan}])
    keys = build_member_key(clean)
    assert keys["member_key_source"].tolist() == ["pseudo", "none"] and pd.isna(keys["member_key"].iloc[1])


def test_patient_id_wins_per_line_and_falls_back_to_pseudo_when_blank():
    clean = frame([{}, {}, {}])
    raw = pd.DataFrame({"PatientID": ["P1", "", None]})
    keys = build_member_key(clean, raw)
    assert keys["member_key_source"].tolist() == ["patient_id", "pseudo", "pseudo"]
    assert keys["member_key"].iloc[1] == keys["member_key"].iloc[2] != keys["member_key"].iloc[0]
    assert not keys["member_key"].str.contains("P1").any()  # the id itself is never kept


def test_a_hashed_id_never_equals_a_pseudo_key():
    clean = frame([{}])
    pseudo = build_member_key(clean)["member_key"].iloc[0]
    assert build_member_key(clean, pd.DataFrame({"PatientID": ["x"]}))["member_key"].iloc[0] != pseudo
    assert patient_ids(None) is None and patient_ids(pd.DataFrame({"a": [1]})) is None
    assert patient_ids(pd.DataFrame({"MRN": [" 7 ", ""]})).tolist()[0] == "7"


def test_repeat_features_count_only_earlier_requests_of_the_same_member_and_service():
    clean = frame([
        {"request_key": "r1", "event_dt": "2025-01-01 10:00"},
        {"request_key": "r2", "event_dt": "2025-01-01 15:00"},
        {"request_key": "r3", "event_dt": "2025-01-10 09:00"},
        {"request_key": "r3", "event_dt": "2025-01-10 09:00", "service_key": "T"},
        {"request_key": "r4", "event_dt": "2025-03-01 09:00"},
    ])
    clean["event_dt"] = pd.to_datetime(clean["event_dt"])
    out = add_repeat_features(clean)
    assert set(REPEAT_COLUMNS) <= set(out.columns)
    assert out["rep_same_service_same_day"].tolist() == [0, 1, 0, 0, 0]
    assert out["rep_same_service_prior_14d"].tolist() == [0, 1, 2, 0, 0]
    assert out["rep_visits_prior_14d"].tolist() == [0, 1, 2, 2, 0]
    assert out["rep_same_service_days_since"].iloc[2] == pd.Timedelta("8 days 18 hours") / pd.Timedelta("1D")
    assert out["rep_key_known"].all()


def test_lines_of_one_request_never_count_for_each_other():
    clean = frame([{"request_key": "r1", "event_dt": "2025-01-01 10:00"}] * 2)
    clean["event_dt"] = pd.to_datetime(clean["event_dt"])
    out = add_repeat_features(clean)
    assert (out["rep_same_service_prior_14d"] == 0).all() and (out["rep_same_service_same_day"] == 0).all()


def test_different_members_do_not_interact_and_unknown_members_get_zero():
    clean = frame([
        {"request_key": "r1", "event_dt": "2025-01-01 10:00"},
        {"request_key": "r2", "event_dt": "2025-01-01 12:00", "age": 31.0},
        {"request_key": "r3", "event_dt": "2025-01-01 13:00", "age": np.nan},
    ])
    clean["event_dt"] = pd.to_datetime(clean["event_dt"])
    out = add_repeat_features(clean)
    assert (out["rep_same_service_same_day"] == 0).all() and out["rep_key_known"].tolist() == [True, True, False]


def test_a_patient_id_links_lines_that_the_pseudo_key_would_split():
    clean = frame([
        {"request_key": "r1", "event_dt": "2025-01-01 10:00", "age": 30.0},
        {"request_key": "r2", "event_dt": "2025-01-01 12:00", "age": 41.0},
    ])
    clean["event_dt"] = pd.to_datetime(clean["event_dt"])
    assert add_repeat_features(clean)["rep_same_service_same_day"].tolist() == [0, 0]
    out = add_repeat_features(clean, pd.DataFrame({"PatientID": ["P1", "P1"]}))
    assert out["rep_same_service_same_day"].tolist() == [0, 1]


def test_empty_frame_and_input_untouched():
    clean = frame([{"request_key": "r1", "event_dt": "2025-01-01 10:00"}])
    clean["event_dt"] = pd.to_datetime(clean["event_dt"])
    assert len(add_repeat_features(clean.iloc[0:0])) == 0
    add_repeat_features(clean)
    assert "rep_key_known" not in clean
