import { Link, useSearchParams } from "react-router-dom";
import { Icon } from "../../shared/components/Icon";
import { ServiceGlyph } from "../../shared/components/ServiceGlyph";
import { useT, useTitle } from "../../shared/i18n";
import { demoKeyHref } from "../../shared/links";
import { productOf } from "../../shared/products";
import { siteConfig } from "../site.config";

/** The two services people sign in to on the web; the other three are APIs a hospital system calls with a key. */
export const WEB_SERVICES = ["recovery", "insights"] as const;
export type WebService = (typeof WEB_SERVICES)[number];

/**
 * Where a service signs people in, on its own host: the admin door (`?to=admin`), or the staff door with the page
 * asked for when that page belongs to this service (`?next=/recovery/report`). Never another site's address.
 */
export function signInHref(host: string, service: WebService, params: URLSearchParams): string {
  if (params.get("to") === "admin") return `${host}/admin/login`;
  const next = params.get("next");
  const safe = next && next.startsWith("/") && !next.startsWith("//") && productOf(next) === service ? next : null;
  return `${host}/login${safe ? `?next=${encodeURIComponent(safe)}` : ""}`;
}

/**
 * The site's way to sign in: each web service has its own address and its own accounts (MASTER_PLAN.md, "Target
 * architecture"), so the page lists them; the service the visitor came from comes first. Nothing is fetched.
 */
export function SignInPage() {
  const t = useT();
  useTitle(t("site.signIn"));
  const [params] = useSearchParams();
  const { hosts, supportEmail } = siteConfig();
  const asked = productOf(params.get("next") ?? "");
  const order = [...WEB_SERVICES].sort((a, b) => Number(b === asked) - Number(a === asked));

  return (
    <div className="home signin-page">
      <section className="hero signin-hero" aria-labelledby="signin-h">
        <div className="hero-inner signin-inner">
          <div className="signin-card">
            <span className="signin-icon"><Icon name="lock" size={26} /></span>
            <h1 id="signin-h">{t("signin.title")}</h1>
            <p className="signin-lede">{t("signin.lede")}</p>
            <ul className="signin-services">
              {order.map((id) => (
                <li key={id} className="signin-service" data-testid={`signin-${id}`}>
                  <ServiceGlyph id={id} />
                  <span className="signin-service-text">
                    <span className="signin-service-name">{t(`svc.${id}.name`)}</span>
                    <span className="signin-service-lede">{t(`svc.${id}.tagline`)}</span>
                    <a className="signin-service-admin" href={signInHref(hosts[id], id, new URLSearchParams({ to: "admin" }))}>
                      {t("auth.adminLink")}
                    </a>
                  </span>
                  <a className="btn btn-gold" href={signInHref(hosts[id], id, params)}>{t("signin.go")}</a>
                </li>
              ))}
            </ul>
            <p className="signin-apis">{t("signin.apis")}</p>
            <p className="signin-member">{t("signin.closed.body")}</p>
            <div className="hero-ctas signin-ctas">
              <Link to="/book" className="btn btn-gold btn-lg"><Icon name="calendar" size={20} />{t("book.cta")}</Link>
              <a href={demoKeyHref()} className="btn btn-lg btn-outline hero-secondary"><Icon name="key" size={18} />{t("book.haveKey")}</a>
            </div>
            {supportEmail && (
              <p className="signin-member">
                {t("signin.member")}{" "}
                <a className="signin-retry" href={`mailto:${supportEmail}?subject=${encodeURIComponent(t("signin.mailSubject"))}`}>
                  {t("signin.contact")}
                </a>
              </p>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
