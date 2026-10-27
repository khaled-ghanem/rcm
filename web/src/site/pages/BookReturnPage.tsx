import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { getBooking, paymobReturn, type Booking } from "../../shared/api/client";
import { Icon } from "../../shared/components/Icon";
import { useSiteSettings } from "../../shared/hooks";
import { useT, useTitle } from "../../shared/i18n";
import { BookingDone } from "../components/BookingWidget";

type State = { kind: "checking" } | { kind: "done"; booking: Booking } | { kind: "failed" } | { kind: "error" };

/** The e-mail the visitor typed before leaving for Paymob (this tab only), to say where the invitation goes. */
function savedEmail(id: string | undefined): string | null {
  try {
    const saved = JSON.parse(window.sessionStorage.getItem("teriaq.booking") ?? "null") as { id?: string; email?: string } | null;
    return saved && saved.id === id ? saved.email ?? null : null;
  } catch {
    return null;
  }
}

/**
 * Back from Paymob's page (/book/return/<booking>?...&hmac=): the server checks Paymob's signature on the result and
 * settles the booking (Paymob's own notification may have done it already). Paid shows the meeting; not paid says so,
 * with the way back to choose a time; anything unexpected says to write to us.
 */
export function BookReturnPage() {
  const t = useT();
  useTitle(t("book.cta"));
  const { id } = useParams();
  const [params] = useSearchParams();
  const contact = useSiteSettings()?.contact_email ?? null;
  const [state, setState] = useState<State>({ kind: "checking" });

  useEffect(() => {
    if (!id) return;
    let live = true;
    const query = Object.fromEntries(params.entries());
    const ask = query.hmac ? paymobReturn(id, query) : getBooking(id);
    ask
      .then((b) => {
        if (!live) return;
        if (b.status === "confirmed" || b.status === "paid") setState({ kind: "done", booking: b });
        else setState(query.success === "true" ? { kind: "error" } : { kind: "failed" });
      })
      .catch(() => { if (live) setState({ kind: "error" }); });
    return () => { live = false; };
  }, [id, params]);

  return (
    <div className="home signin-page">
      <section className="hero signin-hero" aria-labelledby="return-h">
        <div className="hero-inner signin-inner">
          {state.kind === "checking" && (
            <div className="signin-card" role="status">
              <span className="spinner" aria-hidden="true" />
              <h1 id="return-h" className="signin-checking">{t("book.return.checking")}</h1>
            </div>
          )}
          {state.kind === "done" && (
            <div className="return-card">
              {state.booking.problem === "paid_time_taken" ? (
                <>
                  <h1 id="return-h" className="sr-only">{t("book.done.paidTitle")}</h1>
                  <p className="bk-error" role="alert">{t("book.return.taken")}</p>
                </>
              ) : <BookingDone booking={state.booking} email={savedEmail(id)} page />}
            </div>
          )}
          {(state.kind === "failed" || state.kind === "error") && (
            <div className="signin-card">
              <span className="signin-icon"><Icon name="alert" size={26} /></span>
              <h1 id="return-h">{t(state.kind === "failed" ? "book.return.failedTitle" : "book.return.errorTitle")}</h1>
              <p className="signin-lede">{t(state.kind === "failed" ? "book.return.failed" : "book.return.error")}</p>
              <div className="hero-ctas signin-ctas">
                <Link to="/book" className="btn btn-gold btn-lg"><Icon name="calendar" size={20} />{t("book.return.again")}</Link>
              </div>
              {contact && (
                <p className="signin-member">
                  {t("book.form.contact")} <a className="signin-retry" href={`mailto:${contact}`} dir="ltr">{contact}</a>
                </p>
              )}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
