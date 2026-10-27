import { useRef } from "react";
import { Link } from "react-router-dom";
import { Icon, type IconName } from "../../shared/components/Icon";
import { useReveal, useSiteSettings } from "../../shared/hooks";
import { ServiceGlyph } from "../../shared/components/ServiceGlyph";
import { LetterVignette } from "../../shared/components/Vignettes";
import { CycleVisual } from "../components/Cycle";
import { WhatsAppButton } from "../components/WhatsApp";
import { useT, useTitle, type MsgKey } from "../../shared/i18n";
import { OFFERS, SERVICES, type Product } from "../../shared/products";

const RECOVER_POINTS = 4;
const FIT: { icon: IconName; key: string }[] = [
  { icon: "data", key: "home.fit.1" },
  { icon: "payer", key: "home.fit.2" },
  { icon: "users", key: "home.fit.3" },
  { icon: "globe", key: "home.fit.4" },
];
const START: { icon: IconName; key: string }[] = [
  { icon: "calendar", key: "home.start.1" },
  { icon: "chart", key: "home.start.2" },
  { icon: "recover", key: "home.start.3" },
];
const TRUST: { icon: IconName; key: string }[] = [
  { icon: "link", key: "home.trust.1" },
  { icon: "users", key: "home.trust.2" },
  { icon: "lock", key: "home.trust.3" },
  { icon: "globe", key: "home.trust.4" },
];
const STANDARDS = ["HL7 FHIR R4", "ICD-10-AM", "Excel / CSV"];

