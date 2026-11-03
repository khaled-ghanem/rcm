import { Fragment, useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation } from "react-router-dom";
import { Logo } from "../../shared/brand/Logo";
import { Icon } from "../../shared/components/Icon";
import { LanguageToggle } from "../../shared/components/LanguageToggle";
import { ServiceGlyph } from "../../shared/components/ServiceGlyph";
import { useScrolled } from "../../shared/hooks";
import { useT } from "../../shared/i18n";
import { OFFERS, SERVICES } from "../../shared/products";

/** "Services" leads to the services on the home page (scrolling there when already on it). */
function SectionLink({ hash, label }: { hash: string; label: string }) {
  const { pathname } = useLocation();
  return (
    <Link to={`/#${hash}`} className="nav-link"
      onClick={() => { if (pathname === "/") document.getElementById(hash)?.scrollIntoView(); }}>{label}</Link>
  );
}

function MobileSheet({ onClose }: { onClose: () => void }) {
  const t = useT();
  const { pathname } = useLocation();
  const [first] = useState(pathname);
  useEffect(() => { if (pathname !== first) onClose(); }, [pathname, first, onClose]);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="sheet-layer">
      <div className="sheet-backdrop" onClick={onClose} />
      <div className="sheet" role="dialog" aria-modal="true" aria-label={t("site.menu")}>
        <div className="sheet-head">
          <Logo size={30} />
          <button type="button" className="icon-btn" aria-label={t("site.close")} onClick={onClose} autoFocus><Icon name="close" /></button>
        </div>
        <div className="sheet-body">
          {(["recover", "prevent"] as const).map((offer) => (
            <Fragment key={offer}>
              <p className="sheet-label">{t(`offer.${offer}.name`)}</p>
              {OFFERS[offer].map((id) => (
                <Link key={id} to={SERVICES[id].intro} className="svc-link">
                  <ServiceGlyph id={id} />
                  <span className="svc-link-text">
                    <span className="svc-link-name">{t(`svc.${id}.name`)}</span>
                    <span className="svc-link-lede">{t(`svc.${id}.tagline`)}</span>
                  </span>
                </Link>
              ))}
            </Fragment>
          ))}
          <p className="sheet-label">{t("site.account")}</p>
          <Link className="menu-item" to="/book"><Icon name="calendar" />{t("book.cta")}</Link>
          <Link className="menu-item" to="/signin"><Icon name="user" />{t("site.signIn")}</Link>
          <div style={{ padding: "var(--s-3)" }}><LanguageToggle /></div>
        </div>
      </div>
    </div>
  );
}

/**
 * The marketing site's header: see-through over the dark hero until the page scrolls. The services, how it works, who it
 * is for, how we start and the questions (sections of the home page), the language, signing in (on the platform) and
 * booking.
 */
export function SiteHeader() {
  const t = useT();
  const scrolled = useScrolled();
  const [sheet, setSheet] = useState(false);
  const closeSheet = useCallback(() => setSheet(false), []);
  return (
    <header className={`site-header is-dark${scrolled ? " is-solid" : ""}`}>
      <div className="site-header-row">
        <Logo />
        <nav className="site-nav" aria-label={t("nav.label")}>
          <SectionLink hash="solutions" label={t("site.services")} />
          <SectionLink hash="how" label={t("site.how")} />
          <SectionLink hash="who" label={t("site.who")} />
          <span className="nav-text-optional"><SectionLink hash="start" label={t("site.start")} /></span>
          <span className="nav-text-optional"><SectionLink hash="faq" label={t("site.faq")} /></span>
        </nav>
        <div className="header-actions">
          <span className="hide-sm"><LanguageToggle /></span>
          <Link to="/signin" className="btn btn-quiet btn-sm hide-sm header-signin">{t("site.signIn")}</Link>
          <Link to="/book" className="btn btn-gold btn-sm header-book" aria-label={t("book.cta")}>
            <Icon name="calendar" size={16} /><span>{t("book.ctaShort")}</span>
          </Link>
          <button type="button" className="icon-btn menu-button" aria-label={t("site.menu")} aria-expanded={sheet}
            onClick={() => setSheet(true)}><Icon name="menu" /></button>
        </div>
      </div>
      {sheet && createPortal(<MobileSheet onClose={closeSheet} />, document.body)}
    </header>
  );
}
