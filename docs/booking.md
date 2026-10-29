# Booking the free diagnosis session (the site's `/book`)

Written 2026-10-27. Replaces the Cal.com embed. A visitor books the free diagnosis session on the site itself
(decided 2026-10-27 with the owner: free, 30 minutes, and no person's name or title anywhere: "we review where your
revenue is lost, and agree on the Denial X-ray"). `RCM_BOOKING_FEE_USD=0` makes it free (the steps below without
the payment); a fee set again later brings the payment back and the page's title drops the word "free". The
session's length is `RCM_BOOKING_SLOT_MINUTES` (30 by default), shown on the page.

The site's other public settings come from the same service (`GET /v1/site`): the contact address, the LinkedIn page
and the WhatsApp number (`RCM_SITE_WHATSAPP`, any format, its digits are used; empty = no WhatsApp button). The site
shows a WhatsApp button in the corner of every page and beside its calls to action, each opening a chat whose first
line is written in the page's language. `make demo-booking-keys` sends these settings from the laptop's `.env`.

## Visits

The site counts its page views without cookies (`rcm.booking.visits`): one beacon per page shown
(`POST /v1/site/visit` {path, source}), where the source is the campaign's `utm_source` or the referring site's
host. Only daily totals per (day, path, source) are kept, in the booking service's own database (`site_visits`); no
address, browser, identifier or full referring address, and nothing when the browser asks not to be tracked. The
privacy policy says so. `python -m rcm.booking.visits [--days 30]` (in the booking container on the server) prints the
views by source and by page with the meetings booked over the same days; links shared on LinkedIn carry
`?utm_source=linkedin`.

## The booking steps

1. **Pick a day and time.** Only free times are shown. They come from the owner's working hours minus Google
   Calendar's busy times and the times other visitors hold or have booked. The visitor sees them on their own clock.
