"""The owner's meeting hours and the free times they leave.

    RCM_BOOKING_HOURS="sun-thu 10:00-16:00; sat 11:00-13:00"
    RCM_BOOKING_HOURS="sun-thu 10:00-13:00 14:00-17:00"      (two windows a day: a lunch break)

Each part names days (one day, or a range that may wrap past Sunday: "fri-sun") and one or more windows on the owner's
clock (RCM_BOOKING_TIMEZONE). A window is cut into slots of RCM_BOOKING_SLOT_MINUTES from its start; a slot is free
when it starts at least the notice ahead of now and overlaps no busy interval (the owner's calendar, and the times
other visitors hold or booked). Slot times follow the wall clock, so a change of daylight saving keeps 10:00 at 10:00.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # the order of datetime.weekday()

Week = dict[int, list[tuple[time, time]]]


class HoursError(ValueError):
    pass


def _clock(text: str) -> time:
    try:
        return datetime.strptime(text.strip(), "%H:%M").time()
    except ValueError as exc:
        raise HoursError(f"{text!r} is not a time (hh:mm)") from exc


def parse_hours(spec: str) -> Week:
    week: Week = {d: [] for d in range(7)}
    for part in spec.lower().split(";"):
        if not part.strip():
            continue
        days, *windows = part.split()
        if not windows:
            raise HoursError(f"{part.strip()!r}: expected days and hh:mm-hh:mm")
        first, _, last = days.partition("-")
        last = last or first
        if first not in DAYS or last not in DAYS:
            raise HoursError(f"{days!r}: days are {', '.join(DAYS)}")
        i, j = DAYS.index(first), DAYS.index(last)
        for window in windows:
            start_text, _, end_text = window.partition("-")
            start, end = _clock(start_text), _clock(end_text)
            if end <= start:
                raise HoursError(f"{window!r}: the end comes before the start")
            for k in range((j - i) % 7 + 1):
                week[(i + k) % 7].append((start, end))
    for day in week.values():
        day.sort()
    return week


def free_slots(now: datetime, *, week: Week, tz: ZoneInfo, slot_minutes: int, days_ahead: int, notice_hours: int,
               busy: Iterable[tuple[datetime, datetime]]) -> list[datetime]:
    """Start times (UTC, in order) of the free slots from today to `days_ahead` days on, on the owner's clock."""
    step = timedelta(minutes=slot_minutes)
    earliest = now + timedelta(hours=notice_hours)
    taken = sorted((s.astimezone(UTC), e.astimezone(UTC)) for s, e in busy)
    today: date = now.astimezone(tz).date()
    out: list[datetime] = []
    for offset in range(days_ahead):
        day = today + timedelta(days=offset)
        for start, end in week[day.weekday()]:
            slot, close = datetime.combine(day, start, tz), datetime.combine(day, end, tz)
            while slot + step <= close:
                s, e = slot.astimezone(UTC), (slot + step).astimezone(UTC)
                if s >= earliest and not any(b < e and s < f for b, f in taken):
                    out.append(s)
                slot += step
    return out
