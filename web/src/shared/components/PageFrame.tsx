import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { LogoMark } from "../brand/Logo";
import { useT } from "../i18n";

/** Back to the top of the page on every new page (not on a filter change), or to the section a link names (/#services). */
export function ScrollTop() {
  const { pathname, hash } = useLocation();
  // a block body: newer browsers return a Promise from scrollTo, and an effect may only return a clean-up function
  useEffect(() => {
    const target = hash ? document.getElementById(decodeURIComponent(hash.slice(1))) : null;
    if (target) target.scrollIntoView();
    else window.scrollTo(0, 0);
  }, [pathname, hash]);
  return null;
}

export function SkipLink() {
  const t = useT();
  return <a className="skip-link" href="#main">{t("site.skip")}</a>;
}

/** The mark while something loads (the session, a lazy page). */
export function Boot() {
  const t = useT();
  return (
    <div className="boot" role="status" aria-label={t("common.signingIn")}>
      <span className="boot-mark"><LogoMark size={56} /></span>
    </div>
  );
}
