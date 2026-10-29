from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select, text

from rcm.adapters.canonical import REQUEST_REF
from rcm.data.member_key import add_repeat_features, build_member_key, merge_history
from rcm.db.member_history import MemberHistory
from rcm.db.models import MemberEvent
from rcm.db.session import create_schema, make_engine, make_session_factory

SECRET = "s" * 32
TODAY = pd.Timestamp.now().normalize()


def day(offset: int, at: str = "09:00") -> str:
    """A date `offset` days from today (history is only kept for recent dates)."""
    return (TODAY + timedelta(days=offset)).strftime(f"%Y-%m-%d {at}")


def frame(rows):
    base = {"company_name": "ACME", "grade_key": "B", "age": 30.0, "department": "X", "service_key": "MRI KNEE"}
    out = pd.DataFrame([{**base, **r} for r in rows])
    out["event_dt"] = pd.to_datetime(out["event_dt"])
    return out


@pytest.fixture()
def sessions(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'history.db'}")
    create_schema(engine)
    return make_session_factory(engine)


def test_the_key_for_storage_is_an_hmac_per_tenant_and_never_the_id():
    clean = frame([{"request_key": "r1", "event_dt": "2026-03-01"}])
    raw = pd.DataFrame({"PatientID": ["MRN-778812"]})
    a = build_member_key(clean, raw, secret=f"{SECRET}:h1")["member_key"].iloc[0]
    b = build_member_key(clean, raw, secret=f"{SECRET}:h2")["member_key"].iloc[0]
    plain = build_member_key(clean, raw)["member_key"].iloc[0]
    assert a.startswith("p:") and len(a) == 34 and a != b != plain
    assert "778812" not in a


def test_merged_history_counts_earlier_requests_of_the_same_member_only():
    clean = add_repeat_features(frame([{"request_key": "now", "event_dt": "2026-03-10 00:00"}]))
    member = pd.Series(["p:a"], index=clean.index)
    history = pd.DataFrame({
        "member_key": ["p:a", "p:a", "p:a", "p:b"],
        "service_key": ["MRI KNEE", "MRI KNEE", "CBC", "MRI KNEE"],
        "event_date": [date(2026, 3, 10), date(2026, 3, 5), date(2026, 3, 9), date(2026, 3, 10)],
        "request_hash": ["h1", "h2", "h3", "h4"],
    })
    out = merge_history(clean, member, history).iloc[0]
    assert out["rep_same_service_same_day"] == 1  # a stored request of the same date counts as earlier
    assert out["rep_same_service_prior_14d"] == 2 and out["rep_visits_prior_14d"] == 3
    assert out["rep_same_service_days_since"] == pytest.approx(1 / 1440, abs=1e-6)  # same date: the latest one
    later = history.assign(event_date=[date(2026, 3, 11)] * 4)
    assert merge_history(clean, member, later).iloc[0]["rep_same_service_prior_14d"] == 0  # never a later request
    assert merge_history(clean, member, history.iloc[0:0]) is clean


def test_store_reads_back_other_requests_and_never_counts_the_request_itself(sessions):
    store = MemberHistory(sessions, SECRET)
    raw = pd.DataFrame({"PatientID": ["MRN-1"]})
    first = add_repeat_features(frame([{"request_key": "r1", "event_dt": day(-3)}]), raw)
    assert store.record(first, raw, "h1") == 1
    assert store.record(first, raw, "h1") == 1  # offered again, stored once
    with sessions() as db:
        assert db.scalar(select(MemberEvent.key_source)) == "patient_id"
        assert "MRN-1" not in str(db.execute(text("SELECT * FROM member_events")).fetchall())
        assert len(db.scalars(select(MemberEvent)).all()) == 1
    again = store.apply(first, raw, "h1")
    assert again.iloc[0]["rep_same_service_prior_14d"] == 0  # the same request scored twice does not count itself
    second = add_repeat_features(frame([{"request_key": "r2", "event_dt": day(-1, "11:00")}]), raw)
    seen = store.apply(second, raw, "h1").iloc[0]
    assert seen["rep_same_service_prior_14d"] == 1 and seen["rep_same_service_days_since"] == pytest.approx(2 + 11 / 24)
    assert store.apply(second, raw, "h2").iloc[0]["rep_same_service_prior_14d"] == 0  # another hospital never matches
    other = pd.DataFrame({"PatientID": ["MRN-2"]})
    assert store.apply(second, other, "h1").iloc[0]["rep_same_service_prior_14d"] == 0


def test_api_calls_use_the_callers_request_id_and_old_rows_expire(sessions):
    store = MemberHistory(sessions, SECRET, keep_days=30)
    clean = add_repeat_features(frame([{"request_key": f"1|{day(-1)}", "event_dt": day(-1)}]))
    one = pd.DataFrame({"PatientID": ["MRN-1"], REQUEST_REF: ["REQ-1"]})
    two = pd.DataFrame({"PatientID": ["MRN-1"], REQUEST_REF: ["REQ-2"]})
    store.record(clean, one, "h1")
    assert store.apply(clean, two, "h1").iloc[0]["rep_same_service_same_day"] == 1  # same internal key, another request
    assert store.record(add_repeat_features(frame([{"request_key": "r9", "event_dt": day(-60)}])), one, "h1") == 0
    with sessions() as db:
        db.add(MemberEvent(tenant_id="h1", member_key="p:x", key_source="patient_id", service_key="CBC",
                           event_date=(TODAY - timedelta(days=45)).date(), request_hash="old"))
        db.commit()
    store.record(clean, two, "h1")  # writing prunes what is past the retention
    with sessions() as db:
        assert {e.request_hash for e in db.scalars(select(MemberEvent))} == set(store.keys(clean, one, "h1")["request_hash"]) | set(
            store.keys(clean, two, "h1")["request_hash"])
    assert store.forget("h1") == 2


def test_lines_without_a_key_or_a_date_are_neither_stored_nor_matched(sessions):
    store = MemberHistory(sessions, SECRET)
    clean = add_repeat_features(frame([{"request_key": "r1", "event_dt": day(-1), "age": np.nan}]))
    assert store.record(clean, None, "h1") == 0
    assert store.apply(clean, None, "h1") is clean
