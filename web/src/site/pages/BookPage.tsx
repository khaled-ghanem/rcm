import { useRef } from "react";
import { Link } from "react-router-dom";
import type { SiteSettings } from "../../shared/api/client";
import { Icon, type IconName } from "../../shared/components/Icon";
import { useReveal, useSiteSettings } from "../../shared/hooks";
import { useT, useTitle, type MsgKey } from "../../shared/i18n";
import { demoKeyHref } from "../../shared/links";
import { BookingWidget, money } from "../components/BookingWidget";
import { WhatsAppGlyph, useWhatsApp } from "../components/WhatsApp";

function Fee({ site }: { site: SiteSettings }) {
  const t = useT();
  if (site.booking_fee_usd == null) return null;
  const fee = site.booking_fee_usd;
  return (
    <li className="book-fee">
      <span className="book-fact-icon"><Icon name="wallet" size={20} /></span>
      <span>
        <strong>{fee > 0 ? t("book.fact.fee", { fee: money(fee) }) : t("book.fact.free")}</strong>
        {fee > 0 && <small>{t("book.fee.why")}</small>}
      </span>
    </li>
  );
}

const FACTS: { icon: IconName; key: MsgKey }[] = [
  { icon: "video", key: "book.fact.meeting" },
  { icon: "clock", key: "book.fact.minutes" },
  { icon: "shield", key: "book.fact.data" },
  { icon: "key", key: "book.fact.key" },
];

/**
 * The way in: book the free diagnosis session on this page (BookingWidget: the owner's free times from Google Calendar;
 * a fee, when one is set, paid before Confirm works), agree there on the Denial X-ray, then get a private demo key from
 * the admin console. The session's length is the booking service's slot length.
 * The fee, the booking's state and the contact address come from the booking service (rcm.booking), which runs apart
 * from the platform: the site and its booking work while the platform is down.
 */
export function BookPage() {
  const t = useT();
  const root = useRef<HTMLDivElement>(null);
  useReveal(root);
  useTitle(t("book.cta"));
  const site = useSiteSettings();
  const whatsapp = useWhatsApp();
  const paid = (site?.booking_fee_usd ?? 0) > 0;
  const minutes = site?.booking?.slot_minutes ?? 30;
  // with a fee, paying is a step of its own (the price itself is said once, on the meeting card); free, three steps
  const steps: { icon: IconName; title: MsgKey; body: MsgKey }[] = [
    { icon: "calendar", title: "book.step1.title", body: paid ? "book.step1.body" : "book.step1.bodyFree" },
    ...(paid ? [{ icon: "wallet" as IconName, title: "book.stepPay.title" as MsgKey, body: "book.stepPay.body" as MsgKey }] : []),
    { icon: "video", title: "book.step2.title", body: "book.step2.body" },
    { icon: "key", title: "book.step3.title", body: "book.step3.body" },
  ];

  return (
    <div ref={root} className="home book">
      <section className="hero book-hero" aria-labelledby="book-h">
        <div className="hero-inner">
          <div>
            <nav className="intro-crumbs" aria-label={t("site.breadcrumbs")}>
              <Link to="/">{t("site.home")}</Link>
              <Icon name="chevron" size={14} flip />
              <span aria-current="page">{t("book.cta")}</span>
            </nav>
            <span className="eyebrow-chip" style={{ marginTop: "var(--s-5)" }}><span className="live-dot" />{t("book.eyebrow")}</span>
            <h1 id="book-h">{t(paid ? "book.titlePaid" : "book.title", { minutes })}</h1>
            <p className="hero-tagline">{t("book.tagline")}</p>
            <div className="hero-ctas">
              <a href="#book-form" className="btn btn-gold btn-lg"><Icon name="calendar" size={20} />{t("book.pick")}</a>
              <a href={demoKeyHref()} className="btn btn-lg btn-outline hero-secondary"><Icon name="key" size={18} />{t("book.haveKey")}</a>
            </div>
          </div>
          <aside className="book-card" aria-label={t("book.card")}>
            <h2>{t("book.card")}</h2>
            <ul className="book-facts">
              {FACTS.map((f) => (
                <li key={f.key}><span className="book-fact-icon"><Icon name={f.icon} size={20} /></span><span>{t(f.key, { minutes })}</span></li>
              ))}
              {site && <Fee site={site} />}
            </ul>
          </aside>
        </div>
      </section>

      <section className="section" aria-labelledby="book-steps-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="layers" size={18} />{t("book.steps.eyebrow")}</span>
            <h2 id="book-steps-h" className="section-title">{t("book.steps.title")}</h2>
          </header>
          <ol className={`steps${steps.length === 4 ? " is-4" : ""}`}>
            {steps.map((s, i) => (
              <li key={i} className="step reveal">{/* a stable key: the step's wording changes when the fee arrives */}
                <span className="step-badge"><Icon name={s.icon} size={26} /><span className="step-num">{i + 1}</span></span>
                <h3>{t(s.title)}</h3>
                <p>{t(s.body)}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section id="book-form" className="section is-tint" aria-labelledby="book-form-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="calendar" size={18} />{t("book.form.eyebrow")}</span>
            <h2 id="book-form-h" className="section-title">{t("book.form.title")}</h2>
            <p className="section-lede">{t(paid ? "book.form.lede" : "book.form.ledeFree")}</p>
            <ul className="book-trust">
              {paid && <li><Icon name="lock" size={16} />{t("book.trust.secure")}</li>}
              <li><Icon name="bolt" size={16} />{t("book.trust.instant")}</li>
              <li><Icon name="video" size={16} />{t("book.trust.video")}</li>
            </ul>
          </header>
          <div className="book-frame reveal">
            {site === undefined ? <p className="muted book-wait">{t("book.form.loading")}</p>
              : site?.booking?.open ? <BookingWidget site={site} />
              : (
                <div className="book-soon">
                  <span className="book-fact-icon"><Icon name="calendar" size={22} /></span>
                  <p>{t("book.form.soon")}</p>
                </div>
              )}
            {site?.contact_email && (
              <p className="book-contact">
                <Icon name="letter" size={16} />{t("book.form.contact")} <a href={`mailto:${site.contact_email}`} dir="ltr">{site.contact_email}</a>
              </p>
            )}
            {whatsapp && (
              <p className="book-contact">
                <WhatsAppGlyph size={16} /><a href={whatsapp} target="_blank" rel="noopener noreferrer">{t("book.form.whatsapp")}</a>
              </p>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
