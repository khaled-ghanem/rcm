import { Link } from "react-router-dom";
import { Logo } from "../../shared/brand/Logo";
import { useSiteSettings } from "../../shared/hooks";
import { useLang, useT } from "../../shared/i18n";
import { OFFERS, SERVICES } from "../../shared/products";
import { WhatsAppGlyph, useWhatsApp } from "./WhatsApp";

function LinkedInGlyph() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <rect x="1.5" y="1.5" width="21" height="21" rx="4.5" fill="currentColor" />
      <path d="M7 10v7 M7 7v.01 M11 17v-4.2c0-1.6 1-2.8 2.5-2.8S16 11 16 12.8V17 M11 10v7" stroke="var(--night)" strokeWidth="2" strokeLinecap="round" fill="none" />
    </svg>
  );
}

/** The site's footer: the brand line, the services of the two solutions, and the ways in (the diagnosis session, WhatsApp, the platform). */
export function SiteFooter() {
  const t = useT();
  const { lang, setLang } = useLang();
  const linkedIn = useSiteSettings()?.linkedin_url;
  const whatsapp = useWhatsApp();
  const year = new Date().getFullYear();
  return (
    <footer className="site-footer">
      <div className="footer-inner">
        <div className="footer-brand">
          <Logo tone="light" />
          <p>{t("footer.about")}</p>
          {linkedIn && (
            <a className="footer-social" href={linkedIn} target="_blank" rel="noopener noreferrer">
              <LinkedInGlyph /><span>{t("footer.linkedin")}</span>
            </a>
          )}
        </div>
        <div className="footer-col">
          <h2>{t("site.services")}</h2>
          <ul>
            {[...OFFERS.recover, ...OFFERS.prevent].map((id) => <li key={id}><Link to={SERVICES[id].intro}>{t(`svc.${id}.name`)}</Link></li>)}
          </ul>
        </div>
        <div className="footer-col">
          <h2>{t("footer.platform")}</h2>
          <ul>
            <li><Link to="/book">{t("book.cta")}</Link></li>
            {whatsapp && (
              <li><a className="footer-wa" href={whatsapp} target="_blank" rel="noopener noreferrer"><WhatsAppGlyph size={16} />{t("wa.label")}</a></li>
            )}
            <li><Link to="/signin">{t("site.signIn")}</Link></li>
            <li><Link to="/signin?to=admin">{t("auth.adminLink")}</Link></li>
            <li>
              <button type="button" lang={lang === "ar" ? "en" : "ar"} onClick={() => setLang(lang === "ar" ? "en" : "ar")}>
                {t(lang === "ar" ? "lang.name.en" : "lang.name.ar")}
              </button>
            </li>
          </ul>
        </div>
      </div>
      <div className="footer-bottom">
        <span>{t("footer.rights", { year })}</span>
        <span className="footer-legal">
          <Link to="/privacy">{t("legal.privacy.title")}</Link>
          <Link to="/terms">{t("legal.terms.title")}</Link>
        </span>
        <span>{t("footer.made")}</span>
      </div>
    </footer>
  );
}
