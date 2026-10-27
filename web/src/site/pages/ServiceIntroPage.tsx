import { useRef, type ReactNode } from "react";
import { Link, Navigate, useParams } from "react-router-dom";
import { Icon, type IconName } from "../../shared/components/Icon";
import { useReveal } from "../../shared/hooks";
import { ServiceGlyph } from "../../shared/components/ServiceGlyph";
import {
  ClaimsVignette, DocumentationVignette, InsightsVignette, LetterVignette, PriorAuthVignette, RecoveryVignette,
} from "../../shared/components/Vignettes";
import { useT, useTitle, type MsgKey } from "../../shared/i18n";
import { OFFERS, SERVICES, offerOf, productOfSlug, type Product } from "../../shared/products";
import { WhatsAppButton } from "../components/WhatsApp";

const PICTURE: Record<Product, () => ReactNode> = {
  recovery: () => <RecoveryVignette />,
  prior_auth: () => <PriorAuthVignette />,
  claims: () => <ClaimsVignette />,
  documentation: () => <DocumentationVignette />,
  insights: () => <InsightsVignette />,
};

/** The icon of each of a service's four features, in the order of its `f1..f4` strings. */
const FEATURE_ICONS: Record<Product, IconName[]> = {
  recovery: ["letter", "link", "clock", "users"],
  prior_auth: ["review", "why", "wallet", "bolt"],
  claims: ["scan", "risk", "check", "bolt"],
  documentation: ["mic", "quality", "tag", "shield"],
  insights: ["where", "why", "chart", "sliders"],
};
const PAIRS = [1, 2, 3];

/**
 * A service introduced to someone who does not know it yet: the solution it belongs to ("recover" or "prevent"), a
 * hero with its picture, its four features as a bento grid (the first one large and dark), life without and with
 * Teriaq, the free diagnosis session as the way in, and the other services in the order of the two solutions. The
 * home page's solutions, the header's menu and the footer lead here for visitors; signed in, they open the service.
 */
export function ServiceIntroPage() {
  const id = productOfSlug(useParams().slug ?? "");
  if (!id) return <Navigate to="/" replace />;
  // keyed by the service: moving to another service's page mounts it afresh, so its sections fade in again
  return <IntroBody key={id} id={id} />;
}