/** Drops drifting in the hero, the brand's motif. */
function Drops() {
  // inline-start = the text side; the drops stay in the margins around the picture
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

/** A service of an offer: its glyph, name and line, leading to its introduction. */
function Module({ id, dark = false }: { id: Product; dark?: boolean }) {
  const t = useT();
  return (
    <Link to={SERVICES[id].intro} className={`offer-module${dark ? " is-dark" : ""}`}>
      <ServiceGlyph id={id} />
      <span className="offer-module-text">
        <span className="offer-module-name">{t(`svc.${id}.name` as MsgKey)}</span>
        <span className="offer-module-lede">{t(`svc.${id}.tagline` as MsgKey)}</span>
      </span>
      <Icon name="arrow" flip size={18} />
    </Link>
  );
}

/**
 * The front door (docs/service_review.md): two offers, "recover" first and largest, "prevent" beside it with its
 * services smaller; a solution fitted to each organization; how we start (a free diagnosis session, the Denial X-ray,
 * a pilot); trust. Open to everyone; the way in is the free diagnosis session.
 */
export function HomePage() {
  const t = useT();
  const root = useRef<HTMLDivElement>(null);
  useReveal(root);
  useTitle(t("home.hero.eyebrow"));
  const minutes = useSiteSettings()?.booking?.slot_minutes ?? 30;

  return (
    <div ref={root} className="home">
      <section className="hero" aria-labelledby="hero-h">
        <Drops />
        <div className="hero-inner">
          <div>
            <h1 id="hero-h">{t("home.hero.title.a")} <span className="glow">{t("home.hero.title.b")}</span></h1>
            <p className="hero-tagline">
              <span className="hero-ai"><Icon name="model" size={22} />{t("home.hero.tagline.ai")}</span> {t("home.hero.tagline.rest")}
            </p>
            <p className="hero-lede">{t("home.hero.lede")}</p>
            <div className="hero-ctas">
              <Link to="/book" className="btn btn-gold btn-lg"><Icon name="calendar" size={20} />{t("book.cta")}</Link>
              <a href="#solutions" className="btn btn-lg btn-outline hero-secondary">{t("home.hero.secondary")}<Icon name="down" size={18} /></a>
            </div>
            <ul className="hero-trust">
              <li><Icon name="shield" size={16} />{t("home.hero.trust1")}</li>
              <li><Icon name="user" size={16} />{t("home.hero.trust2")}</li>
              <li><Icon name="globe" size={16} />{t("home.hero.trust3")}</li>
            </ul>
          </div>
          <div className="hero-visual"><CycleVisual /></div>
        </div>
      </section>

      <section id="solutions" className="section" aria-labelledby="solutions-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="grid" size={18} />{t("home.solutions.eyebrow")}</span>
            <h2 id="solutions-h" className="section-title">{t("home.solutions.title")}</h2>
            <p className="section-lede">{t("home.solutions.lede")}</p>
          </header>

          <article className="feature reveal" aria-labelledby="offer-recover-h">
            <div>
              <span className="pill-gold"><Icon name="bolt" size={14} />{t("offer.recover.badge")}</span>
              <div className="feature-name" style={{ marginTop: "var(--s-4)" }}>
                <ServiceGlyph id="recovery" size="xl" />
                <h3 id="offer-recover-h" style={{ margin: 0 }}>{t("offer.recover.name")}</h3>
              </div>
              <p style={{ marginTop: "var(--s-4)" }}>{t("offer.recover.desc")}</p>
              <ul className="ticks">
                {Array.from({ length: RECOVER_POINTS }, (_, i) => (
                  <li key={i}><span className="tick"><Icon name="check" size={14} /></span>{t(`offer.recover.point${i + 1}` as MsgKey)}</li>
                ))}
              </ul>
              <div className="offer-modules">
                {OFFERS.recover.map((id) => <Module key={id} id={id} dark />)}
              </div>
            </div>
            <LetterVignette />
          </article>

          <article className="offer-prevent reveal" aria-labelledby="offer-prevent-h">
            <header className="offer-prevent-head">
              <span className="offer-mark"><Icon name="shield" size={24} /></span>
              <div>
                <h3 id="offer-prevent-h">{t("offer.prevent.name")}</h3>
                <p>{t("offer.prevent.desc")}</p>
              </div>
            </header>
            <div className="offer-prevent-grid">
              {OFFERS.prevent.map((id) => <Module key={id} id={id} />)}
            </div>
          </article>
        </div>
      </section>

      <section id="fit" className="section is-tint" aria-labelledby="fit-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="sliders" size={18} />{t("home.fit.eyebrow")}</span>
            <h2 id="fit-h" className="section-title">{t("home.fit.title")}</h2>
            <p className="section-lede">{t("home.fit.lede")}</p>
          </header>
          <div className="trust-grid">
            {FIT.map((x) => (
              <article key={x.key} className="trust-tile reveal">
                <span className="trust-icon"><Icon name={x.icon} size={22} /></span>
                <h3>{t(`${x.key}.title` as MsgKey)}</h3>
                <p>{t(`${x.key}.body` as MsgKey)}</p>
              </article>
            ))}
          </div>
          <div className="fit-strip reveal">
            <p><Icon name="users" size={20} />{t("home.fit.experience")}</p>
            <p><Icon name="bolt" size={20} />{t("home.fit.speed")}</p>
          </div>
        </div>
      </section>

      <section id="start" className="section" aria-labelledby="start-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="layers" size={18} />{t("home.start.eyebrow")}</span>
            <h2 id="start-h" className="section-title">{t("home.start.title")}</h2>
          </header>
          <ol className="steps">
            {START.map((s, i) => (
              <li key={s.key} className="step reveal">
                <span className="step-badge"><Icon name={s.icon} size={26} /><span className="step-num">{i + 1}</span></span>
                <h3>{t(`${s.key}.title` as MsgKey)}</h3>
                <p>{t(`${s.key}.body` as MsgKey, { minutes })}</p>
              </li>
            ))}
          </ol>
          <div className="steps-cta reveal">
            <Link to="/book" className="btn btn-primary btn-lg"><Icon name="calendar" size={20} />{t("book.cta")}</Link>
          </div>
        </div>
      </section>

      <section id="trust" className="section is-tint" aria-labelledby="trust-h">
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

      <section className="section" aria-labelledby="cta-h">
        <div className="section-inner">
          <div className="cta-band reveal">
            <h2 id="cta-h">{t("home.cta.titleGuest")}</h2>
            <p>{t("home.cta.ledeGuest", { minutes })}</p>
            <div className="hero-ctas">
              <Link to="/book" className="btn btn-gold btn-lg"><Icon name="calendar" size={20} />{t("book.cta")}</Link>
              <WhatsAppButton />
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
