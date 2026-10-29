import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Icon } from "../../shared/components/Icon";
import { useSiteSettings } from "../../shared/hooks";
import { useT, useTitle } from "../../shared/i18n";
import { appHref, demoKeyHref } from "../../shared/links";
import { openPlatform, platformUp } from "../platform";

/** Where to sign in: the admin door, or the staff door with an optional page to open after (a path on the platform). */
export function signInTarget(params: URLSearchParams): string {
  if (params.get("to") === "admin") return appHref("/admin/login");
  const next = params.get("next");
  const safe = next && next.startsWith("/") && !next.startsWith("//") ? next : null;
  return appHref(safe ? `/login?next=${encodeURIComponent(safe)}` : "/login");
}

/** The site's way to sign in: on to the platform when its server answers, otherwise say who it is for and how to try. */
export function SignInPage() {
  const t = useT();
  useTitle(t("site.signIn"));
  const [params] = useSearchParams();
  const target = signInTarget(params);
  const support = useSiteSettings()?.support_email ?? null;
  const [state, setState] = useState<"checking" | "closed">("checking");
  const check = useCallback(() => {
    setState("checking");
    void platformUp().then((up) => {
      if (up) openPlatform(target);
      else setState("closed");
    });
  }, [target]);
  useEffect(() => { check(); }, [check]);

  return (
    <div className="home signin-page">
      <section className="hero signin-hero" aria-labelledby="signin-h">
        <div className="hero-inner signin-inner">
          {state === "checking" ? (
            <div className="signin-card" role="status">
              <span className="spinner" aria-hidden="true" />
              <h1 id="signin-h" className="signin-checking">{t("signin.checking")}</h1>
            </div>
          ) : (
            <div className="signin-card">
              <span className="signin-icon"><Icon name="lock" size={26} /></span>
              <h1 id="signin-h">{t("signin.closed.title")}</h1>
              <p className="signin-lede">{t("signin.closed.body")}</p>
              <div className="hero-ctas signin-ctas">
                <Link to="/book" className="btn btn-gold btn-lg"><Icon name="calendar" size={20} />{t("book.cta")}</Link>
                <a href={demoKeyHref()} className="btn btn-lg btn-outline hero-secondary"><Icon name="key" size={18} />{t("book.haveKey")}</a>
              </div>
              <p className="signin-member">
                {t("signin.member")}{" "}
                {support && (
                  <>
                    <a className="signin-retry" href={`mailto:${support}?subject=${encodeURIComponent(t("signin.mailSubject"))}`}>
                      {t("signin.contact")}
                    </a>
                    <span aria-hidden="true"> · </span>
                  </>
                )}
                <button type="button" className="signin-retry" onClick={check}>{t("signin.retry")}</button>
              </p>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
