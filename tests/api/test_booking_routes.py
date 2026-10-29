"""The booking service on its own (rcm.booking.app): what the public site calls, without the platform."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from tests.unit.booking.test_booking_service import FakeCalendar, FakePaymob, FakePayPal

from rcm.booking.app import create_booking_app
from rcm.booking.service import BookingService
from rcm.booking.store import open_store
from rcm.config import Settings

NOW = datetime(2026, 11, 1, 6, 0, tzinfo=UTC)
FORM = {"name": "Dr Sara", "email": "Sara@Hospital.example", "organization": "Al Noor Hospital", "lang": "ar",
        "visitor_tz": "Asia/Riyadh"}


@pytest.fixture()
def booking(tmp_path):
    settings = Settings(_env_file=None, env="test", data_dir=tmp_path, booking_fee_usd=50.0, paypal_client_id="pub-id",
                        booking_hours="sun-thu 10:00-12:00", booking_min_notice_hours=0, booking_slot_minutes=60)
    svc = BookingService(settings, calendar=FakeCalendar(), paypal=FakePayPal(), sessions=open_store("sqlite://", tmp_path),
                         notify=lambda s, t: None, clock=lambda: NOW)
    return TestClient(create_booking_app(settings, svc), raise_server_exceptions=False)


def test_the_site_books_a_paid_meeting_through_the_booking_service_alone(booking):
    site = booking.get("/v1/site").json()
    assert site["booking"] == {"open": True, "currency": "USD", "slot_minutes": 60, "paypal_client_id": "pub-id",
                               "card": None}
    slots = booking.get("/v1/booking/slots").json()
    assert slots["slots"][0] == "2026-11-01T08:00:00Z" and slots["slot_minutes"] == 60
    res = booking.post("/v1/booking", json={**FORM, "start": slots["slots"][0]})
    assert res.status_code == 201
    held = res.json()
    assert held["status"] == "held" and held["start"] == "2026-11-01T08:00:00Z" and held["order_id"]
    assert booking.post("/v1/booking", json={**FORM, "start": slots["slots"][0]}).json()["error"]["code"] == "slot_taken"
    assert booking.post(f"/v1/booking/{held['id']}/approved", json={"order_id": held["order_id"]}).json() == {"approved": True}
    done = booking.post(f"/v1/booking/{held['id']}/confirm", json={"order_id": held["order_id"]}).json()
    assert done["status"] == "confirmed" and done["meet_url"]
    assert booking.get("/healthz").json() == {"status": "ok", "booking_open": True}


def test_the_booking_form_is_checked_and_errors_keep_the_api_shape(booking):
    start = booking.get("/v1/booking/slots").json()["slots"][0]
    bad = booking.post("/v1/booking", json={**FORM, "email": "not-an-address", "start": start})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "validation_error"
    naive = booking.post("/v1/booking", json={**FORM, "start": "2026-11-01T08:00:00"})
    assert naive.json()["error"]["code"] == "invalid_booking"
    odd = booking.post("/v1/booking", json={**FORM, "start": "2026-11-01T08:10:00Z"})  # not one of the slots
    assert odd.status_code == 409 and odd.json()["error"]["code"] == "slot_taken"
    assert booking.post("/v1/booking/nothing/confirm", json={"order_id": "x"}).status_code == 404
    assert booking.post("/v1/booking/" + "0" * 32 + "/release").status_code == 204


def test_holding_times_is_limited_per_address(booking):
    slots = booking.get("/v1/booking/slots").json()["slots"]
    codes = [booking.post("/v1/booking", json={**FORM, "start": s}).status_code for s in slots[:7]]
    assert codes[:6] == [201] * 6 and codes[6] == 429


@pytest.fixture()
def card(tmp_path):
    settings = Settings(_env_file=None, env="test", data_dir=tmp_path, booking_fee_usd=50.0, paymob_amount=2500.0,
                        booking_hours="sun-thu 10:00-12:00", booking_min_notice_hours=0, booking_slot_minutes=60)
    svc = BookingService(settings, calendar=FakeCalendar(), paypal=None, paymob=FakePaymob(),
                         sessions=open_store("sqlite://", tmp_path), notify=lambda s, t: None, clock=lambda: NOW)
    return TestClient(create_booking_app(settings, svc), raise_server_exceptions=False)


def test_a_card_booking_through_paymobs_page_and_its_signed_messages(card):
    assert card.get("/v1/site").json()["booking"]["card"] == {"currency": "EGP", "amount": 2500.0}
    start = card.get("/v1/booking/slots").json()["slots"][0]
    no_origin = card.post("/v1/booking", json={**FORM, "start": start, "provider": "paymob"})
    assert no_origin.json()["error"]["code"] == "payment_method_unavailable"  # nowhere to come back to
    held = card.post("/v1/booking", json={**FORM, "start": start, "provider": "paymob"},
                     headers={"Origin": "https://teriaq.example"}).json()
    assert held["status"] == "held" and held["checkout_url"] and held["order_id"] is None
    order = card.app.state.booking.paymob.intentions[0]
    assert order["redirection_url"] == f"https://teriaq.example/book/return/{held['id']}"
    obj = {"id": 5, "success": True, "pending": False, "amount_cents": 250000, "currency": "EGP", "is_voided": False,
           "is_refunded": False, "order": {"id": 771, "merchant_order_id": held["id"]}}
    assert card.post("/v1/booking/paymob/notify?hmac=forged", json={"type": "TRANSACTION", "obj": obj}).status_code == 403
    assert card.post("/v1/booking/paymob/notify?hmac=good", json={"type": "TRANSACTION", "obj": obj}).json() == {"received": True}
    assert card.get(f"/v1/booking/{held['id']}").json()["status"] == "confirmed"
    back = card.post(f"/v1/booking/{held['id']}/paymob-return",
                     json={"params": {"id": "5", "success": "true", "order": "771", "hmac": "good"}}).json()
    assert back["status"] == "confirmed" and back["meet_url"]
    assert card.get("/v1/booking/" + "f" * 32).status_code == 404


def test_the_site_counts_page_views_as_daily_totals_and_nothing_about_a_person(booking):
    from rcm.booking.visits import clean_path, clean_source, report

    sessions = booking.app.state.booking.sessions
    for body in ({"path": "/services/recovery?utm_source=linkedin", "source": "LinkedIn"},
                 {"path": "/services/recovery#top", "source": "linkedin"},
                 {"path": "/book/return/" + "a" * 32, "source": "www.Google.com"},
                 {"path": "/", "source": None},
                 {"path": "https://elsewhere.example/x", "source": "spam"}):  # not a page of the site: not counted
        assert booking.post("/v1/site/visit", json=body).status_code == 204
    got = report(sessions, days=1)
    assert got["views"] == 4 and dict(got["by_page"]) == {"/services/recovery": 2, "/book/return/:id": 1, "/": 1}
    assert dict(got["by_source"]) == {"linkedin": 2, "google.com": 1, "direct": 1}
    # what is kept: the day, the page and the source, nothing else
    from rcm.booking.store import SiteVisit
    assert set(SiteVisit.__table__.columns.keys()) == {"day", "path", "source", "count"}
    assert clean_path("/a//b") is None and clean_path("/x<script>") is None and clean_source("") == "direct"
