import { useEffect, useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { codeMessage, errorMessage, getAuthOptions, type MfaChallenge, type Session } from "../../shared/api/client";
import { inAdminConsole, useAuth, type Console } from "../auth";
import { SignInSecondStep } from "../components/mfa/Mfa";
import { OrgSignIn } from "../components/sso/Sso";
import { Logo } from "../../shared/brand/Logo";
import { ErrorBanner } from "../../shared/components/Common";
import { Icon } from "../../shared/components/Icon";
import { LanguageToggle } from "../../shared/components/LanguageToggle";
import { DICTS, useT, useTitle, type MsgKey } from "../../shared/i18n";
import { siteHref } from "../../shared/links";

/** Only paths inside the app may follow a sign-in (never another site). */
function safeNext(next: string | null, fallback: string): string {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : fallback;
}

/**
 * Two doors. People sign in to use the services; the admin signs in through the admin console's own page, which
 * accepts administrators only and opens the console.
 */
export function LoginPage({ console }: { console: Console }) {
  const t = useT();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const { status, me, ended, signIn, signInDemo, startWith } = useAuth();
  const [challenge, setChallenge] = useState<MfaChallenge | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [demo, setDemo] = useState(false);
  const [keyOpen, setKeyOpen] = useState(() => params.get("key") === "1"); // the site's "I have a demo key"
  const [demoKey, setDemoKey] = useState("");
  const [space, setSpace] = useState<"sample" | "own">("sample");
  const admin = console === "admin";
  useTitle(t(admin ? "auth.admin.title" : "auth.title"));
  const next = safeNext(params.get("next"), admin ? "/owner" : "/");  // /owner sends a hospital's admin on to /admin

  useEffect(() => {
    if (admin) return;
    let live = true;
    getAuthOptions().then((o) => live && setDemo(o.demo)).catch(() => undefined);
    return () => { live = false; };
  }, [admin]);

  // Already signed in through the right door: go on.
  if (status === "ready" && me && (!admin || inAdminConsole(me))) return <Navigate to={next} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const second = await signIn(username.trim(), password, console);
      if (second) {  // the second step (or setting the app up) before the session
        setChallenge(second);
        setPassword("");
        setBusy(false);
        return;
      }
      navigate(next, { replace: true });
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  async function openDemo(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signInDemo(demoKey.trim(), space);
      navigate("/", { replace: true });
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  async function signedIn(session: Session) {
    await startWith?.(session);
    navigate(next, { replace: true });
  }

  const ssoCode = params.get("sso");  // the hospital's own sign-in came back with a refusal
  const message = error == null
    ? (ssoCode ? t((/^[a-z_]+$/.test(ssoCode) && `err.api.${ssoCode}` in DICTS.en ? `err.api.${ssoCode}` : "err.api.sso_failed") as MsgKey) : null)
    : codeMessage(error, t) ?? errorMessage(error, t);
  const k = (key: string) => `${admin ? "auth.admin" : "auth"}.${key}` as MsgKey;
  return (
    <div className="auth">
      <aside className={`auth-side${admin ? " is-admin" : ""}`}>
        <Logo tone="light" />
        <div>
          {admin && <span className="admin-tag"><Icon name="shield" size={14} />{t("site.adminConsole")}</span>}
          <h2>{t(k("side.title"))}</h2>
          <ul className="ticks">
            {[1, 2, 3].map((i) => (
              <li key={i}><span className="tick"><Icon name="check" size={14} /></span>{t(k(`side.${i}`))}</li>
            ))}
          </ul>
        </div>
        <p className="auth-side-foot">{t("footer.rights", { year: new Date().getFullYear() })}</p>
      </aside>
      <main className="auth-main" id="main">
        <div className="auth-top">
          <a href={siteHref("/")} className="btn btn-quiet btn-sm"><Icon name="back" size={16} flip />{t("auth.back")}</a>
          <LanguageToggle />
        </div>
        <div className="auth-center">
          {challenge ? (
            <div className="auth-card">
              <SignInSecondStep challenge={challenge} onSession={signedIn} onRestart={() => setChallenge(null)} />
            </div>
          ) : (
          <div className="auth-card">
            {admin ? <span className="admin-chip"><Icon name="shield" size={14} />{t("site.adminConsole")}</span>
              : <span className="eyebrow"><Icon name="lock" size={16} />{t("auth.secure")}</span>}
            <h1>{t(k("title"))}</h1>
            <p className="lede">{t(k("lede"))}</p>
            {ended === "expired" && !error && <div className="banner banner-info" role="status">{t("auth.expired")}</div>}
            <ErrorBanner message={message} />
            <form className="auth-form" onSubmit={(e) => void submit(e)} noValidate>
              <div className="field">
                <label htmlFor="login-user">{t("auth.username")}</label>
                <input id="login-user" name="username" dir="ltr" autoComplete="username" autoCapitalize="none" spellCheck={false}
                  value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus />
              </div>
              <div className="field">
                <label htmlFor="login-pass">{t("auth.password")}</label>
                <div className="password-wrap">
                  <input id="login-pass" name="password" dir="ltr" type={show ? "text" : "password"} autoComplete="current-password"
                    value={password} onChange={(e) => setPassword(e.target.value)} required />
                  <button type="button" className="password-toggle" aria-pressed={show} onClick={() => setShow((s) => !s)}>
                    <Icon name={show ? "eyeOff" : "eye"} size={16} />{t(show ? "auth.hide" : "auth.show")}
                  </button>
                </div>
              </div>
              <button type="submit" className={`btn ${admin ? "btn-gold" : "btn-primary"}`} disabled={busy || !username.trim() || !password}>
                {busy ? t("auth.busy") : t("auth.submit")}
              </button>
            </form>
            <OrgSignIn console={console} />
            {!admin && (
              <>
                <p className="auth-or">{t("auth.or")}</p>
                {demo && keyOpen ? (
                  <form className="auth-form demo-key-form" onSubmit={(e) => void openDemo(e)} noValidate>
                    <div className="field">
                      <label htmlFor="demo-key">{t("auth.demoKey")}</label>
                      <input id="demo-key" name="demo-key" dir="ltr" autoComplete="off" autoCapitalize="none" spellCheck={false}
                        placeholder="tq_demo_…" value={demoKey} onChange={(e) => setDemoKey(e.target.value)} autoFocus />
                    </div>
                    <fieldset className="field demo-space" data-testid="demo-space">
                      <legend>{t("auth.demoSpace")}</legend>
                      <label><input type="radio" name="demo-space" value="sample" checked={space === "sample"}
                        onChange={() => setSpace("sample")} /> {t("auth.demoSpaceSample")}</label>
                      <label><input type="radio" name="demo-space" value="own" checked={space === "own"}
                        onChange={() => setSpace("own")} /> {t("auth.demoSpaceOwn")}</label>
                    </fieldset>
                    <button type="submit" className="btn btn-outline" disabled={busy || demoKey.trim().length < 8}>
                      <Icon name="play" size={16} />{t("auth.demoOpen")}
                    </button>
                    <p className="note-line"><Icon name="info" size={16} />{t("auth.demoNote")}</p>
                  </form>
                ) : (
                  <div className="demo-choices">
                    <a href={siteHref("/book")} className="btn btn-gold"><Icon name="calendar" size={16} />{t("book.cta")}</a>
                    {demo && (
                      <button type="button" className="btn btn-outline" onClick={() => setKeyOpen(true)}>
                        <Icon name="key" size={16} />{t("auth.haveKey")}
                      </button>
                    )}
                  </div>
                )}
              </>
            )}
            <div className="auth-links">
              {admin
                ? <Link to="/login"><Icon name="user" size={16} />{t("auth.userLink")}</Link>
                : <Link to="/admin/login"><Icon name="shield" size={16} />{t("auth.adminLink")}</Link>}
              <span className="muted small">{t("auth.help")}</span>
            </div>
          </div>
          )}
        </div>
      </main>
    </div>
  );
}