function IntroBody({ id }: { id: Product }) {
  const t = useT();
  const root = useRef<HTMLDivElement>(null);
  useReveal(root);
  const name = t(`svc.${id}.name` as MsgKey);
  useTitle(name);
  const svc = SERVICES[id];
  const gold = id === "recovery";
  const signIn = `/signin?next=${encodeURIComponent(svc.home)}`; // the platform's page for this service, once signed in
  const offer = offerOf(id);
  const others = [...OFFERS.recover, ...OFFERS.prevent].filter((p) => p !== id);
  const k = (rest: string) => t(`svc.${id}.${rest}` as MsgKey);
  const icons = FEATURE_ICONS[id];

  const ctas = (
    <>
      <Link to="/book" className="btn btn-lg btn-gold"><Icon name="calendar" size={20} />{t("book.cta")}</Link>
      <Link to={signIn} className="btn btn-lg btn-outline hero-secondary"><Icon name="user" size={18} />{t("intro.signIn")}</Link>
    </>
  );

  return (
    <div ref={root} className="home intro">
      <section className={`hero intro-hero${gold ? " is-gold" : ""}`} aria-labelledby="intro-h">
        <div className="hero-inner">
          <div>
            <nav className="intro-crumbs" aria-label={t("site.breadcrumbs")}>
              <Link to="/">{t("site.home")}</Link>
              <Icon name="chevron" size={14} flip />
              <Link to="/#solutions">{t(`offer.${offer}.name`)}</Link>
            </nav>
            <div className="intro-name">
              <ServiceGlyph id={id} size="xl" />
              <Link to="/#solutions" className={`offer-pill is-${offer}`}>
                <Icon name={offer === "recover" ? "recover" : "shield"} size={14} />{t(`offer.${offer}.part`)}
              </Link>
              {gold && <span className="pill-gold"><Icon name="bolt" size={14} />{t("svc.recovery.badge")}</span>}
            </div>
            <h1 id="intro-h">{name}</h1>
            <p className="hero-tagline">{k("tagline")}</p>
            <p className="hero-lede">{k("desc")}</p>
            <div className="hero-ctas">{ctas}</div>
          </div>
          <div className="hero-visual">{PICTURE[id]()}</div>
        </div>
      </section>

      <section className="section" aria-labelledby="intro-what-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="check" size={18} />{t("intro.what.eyebrow")}</span>
            <h2 id="intro-what-h" className="section-title">{t("intro.features.title", { name })}</h2>
          </header>
          <div className={`bento${gold ? " is-gold" : ""}`}>
            <article className="bento-tile is-lead reveal">
              <div className="bento-lead-text">
                <span className="bento-icon"><Icon name={icons[0]} size={26} /></span>
                <h3>{k("f1.title")}</h3>
                <p>{k("f1.body")}</p>
              </div>
              {gold
                ? <div className="bento-lead-pic"><LetterVignette /></div>
                : <span className="bento-watermark" aria-hidden="true"><Icon name={icons[0]} size={240} /></span>}
            </article>
            {[2, 3, 4].map((n) => (
              <article key={n} className={`bento-tile reveal${n === 4 ? " is-wide" : ""}`}>
                <span className="bento-icon"><Icon name={icons[n - 1]} size={24} /></span>
                <h3>{k(`f${n}.title`)}</h3>
                <p>{k(`f${n}.body`)}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section className="section is-tint" aria-labelledby="intro-compare-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="sliders" size={18} />{t("intro.compare.eyebrow")}</span>
            <h2 id="intro-compare-h" className="section-title">{t("intro.compare.title")}</h2>
          </header>
          <div className="compare">
            <div className="compare-col is-without reveal">
              <h3><span className="compare-mark"><Icon name="close" size={16} /></span>{t("intro.compare.without")}</h3>
              <ul>{PAIRS.map((n) => <li key={n}><Icon name="close" size={16} />{k(`b${n}.before`)}</li>)}</ul>
            </div>
            <div className="compare-col is-with reveal">
              <h3><span className="compare-mark"><Icon name="check" size={16} /></span>{t("intro.compare.with")}</h3>
              <ul>{PAIRS.map((n) => <li key={n}><Icon name="check" size={16} />{k(`b${n}.after`)}</li>)}</ul>
            </div>
          </div>
        </div>
      </section>

      <section className="section" aria-labelledby="intro-cta-h">
        <div className="section-inner">
          <div className="cta-band reveal">
            <h2 id="intro-cta-h">{t("intro.cta.title", { name })}</h2>
            <p>{t("intro.cta.lede")}</p>
            <div className="hero-ctas">
              <Link to="/book" className="btn btn-lg btn-gold"><Icon name="calendar" size={20} />{t("book.cta")}</Link>
              <WhatsAppButton />
            </div>
          </div>
        </div>
      </section>

      <section className="section is-tint" aria-labelledby="intro-more-h">
        <div className="section-inner">
          <header className="section-head reveal">
            <span className="eyebrow"><Icon name="grid" size={18} />{t("site.services")}</span>
            <h2 id="intro-more-h" className="section-title">{t("intro.more.title")}</h2>
          </header>
          <div className="intro-others">
            {others.map((p) => (
              <Link key={p} to={SERVICES[p].intro} className="svc-link intro-other reveal">
                <ServiceGlyph id={p} />
                <span className="svc-link-text">
                  <span className="svc-link-name">{t(`svc.${p}.name` as MsgKey)}</span>
                  <span className="svc-link-lede">{t(`svc.${p}.tagline` as MsgKey)}</span>
                </span>
                <Icon name="arrow" flip size={18} />
              </Link>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
