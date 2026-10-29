import { useEffect, useState, type FormEvent } from "react";
import type { ServiceId } from "../../../shared/api/client";
import { getPriceBook, getQuote, savePriceBook, type OfferId, type PriceBook, type Quote } from "../../../shared/api/plan";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { ServiceGlyph } from "../../../shared/components/ServiceGlyph";
import { useT, useTitle, type MsgKey } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { OFFERS, PRODUCT_ORDER } from "../../../shared/products";
import { useAuth } from "../../auth";
import { useFailure } from "../../components/admin/AdminPanels";

const SERVICES = PRODUCT_ORDER as ServiceId[];
const OFFER_IDS: OfferId[] = ["recover", "prevent"];

/** Bands as "from:percent" pairs, one per line, for editing. */
const bandsText = (bands: [number, number][]) => bands.map(([n, p]) => `${n}: ${p}`).join("\n");
const parseBands = (text: string): [number, number][] =>
  text.split(/\n+/).map((l) => l.split(/[:,\s]+/).filter(Boolean).map(Number)).filter((x) => x.length === 2)
    .map(([n, p]) => [n, p] as [number, number]);

/** The price book: the "from" price of each service per branch per month, and the discounts. */
function BookEditor({ book, onSaved }: { book: PriceBook; onSaved: (b: PriceBook) => void }) {
  const t = useT();
  const { token } = useAuth();
  const { setError, message } = useFailure();
  const [prices, setPrices] = useState<Record<string, string>>(
    Object.fromEntries(SERVICES.map((s) => [s, book.prices[s] == null ? "" : String(book.prices[s])])));
  const [bundle, setBundle] = useState(bandsText(book.bundle));
  const [branches, setBranches] = useState(bandsText(book.branches));
  const [annual, setAnnual] = useState(String(book.annual));
  const [currency, setCurrency] = useState(book.currency);
  const [offers, setOffers] = useState<Record<OfferId, string>>(
    { recover: String(book.offers?.recover ?? 0), prevent: String(book.offers?.prevent ?? 0) });
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  async function save(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      onSaved(await savePriceBook(token, {
        currency: currency.trim().toUpperCase() || "SAR", annual: Number(annual) || 0, bundle: parseBands(bundle), branches: parseBands(branches),
        offers: { recover: Number(offers.recover) || 0, prevent: Number(offers.prevent) || 0 },
        prices: Object.fromEntries(SERVICES.map((s) => [s, prices[s] === "" ? null : Number(prices[s])])),
      }));
      setSaved(true);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="card adm-card" aria-labelledby="book-h" onSubmit={(e) => void save(e)}>
      <h2 id="book-h" className="card-title"><Icon name="wallet" />{t("pricing.book")}</h2>
      <p className="muted small">{t("pricing.bookLede")}</p>
      <ErrorBanner message={message} />
      <div className="price-rows">
        {SERVICES.map((s) => (
          <label key={s} className="price-row">
            <ServiceGlyph id={s} />
            <span className="price-name">{t(`svc.${s}.name` as MsgKey)}</span>
            <span className="price-input"><span className="muted small">{t("pricing.from")}</span>
              <input type="number" min={0} step="any" inputMode="decimal" value={prices[s]} aria-label={t(`svc.${s}.name` as MsgKey)}
                onChange={(e) => setPrices({ ...prices, [s]: e.target.value })} placeholder="—" />
              <span className="muted small">{t("pricing.perBranchMonth", { currency })}</span></span>
          </label>
        ))}
      </div>
      <div className="nt-grid">
        <div className="field">
          <label htmlFor="book-bundle">{t("pricing.bundle")}</label>
          <textarea id="book-bundle" dir="ltr" rows={3} value={bundle} onChange={(e) => setBundle(e.target.value)} aria-describedby="book-bundle-hint" />
          <small id="book-bundle-hint" className="muted">{t("pricing.bundleHint")}</small>
        </div>
        <div className="field">
          <label htmlFor="book-branches">{t("pricing.branchBands")}</label>
          <textarea id="book-branches" dir="ltr" rows={3} value={branches} onChange={(e) => setBranches(e.target.value)} aria-describedby="book-branches-hint" />
          <small id="book-branches-hint" className="muted">{t("pricing.branchBandsHint")}</small>
        </div>
        <div className="field">
          <label htmlFor="book-annual">{t("pricing.annual")}</label>
          <input id="book-annual" type="number" min={0} max={99} value={annual} onChange={(e) => setAnnual(e.target.value)} />
          <label htmlFor="book-currency" style={{ marginTop: "var(--s-2)" }}>{t("pricing.currency")}</label>
          <input id="book-currency" dir="ltr" maxLength={3} value={currency} onChange={(e) => setCurrency(e.target.value)} />
        </div>
        <fieldset className="field" aria-describedby="book-offers-hint">
          <legend>{t("pricing.offers")}</legend>
          {OFFER_IDS.map((o) => (
            <label key={o} htmlFor={`book-offer-${o}`} className="small">{t("pricing.offerPct", { offer: t(`offer.${o}.name` as MsgKey) })}
              <input id={`book-offer-${o}`} type="number" min={0} max={99} value={offers[o]} onChange={(e) => setOffers({ ...offers, [o]: e.target.value })} />
            </label>
          ))}
          <small id="book-offers-hint" className="muted">{t("pricing.offersHint")}</small>
        </fieldset>
      </div>
      <span className="row-actions">
        <button type="submit" className="btn btn-primary" disabled={busy}>{t("users.save")}</button>
        {saved && <span className="muted small" role="status"><Icon name="check" size={14} />{t("users.saved")}</span>}
      </span>
    </form>
  );
}

