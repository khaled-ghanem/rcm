import { useRef } from "react";
import { Link } from "react-router-dom";
import { Icon, type IconName } from "../../shared/components/Icon";
import { useReveal } from "../../shared/hooks";
import { ServiceGlyph } from "../../shared/components/ServiceGlyph";
import { WhatsAppButton } from "../components/WhatsApp";
import { useT, useTitle, type MsgKey } from "../../shared/i18n";
import { OFFERS, SERVICES, type Product } from "../../shared/products";
import { HeroTour } from "../components/HeroTour";
import { siteConfig } from "../site.config";

/*
 * The front door, specialised (2026-11-03, from the owner's marketing strategy, kept outside the repository):
 * the category (an AI platform for the healthcare
 * revenue cycle) above one promise (denied NPHIES claims recovered before their deadline), a moving tour of the
 * services with Recovery first, the problem with its sources, how it works, the one-paper difference, the whole
 * platform (recover and prevent), the three audiences, how we start (the free Denial X-ray, a validation month, then a
 * launch-price subscription), trust and questions. Nothing here is claimed that the product does not do today.
 */

const PROBLEM = ["home.problem.1", "home.problem.2", "home.problem.3"] as const;
const HOW: { icon: IconName; key: string }[] = [
  { icon: "upload", key: "home.how.1" },
  { icon: "layers", key: "home.how.2" },
  { icon: "letter", key: "home.how.3" },
];
const PAPERS = [1, 2, 3, 4, 5] as const;
const WHO: { icon: IconName; key: string }[] = [
  { icon: "building", key: "home.who.hospitals" },
  { icon: "users", key: "home.who.rcm" },
  { icon: "home", key: "home.who.clinics" },
];
const START: { icon: IconName; key: string }[] = [
  { icon: "calendar", key: "home.start.1" },
  { icon: "chart", key: "home.start.2" },
  { icon: "shield", key: "home.start.3" },
  { icon: "recover", key: "home.start.4" },
];
const TRUST: { icon: IconName; key: string }[] = [
  { icon: "link", key: "home.trust.1" },
  { icon: "users", key: "home.trust.2" },
  { icon: "lock", key: "home.trust.3" },
  { icon: "globe", key: "home.trust.4" },
];
const FAQ = [1, 2, 3, 4, 5, 6] as const;
const STANDARDS = ["NPHIES · HL7 FHIR R4", "ICD-10-AM", "SBS V3", "Excel / CSV"];

/** Drops drifting in the hero, the brand's motif. */
function Drops() {
  const drops = [
    { top: "9%", start: "50%", size: 18, delay: "0s" },
    { top: "34%", start: "96%", size: 24, delay: "-4s" },
    { top: "88%", start: "52%", size: 16, delay: "-8s" },
    { top: "90%", start: "6%", size: 22, delay: "-2s" },
  ];
  return (
    <div className="hero-drops" aria-hidden="true">
      {drops.map((d, i) => (
        <svg key={i} className="hero-drop" width={d.size} height={d.size} viewBox="0 0 48 48" style={{ top: d.top, insetInlineStart: d.start, animationDelay: d.delay }}>
          <path d="M24 3.5C24 3.5 9 18.6 9 29.2a15 15 0 0 0 30 0C39 18.6 24 3.5 24 3.5Z" fill="none" stroke="#2fd0b8" strokeOpacity=".45" strokeWidth="2" />
        </svg>
      ))}
    </div>
  );
}

/** One service of the platform: its name and line, leading to its introduction; Recovery, the core, is the larger card. */
function ServiceCard({ id }: { id: Product }) {
  const t = useT();
  return (
    <Link to={SERVICES[id].intro} className={`platform-card${id === "recovery" ? " is-core" : ""}`}>
      <ServiceGlyph id={id} size={id === "recovery" ? "lg" : "md"} />
      <span className="platform-card-name">{t(`svc.${id}.name` as MsgKey)}</span>
      <span className="platform-card-lede">{t(`svc.${id}.tagline` as MsgKey)}</span>
      <span className="go-link">{t("home.platform.more")}<Icon name="arrow" flip size={16} /></span>
    </Link>
  );
}

