from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from rcm.booking.hours import HoursError, free_slots, parse_hours

CAIRO = ZoneInfo("Africa/Cairo")


def test_hours_name_days_ranges_that_wrap_and_several_windows():
    week = parse_hours("sun-thu 10:00-13:00 14:00-16:00; fri-sat 11:00-12:00")
    assert [str(s) for s, _ in week[6]] == ["10:00:00", "14:00:00"]  # Sunday
    assert week[4] == week[5] and len(week[4]) == 1  # Friday and Saturday
    assert parse_hours("fri-sun 09:00-10:00")[0] == []  # Monday is outside the wrapped range
    for bad in ("someday 10:00-12:00", "mon 12:00-10:00", "mon", "mon 10-12"):
        with pytest.raises(HoursError):
            parse_hours(bad)


def test_free_slots_follow_the_owners_clock_notice_and_busy_times():
    week = parse_hours("sun 10:00-12:00")
    now = datetime(2026, 11, 1, 7, 0, tzinfo=UTC)  # Sunday 09:00 in Cairo (UTC+2 in November)
    slots = free_slots(now, week=week, tz=CAIRO, slot_minutes=30, days_ahead=1, notice_hours=0, busy=[])
    assert [s.astimezone(CAIRO).strftime("%H:%M") for s in slots] == ["10:00", "10:30", "11:00", "11:30"]
    busy = [(datetime(2026, 11, 1, 8, 15, tzinfo=UTC), datetime(2026, 11, 1, 8, 45, tzinfo=UTC))]  # 10:15-10:45
    slots = free_slots(now, week=week, tz=CAIRO, slot_minutes=30, days_ahead=1, notice_hours=2, busy=busy)
    assert [s.astimezone(CAIRO).strftime("%H:%M") for s in slots] == ["11:00", "11:30"]  # notice to 11:00


def test_slots_keep_the_wall_clock_across_daylight_saving():
    week = parse_hours("mon-sun 10:00-11:00")
    now = datetime(2026, 10, 27, 0, 0, tzinfo=UTC)  # Egypt leaves summer time on the last Thursday of October
    slots = free_slots(now, week=week, tz=CAIRO, slot_minutes=60, days_ahead=6, notice_hours=0, busy=[])
    assert {s.astimezone(CAIRO).strftime("%H:%M") for s in slots} == {"10:00"}
    assert {s.utcoffset() for s in slots} == {timedelta(0)}  # returned in UTC
    assert len({s.astimezone(CAIRO).utcoffset() for s in slots}) == 2  # both offsets met