2. **Enter their details:** name, work e-mail and organization, plus an optional role and what they want to see.
3. **Approve the fee with PayPal** (PayPal account or card, in PayPal's window). No money moves yet.
4. **Confirm booking.** The button works only once the payment is approved. Pressing it does three things on the
   server:
   - checks that the time is still the visitor's;
   - takes the fee, then checks the amount, currency and booking;
   - writes the meeting into the owner's Google Calendar with a Google Meet link, and Google e-mails the invitation.

With `RCM_BOOKING_FEE_USD=0` (or unset) there is no step 3, and Confirm books the meeting at once.

## Why its own service

The site is static files and works without the platform. Its only API is `/v1/site` and `/v1/booking/*`, served by
`rcm.booking.app`, a small service with no models, no pandas and its own SQLite (`data/booking/booking.db`). It runs
on the demo server, which is always on and is Teriaq's public face (the landing page at `/`, the demo at `/app/`).
There it is the `booking` container, and nginx sends those paths to it. The dev server (the subscribers' platform)
can be stopped without touching the landing page or its booking, and the booking keeps working while the demo's API
restarts. On this laptop the platform's API serves the same routes, so
`make local` needs nothing extra.

| Method & path | Notes |
|---|---|
| GET /v1/site | LinkedIn, contact address, fee, `booking: {open, currency, slot_minutes, paypal_client_id}` |
| GET /v1/booking/slots | free start times (UTC); 120 per minute per address |
| POST /v1/booking | holds the time for 15 minutes (+ the PayPal order); free: confirmed at once. 6 holds per address in 10 min |
| POST /v1/booking/{id}/confirm | `{order_id}`: capture, then calendar |
| GET /v1/booking/{id} | the booking as it stands (the return page) |
| POST /v1/booking/paymob/notify?hmac= | Paymob's signed notification: settles a card payment |
| POST /v1/booking/{id}/paymob-return | `{params}`: the signed result in the visitor's return address |
| POST /v1/booking/{id}/approved | `{order_id}` -> `{approved}`: asked by the page when PayPal's window closes without reporting an approval |
| POST /v1/booking/{id}/release | lets a held time go (the visitor changed it, or the payment was refused) |

## Paying by card (Paymob, 2026-10-27)

A second way to pay, beside PayPal: **Pay by card** (Visa / Mastercard) on Paymob's hosted page, settled to the owner's
Egyptian bank account. No PayPal account is needed by the visitor.

1. The visitor picks a time, fills the details and presses *Pay by card*. The server holds the time and creates a
   Paymob payment intention for `RCM_PAYMOB_AMOUNT` (`RCM_PAYMOB_CURRENCY`, EGP by default) with the booking id as
   `special_reference`, an expiry equal to the hold (15 min) and two addresses: `notification_url`
   (`<site>/v1/booking/paymob/notify`) and `redirection_url` (`<site>/book/return/<booking>`).
2. The page sends the visitor to `https://eg.checkout.paymob.com/?publicKey=...&clientSecret=...`.
3. Paymob tells the server (POST notification, the source of truth) and sends the visitor back (GET return). Both
   carry an HMAC (SHA-512, the account's HMAC secret) over 20 fields in Paymob's order (`paymob.HMAC_FIELDS`); an
   unsigned or wrong message is refused (403). The amount, currency and Paymob's order must match the booking.
4. Paid: the meeting goes into the calendar exactly as for PayPal; both messages may arrive, the second changes
   nothing. Declined: nothing is booked and the time stays held for another try. Paid after the time was taken
   meanwhile: recorded as paid, nothing booked, the owner is e-mailed to offer another time or refund.

`<site>` is `RCM_SITE_URL` (set it on the server: the public link) or, when empty, the page that asked (localhost in
development: there the notification cannot reach the laptop, and the visitor's signed return settles it).
Tests: `tests/unit/booking/test_booking_paymob.py` checks the HMAC against the string Paymob's documentation builds.

## Lessons from the first real run (sandbox, 2026-10-27)

* The order says `user_action: CONTINUE` (the visitor confirms on our page, where the money is taken), so PayPal's
  script must load with `commit=false`. Without it PayPal's window closed after the approval as if cancelled, and the
  visitor had to click PayPal again. As a safety net the page asks `/approved` whenever PayPal reports a cancel.
* PayPal sends the approval a few seconds after its window closes; the page shows "finish the payment in PayPal's
  window" meanwhile.
* `COMPLIANCE_VIOLATION` at capture came from the default sandbox accounts made in Egypt (the developer account's
  country): refused with an Egyptian and with a Saudi buyer, fine with a US sandbox business account. It is treated as
  a decline (the visitor may pay another way) and the owner is e-mailed. Whether the real Egyptian business account
  receives is checked with a live USD 1 payment from outside Egypt before opening the booking (then refunded).

## What can go wrong, and what happens

| Case | Result |
|---|---|
| Someone else takes the time first | "That time was just taken": the times reload. No money moved |
| The hold lapsed (over 15 minutes) | Kept if still free; otherwise refused **before** any payment |
| The card is declined | The time is released and the visitor pays again (another card or account) |
| PayPal captures a different amount, currency or booking | Not a booking; the owner is e-mailed to check and refund |
| Google Calendar fails after the payment | The booking stays `paid` and its time stays held. The visitor sees "Payment received, your time is kept". The owner is e-mailed once, and the meeting is written at the next chance |
| The calendar or PayPal is not set up | The page says "Online booking opens soon" and shows the contact address |

The owner's e-mails go through Amazon SES when `RCM_MAIL_FROM` and `RCM_OWNER_EMAIL` are set; otherwise they go to the
log. Logs carry booking ids (first 8 characters) and status codes, never the visitor's details.

## Setting it up (the owner, once)

### 1. Google Calendar (free)

1. https://console.cloud.google.com: create a project (e.g. "Teriaq booking").
2. *APIs & Services → Library*: enable **Google Calendar API**.
3. *Google Auth Platform* (OAuth consent screen):
   - *Branding*: app name Teriaq and your e-mail; no logo (a logo needs Google's brand review). Publishing needs the
     app's links: home page `https://teriaq-demo.tailf9229b.ts.net`, privacy policy `.../privacy`, terms `.../terms`
     (the site's LegalPage), and the authorized domain `tailf9229b.ts.net` (`ts.net` is on the Public Suffix List,
     so each tailnet is its own domain). Google does not open the links to publish; change them when a domain comes.
   - *Audience*: External, then **Publish app → In production**. Google ends the refresh tokens of apps left in
     "Testing" after 7 days.
   - *Data access*: add the scopes `.../auth/calendar.events` and `.../auth/calendar.freebusy`.
4. *Clients → Create client → Desktop app*. Copy the client id and secret into this laptop's `.env`:
   `RCM_GOOGLE_CLIENT_ID=...`, `RCM_GOOGLE_CLIENT_SECRET=...`.
5. `make local-booking-google`. The browser opens Google's consent page. Google says the app is not verified, which is
   normal for your own app: choose *Advanced → Go to Teriaq*, tick both permissions and allow. The command writes
   `RCM_GOOGLE_REFRESH_TOKEN` into `.env` without showing it, then reads your coming week to prove the connection.

The service can add events and see free/busy times, nothing else of your calendar. To revoke it, remove "Teriaq" at
https://myaccount.google.com/permissions.

### 2. PayPal (only with a fee)

1. A **PayPal Business** account. For Egypt, PayPal needs a linked Egyptian Visa card to receive money, and
   withdrawing costs a fixed fee (125 EGP at the time of writing). PayPal also takes its usual fee on each payment;
   see your account's fee page.
2. https://developer.paypal.com → *Apps & Credentials → Sandbox → Create App*. Put its client id and secret in `.env`
   with `RCM_PAYPAL_ENV=sandbox`. Test with a sandbox buyer from *Sandbox accounts* (fake money).
3. When it works, switch to the *Live* tab, create the live app, and put its id and secret in `.env` with
   `RCM_PAYPAL_ENV=live`.

The client id is public by design (PayPal's buttons need it). The secret stays on the server.

### 3. Hours, fee and contact (`.env`)

```
RCM_BOOKING_FEE_USD=50
RCM_BOOKING_TIMEZONE=Africa/Cairo
RCM_BOOKING_HOURS=sun-thu 10:00-13:00 14:00-17:00
RCM_BOOKING_SLOT_MINUTES=45
RCM_BOOKING_DAYS_AHEAD=21
RCM_BOOKING_MIN_NOTICE_HOURS=24
RCM_CONTACT_EMAIL=you@...
```

### 4. To the demo server

`make demo-booking-keys` sends every `RCM_GOOGLE_*`, `RCM_PAYPAL_*` and `RCM_BOOKING_*` line, plus the contact,
LinkedIn and owner e-mail, from this laptop's `.env` to the demo server's `.env`. It goes over SSH standard input,
never a command line. `docker/set_env.py` refuses any other setting. The command then restarts the `booking`
container. The first time, run `make demo-deploy` before it, so the container exists.

## Code

`src/rcm/booking/`:

- `hours.py`: working hours → free slots, on the owner's clock, daylight saving safe.
- `google.py`: freeBusy and `events.insert` with a Meet link, `sendUpdates=all`. The event id is the booking id, so a
  retry never makes a second meeting.
- `paypal.py`: Orders v2 create and capture, with a `PayPal-Request-Id` on both.
- `store.py`: the `bookings` table.
- `service.py`: the rules above.
- `routes.py`, `app.py`: the API.
- `google_auth.py`: the one-time consent.

Web: `web/src/site/components/BookingWidget.tsx` and `web/src/site/paypal.ts`.

Tests: `tests/unit/booking/` and `tests/api/test_booking_routes.py`. Google and PayPal are simulated with
`httpx.MockTransport`, so there is no network.