export function HomePage() {
  const t = useT();
  const root = useRef<HTMLDivElement>(null);
  useReveal(root);
  useTitle(t("home.meta.title"));
  const minutes = siteConfig().meetingMinutes;

  return (
    <div ref={root} className="home">
      <section className="hero" aria-labelledby="hero-h">
        <Drops />
        <div className="hero-inner">
          <div>
            <p className="hero-category">{t("home.hero.category")}</p>
            <p className="hero-slogan">{t("home.hero.title.a")} <span className="glow">{t("home.hero.title.b")}</span></p>
            <h1 id="hero-h" className="hero-promise">{t("home.hero.h1")}</h1>
            <p className="hero-lede">{t("home.hero.lede2")}</p>
            <div className="hero-ctas">
              <Link to="/book" className="btn btn-gold btn-lg"><Icon name="calendar" size={20} />{t("home.hero.ctaXray")}</Link>
              <a href="#solutions" className="btn btn-lg btn-outline hero-secondary"><Icon name="grid" size={18} />{t("home.hero.services")}</a>
            </div>
            <p className="hero-for">{t("home.hero.for")}</p>
            <ul className="hero-trust">
              <li><Icon name="link" size={16} />{t("home.hero.chip1")}</li>
              <li><Icon name="user" size={16} />{t("home.hero.chip2")}</li>
              <li><Icon name="globe" size={16} />{t("home.hero.chip3")}</li>
            </ul>
          </div>
          <HeroTour />
        </div>
      </section>

      <section id="problem" className="section" aria-labelledby="problem-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="alert" size={18} />{t("home.problem.eyebrow")}</span>
            <h2 id="problem-h" className="section-title">{t("home.problem.title")}</h2>
          </header>
          <ul className="problem-list">
            {PROBLEM.map((k) => (
              <li key={k} className="reveal">
                <h3>{t(`${k}.title` as MsgKey)}</h3>
                <p>{t(`${k}.body` as MsgKey)}</p>
                <span className="problem-source">{t(`${k}.source` as MsgKey)}</span>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section id="how" className="section is-tint" aria-labelledby="how-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="layers" size={18} />{t("home.how.eyebrow")}</span>
            <h2 id="how-h" className="section-title">{t("home.how.title")}</h2>
          </header>
          <ol className="steps">
            {HOW.map((s, i) => (
              <li key={s.key} className="step reveal">
                <span className="step-badge"><Icon name={s.icon} size={26} /><span className="step-num">{i + 1}</span></span>
                <h3>{t(`${s.key}.title` as MsgKey)}</h3>
                <p>{t(`${s.key}.body` as MsgKey)}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section id="paper" className="section" aria-labelledby="paper-h">
        <div className="section-inner paper-split">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="folder" size={18} />{t("home.paper.eyebrow")}</span>
            <h2 id="paper-h" className="section-title">{t("home.paper.title")}</h2>
            <p className="section-lede">{t("home.paper.lede")}</p>
          </header>
          <div className="paper-table reveal">
            <table>
              <thead><tr><th>{t("home.paper.case")}</th><th>{t("home.paper.asked")}</th></tr></thead>
              <tbody>
                {PAPERS.map((n) => (
                  <tr key={n}>
                    <td>{t(`home.paper.${n}.case` as MsgKey)}</td>
                    <td>{t(`home.paper.${n}.paper` as MsgKey)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="paper-note">{t("home.paper.note")}</p>
          </div>
        </div>
      </section>

      <section id="solutions" className="section is-tint" aria-labelledby="platform-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="grid" size={18} />{t("home.platform.eyebrow")}</span>
            <h2 id="platform-h" className="section-title">{t("home.platform.title")}</h2>
            <p className="section-lede">{t("home.platform.lede")}</p>
          </header>
          <div className="platform-map">
            {(["recover", "prevent"] as const).map((offer) => (
              <div key={offer} className={`platform-group is-${offer} reveal`} role="group" aria-labelledby={`platform-${offer}`}>
                <h3 id={`platform-${offer}`} className="platform-group-name">
                  {t(`offer.${offer}.name`)}
                  {offer === "recover" && <span className="platform-badge">{t("offer.recover.badge")}</span>}
                </h3>
                <p className="platform-group-desc">{t(`offer.${offer}.desc`)}</p>
                <div className="platform-cards">{OFFERS[offer].map((id) => <ServiceCard key={id} id={id} />)}</div>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section id="who" className="section" aria-labelledby="who-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="users" size={18} />{t("home.who.eyebrow")}</span>
            <h2 id="who-h" className="section-title">{t("home.who.title")}</h2>
          </header>
          <div className="who-grid">
            {WHO.map((w) => (
              <article key={w.key} className="who-card reveal" aria-labelledby={`${w.key}-h`}>
                <span className="trust-icon"><Icon name={w.icon} size={22} /></span>
                <h3 id={`${w.key}-h`}>{t(`${w.key}.title` as MsgKey)}</h3>
                <dl>
                  <dt>{t("home.who.painLabel")}</dt><dd>{t(`${w.key}.pain` as MsgKey)}</dd>
                  <dt>{t("home.who.gainLabel")}</dt><dd>{t(`${w.key}.gain` as MsgKey)}</dd>
                </dl>
                <Link to="/book" className="go-link">{t("home.who.cta")}<Icon name="arrow" flip size={16} /></Link>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section id="start" className="section is-tint" aria-labelledby="start-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="calendar" size={18} />{t("home.start.eyebrow")}</span>
            <h2 id="start-h" className="section-title">{t("home.start.title")}</h2>
          </header>
          <ol className="steps is-4">
            {START.map((s, i) => (
              <li key={s.key} className="step reveal">
                <span className="step-badge"><Icon name={s.icon} size={26} /><span className="step-num">{i + 1}</span></span>
                <h3>{t(`${s.key}.title` as MsgKey)}</h3>
                <p>{t(`${s.key}.body` as MsgKey, { minutes })}</p>
              </li>
            ))}
          </ol>
          <div className="steps-cta reveal">
            <Link to="/book" className="btn btn-primary btn-lg"><Icon name="calendar" size={20} />{t("home.hero.ctaXray")}</Link>
          </div>
        </div>
      </section>

      <section id="trust" className="section" aria-labelledby="trust-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="shield" size={18} />{t("home.trust.eyebrow")}</span>
            <h2 id="trust-h" className="section-title">{t("home.trust.title")}</h2>
            <p className="section-lede">{t("home.trust.lede")}</p>
          </header>
          <div className="trust-grid">
            {TRUST.map((x) => (
              <article key={x.key} className="trust-tile reveal">
                <span className="trust-icon"><Icon name={x.icon} size={22} /></span>
                <h3>{t(`${x.key}.title` as MsgKey)}</h3>
                <p>{t(`${x.key}.body` as MsgKey)}</p>
              </article>
            ))}
          </div>
          <ul className="standards reveal" aria-label={t("home.standards")}>
            {STANDARDS.map((s) => <li key={s} dir="ltr">{s}</li>)}
          </ul>
        </div>
      </section>

      <section id="faq" className="section is-tint" aria-labelledby="faq-h">
        <div className="section-inner faq-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="info" size={18} />{t("home.faq.eyebrow")}</span>
            <h2 id="faq-h" className="section-title">{t("home.faq.title")}</h2>
          </header>
          <div className="faq reveal">
            {FAQ.map((n) => (
              <details key={n}>
                <summary>{t(`home.faq.${n}.q` as MsgKey)}</summary>
                <p>{t(`home.faq.${n}.a` as MsgKey)}</p>
              </details>
            ))}
          </div>
        </div>
      </section>

      <section className="section" aria-labelledby="cta-h">
        <div className="section-inner">
          <div className="cta-band reveal">
            <h2 id="cta-h">{t("home.cta.titleGuest")}</h2>
            <p>{t("home.cta.ledeGuest", { minutes })}</p>
            <div className="hero-ctas">
              <Link to="/book" className="btn btn-gold btn-lg"><Icon name="calendar" size={20} />{t("home.hero.ctaXray")}</Link>
              <WhatsAppButton />
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
