import { Fragment, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Icon } from "../../shared/components/Icon";
import { useSiteSettings } from "../../shared/hooks";
import { useFmt } from "../../shared/i18n/format";
import { useLang, useT, useTitle } from "../../shared/i18n";
import { PRIVACY, TERMS, UPDATED, type LegalDoc } from "./legalText";

/** Text with "{email}" turned into a mail link (or the words for "the booking page" while no address is set). */
function WithEmail({ text, email }: { text: string; email: string | null }) {
  const t = useT();
  const parts = text.split("{email}");
  return (
    <>
      {parts.map((part, i) => (
        <Fragment key={i}>
          {part}
          {i < parts.length - 1 && (email
            ? <a href={`mailto:${email}`} dir="ltr">{email}</a>
            : <Link to="/book">{t("legal.noEmail")}</Link>)}
        </Fragment>
      ))}
    </>
  );
}

/** The privacy policy or the terms of the public site, in the page's language. */
export function LegalPage({ kind }: { kind: "privacy" | "terms" }) {
  const t = useT();
  const { lang } = useLang();
  const fmt = useFmt();
  const doc: LegalDoc = kind === "privacy" ? PRIVACY : TERMS;
  const title = t(kind === "privacy" ? "legal.privacy.title" : "legal.terms.title");
  useTitle(title);
  const email = useSiteSettings()?.contact_email ?? null;
  const say = (text: string): ReactNode => <WithEmail text={text} email={email} />;
  return (
    <div className="home legal-page">
      <section className="hero legal-hero" aria-labelledby="legal-h">
        <div className="hero-inner legal-hero-inner">
          <div>
            <nav className="intro-crumbs" aria-label={t("site.breadcrumbs")}>
              <Link to="/">{t("site.home")}</Link>
              <Icon name="chevron" size={14} flip />
              <span aria-current="page">{title}</span>
            </nav>
            <h1 id="legal-h">{title}</h1>
            <p className="legal-updated">{t("legal.updated", { date: fmt.date(UPDATED) })}</p>
            <p className="legal-lede">{doc.lede[lang]}</p>
          </div>
        </div>
      </section>
      <section className="section">
        <div className="section-inner">
          <div className="legal">
          {doc.sections[lang].map((s) => (
            <section key={s.h}>
              <h2>{s.h}</h2>
              {s.li && <ul>{s.li.map((line) => <li key={line}>{say(line)}</li>)}</ul>}
              {s.p?.map((line) => <p key={line}>{say(line)}</p>)}
            </section>
          ))}
          <p className="legal-other">
            <Link to={kind === "privacy" ? "/terms" : "/privacy"}>
              {t(kind === "privacy" ? "legal.terms.title" : "legal.privacy.title")}<Icon name="arrow" size={16} flip />
            </Link>
          </p>
          </div>
        </div>
      </section>
    </div>
  );
}
