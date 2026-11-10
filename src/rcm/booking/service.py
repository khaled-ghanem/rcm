"""Booking the introductory meeting (the public site's /book): free times, a hold while the visitor pays, the
confirmation.

    slots()                the free start times (UTC): the owner's hours (hours.py) minus Google Calendar's busy times
                           and the times other visitors hold or booked
    hold(details, start)   keeps the time for RCM_BOOKING_HOLD_MINUTES and, with a fee, opens the PayPal order;
                           free (fee 0 or unset), the meeting is booked at once
    confirm(id, order_id)  the visitor approved the payment and pressed Confirm: the time is checked to be still
                           theirs, the order is captured (amount, currency and booking checked), then the meeting goes
                           into the owner's calendar with a Meet link and Google e-mails the invitation
    release(id)            the visitor changed the time or gave up before paying

By card (Paymob): hold(details, start, provider="paymob") keeps the time and opens a Paymob payment intention for
RCM_PAYMOB_AMOUNT; the visitor pays on Paymob's page. Paymob's signed notification (card_notify) and the visitor's
signed return (card_return) settle it: the amount, currency and order are checked, then the meeting is written. The
intention expires with the hold, so a card is not charged for a time let go; if it ever is, the owner is told.

Money is never taken for a time that is not kept: the time is checked before the capture. If the calendar fails
after the money was taken, the booking stays `paid` (its time still kept), the owner is told by e-mail (or the log),
and the meeting is written at the next chance (the next visitor who opens the page). One process serves the bookings
(a lock orders holds and confirmations); more processes would need a database lock instead.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.booking.google import CalendarError, GoogleCalendar
from rcm.booking.hours import HoursError, Week, free_slots, parse_hours
from rcm.booking.paymob import Paymob, PaymobError, Transaction, transaction
from rcm.booking.paypal import PaymentError, PayPal
from rcm.booking.store import (
    CONFIRMED,
    HELD,
    PAID,
    PAYMOB,
    PAYPAL,
    RELEASED,
    Booking,
    now_utc,
    open_store,
    utc,
)
from rcm.config.settings import secret_value
from rcm.logging import get_logger

log = get_logger("booking")

CURRENCY = "USD"
BRAND = "Teriaq | ترياق"
BUSY_CACHE_SECONDS = 60.0  # Google's busy times are read at most once a minute
RETRY_SECONDS = 300.0  # paid bookings whose meeting is not written yet are tried again this often
CAPTURE_MINUTES = 10  # the time stays the visitor's this long while PayPal takes the money


class BookingError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass(frozen=True)
class Details:
    name: str
    email: str
    organization: str
    role: str = ""
    notes: str = ""
    lang: str = "ar"
    visitor_tz: str = ""


def fee_of(fee_usd: float | None) -> Decimal | None:
    """The fee to charge; None = nothing to pay (0 = free, unset = no fee)."""
    return Decimal(str(fee_usd)).quantize(Decimal("0.01")) if fee_usd else None


def owner_mail(settings) -> Callable[[str, str], None]:
    """Tell the owner something needs them: Amazon SES when RCM_MAIL_FROM and RCM_OWNER_EMAIL are set, else the log."""

    def send(subject: str, text: str) -> None:
        if not (settings.mail_from and settings.owner_email):
            log.warning("booking needs the owner (no RCM_MAIL_FROM / RCM_OWNER_EMAIL to mail it): %s", subject)
            return
        try:
            import boto3

            boto3.client("sesv2", region_name=settings.aws_region or None).send_email(
                FromEmailAddress=settings.mail_from, Destination={"ToAddresses": [settings.owner_email]},
                Content={"Simple": {"Subject": {"Data": subject, "Charset": "UTF-8"},
                                    "Body": {"Text": {"Data": text, "Charset": "UTF-8"}}}})
        except Exception as exc:  # the booking itself is already saved
            log.error("owner mail failed: %s (%s)", type(exc).__name__, subject)

    return send


class BookingService:
    def __init__(self, settings, *, calendar: GoogleCalendar | None, paypal: PayPal | None,
                 paymob: Paymob | None = None, sessions: sessionmaker[Session] | None = None,
                 notify: Callable[[str, str], None] | None = None, clock: Callable[[], datetime] = now_utc) -> None:
        self.settings, self.calendar, self.paypal, self.paymob, self.clock = settings, calendar, paypal, paymob, clock
        self.notify = notify or owner_mail(settings)
        self._sessions = sessions
        self._lock = threading.Lock()
        self._busy: tuple[float, datetime, list[tuple[datetime, datetime]]] | None = None
        self._retried = 0.0
        self.week: Week | None = None
        self.tz: ZoneInfo | None = None
        try:
            self.week, self.tz = parse_hours(settings.booking_hours), ZoneInfo(settings.booking_timezone)
        except (HoursError, ZoneInfoNotFoundError, ValueError) as exc:
            log.error("booking closed: bad hours or time zone (%s)", exc)

    @classmethod
    def from_settings(cls, settings) -> BookingService:
        s = settings
        calendar = (GoogleCalendar(s.google_client_id, secret_value(s.google_client_secret), secret_value(s.google_refresh_token), s.google_calendar_id)
                    if s.google_client_id and secret_value(s.google_client_secret) and secret_value(s.google_refresh_token) else None)
        paypal = (PayPal(s.paypal_client_id, secret_value(s.paypal_client_secret), s.paypal_env)
                  if s.paypal_client_id and secret_value(s.paypal_client_secret) else None)
        paymob = (Paymob(secret_value(s.paymob_secret_key), s.paymob_public_key, s.paymob_integration_id, secret_value(s.paymob_hmac_secret),
                         api=s.paymob_api, checkout=s.paymob_checkout)
                  if secret_value(s.paymob_secret_key) and s.paymob_public_key and s.paymob_integration_id and secret_value(s.paymob_hmac_secret)
                  else None)
        return cls(settings, calendar=calendar, paypal=paypal, paymob=paymob)

    @property
    def sessions(self) -> sessionmaker[Session]:  # opened on first use: a platform that never books makes no file
        if self._sessions is None:
            self._sessions = open_store(secret_value(self.settings.booking_database_url), self.settings.data_dir)
        return self._sessions

    @property
    def fee(self) -> Decimal | None:
        return fee_of(self.settings.booking_fee_usd)

    @property
    def card_amount(self) -> Decimal | None:
        """The fee by card (Paymob), in RCM_PAYMOB_CURRENCY; None = no card payment."""
        amount = self.settings.paymob_amount
        return Decimal(str(amount)).quantize(Decimal("0.01")) if self.paymob and amount else None

    @property
    def is_open(self) -> bool:
        return (self.calendar is not None and self.week is not None and self.tz is not None
                and (self.fee is None or self.paypal is not None or self.card_amount is not None))

    def public(self) -> dict:
        """What the site needs to show the booking form (the PayPal client id is public by design)."""
        paid = self.is_open and self.fee is not None
        card = self.card_amount if paid else None
        return {"open": self.is_open, "currency": CURRENCY, "slot_minutes": self.settings.booking_slot_minutes,
                "paypal_client_id": self.settings.paypal_client_id if paid and self.paypal else None,
                "card": {"currency": self.settings.paymob_currency, "amount": float(card)} if card else None}

    # free times -------------------------------------------------------------------------------------------------

    def _require_open(self) -> None:
        if not self.is_open:
            raise BookingError(503, "booking_closed", "Online booking is not open yet")

    def _calendar_busy(self, now: datetime) -> list[tuple[datetime, datetime]]:
        if self._busy and self._busy[0] > time.monotonic() and self._busy[1] <= now:
            return self._busy[2]
        assert self.calendar is not None
        try:
            busy = self.calendar.busy(now, now + timedelta(days=self.settings.booking_days_ahead + 1))
        except CalendarError as exc:
            log.error("calendar busy times failed: %s", exc)
            raise BookingError(502, "calendar_unavailable", "The calendar did not answer; try again in a minute") from exc
        self._busy = (time.monotonic() + BUSY_CACHE_SECONDS, now, busy)
        return busy

    def _taken(self, db: Session, now: datetime, exclude: str | None = None) -> list[tuple[datetime, datetime]]:
        rows = db.scalars(select(Booking).where(
            Booking.end_at > now,
            or_(Booking.status.in_((PAID, CONFIRMED)), (Booking.status == HELD) & (Booking.hold_until > now)))).all()
        return [(utc(b.start_at), utc(b.end_at)) for b in rows if b.id != exclude]  # type: ignore[misc]

    def _free(self, db: Session, now: datetime) -> list[datetime]:
        assert self.week is not None and self.tz is not None
        s = self.settings
        return free_slots(now, week=self.week, tz=self.tz, slot_minutes=s.booking_slot_minutes,
                          days_ahead=s.booking_days_ahead, notice_hours=s.booking_min_notice_hours,
                          busy=self._calendar_busy(now) + self._taken(db, now))

    def slots(self) -> list[datetime]:
        self._require_open()
        now = self.clock()
        self._retry_unscheduled()
        with self.sessions() as db:
            return self._free(db, now)

    # booking ----------------------------------------------------------------------------------------------------

    def hold(self, details: Details, start: datetime, provider: str = PAYPAL, site: str | None = None) -> dict:
        """Keep the time; with a fee, open the payment (PayPal's order, or Paymob's page for a card). `site` is the
        site's public address, for Paymob's return and notification."""
        self._require_open()
        now, fee = self.clock(), self.fee
        card = provider == PAYMOB and fee is not None
        if card and (self.card_amount is None or not site):
            raise BookingError(409, "payment_method_unavailable", "Paying by card is not available")
        if fee is not None and not card and self.paypal is None:
            raise BookingError(409, "payment_method_unavailable", "Paying with PayPal is not available")
        amount, currency = (self.card_amount, self.settings.paymob_currency) if card else (fee, CURRENCY)
        with self._lock, self.sessions() as db:
            if start not in self._free(db, now):
                raise BookingError(409, "slot_taken", "That time is no longer free")
            booking = Booking(id=uuid.uuid4().hex, status=HELD, start_at=start,
                              end_at=start + timedelta(minutes=self.settings.booking_slot_minutes),
                              hold_until=now + timedelta(minutes=self.settings.booking_hold_minutes),
                              name=details.name, email=details.email, organization=details.organization,
                              role=details.role, notes=details.notes, lang=details.lang, visitor_tz=details.visitor_tz,
                              fee=f"{amount:.2f}" if amount else None, currency=currency, created_at=now,
                              provider=(PAYMOB if card else PAYPAL) if fee else None)
            db.add(booking)
            db.commit()
            booking_id = booking.id
        if fee is None:
            return self._schedule(booking_id, paid=False)
        if card:
            return self._open_card(booking_id, details, amount, currency, site)  # type: ignore[arg-type]
        assert self.paypal is not None
        try:
            order = self.paypal.create_order(amount=fee, currency=CURRENCY, reference=booking_id, brand=BRAND,
                                             description="Teriaq introductory meeting and private demo")
        except PaymentError as exc:
            log.error("booking %s: PayPal order failed: %s", booking_id[:8], exc)
            self._update(booking_id, status=RELEASED, problem="paypal_order")
            raise BookingError(502, "payment_unavailable", "The payment service did not answer; try again") from exc
        return self._update(booking_id, order_id=order)

    def confirm(self, booking_id: str, order_id: str) -> dict:
        self._require_open()
        now = self.clock()
        with self._lock, self.sessions() as db:
            b = db.get(Booking, booking_id)
            if b is None or (b.fee and b.order_id != order_id):  # only the order this server made for this booking
                raise BookingError(404, "booking_not_found", "No such booking")
            if b.provider == PAYMOB:  # a card payment is settled by Paymob's signed messages, not by Confirm
                raise BookingError(409, "payment_method_unavailable", "This booking is paid by card")
            if b.status in (CONFIRMED, PAID) or not b.fee:  # done already (a repeated click), or waiting for Google
                pass
            elif b.status == RELEASED:
                raise BookingError(409, "booking_expired", "The time was let go; choose a time again")
            else:  # held: the time must still be this visitor's before any money moves
                if utc(b.hold_until) <= now:  # type: ignore[operator]
                    busy = self._calendar_busy(now) + self._taken(db, now, exclude=b.id)
                    start, end = utc(b.start_at), utc(b.end_at)
                    if any(s < end and start < e for s, e in busy):  # type: ignore[operator]
                        b.status = RELEASED
                        db.commit()
                        raise BookingError(409, "booking_expired", "The time was taken meanwhile; choose another")
                b.hold_until = now + timedelta(minutes=CAPTURE_MINUTES)
                db.commit()
            status, fee = b.status, b.fee
        if status == HELD and fee:
            self._capture(booking_id, order_id, Decimal(fee))
        if status == CONFIRMED:
            return self._view(booking_id)
        return self._schedule(booking_id, paid=bool(fee))

    def _capture(self, booking_id: str, order_id: str, fee: Decimal) -> None:
        assert self.paypal is not None
        try:
            cap = self.paypal.capture(order_id)
        except PaymentError as exc:
            log.warning("booking %s: capture refused: %s", booking_id[:8], exc)  # PayPal's issue name, no personal data
            if exc.detail in ("COMPLIANCE_VIOLATION", "PAYEE_BLOCKED_TRANSACTION"):  # may be the owner's account itself
                self.notify(f"Teriaq booking {booking_id[:8]}: PayPal refused a payment ({exc.detail})",
                            f"PayPal refused order {order_id} with {exc.detail}. If every payment fails this way, check "
                            "the PayPal account's limits and countries, or ask PayPal's merchant support.")
            if exc.code == "declined":
                raise BookingError(402, "payment_declined", "The payment was declined; try another card or account") from exc
            if exc.code == "not_approved":
                raise BookingError(409, "payment_not_approved", "The payment is not approved yet") from exc
            if exc.code == "unavailable":
                raise BookingError(502, "payment_unavailable", "The payment service did not answer; try again") from exc
            raise BookingError(402, "payment_failed", "The payment did not go through") from exc
        right = (cap.status in ("COMPLETED", "PENDING") and cap.amount == fee and cap.currency == CURRENCY
                 and cap.reference in (None, booking_id))
        if not right:
            log.error("booking %s: capture does not match (%s %s %s)", booking_id[:8], cap.status, cap.amount, cap.currency)
            self._update(booking_id, problem="payment_mismatch", capture_id=cap.capture_id, capture_status=cap.status)
            self.notify(f"Teriaq booking {booking_id[:8]}: the PayPal payment does not match the fee",
                        f"Order {order_id}, capture {cap.capture_id}: {cap.status} {cap.amount} {cap.currency} "
                        f"(expected COMPLETED {fee} {CURRENCY}). Check it in PayPal and refund if needed.")
            raise BookingError(402, "payment_failed", "The payment did not go through")
        self._update(booking_id, status=PAID, capture_id=cap.capture_id, capture_status=cap.status)

    def _schedule(self, booking_id: str, paid: bool) -> dict:
        """Write the meeting into the owner's calendar (idempotent: the event id is the booking id)."""
        assert self.calendar is not None
        with self.sessions() as db:
            b = db.get(Booking, booking_id)
            assert b is not None
            if b.status == CONFIRMED:
                return self._view(booking_id)
            description = _description(b)
            args = dict(event_id=b.id, start=utc(b.start_at), end=utc(b.end_at), summary=f"{BRAND} · {b.organization}",
                        description=description, guest_email=b.email, guest_name=b.name)
            reported = b.problem == "calendar"
        try:
            meeting = self.calendar.add_meeting(**args)  # type: ignore[arg-type]
        except CalendarError as exc:
            log.error("booking %s: calendar write failed: %s", booking_id[:8], exc)
            if not paid:  # nothing was paid: let the time go and say so
                self._update(booking_id, status=RELEASED, problem="calendar")
                raise BookingError(502, "calendar_unavailable", "The calendar did not answer; try again in a minute") from exc
            if not reported:
                self.notify(f"Teriaq booking {booking_id[:8]}: paid, but the meeting is not in the calendar yet",
                            f"Google Calendar refused ({exc}). The time stays held and the service retries; if it "
                            "keeps failing, run python -m rcm.booking.google_auth again.\n\n" + description)
            return self._update(booking_id, problem="calendar")
        self._busy = None
        return self._update(booking_id, status=CONFIRMED, event_id=meeting.event_id, meet_url=meeting.meet_url,
                            confirmed_at=self.clock(), hold_until=None, problem=None)

    def _retry_unscheduled(self) -> None:
        if time.monotonic() - self._retried < RETRY_SECONDS:
            return
        self._retried = time.monotonic()
        with self.sessions() as db:
            waiting = db.scalars(select(Booking.id).where(Booking.status == PAID)).all()
        for booking_id in waiting:
            try:
                self._schedule(booking_id, paid=True)
            except Exception as exc:  # never stops the page from showing the free times
                log.error("booking %s: retry failed: %s", booking_id[:8], type(exc).__name__)

    # by card (Paymob) --------------------------------------------------------------------------------------------

    def _open_card(self, booking_id: str, details: Details, amount: Decimal, currency: str, site: str) -> dict:
        assert self.paymob is not None
        base = site.rstrip("/")
        try:
            intention = self.paymob.create_intention(
                amount_cents=int(amount * 100), currency=currency, reference=booking_id,
                item="Teriaq meeting and private demo", name=details.name, email=details.email,
                notification_url=f"{base}/v1/booking/paymob/notify", redirection_url=f"{base}/book/return/{booking_id}",
                expiration_seconds=self.settings.booking_hold_minutes * 60)
        except PaymobError as exc:
            log.error("booking %s: Paymob intention failed: %s", booking_id[:8], exc)
            self._update(booking_id, status=RELEASED, problem="paymob_intention")
            raise BookingError(502, "payment_unavailable", "The payment service did not answer; try again") from exc
        return self._update(booking_id, order_id=intention.order_id, checkout=intention.client_secret)

    def card_notify(self, obj: dict, received_hmac: str) -> dict:
        """Paymob's server-to-server notification (the source of truth): signed, then settled."""
        if self.paymob is None or not self.paymob.verify(obj, received_hmac, nested=True):
            raise BookingError(403, "bad_signature", "The payment message is not signed by Paymob")
        txn = transaction(obj, nested=True)
        with self.sessions() as db:
            b = db.get(Booking, txn.reference) if txn.reference else None
            if b is None and txn.order_id:
                b = db.scalars(select(Booking).where(Booking.order_id == txn.order_id, Booking.provider == PAYMOB)).first()
            booking_id = b.id if b is not None else None
        if booking_id is None:
            log.warning("Paymob notification for an unknown order (transaction %s)", txn.id)
            raise BookingError(404, "booking_not_found", "No such booking")
        return self._settle_card(booking_id, txn)

    def card_return(self, booking_id: str, params: dict) -> dict:
        """The visitor's browser back from Paymob's page, with Paymob's signed result in the query."""
        if self.paymob is None:
            raise BookingError(503, "booking_closed", "Paying by card is not available")
        fields = {k: v for k, v in params.items() if k != "hmac"}
        if not self.paymob.verify(fields, str(params.get("hmac", "")), nested=False):
            raise BookingError(403, "bad_signature", "The payment result is not signed by Paymob")
        return self._settle_card(booking_id, transaction(fields, nested=False))

    def _settle_card(self, booking_id: str, txn: Transaction) -> dict:
        """Record a signed card result once: wrong amount or currency, a decline, or a time lost are never a booking."""
        now = self.clock()
        with self._lock, self.sessions() as db:
            b = db.get(Booking, booking_id)
            if b is None or b.provider != PAYMOB or (txn.order_id and b.order_id != txn.order_id):
                raise BookingError(404, "booking_not_found", "No such booking")
            if b.status in (PAID, CONFIRMED) or not txn.success or txn.pending or txn.voided_or_refunded:
                status = b.status  # done already (the other message came first), or not paid: nothing to record
            elif txn.amount_cents != int(Decimal(b.fee or "0") * 100) or txn.currency != b.currency:
                log.error("booking %s: card payment does not match (%s %s)", booking_id[:8], txn.amount_cents, txn.currency)
                b.problem, b.capture_id, b.capture_status = "payment_mismatch", txn.id, "MISMATCH"
                db.commit()
                self.notify(f"Teriaq booking {booking_id[:8]}: the card payment does not match the fee",
                            f"Paymob transaction {txn.id}: {txn.amount_cents} {txn.currency} (expected {b.fee} "
                            f"{b.currency}). Check it in Paymob and refund if needed.")
                return self._view(booking_id)
            else:
                lost = b.status == RELEASED or utc(b.hold_until) <= now  # type: ignore[operator]
                if lost:  # paid after the hold lapsed: keep the time only if nobody took it meanwhile
                    busy = self._calendar_busy(now) + self._taken(db, now, exclude=b.id)
                    start, end = utc(b.start_at), utc(b.end_at)
                    lost = any(s < end and start < e for s, e in busy)  # type: ignore[operator]
                b.status, b.capture_id, b.capture_status = PAID, txn.id, "PAID"
                b.problem = "paid_time_taken" if lost else None
                db.commit()
                status = PAID if not lost else "lost"
                if lost:
                    self.notify(f"Teriaq booking {booking_id[:8]}: paid by card after the time was taken",
                                f"Paymob transaction {txn.id}. Offer another time or refund.\n\n{_description(b)}")
        if status == PAID:
            return self._schedule(booking_id, paid=True)
        return self._view(booking_id)

    def status(self, booking_id: str) -> dict:
        with self.sessions() as db:
            if db.get(Booking, booking_id) is None:
                raise BookingError(404, "booking_not_found", "No such booking")
        return self._view(booking_id)

    def approved(self, booking_id: str, order_id: str) -> bool:
        """Whether the visitor approved this booking's PayPal order. The page asks when PayPal's window closes without
        telling it, so an approval PayPal did not report to the page still unlocks Confirm."""
        self._require_open()
        with self.sessions() as db:
            b = db.get(Booking, booking_id)
            if b is None or not b.fee or b.order_id != order_id:
                raise BookingError(404, "booking_not_found", "No such booking")
            if b.status != HELD:
                return False
        assert self.paypal is not None
        try:
            return self.paypal.order_status(order_id) in ("APPROVED", "COMPLETED")
        except PaymentError as exc:
            log.warning("booking %s: order status unknown: %s", booking_id[:8], exc)
            return False

    def release(self, booking_id: str) -> None:
        with self._lock, self.sessions() as db:
            b = db.get(Booking, booking_id)
            if b is not None and b.status == HELD:  # money taken or a meeting made: never let go from the page
                b.status = RELEASED
                db.commit()

    # rows -------------------------------------------------------------------------------------------------------

    def _update(self, booking_id: str, **values) -> dict:
        with self.sessions() as db:
            b = db.get(Booking, booking_id)
            assert b is not None
            for k, v in values.items():
                setattr(b, k, v)
            db.commit()
        return self._view(booking_id)

    def _view(self, booking_id: str) -> dict:
        with self.sessions() as db:
            b = db.get(Booking, booking_id)
            assert b is not None
            card = b.provider == PAYMOB
            checkout = (self.paymob.checkout_url(b.checkout) if card and b.status == HELD and b.checkout and self.paymob
                        else None)
            return {"id": b.id, "status": b.status, "start": utc(b.start_at), "end": utc(b.end_at),
                    "hold_until": utc(b.hold_until), "order_id": None if card else b.order_id, "meet_url": b.meet_url,
                    "fee": float(b.fee) if b.fee else None, "currency": b.currency, "provider": b.provider,
                    "checkout_url": checkout, "problem": b.problem if b.problem == "paid_time_taken" else None}


def _description(b: Booking) -> str:
    lines = ["Free diagnosis session: where the revenue is lost, and the Denial X-ray to agree on; then a private demo key.",
             "جلسة تشخيص مجانية: نراجع أين يضيع الإيراد، ونتفق على أشعة الرفض، ثم مفتاح عرض تجريبي خاص.", "",
             f"Name / الاسم: {b.name}", f"Organization / الجهة: {b.organization}"]
    if b.role:
        lines.append(f"Role / المنصب: {b.role}")
    if b.notes:
        lines.append(f"Notes / ملاحظات: {b.notes}")
    lines.append(f"Booking / الحجز: {b.id[:8]}" + (f" (paid {b.fee} {b.currency})" if b.fee else ""))
    return "\n".join(lines)
