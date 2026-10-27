import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  ApiError, bookingApproved, confirmBooking, getBookingSlots, holdBooking, releaseBooking, type Booking, type SiteSettings,
} from "../../shared/api/client";
import { Icon } from "../../shared/components/Icon";
import { useLang, useT, type MsgKey } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";
import { goTo } from "../navigate";
import { loadPayPal, type PayPalButtons } from "../paypal";

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/;
// Latin digits in both languages, as everywhere in Teriaq (shared/i18n/format.ts)
const LOCALE = { en: "en-US-u-nu-latn", ar: "ar-EG-u-nu-latn" } as const;

/** "$50" (or "$49.50"): the fee as the page shows it. */
export const money = (fee: number) => `$${fee % 1 ? fee.toFixed(2) : fee}`;

const ERRORS: Record<string, MsgKey> = {
  slot_taken: "book.err.taken", booking_expired: "book.err.taken", payment_declined: "book.err.declined",
  payment_not_approved: "book.err.notApproved", payment_failed: "book.err.payment",
  payment_unavailable: "book.err.unavailable", calendar_unavailable: "book.err.unavailable",
  booking_closed: "book.err.closed", rate_limited: "book.err.tooMany", network_error: "book.err.network",
  payment_method_unavailable: "book.err.method",
};
const errorKey = (e: unknown): MsgKey => (e instanceof ApiError && ERRORS[e.code]) || "book.err.generic";

export function visitorZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

interface Day { key: string; weekday: string; date: string; slots: string[] }

/** The free times on the visitor's clock: grouped by their own day, labelled in the page's language. */
export function useClock(zone: string) {
  const { lang } = useLang();
  return useMemo(() => {
    const locale = LOCALE[lang];
    const fmt = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(locale, { timeZone: zone, ...o });
    const dayKey = new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" });
    const weekday = fmt({ weekday: "short" });
    const date = fmt({ day: "numeric", month: "short" });
    const time = fmt({ hour: "numeric", minute: "2-digit" });
    const long = fmt({ weekday: "long", day: "numeric", month: "long", hour: "numeric", minute: "2-digit" });
    const days = (slots: string[]): Day[] => {
      const out: Day[] = [];
      for (const s of slots) {
        const d = new Date(s);
        const key = dayKey.format(d);
        if (out[out.length - 1]?.key !== key) out.push({ key, weekday: weekday.format(d), date: date.format(d), slots: [] });
        out[out.length - 1].slots.push(s);
      }
      return out;
    };
    return { days, time: (s: string) => time.format(new Date(s)), long: (s: string) => long.format(new Date(s)) };
  }, [lang, zone]);
}

