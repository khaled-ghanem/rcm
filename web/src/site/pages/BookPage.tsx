import { useRef } from "react";
import { Link } from "react-router-dom";
import { Icon, type IconName } from "../../shared/components/Icon";
import { useReveal } from "../../shared/hooks";
import { useT, useTitle, type MsgKey } from "../../shared/i18n";
import { demoKeyHref } from "../../shared/links";
import { WhatsAppGlyph, useWhatsApp } from "../components/WhatsApp";
import { siteConfig } from "../site.config";

const FACTS: { icon: IconName; key: MsgKey }[] = [
  { icon: "video", key: "book.fact.meeting" },
  { icon: "clock", key: "book.fact.minutes" },
  { icon: "shield", key: "book.fact.data" },
  { icon: "key", key: "book.fact.key" },
];

const STEPS: { icon: IconName; title: MsgKey; body: MsgKey }[] = [
  { icon: "calendar", title: "book.step1.title", body: "book.step1.bodyFree" },
  { icon: "video", title: "book.step2.title", body: "book.step2.body" },
  { icon: "key", title: "book.step3.title", body: "book.step3.body" },
];

/**
 * The way in: book the free diagnosis session, agree there on the Denial X-ray, then get a private demo key from the
 * admin console. The times are the owner's free booking page (a Google Calendar appointment schedule,
 * VITE_SCHEDULER_URL), shown in a frame with a plain link beside it; without one the page offers the contact
 * options. Nothing here calls a server of ours (docs/DECISIONS.md, D1).
 */
export function BookPage() {
  const t = useT();
  const root = useRef<HTMLDivElement>(null);
  useReveal(root);
  useTitle(t("book.cta"));
  const { schedulerUrl, contactEmail, meetingMinutes: minutes } = siteConfig();
  const whatsapp = useWhatsApp();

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
            <h1 id="book-h">{t("book.title", { minutes })}</h1>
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
          <ol className="steps">
            {STEPS.map((s, i) => (
              <li key={s.title} className="step reveal">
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
            <p className="section-lede">{t(schedulerUrl ? "book.form.ledeFree" : "book.form.direct")}</p>
            <ul className="book-trust">
              <li><Icon name="bolt" size={16} />{t("book.trust.instant")}</li>
              <li><Icon name="video" size={16} />{t("book.trust.video")}</li>
            </ul>
          </header>
          <div className="book-frame reveal">
            {schedulerUrl ? (
              <>
                <iframe className="book-scheduler" src={schedulerUrl} title={t("book.frame.title")} loading="lazy"
                  referrerPolicy="strict-origin-when-cross-origin" />
                <p className="book-contact">
                  <Icon name="calendar" size={16} />
                  <a href={schedulerUrl} target="_blank" rel="noopener noreferrer">{t("book.frame.open")}</a>
                </p>
              </>
            ) : (
              <div className="book-soon">
                <span className="book-fact-icon"><Icon name="calendar" size={22} /></span>
                <p>{t("book.form.direct")}</p>
              </div>
            )}
            {contactEmail && (
              <p className="book-contact">
                <Icon name="letter" size={16} />{t("book.form.contact")} <a href={`mailto:${contactEmail}`} dir="ltr">{contactEmail}</a>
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
