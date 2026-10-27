import { useId } from "react";
import { Link } from "react-router-dom";
import { useLang, useT } from "../i18n";

/**
 * The Teriaq mark: an antidote drop holding a check whose long stroke breaks out of it (the claim paid, the money
 * back). A mark never mirrors in right-to-left layouts.
 */
export function LogoMark({ size = 36, title }: { size?: number; title?: string }) {
  const id = `tq${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  return (
    <svg className="logo-mark" width={size} height={size} viewBox="0 0 48 48" focusable="false"
      role={title ? "img" : undefined} aria-hidden={title ? undefined : true}>
      {title && <title>{title}</title>}
      <defs>
        <linearGradient id={id} x1="8" y1="4" x2="40" y2="46" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#1FC2AE" />
          <stop offset="1" stopColor="#0A5C63" />
        </linearGradient>
      </defs>
      <path d="M24 3.5C24 3.5 9 18.6 9 29.2a15 15 0 0 0 30 0C39 18.6 24 3.5 24 3.5Z" fill={`url(#${id})`} />
      <path d="M16.5 29.5l5.6 5.4L37.5 17" fill="none" stroke="#fff" strokeWidth="4.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/**
 * The Latin name with its "ia" marked: on load and on hover the two letters turn over and read "AI", the brand's nod to
 * what is inside. Both faces have the same letters, so the word keeps its width while they turn.
 */
function LatinName({ text }: { text: string }) {
  const at = text.toLowerCase().indexOf("ia");
  if (at < 0) return <>{text}</>;
  const pair = text.slice(at, at + 2);
  return (
    <>
      {text.slice(0, at)}
      <span className="logo-ai">
        <span className="logo-ai-front">{pair}</span>
        <span className="logo-ai-back" aria-hidden="true">{pair[1] + pair[0]}</span>
      </span>
      {text.slice(at + 2)}
    </>
  );
}

/** The lockup: the mark, the name in the interface's language, and the name in the other script beneath it. */
export function Logo({ to = "/", size = 36, tone = "auto" }: { to?: string | null; size?: number; tone?: "auto" | "light" }) {
  const t = useT();
  const { lang } = useLang();
  const body = (
    <>
      <LogoMark size={size} />
      <span className="logo-words">
        <span className="logo-name">{lang === "ar" ? "ترياق" : <LatinName text="Teriaq" />}</span>
        <span className="logo-sub" lang={lang === "ar" ? "en" : "ar"}>{lang === "ar" ? <LatinName text="TERIAQ" /> : "ترياق"}</span>
      </span>
    </>
  );
  const cls = `logo${tone === "light" ? " logo-light" : ""}`;
  if (to === null) return <span className={cls}>{body}</span>;
  return <Link to={to} className={cls} aria-label={t("site.homeLink")}>{body}</Link>;
}
