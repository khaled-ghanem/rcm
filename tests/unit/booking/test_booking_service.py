"""The booking flow with a fake calendar and a fake PayPal: the time is kept before any money moves, the money is
checked before the meeting is made, and a failing calendar never loses a paid booking."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from rcm.booking.google import CalendarError, Meeting
from rcm.booking.paymob import Intention
from rcm.booking.paypal import Capture, PaymentError
from rcm.booking.service import BookingError, BookingService, Details
from rcm.booking.store import CONFIRMED, PAID, RELEASED, open_store
from rcm.config import Settings

NOW = datetime(2026, 11, 1, 6, 0, tzinfo=UTC)  # Sunday 08:00 in Cairo
VISITOR = Details(name="Dr Sara", email="sara@hospital.example", organization="Al Noor Hospital", lang="en")


class FakeCalendar:
    def __init__(self):
        self.busy_times, self.meetings, self.fail = [], {}, False

    def busy(self, start, end):
        return list(self.busy_times)

    def add_meeting(self, *, event_id, start, end, summary, description, guest_email, guest_name):
        if self.fail:
            raise CalendarError("events.insert: 503")
        self.meetings[event_id] = (start, guest_email, summary)
        return Meeting(event_id, f"https://meet.google.com/{event_id[:3]}")


class FakePayPal:
    def __init__(self):
        self.orders, self.captures, self.refuse, self.amount, self.status = {}, [], None, None, "APPROVED"

    def create_order(self, *, amount, currency, reference, description, brand):
        self.orders[f"O-{reference[:6]}"] = (reference, amount)
        return f"O-{reference[:6]}"

    def order_status(self, order_id):
        return self.status

    def capture(self, order_id):
        if self.refuse:
            raise PaymentError(self.refuse)
        reference, amount = self.orders[order_id]
        self.captures.append(order_id)
        return Capture(order_id, "CAP-" + order_id, "COMPLETED", self.amount or amount, "USD", reference)


class FakePaymob:
    def __init__(self):
        self.intentions = []

    def create_intention(self, **kwargs):
        self.intentions.append(kwargs)
        return Intention(client_secret="cs_" + kwargs["reference"][:6], order_id=f"77{len(self.intentions)}")

    def checkout_url(self, client_secret):
        return "https://pay.example/?cs=" + client_secret

    def verify(self, source, received, nested):
        return received == "good"


def paid_by_card(booking, success=True, cents=500000, currency="EGP"):
    """Paymob's notification obj for this booking's order."""
    return {"id": 9001, "success": success, "pending": False, "amount_cents": cents, "currency": currency,
            "is_voided": False, "is_refunded": False,
            "order": {"id": int(booking["order_id"]), "merchant_order_id": booking["id"]}}


@pytest.fixture()
def make(tmp_path):
    def build(fee=50.0, **overrides):
        values = {"booking_hours": "sun-thu 10:00-12:00", "booking_timezone": "Africa/Cairo", "booking_slot_minutes": 60,
                  "booking_days_ahead": 3, "booking_min_notice_hours": 0, "booking_hold_minutes": 15, **overrides}
        settings = Settings(_env_file=None, env="test", data_dir=tmp_path, booking_fee_usd=fee, **values)
        mails = []
        svc = BookingService(settings, calendar=FakeCalendar(), paypal=FakePayPal(), paymob=FakePaymob(),
                             sessions=open_store("sqlite://", tmp_path), notify=lambda s, t: mails.append(s),
                             clock=lambda: NOW)
        svc.mails = mails
        return svc
    return build


def test_a_paid_booking_holds_the_time_takes_the_fee_then_makes_the_meeting(make):
    svc = make()
    slots = svc.slots()
    assert [s.isoformat() for s in slots[:2]] == ["2026-11-01T08:00:00+00:00", "2026-11-01T09:00:00+00:00"]
    held = svc.hold(VISITOR, slots[0])
    assert held["status"] == "held" and held["order_id"] and held["fee"] == 50.0 and held["meet_url"] is None
    assert slots[0] not in svc.slots()  # kept for this visitor while they pay
    with pytest.raises(BookingError) as err:
        svc.hold(VISITOR, slots[0])
    assert err.value.code == "slot_taken"
    done = svc.confirm(held["id"], held["order_id"])
    assert done["status"] == CONFIRMED and done["meet_url"].startswith("https://meet.google.com/")
    assert svc.paypal.captures == [held["order_id"]]
    assert svc.calendar.meetings[held["id"]][1] == "sara@hospital.example"
    assert svc.confirm(held["id"], held["order_id"])["status"] == CONFIRMED  # a repeated click changes nothing
    assert svc.paypal.captures == [held["order_id"]]


def test_the_page_can_ask_whether_paypal_approved_the_order(make):
    svc = make()
    held = svc.hold(VISITOR, svc.slots()[0])
    assert svc.approved(held["id"], held["order_id"]) is True  # PayPal says APPROVED
    svc.paypal.status = "CREATED"
    assert svc.approved(held["id"], held["order_id"]) is False
    with pytest.raises(BookingError) as err:
        svc.approved(held["id"], "O-someone-else")
    assert err.value.code == "booking_not_found"
    svc.release(held["id"])
    svc.paypal.status = "APPROVED"
    assert svc.approved(held["id"], held["order_id"]) is False  # a time let go is never approved again


def card_hold(svc, start=None):
    view = svc.hold(VISITOR, start or svc.slots()[0], provider="paymob", site="https://teriaq.example")
    with svc.sessions() as db:  # the test reads Paymob's order id as Paymob would send it back
        from rcm.booking.store import Booking

        return {**view, "order_id": db.get(Booking, view["id"]).order_id}


def test_a_card_booking_goes_to_paymobs_page_and_is_booked_by_its_signed_notification(make):
    svc = make(paymob_amount=5000.0)
    assert svc.public()["card"] == {"currency": "EGP", "amount": 5000.0}
    held = card_hold(svc)
    assert held["status"] == "held" and held["checkout_url"].startswith("https://pay.example/?cs=")
    sent = svc.paymob.intentions[0]
    assert sent["amount_cents"] == 500000 and sent["currency"] == "EGP" and sent["reference"] == held["id"]
    assert sent["notification_url"] == "https://teriaq.example/v1/booking/paymob/notify"
    assert sent["redirection_url"] == f"https://teriaq.example/book/return/{held['id']}"
    assert sent["expiration_seconds"] == 15 * 60  # the page stops taking money when the hold ends
    with pytest.raises(BookingError) as err:
        svc.card_notify(paid_by_card(held), "forged")
    assert err.value.code == "bad_signature" and svc.calendar.meetings == {}
    done = svc.card_notify(paid_by_card(held), "good")
    assert done["status"] == CONFIRMED and done["meet_url"] and done["checkout_url"] is None
    assert svc.card_notify(paid_by_card(held), "good")["status"] == CONFIRMED  # Paymob may send it twice
    params = {"id": "9001", "success": "true", "pending": "false", "amount_cents": "500000", "currency": "EGP",
              "order": held["order_id"], "hmac": "good"}
    assert svc.card_return(held["id"], params)["status"] == CONFIRMED  # the visitor's return after the notification
    assert len(svc.calendar.meetings) == 1
    with pytest.raises(BookingError):
        svc.confirm(held["id"], held["order_id"])  # Confirm is PayPal's step


def test_a_declined_or_wrong_card_payment_books_nothing(make):
    svc = make(paymob_amount=5000.0)
    held = card_hold(svc)
    assert svc.card_notify(paid_by_card(held, success=False), "good")["status"] == "held"  # may try another card
    assert svc.card_notify(paid_by_card(held, cents=100), "good")["status"] == "held"
    assert svc.calendar.meetings == {} and len(svc.mails) == 1 and "does not match" in svc.mails[0]
    with pytest.raises(BookingError) as err:
        svc.card_return(held["id"], {"id": "1", "success": "true", "order": "999", "hmac": "good"})  # another order
    assert err.value.code == "booking_not_found"


def test_a_card_paid_after_the_time_was_taken_tells_the_owner_and_books_nothing(make):
    svc = make(paymob_amount=5000.0)
    start = svc.slots()[0]
    held = card_hold(svc, start)
    svc.clock = lambda: NOW + timedelta(minutes=30)  # the hold lapsed
    svc.calendar.busy_times = [(start, start + timedelta(minutes=60))]
    svc._busy = None
    done = svc.card_notify(paid_by_card(held), "good")
    assert done["status"] == PAID and done["problem"] == "paid_time_taken" and svc.calendar.meetings == {}
    assert len(svc.mails) == 1 and "after the time was taken" in svc.mails[0]


def test_paying_by_card_alone_opens_booking_and_an_unconfigured_card_is_refused(make):
    svc = make(paymob_amount=5000.0)
    svc.paypal = None
    assert svc.is_open and svc.public()["paypal_client_id"] is None
    with pytest.raises(BookingError) as err:
        svc.hold(VISITOR, svc.slots()[0])  # PayPal asked for, not configured
    assert err.value.code == "payment_method_unavailable"
    plain = make()
    assert plain.public()["card"] is None
    with pytest.raises(BookingError):
        plain.hold(VISITOR, plain.slots()[0], provider="paymob", site="https://teriaq.example")


def test_only_the_order_made_for_the_booking_confirms_it(make):
    svc = make()
    held = svc.hold(VISITOR, svc.slots()[0])
    with pytest.raises(BookingError) as err:
        svc.confirm(held["id"], "O-someone-else")
    assert err.value.code == "booking_not_found" and svc.paypal.captures == []


def test_a_wrong_amount_is_not_a_booking_and_the_owner_is_told(make):
    svc = make()
    held = svc.hold(VISITOR, svc.slots()[0])
    svc.paypal.amount = Decimal("1.00")
    with pytest.raises(BookingError) as err:
        svc.confirm(held["id"], held["order_id"])
    assert err.value.code == "payment_failed" and svc.calendar.meetings == {}
    assert len(svc.mails) == 1 and "does not match" in svc.mails[0]


def test_a_declined_card_keeps_the_time_until_the_visitor_lets_it_go(make):
    svc = make()
    start = svc.slots()[0]
    held = svc.hold(VISITOR, start)
    svc.paypal.refuse = "declined"
    with pytest.raises(BookingError) as err:
        svc.confirm(held["id"], held["order_id"])
    assert err.value.code == "payment_declined" and start not in svc.slots()
    svc.release(held["id"])
    assert start in svc.slots()


def test_a_payment_paypal_refuses_for_compliance_tells_the_owner(make):
    svc = make()
    held = svc.hold(VISITOR, svc.slots()[0])

    def refuse(order_id):
        raise PaymentError("declined", "COMPLIANCE_VIOLATION")

    svc.paypal.capture = refuse
    with pytest.raises(BookingError) as err:
        svc.confirm(held["id"], held["order_id"])
    assert err.value.code == "payment_declined" and len(svc.mails) == 1 and "COMPLIANCE_VIOLATION" in svc.mails[0]


def test_a_lapsed_hold_is_kept_when_free_and_refused_before_any_payment_when_taken(make):
    svc = make()
    start = svc.slots()[0]
    first = svc.hold(VISITOR, start)
    svc.clock = lambda: NOW + timedelta(minutes=20)  # the hold lapsed while the visitor paid
    assert svc.confirm(first["id"], first["order_id"])["status"] == CONFIRMED  # nobody took it: kept

    svc = make()
    start = svc.slots()[1]
    late = svc.hold(VISITOR, start)
    svc.clock = lambda: NOW + timedelta(minutes=20)
    svc.calendar.busy_times = [(start, start + timedelta(minutes=60))]  # the owner filled the time meanwhile
    svc._busy = None
    with pytest.raises(BookingError) as err:
        svc.confirm(late["id"], late["order_id"])
    assert err.value.code == "booking_expired" and svc.paypal.captures == []


def test_a_paid_booking_survives_a_failing_calendar_and_is_written_later(make):
    svc = make()
    start = svc.slots()[0]
    held = svc.hold(VISITOR, start)
    svc.calendar.fail = True
    paid = svc.confirm(held["id"], held["order_id"])
    assert paid["status"] == PAID and paid["meet_url"] is None and len(svc.mails) == 1
    svc.calendar.fail = False
    svc._retried = 0.0
    assert start not in svc.slots()  # still the visitor's; this call also wrote the meeting
    assert svc.confirm(held["id"], held["order_id"])["status"] == CONFIRMED
    assert svc.paypal.captures == [held["order_id"]] and len(svc.mails) == 1  # charged once, told once


@pytest.mark.parametrize("fee", [0.0, None])
def test_a_free_booking_is_confirmed_at_once_and_needs_no_paypal(make, fee):
    svc = make(fee=fee)
    svc.paypal = None
    assert svc.is_open and svc.public()["paypal_client_id"] is None
    done = svc.hold(VISITOR, svc.slots()[0])
    assert done["status"] == CONFIRMED and done["fee"] is None and done["order_id"] is None


def test_booking_is_closed_without_a_calendar_or_without_paypal_for_a_fee(make):
    svc = make()
    svc.paypal = None
    assert not svc.is_open
    with pytest.raises(BookingError) as err:
        svc.slots()
    assert err.value.code == "booking_closed"
    svc = make()
    svc.calendar = None
    assert not svc.is_open and svc.public() == {"open": False, "currency": "USD", "slot_minutes": 60,
                                                "paypal_client_id": None, "card": None}
    assert not make(booking_hours="someday 10:00-11:00").is_open


def test_a_free_booking_with_a_failing_calendar_lets_the_time_go(make):
    svc = make(fee=0)
    start = svc.slots()[0]
    svc.calendar.fail = True
    with pytest.raises(BookingError) as err:
        svc.hold(VISITOR, start)
    assert err.value.code == "calendar_unavailable"
    with svc.sessions() as db:
        from rcm.booking.store import Booking

        assert [b.status for b in db.query(Booking)] == [RELEASED]
