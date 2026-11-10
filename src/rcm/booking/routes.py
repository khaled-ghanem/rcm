"""The public site's API: its settings and booking a meeting. Served by the booking service alone (rcm.booking.app,
behind nginx on the server, so the site works while the platform is down) and also by the platform's API for local
development.

| Method & path | Who | Notes |
|---|---|---|
| GET /v1/site | anyone | company links, contact and support addresses, the WhatsApp number, the fee shown, whether booking is open (+ PayPal's public id) |
| POST /v1/site/visit | anyone | {path, source?} -> 204: one page view, counted as a daily total (rcm.booking.visits) |
| GET /v1/booking/slots | anyone | the free start times (UTC ISO); the page shows them on the visitor's clock |
| POST /v1/booking | anyone | {start, name, email, organization, role?, notes?, lang, visitor_tz, provider paypal\\|paymob} -> 201 held (+ PayPal order id, or Paymob's checkout_url), or confirmed when free |
| GET /v1/booking/{id} | anyone | the booking as it stands (the site's return page) |
| POST /v1/booking/paymob/notify?hmac= | Paymob | the signed transaction notification: settles a card payment |
| POST /v1/booking/{id}/paymob-return | anyone | {params}: the signed result Paymob put in the visitor's return address |
| POST /v1/booking/{id}/confirm | anyone | {order_id}: takes the payment, then writes the meeting -> confirmed (or paid while the calendar retries) |
| POST /v1/booking/{id}/approved | anyone | {order_id} -> {approved}: did the visitor approve the PayPal order (asked when PayPal's window closes without saying) |
| POST /v1/booking/{id}/release | anyone | 204: lets a held time go (the visitor changed it or gave up) |

The booking id (128 random bits) and the PayPal order id together are what lets a visitor confirm their booking.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Literal

from fastapi import FastAPI, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from rcm.booking.service import BookingError, BookingService, Details
from rcm.booking.visits import clean_path, clean_source, record
from rcm.platform.errors import ApiError, RateLimiter

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
BOOKING_ID = re.compile(r"^[0-9a-f]{32}$")


class BookingIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    start: datetime
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(max_length=200)
    organization: str = Field(min_length=2, max_length=160)
    role: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=1000)
    lang: Literal["ar", "en"] = "ar"
    visitor_tz: str = Field(default="", max_length=64)
    provider: Literal["paypal", "paymob"] = "paypal"

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        if not EMAIL.match(value):
            raise ValueError("not an e-mail address")
        return value.lower()


class ReturnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    params: dict[str, str] = Field(max_length=80)


class VisitIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    path: str = Field(max_length=300)
    source: str | None = Field(default=None, max_length=300)


class ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str = Field(default="", max_length=64)


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _json(view: dict) -> dict:
    return {k: (v.isoformat().replace("+00:00", "Z") if isinstance(v, datetime) else v) for k, v in view.items()}


def _api(exc: BookingError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


def _site(request: Request) -> str | None:
    """The site's public address for Paymob's return and notification: RCM_SITE_URL, else the page that asked."""
    configured = request.app.state.settings.site_url.strip()
    origin = (request.headers.get("origin") or "").strip()
    local = re.match(r"^http://(localhost|127\.0\.0\.1)(:\d+)?$", origin)
    return configured or (origin if origin.startswith("https://") or local else None)


def _booking_id(value: str) -> str:
    if not BOOKING_ID.match(value):
        raise ApiError(404, "booking_not_found", "No such booking")
    return value


def register_booking_routes(app: FastAPI) -> None:
    """Needs app.state.settings and app.state.booking (a BookingService)."""
    holds = RateLimiter(6, 600.0)  # six times held per address in ten minutes: nobody can block the calendar
    confirms = RateLimiter(30, 600.0)
    reads = RateLimiter(120, 60.0)
    notices = RateLimiter(120, 60.0)  # Paymob's servers
    views = RateLimiter(120, 60.0)  # page views per address: a beacon past it is simply not counted

    def booking(request: Request) -> BookingService:
        return request.app.state.booking

    @app.get("/v1/site")
    def site(request: Request):
        settings = request.app.state.settings

        def web(url: str) -> str | None:  # only a web address is ever linked
            return url.strip() if url.strip().startswith("https://") else None

        def whatsapp(number: str) -> str | None:  # wa.me takes the number's digits alone
            digits = re.sub(r"\D", "", number)
            return digits if 8 <= len(digits) <= 15 else None

        contact = settings.contact_email.strip() or None
        public_booking = booking(request).public() if settings.product_profile == "suite" else {
            "open": False, "currency": "USD", "slot_minutes": settings.booking_slot_minutes,
            "paypal_client_id": None, "card": None,
        }
        return {"linkedin_url": web(settings.site_linkedin_url), "contact_email": contact,
                "support_email": settings.support_email.strip() or contact,
                "whatsapp": whatsapp(settings.site_whatsapp),
                "booking_fee_usd": settings.booking_fee_usd if settings.product_profile == "suite" else None,
                "booking": public_booking}

    @app.post("/v1/site/visit", status_code=204)
    def visit(body: VisitIn, request: Request):
        """A page view of the public site: only the day's total per page and source is kept, never who it was."""
        try:
            views.check(_ip(request))
        except ApiError:
            return Response(status_code=204)  # a beacon never reads its answer: past the limit it is not counted
        path = clean_path(body.path)
        if path:
            record(booking(request).sessions, path, clean_source(body.source))
        return Response(status_code=204)

    @app.get("/v1/booking/slots")
    def slots(request: Request):
        reads.check(_ip(request))
        svc = booking(request)
        try:
            free = svc.slots()
        except BookingError as exc:
            raise _api(exc) from exc
        return {"slots": [s.astimezone(UTC).isoformat().replace("+00:00", "Z") for s in free],
                "slot_minutes": svc.settings.booking_slot_minutes}

    @app.post("/v1/booking", status_code=201)
    def hold(body: BookingIn, request: Request):
        holds.check(_ip(request))
        if body.start.tzinfo is None:
            raise ApiError(422, "invalid_booking", "The start time needs its time zone")
        details = Details(name=body.name, email=body.email, organization=body.organization, role=body.role,
                          notes=body.notes, lang=body.lang, visitor_tz=body.visitor_tz)
        try:
            return _json(booking(request).hold(details, body.start.astimezone(UTC), provider=body.provider,
                                               site=_site(request)))
        except BookingError as exc:
            raise _api(exc) from exc

    # Paymob's notification first: its path would otherwise read as a booking id
    @app.post("/v1/booking/paymob/notify")
    async def paymob_notify(request: Request, hmac: str = ""):
        notices.check(_ip(request))
        try:
            payload = await request.json()
        except ValueError as exc:
            raise ApiError(422, "validation_error", "Not JSON") from exc
        obj = payload.get("obj") if isinstance(payload, dict) else None
        if not isinstance(obj, dict):
            raise ApiError(422, "validation_error", "No transaction in the message")
        try:
            booking(request).card_notify(obj, hmac)
        except BookingError as exc:
            raise _api(exc) from exc
        return {"received": True}

    @app.get("/v1/booking/{booking_id}")
    def status(booking_id: str, request: Request):
        reads.check(_ip(request))
        try:
            return _json(booking(request).status(_booking_id(booking_id)))
        except BookingError as exc:
            raise _api(exc) from exc

    @app.post("/v1/booking/{booking_id}/paymob-return")
    def paymob_return(booking_id: str, body: ReturnIn, request: Request):
        confirms.check(_ip(request))
        try:
            return _json(booking(request).card_return(_booking_id(booking_id), body.params))
        except BookingError as exc:
            raise _api(exc) from exc

    @app.post("/v1/booking/{booking_id}/confirm")
    def confirm(booking_id: str, body: ConfirmIn, request: Request):
        confirms.check(_ip(request))
        try:
            return _json(booking(request).confirm(_booking_id(booking_id), body.order_id))
        except BookingError as exc:
            raise _api(exc) from exc

    @app.post("/v1/booking/{booking_id}/approved")
    def approved(booking_id: str, body: ConfirmIn, request: Request):
        confirms.check(_ip(request))
        try:
            return {"approved": booking(request).approved(_booking_id(booking_id), body.order_id)}
        except BookingError as exc:
            raise _api(exc) from exc

    @app.post("/v1/booking/{booking_id}/release", status_code=204)
    def release(booking_id: str, request: Request):
        confirms.check(_ip(request))
        booking(request).release(_booking_id(booking_id))
        return Response(status_code=204)
