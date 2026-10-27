"""Google Calendar and PayPal against recorded-shape answers (httpx.MockTransport): no network."""

import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from rcm.booking.google import CalendarError, GoogleCalendar
from rcm.booking.paypal import PaymentError, PayPal

START = datetime(2026, 11, 2, 8, 0, tzinfo=UTC)
END = datetime(2026, 11, 2, 8, 45, tzinfo=UTC)


def google(handler) -> GoogleCalendar:
    def route(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            assert b"grant_type=refresh_token" in request.content
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer at"
        return handler(request)

    return GoogleCalendar("cid", "secret", "refresh", http=httpx.Client(transport=httpx.MockTransport(route)))


def test_google_reads_busy_times_and_adds_a_meeting_with_a_meet_link_once():
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path, dict(request.url.params)))
        if request.url.path.endswith("/freeBusy"):
            return httpx.Response(200, json={"calendars": {"primary": {"busy": [
                {"start": "2026-11-02T09:00:00Z", "end": "2026-11-02T10:00:00Z"}]}}})
        body = json.loads(request.content)
        assert body["conferenceData"]["createRequest"]["conferenceSolutionKey"] == {"type": "hangoutsMeet"}
        assert body["attendees"] == [{"email": "ceo@hospital.example", "displayName": "Dr Sara"}]
        return httpx.Response(200, json={"id": body["id"], "hangoutLink": "https://meet.google.com/abc-defg-hij"})

    cal = google(handler)
    assert cal.busy(START, END) == [(datetime(2026, 11, 2, 9, tzinfo=UTC), datetime(2026, 11, 2, 10, tzinfo=UTC))]
    meeting = cal.add_meeting(event_id="a" * 32, start=START, end=END, summary="s", description="d",
                              guest_email="ceo@hospital.example", guest_name="Dr Sara")
    assert meeting.meet_url == "https://meet.google.com/abc-defg-hij" and meeting.event_id == "a" * 32
    insert = calls[-1]
    assert insert[2] == {"conferenceDataVersion": "1", "sendUpdates": "all"}  # Google e-mails the invitation


def test_google_takes_the_existing_event_on_a_repeat_and_names_failures_without_data():
    def handler(request):
        if request.method == "POST":
            return httpx.Response(409, json={"error": {"code": 409, "status": "ALREADY_EXISTS"}})
        return httpx.Response(200, json={"id": "b" * 32, "conferenceData": {"entryPoints": [
            {"entryPointType": "video", "uri": "https://meet.google.com/xyz"}]}})

    meeting = google(handler).add_meeting(event_id="b" * 32, start=START, end=END, summary="s", description="d",
                                          guest_email="a@b.example", guest_name="A")
    assert meeting.meet_url == "https://meet.google.com/xyz"
    refused = GoogleCalendar("cid", "secret", "refresh", http=httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(400, json={"error": "invalid_grant"}))))
    with pytest.raises(CalendarError, match="token: 400 invalid_grant"):
        refused.busy(START, END)


def paypal(handler) -> PayPal:
    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/oauth2/token":
            return httpx.Response(200, json={"access_token": "pt", "expires_in": 30000})
        assert request.url.host == "api-m.sandbox.paypal.com"
        assert request.headers["Authorization"] == "Bearer pt"
        return handler(request)

    return PayPal("cid", "secret", "sandbox", http=httpx.Client(transport=httpx.MockTransport(route)))


def captured(reference="r1", value="50.00", status="COMPLETED"):
    return {"id": "ORDER1", "status": "COMPLETED", "purchase_units": [{"reference_id": reference, "payments": {
        "captures": [{"id": "CAP1", "status": status, "amount": {"currency_code": "USD", "value": value}}]}}]}


def test_paypal_makes_the_order_without_shipping_and_captures_it_once():
    seen = []

    def handler(request):
        seen.append((request.url.path, request.headers.get("PayPal-Request-Id")))
        if request.url.path == "/v2/checkout/orders":
            body = json.loads(request.content)
            assert body["purchase_units"][0]["amount"] == {"currency_code": "USD", "value": "50.00"}
            assert body["application_context"]["shipping_preference"] == "NO_SHIPPING"
            return httpx.Response(201, json={"id": "ORDER1", "status": "CREATED"})
        return httpx.Response(201, json=captured())

    pp = paypal(handler)
    assert pp.create_order(amount=Decimal("50"), currency="USD", reference="r1", description="d", brand="b") == "ORDER1"
    cap = pp.capture("ORDER1")
    assert (cap.status, cap.amount, cap.currency, cap.reference, cap.capture_id) == ("COMPLETED", Decimal("50.00"),
                                                                                     "USD", "r1", "CAP1")
    assert seen == [("/v2/checkout/orders", "order-r1"), ("/v2/checkout/orders/ORDER1/capture", "capture-ORDER1")]


@pytest.mark.parametrize(("issue", "code"), [("INSTRUMENT_DECLINED", "declined"), ("COMPLIANCE_VIOLATION", "declined"),
                                             ("ORDER_NOT_APPROVED", "not_approved"), ("PAYER_ACTION_REQUIRED", "failed")])
def test_paypal_names_why_a_capture_failed(issue, code):
    pp = paypal(lambda r: httpx.Response(422, json={"name": "UNPROCESSABLE_ENTITY", "details": [{"issue": issue}]}))
    with pytest.raises(PaymentError) as err:
        pp.capture("ORDER1")
    assert err.value.code == code


def test_paypal_reads_an_order_status():
    pp = paypal(lambda r: httpx.Response(200, json={"id": "ORDER1", "status": "APPROVED"}))
    assert pp.order_status("ORDER1") == "APPROVED"


def test_paypal_reads_an_order_captured_already():
    def handler(request):
        if request.method == "POST":
            return httpx.Response(422, json={"details": [{"issue": "ORDER_ALREADY_CAPTURED"}]})
        return httpx.Response(200, json=captured())

    assert paypal(handler).capture("ORDER1").capture_id == "CAP1"
