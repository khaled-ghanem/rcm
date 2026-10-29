"""The owner's Google Calendar: the busy times, and the meeting (an event with its Google Meet link; Google e-mails
the invitation to the visitor).

A personal Google account cannot let a service account write to its calendar, so the service acts for the owner with
an OAuth refresh token made once by `python -m rcm.booking.google_auth` (scopes below). Plain HTTPS calls, no Google
library. The event's id is the booking's id, so a repeated call never makes a second meeting.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3"
# add and read the events it makes, and see free/busy times: nothing else of the owner's calendar
SCOPES = ("https://www.googleapis.com/auth/calendar.events", "https://www.googleapis.com/auth/calendar.freebusy")


class CalendarError(RuntimeError):
    """Google refused or did not answer; the message names the call and the status only (no personal data)."""


@dataclass(frozen=True)
class Meeting:
    event_id: str
    meet_url: str | None


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


class GoogleCalendar:
    def __init__(self, client_id: str, client_secret: str, refresh_token: str, calendar_id: str = "primary",
                 http: httpx.Client | None = None, timeout: float = 15.0) -> None:
        self.client_id, self.client_secret, self.refresh_token = client_id, client_secret, refresh_token
        self.calendar_id = calendar_id or "primary"
        self.http = http or httpx.Client(timeout=timeout)
        self._token: tuple[str, float] | None = None
        self._lock = threading.Lock()

    def _access_token(self) -> str:
        with self._lock:
            if self._token and self._token[1] > time.monotonic():
                return self._token[0]
            try:
                res = self.http.post(TOKEN_URL, data={"client_id": self.client_id, "client_secret": self.client_secret,
                                                      "refresh_token": self.refresh_token, "grant_type": "refresh_token"})
            except httpx.HTTPError as exc:
                raise CalendarError(f"token: {type(exc).__name__}") from exc
            if res.status_code != 200:  # invalid_grant: the consent was withdrawn or expired, run google_auth again
                raise CalendarError(f"token: {res.status_code} {self._reason(res)}")
            body = res.json()
            self._token = (body["access_token"], time.monotonic() + int(body.get("expires_in", 3600)) - 60)
            return self._token[0]

    @staticmethod
    def _reason(res: httpx.Response) -> str:
        try:
            body = res.json()
        except ValueError:
            return ""
        err = body.get("error")
        return err if isinstance(err, str) else str((err or {}).get("status", ""))

    def _call(self, method: str, path: str, label: str, **kwargs) -> tuple[int, dict]:
        try:
            res = self.http.request(method, API + path, headers={"Authorization": "Bearer " + self._access_token()},
                                    **kwargs)
        except httpx.HTTPError as exc:
            raise CalendarError(f"{label}: {type(exc).__name__}") from exc
        return res.status_code, (res.json() if res.content else {})

    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        status, body = self._call("POST", "/freeBusy", "freeBusy",
                                  json={"timeMin": _iso(start), "timeMax": _iso(end), "items": [{"id": self.calendar_id}]})
        if status != 200:
            raise CalendarError(f"freeBusy: {status}")
        calendar = body.get("calendars", {}).get(self.calendar_id, {})
        if calendar.get("errors"):
            raise CalendarError("freeBusy: " + ",".join(str(e.get("reason", "?")) for e in calendar["errors"]))
        return [(_parse(b["start"]), _parse(b["end"])) for b in calendar.get("busy", [])]

    def add_meeting(self, *, event_id: str, start: datetime, end: datetime, summary: str, description: str,
                    guest_email: str, guest_name: str) -> Meeting:
        """The event with a Meet link, the visitor invited (sendUpdates=all: Google e-mails them). Idempotent."""
        events = f"/calendars/{quote(self.calendar_id, safe='')}/events"
        body = {"id": event_id, "summary": summary, "description": description,
                "start": {"dateTime": _iso(start)}, "end": {"dateTime": _iso(end)},
                "attendees": [{"email": guest_email, "displayName": guest_name}],
                "conferenceData": {"createRequest": {"requestId": event_id,
                                                     "conferenceSolutionKey": {"type": "hangoutsMeet"}}},
                "reminders": {"useDefault": True}, "guestsCanInviteOthers": False}
        status, event = self._call("POST", events, "events.insert",
                                   params={"conferenceDataVersion": 1, "sendUpdates": "all"}, json=body)
        if status == 409:  # made by an earlier try that did not hear the answer
            status, event = self._call("GET", f"{events}/{event_id}", "events.get")
        if status != 200:
            raise CalendarError(f"events.insert: {status}")
        entry = next((p.get("uri") for p in event.get("conferenceData", {}).get("entryPoints", [])
                      if p.get("entryPointType") == "video"), None)
        return Meeting(event_id=event.get("id", event_id), meet_url=event.get("hangoutLink") or entry)