/** Price a selection: services with their branches, monthly or annual; the discounts shown one by one. */
function QuoteCard({ book }: { book: PriceBook }) {
  const t = useT();
  const fmt = useFmt();
  const { token } = useAuth();
  const [selection, setSelection] = useState<Partial<Record<ServiceId, number>>>({});
  const [billing, setBilling] = useState<"monthly" | "annual">("monthly");
  const [quote, setQuote] = useState<Quote | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const key = JSON.stringify([selection, billing, book]);
  useEffect(() => {
    if (!token || !Object.values(selection).some((n) => (n ?? 0) > 0)) { setQuote(null); setProblem(null); return; }
    let live = true;
    getQuote(token, selection, billing).then((q) => { if (live) { setQuote(q); setProblem(null); } })
      .catch(() => { if (live) { setQuote(null); setProblem(t("pricing.noPrice")); } });
    return () => { live = false; };
  }, [token, key]);  // the key holds the selection, the billing and the book
  // "5,087 SAR" reads the same in both languages: cells wrap it in <bdi>, interpolations isolate it already
  const money = (n: number) => `${fmt.num(Math.round(n))} ${quote?.currency ?? book.currency}`;
  return (
    <section className="card adm-card" aria-labelledby="quote-h">
      <h2 id="quote-h" className="card-title"><Icon name="chart" />{t("pricing.quote")}</h2>
      <p className="muted small">{t("pricing.quoteLede")}</p>
      <div className="row-actions" role="group" aria-label={t("pricing.offers")}>
        {OFFER_IDS.map((o) => (
          <button key={o} type="button" className="btn btn-sm" onClick={() => setSelection(Object.fromEntries(OFFERS[o].map((s) => [s, 1])))}>
            {t("pricing.useOffer", { offer: t(`offer.${o}.name` as MsgKey) })}
          </button>
        ))}
      </div>
      <div className="price-rows">
        {SERVICES.map((s) => (
          <label key={s} className="price-row">
            <ServiceGlyph id={s} />
            <span className="price-name">{t(`svc.${s}.name` as MsgKey)}</span>
            <span className="price-input"><span className="muted small">{t("pricing.branches")}</span>
              <input type="number" min={0} max={500} value={selection[s] ?? 0} aria-label={t("pricing.branchesFor", { service: t(`svc.${s}.name` as MsgKey) })}
                onChange={(e) => setSelection({ ...selection, [s]: Math.max(0, Number(e.target.value) || 0) })} /></span>
          </label>
        ))}
      </div>
      <div className="net-modes quote-billing" role="radiogroup" aria-label={t("pricing.billing")}>
        {(["monthly", "annual"] as const).map((b) => (
          <label key={b} className={`net-mode${billing === b ? " is-on" : ""}`}>
            <input type="radio" name="quote-billing" checked={billing === b} onChange={() => setBilling(b)} />
            <span className="net-mode-name">{t(`plan.billing.${b}` as MsgKey)}</span>
            <span className="muted small">{b === "annual" ? t("pricing.annualOff", { pct: book.annual }) : t("pricing.monthlyNote")}</span>
          </label>
        ))}
      </div>
      {problem && <p className="muted small">{problem}</p>}
      {quote && (
        <div className="quote-result" data-testid="quote">
          <div className="table-wrap">
            <table className="adm-table">
              <thead><tr><th>{t("pricing.service")}</th><th>{t("pricing.branches")}</th><th>{t("pricing.list")}</th><th>{t("pricing.net")}</th></tr></thead>
              <tbody>
                {quote.lines.map((l) => (
                  <tr key={l.service}><td>{t(`svc.${l.service}.name` as MsgKey)}</td><td>{l.branches}</td>
                    <td><bdi>{money(l.list_monthly)}</bdi></td><td><strong><bdi>{money(l.net_monthly)}</bdi></strong></td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="quote-discounts">
            {quote.lines.some((l) => l.branches_saving > 0) && <li>{t("pricing.savedBranches", { amount: money(quote.lines.reduce((a, l) => a + l.branches_saving, 0)) })}</li>}
            {quote.bundle_pct > 0 && <li>{t("pricing.savedBundle", { pct: quote.bundle_pct })}</li>}
            {quote.offer && (quote.offer_pct ?? 0) > 0 && <li>{t("pricing.savedOffer", { offer: t(`offer.${quote.offer}.name` as MsgKey), pct: quote.offer_pct ?? 0 })}</li>}
            {quote.annual_pct > 0 && <li>{t("pricing.savedAnnual", { pct: quote.annual_pct })}</li>}
          </ul>
          <p className="quote-total">
            <span>{t("pricing.totalMonthly")}</span><strong><bdi>{money(quote.net_monthly)}</bdi></strong>
            {quote.saving_monthly > 0 && <span className="muted small">{t("pricing.instead", { amount: money(quote.list_monthly) })}</span>}
          </p>
          {quote.billing === "annual" && <p className="small">{t("pricing.dueYear", { amount: money(quote.due_per_period) })}</p>}
        </div>
      )}
    </section>
  );
}

/** Teriaq's prices: the book everyone starts from ("starting from"), and a quote for a customer's selection. */
export function OwnerPricingPage() {
  const t = useT();
  useTitle(t("pricing.title"));
  const { token } = useAuth();
  const { setError, message } = useFailure();
  const [book, setBook] = useState<PriceBook | null>(null);
  useEffect(() => { if (token) getPriceBook(token).then(setBook).catch(setError); }, [token, setError]);
  if (!book) return message ? <ErrorBanner message={message} /> : <Spinner label={t("common.loading")} />;
  return (
    <section aria-labelledby="pricing-h" className="adm-page">
      <h1 id="pricing-h">{t("pricing.title")}</h1>
      <p className="lede">{t("pricing.lede")}</p>
      <BookEditor book={book} onSaved={setBook} />
      <QuoteCard book={book} />
    </section>
  );
}