/** The days with free times, in a strip that scrolls sideways; arrows (and a fade) when more days are hidden. */
function DayStrip({ days, current, onPick }: { days: Day[]; current: string | undefined; onPick: (key: string) => void }) {
  const t = useT();
  const strip = useRef<HTMLDivElement>(null);
  const [more, setMore] = useState({ start: false, end: false });
  const measure = useCallback(() => {
    const el = strip.current;
    if (!el) return;
    const max = el.scrollWidth - el.clientWidth;
    const pos = Math.abs(el.scrollLeft); // negative in a right-to-left strip
    setMore({ start: pos > 4, end: pos < max - 4 });
  }, []);
  useEffect(() => {
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [measure, days.length]);
  const go = (towardsEnd: boolean) => {
    const el = strip.current;
    if (!el) return;
    const rtl = getComputedStyle(el).direction === "rtl";
    el.scrollBy({ left: (towardsEnd !== rtl ? 1 : -1) * el.clientWidth * 0.8, behavior: "smooth" });
  };
  const fade = more.start && more.end ? "both" : more.start ? "start" : more.end ? "end" : undefined;
  return (
    <div className="bk-days-wrap">
      {more.start && (
        <button type="button" className="bk-days-nav is-start" aria-label={t("book.w.earlier")} onClick={() => go(false)}>
          <span className="bk-back"><Icon name="chevron" size={18} flip /></span>
        </button>
      )}
      <div ref={strip} className="bk-days" role="group" aria-label={t("book.w.day")} data-fade={fade} onScroll={measure}>
        {days.map((d) => (
          <button key={d.key} type="button" className="bk-day" aria-pressed={d.key === current} onClick={() => onPick(d.key)}>
            <span>{d.weekday}</span><strong>{d.date}</strong>
          </button>
        ))}
      </div>
      {more.end && (
        <button type="button" className="bk-days-nav is-end" aria-label={t("book.w.later")} onClick={() => go(true)}>
          <Icon name="chevron" size={18} flip />
        </button>
      )}
    </div>
  );
}

/** The booked meeting (here, or on the return page after Paymob): when, the invitation, and the video link. */
export function BookingDone({ booking, email, page = false }: { booking: Booking; email: string | null; page?: boolean }) {
  const t = useT();
  const clock = useClock(useMemo(visitorZone, []));
  const confirmed = booking.status === "confirmed";
  return (
    <div className="bk-done" role="status">
      <span className="bk-done-icon"><Icon name="check" size={30} /></span>
      {page ? <h1 id="return-h">{t(confirmed ? "book.done.title" : "book.done.paidTitle")}</h1>
        : <h3>{t(confirmed ? "book.done.title" : "book.done.paidTitle")}</h3>}
      <p className="bk-done-when"><Icon name="calendar" size={18} />{clock.long(booking.start)}</p>
      <p>
        {email ? t(confirmed ? "book.done.invite" : "book.done.paidInvite", { email })
          : t(confirmed ? "book.done.inviteGeneric" : "book.done.paidInviteGeneric")}
      </p>
      {booking.meet_url && (
        <a className="btn btn-primary btn-lg" href={booking.meet_url} target="_blank" rel="noopener noreferrer">
          <Icon name="video" size={18} />{t("book.done.meet")}
        </a>
      )}
      <p className="muted">{t("book.done.next")}</p>
    </div>
  );
}

/** "5,000 EGP" (Latin digits, as everywhere). */
export function useCardAmount(card: { currency: string; amount: number } | null): string | null {
  const t = useT();
  const fmt = useFmt();
  if (!card) return null;
  return `${fmt.num(card.amount)} ${card.currency === "EGP" ? t("currency.egp") : card.currency}`;
}

/** PayPal's buttons for an order the server makes; remounted (a new key) to pay again after a reset. */
function PayButtons({ clientId, currency, createOrder, onApprove, onCancel, onError }: {
  clientId: string;
  currency: string;
  createOrder: () => Promise<string>;
  onApprove: (orderId: string) => void;
  onCancel: () => void;
  onError: () => void;
}) {
  const t = useT();
  const box = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  const calls = useRef({ createOrder, onApprove, onCancel, onError });
  calls.current = { createOrder, onApprove, onCancel, onError };
  useEffect(() => {
    let live = true;
    let buttons: PayPalButtons | null = null;
    loadPayPal(clientId, currency)
      .then((paypal) => {
        if (!live || !box.current) return;
        buttons = paypal.Buttons({
          style: { layout: "vertical", shape: "pill", label: "pay", height: 46 },
          createOrder: () => calls.current.createOrder(),
          onApprove: (data) => calls.current.onApprove(data.orderID),
          onCancel: () => calls.current.onCancel(),
          onError: () => calls.current.onError(),
        });
        return buttons.render(box.current).then(() => { if (live) setState("ready"); });
      })
      .catch(() => { if (live) setState("failed"); });
    return () => {
      live = false;
      void buttons?.close?.();
    };
  }, [clientId, currency]);
  return (
    <div className="bk-pay">
      {state === "loading" && <p className="bk-wait"><span className="spinner" aria-hidden="true" />{t("book.w.paypalLoading")}</p>}
      {state === "failed" && <p className="bk-error" role="alert">{t("book.w.paypalFailed")}</p>}
      <div ref={box} className="bk-paypal" data-testid="paypal-buttons" />
    </div>
  );
}

/**
 * Booking the introductory meeting on the site itself (rcm.booking): the owner's free times from Google Calendar,
 * the visitor's details, PayPal's approval of the fee, then Confirm. The Confirm button works only once the payment is
 * approved; the server takes the money at that moment, after making sure the time is still the visitor's, and writes
 * the meeting with its Meet link (Google e-mails the invitation). Free (fee 0 or unset), Confirm books at once.
 */
export function BookingWidget({ site }: { site: SiteSettings }) {
  const t = useT();
  const { lang } = useLang();
  const zone = useMemo(visitorZone, []);
  const clock = useClock(zone);
  const fee = site.booking_fee_usd ?? 0;
  const hasPaypal = fee > 0 && !!site.booking.paypal_client_id;
  const card = fee > 0 ? site.booking.card ?? null : null; // Paymob: the visitor pays on its page and comes back
  const cardAmount = useCardAmount(card);
  const paid = hasPaypal || !!card;

  const [slots, setSlots] = useState<string[] | null>(null);
  const [loadError, setLoadError] = useState<MsgKey | null>(null);
  const [dayKey, setDayKey] = useState<string | null>(null);
  const [slot, setSlot] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", email: "", organization: "", role: "", notes: "" });
  const [emailTouched, setEmailTouched] = useState(false);
  const [approved, setApproved] = useState(false);
  // from the click on PayPal's button until PayPal answers: its approval arrives a few seconds after its window closes
  const [paying, setPaying] = useState(false);
  const [payKey, setPayKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<MsgKey | null>(null);
  const [done, setDone] = useState<Booking | null>(null);
  // PayPal calls back long after rendering: these refs give it the current choice, not the one it was rendered with
  const hold = useRef<Booking | null>(null);
  const latest = useRef({ slot, form });
  latest.current = { slot, form };
  const payError = useRef<MsgKey | null>(null);

  const load = useCallback(() => {
    setSlots(null);
    setLoadError(null);
    getBookingSlots()
      .then((r) => setSlots(r.slots))
      .catch((e) => setLoadError(errorKey(e)));
  }, []);
  useEffect(load, [load]);

  const days = useMemo(() => clock.days(slots ?? []), [clock, slots]);
  const day = days.find((d) => d.key === dayKey) ?? days[0];
  const detailsOk = form.name.trim().length >= 2 && EMAIL.test(form.email.trim()) && form.organization.trim().length >= 2;
  const ready = !!slot && detailsOk;
  const canConfirm = ready && (!paid || approved) && !busy;

  /** Let the held time go and start the payment again (a new time, new details, or a refused payment). */
  const resetPayment = () => {
    const h = hold.current;
    if (!h && !approved) return;
    if (h) releaseBooking(h.id).catch(() => undefined);
    hold.current = null;
    setApproved(false);
    setPaying(false);
    setPayKey((k) => k + 1);
  };
  const pick = (s: string) => {
    if (s !== slot) resetPayment();
    setSlot(s);
    setError(null);
  };
  const edit = (field: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    resetPayment();
    setForm((f) => ({ ...f, [field]: e.target.value }));
  };
  const request = () => {
    const { slot: start, form: f } = latest.current;
    return {
      start: start!, name: f.name.trim(), email: f.email.trim(), organization: f.organization.trim(), role: f.role.trim(),
      notes: f.notes.trim(), lang, visitor_tz: zone,
    };
  };
  const timeGone = () => {
    resetPayment();
    setSlot(null);
    load();
  };

  const createOrder = async (): Promise<string> => {
    setError(null);
    setPaying(true);
    const h = hold.current;
    if (h?.order_id && h.start === latest.current.slot) return h.order_id; // the visitor closed PayPal and tries again
    try {
      const made = await holdBooking(request());
      hold.current = made;
      return made.order_id!;
    } catch (e) {
      setPaying(false);
      payError.current = errorKey(e);
      setError(payError.current);
      if (e instanceof ApiError && e.code === "slot_taken") timeGone();
      throw e;
    }
  };
  const onApprove = (orderId: string) => {
    setPaying(false);
    if (hold.current?.order_id === orderId) setApproved(true);
  };
  // PayPal's window closed without an approval reaching the page: ask PayPal through our server, so an approval it did
  // not report still unlocks Confirm. Otherwise the time stays held and the next click reuses the same order.
  const onPayCancel = () => {
    const h = hold.current;
    if (!h?.order_id) {
      setPaying(false);
      return;
    }
    bookingApproved(h.id, h.order_id)
      .then((r) => { if (r.approved && hold.current?.id === h.id) setApproved(true); })
      .catch(() => undefined)
      .finally(() => setPaying(false));
  };
  const onPayError = () => {
    setPaying(false);
    setError(payError.current ?? "book.err.payment");
    payError.current = null;
  };

  /** Card: keep the time, then Paymob's page; the return page (/book/return/<id>) shows the result. */
  const payByCard = async () => {
    if (!ready || busy) return;
    resetPayment(); // a PayPal attempt in progress lets its time go first
    setBusy(true);
    setError(null);
    try {
      const made = await holdBooking({ ...request(), provider: "paymob" });
      if (!made.checkout_url) throw new ApiError(502, "payment_unavailable", "no checkout");
      try {
        window.sessionStorage.setItem("teriaq.booking", JSON.stringify({ id: made.id, email: request().email }));
      } catch {
        /* without storage the return page still shows the booking, only without the e-mail */
      }
      goTo(made.checkout_url);
    } catch (e) {
      setError(errorKey(e));
      if (e instanceof ApiError && e.code === "slot_taken") timeGone();
      setBusy(false);
    }
  };

  const confirm = async () => {
    if (!canConfirm) return;
    setBusy(true);
    setError(null);
    try {
      setDone(paid ? await confirmBooking(hold.current!.id, hold.current!.order_id) : await holdBooking(request()));
    } catch (e) {
      setError(errorKey(e));
      const code = e instanceof ApiError ? e.code : "";
      if (code === "slot_taken" || code === "booking_expired") timeGone();
      else if (code.startsWith("payment_") && code !== "payment_unavailable") resetPayment();
    } finally {
      setBusy(false);
    }
  };

  if (done) return <BookingDone booking={done} email={form.email.trim()} />;

  return (
    <div className="bk">
      <section className="bk-col" aria-labelledby="bk-when-h">
        <h3 id="bk-when-h" className="bk-h"><span className="bk-n">1</span>{t("book.w.when")}</h3>
        {slots === null ? (
          loadError ? (
            <div className="bk-empty">
              <p className="bk-error" role="alert">{t(loadError)}</p>
              <button type="button" className="btn btn-quiet" onClick={load}>{t("book.w.retry")}</button>
            </div>
          ) : <p className="bk-wait"><span className="spinner" aria-hidden="true" />{t("book.w.loading")}</p>
        ) : days.length === 0 ? (
          <p className="bk-empty">{t("book.w.none")}</p>
        ) : (
          <>
            <DayStrip days={days} current={day?.key} onPick={setDayKey} />
            <div className="bk-times" role="group" aria-label={t("book.w.time")}>
              {day?.slots.map((s) => (
                <button key={s} type="button" className="bk-time" aria-pressed={s === slot} onClick={() => pick(s)}>
                  <bdi>{clock.time(s)}</bdi>
                </button>
              ))}
            </div>
            <p className="note-line"><Icon name="globe" size={14} /><span>{t("book.w.zone", { zone })}</span></p>
          </>
        )}
      </section>

      <section className="bk-col" aria-labelledby="bk-who-h">
        <h3 id="bk-who-h" className="bk-h"><span className="bk-n">2</span>{t("book.w.details")}</h3>
        <div className="bk-fields">
          <div className="field">
            <label htmlFor="bk-name">{t("book.w.name")} <span aria-hidden="true">*</span></label>
            <input id="bk-name" autoComplete="name" required maxLength={120} value={form.name} onChange={edit("name")} />
          </div>
          <div className="field">
            <label htmlFor="bk-email">{t("book.w.email")} <span aria-hidden="true">*</span></label>
            <input id="bk-email" type="email" dir="ltr" autoComplete="email" required maxLength={200} value={form.email}
              onChange={edit("email")} onBlur={() => setEmailTouched(true)}
              aria-invalid={emailTouched && !EMAIL.test(form.email.trim())} aria-describedby="bk-email-hint" />
            {emailTouched && form.email.trim() !== "" && !EMAIL.test(form.email.trim()) && (
              <small id="bk-email-hint" className="bk-hint-bad">{t("book.w.emailBad")}</small>
            )}
          </div>
          <div className="field">
            <label htmlFor="bk-org">{t("book.w.org")} <span aria-hidden="true">*</span></label>
            <input id="bk-org" autoComplete="organization" required maxLength={160} value={form.organization} onChange={edit("organization")} />
          </div>
          <div className="field">
            <label htmlFor="bk-role">{t("book.w.role")}</label>
            <input id="bk-role" autoComplete="organization-title" maxLength={120} value={form.role} onChange={edit("role")} />
          </div>
          <div className="field wide">
            <label htmlFor="bk-notes">{t("book.w.notes")}</label>
            <textarea id="bk-notes" rows={2} maxLength={1000} value={form.notes} onChange={edit("notes")} />
          </div>
        </div>

        <div className="bk-summary">
          <Icon name="calendar" size={18} />
          {slot ? <span><strong>{t("book.w.selected")}:</strong> {clock.long(slot)}</span> : <span className="muted">{t("book.w.pickFirst")}</span>}
          {paid && <span className="bk-summary-fee">{hasPaypal ? money(fee) : cardAmount}</span>}
        </div>

        {paid && (
          <>
            <h3 className="bk-h bk-h-pay"><span className="bk-n">3</span>{t("book.w.pay")}</h3>
            {approved ? (
              <p className="bk-approved" role="status"><Icon name="check" size={18} />{t("book.w.approved")}</p>
            ) : ready ? (
              <>
                {hasPaypal && (
                  <PayButtons key={payKey} clientId={site.booking.paypal_client_id!} currency={site.booking.currency}
                    createOrder={createOrder} onApprove={onApprove} onCancel={onPayCancel} onError={onPayError} />
                )}
                {paying && <p className="bk-wait bk-paying" role="status"><span className="spinner" aria-hidden="true" />{t("book.w.paying")}</p>}
                {hasPaypal && card && <p className="bk-or"><span>{t("book.w.or")}</span></p>}
                {card && (
                  <>
                    <button type="button" className="btn btn-lg bk-card-btn" disabled={busy} onClick={payByCard}>
                      {busy && !hasPaypal ? <span className="spinner" aria-hidden="true" /> : <Icon name="wallet" size={20} />}
                      <span>{t("book.w.card")}</span>
                      <span className="bk-card-amount"><bdi>{cardAmount}</bdi></span>
                    </button>
                    <p className="bk-fine">{t("book.w.cardNote")}</p>
                  </>
                )}
              </>
            ) : (
              <p className="bk-locked"><Icon name="lock" size={16} />{t("book.w.payFirst")}</p>
            )}
          </>
        )}

        {error && <p className="bk-error" role="alert">{t(error)}</p>}
        {(!paid || hasPaypal) && (
          <>
            {/* Confirm belongs to PayPal and to free booking: a card is settled by Paymob, then the return page */}
            <button type="button" className="btn btn-gold btn-lg bk-submit" disabled={!canConfirm} onClick={confirm}>
              {busy ? <span className="spinner" aria-hidden="true" /> : <Icon name="check" size={20} />}
              {t(busy ? "book.w.confirming" : "book.w.confirm")}
            </button>
            <p className="bk-fine">
              {!paid ? t("book.w.freeNote") : approved ? t("book.w.chargeNow", { fee: money(fee) }) : t("book.w.submitAfterPay")}
            </p>
          </>
        )}
        <p className="bk-fine bk-legal">
          {t("book.w.legal")} <Link to="/terms">{t("legal.terms.title")}</Link> · <Link to="/privacy">{t("legal.privacy.title")}</Link>
        </p>
      </section>
    </div>
  );
}
