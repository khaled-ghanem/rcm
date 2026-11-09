import { useEffect, useState, type FormEvent } from "react";
import { Navigate, useNavigate, useParams } from "react-router-dom";
import { acceptInvitation, previewInvitation, type InvitationPreview } from "../../shared/api/admin";
import { codeMessage, errorMessage } from "../../shared/api/client";
import { Logo } from "../../shared/brand/Logo";
import { ErrorBanner, Spinner } from "../../shared/components/Common";
import { Icon } from "../../shared/components/Icon";
import { LanguageToggle } from "../../shared/components/LanguageToggle";
import { enumLabel, useT, useTitle } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";
import { isManager, useAuth } from "../auth";

/**
 * An invitation link (docs/SECURITY.md, "Invitations"): the person sees which hospital and role it is for, chooses a user name and a
 * password (nobody else ever knows it), and is signed in. A used, revoked or expired link says so.
 */
export function InvitePage() {
  const t = useT();
  const fmt = useFmt();
  useTitle(t("inv.title"));
  const { token = "" } = useParams();
  const navigate = useNavigate();
  const { startWith } = useAuth();
  const [preview, setPreview] = useState<InvitationPreview | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [username, setUsername] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [joined, setJoined] = useState<string | null>(null);

  useEffect(() => {
    previewInvitation(token).then((p) => { setPreview(p); setName(p.display_name); setUsername(p.email.split("@")[0].toLowerCase().replace(/[^a-z0-9._-]/g, ".")); })
      .catch(setError);
  }, [token]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const session = await acceptInvitation(token, { username: username.trim(), password, display_name: name.trim() || undefined });
      await startWith?.(session);
      setJoined(isManager(session.role) ? "/admin" : "/");
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }
  if (joined) return <Navigate to={joined} replace />;
  const message = error == null ? null : codeMessage(error, t) ?? errorMessage(error, t);
  const usable = preview?.state === "pending";
  const strong = password.length >= 10;
  return (
    <div className="auth auth-single">
      <main id="main" className="auth-main">
        <div className="auth-top"><Logo to="/" /><LanguageToggle /></div>
        <div className="auth-center">
        <section className="auth-card" aria-labelledby="inv-h">
          <h1 id="inv-h">{t("inv.title")}</h1>
          {!preview && !message && <Spinner label={t("common.loading")} />}
          <ErrorBanner message={message} />
          {preview && (
            <>
              <p className="lede">{t("inv.lede", { hospital: preview.hospital, role: enumLabel(t, "role", preview.role) })}</p>
              {!usable ? (
                <p className="bk-error" role="alert">{t(`inv.state.${preview.state}` as "inv.state.accepted")}</p>
              ) : (
                <form className="auth-form" onSubmit={(e) => void submit(e)}>
                  <p className="muted small"><Icon name="letter" size={14} /> <span dir="ltr">{preview.email}</span> · {t("inv.until", { date: fmt.date(preview.expires_at) })}</p>
                  <div className="field">
                    <label htmlFor="inv-user">{t("auth.username")}</label>
                    <input id="inv-user" dir="ltr" autoComplete="username" autoCapitalize="none" spellCheck={false}
                      value={username} onChange={(e) => setUsername(e.target.value)} required minLength={3} maxLength={64} />
                    <small className="muted">{t("users.usernameHint")}</small>
                  </div>
                  <div className="field">
                    <label htmlFor="inv-name">{t("users.displayName")}</label>
                    <input id="inv-name" dir="auto" value={name} onChange={(e) => setName(e.target.value)} maxLength={100} />
                  </div>
                  <div className="field">
                    <label htmlFor="inv-pass">{t("auth.password")}</label>
                    <div className="password-wrap">
                      <input id="inv-pass" dir="ltr" type={show ? "text" : "password"} autoComplete="new-password"
                        value={password} onChange={(e) => setPassword(e.target.value)} required minLength={10} />
                      <button type="button" className="password-toggle" aria-pressed={show} onClick={() => setShow((s) => !s)}>
                        <Icon name="eye" size={16} />{t(show ? "auth.hide" : "auth.show")}
                      </button>
                    </div>
                    <small className="muted">{t("users.passwordHint")}</small>
                  </div>
                  <div className="field">
                    <label htmlFor="inv-again">{t("inv.again")}</label>
                    <input id="inv-again" dir="ltr" type={show ? "text" : "password"} autoComplete="new-password"
                      value={again} onChange={(e) => setAgain(e.target.value)} required aria-invalid={again !== "" && again !== password} />
                    {again !== "" && again !== password && <small className="bk-hint-bad">{t("inv.mismatch")}</small>}
                  </div>
                  <button type="submit" className="btn btn-primary" disabled={busy || !strong || again !== password || username.trim().length < 3}>
                    {t("inv.join")}
                  </button>
                </form>
              )}
            </>
          )}
          <p className="muted small inv-foot"><button type="button" className="link-btn" onClick={() => navigate("/login")}>{t("inv.haveAccount")}</button></p>
        </section>
        </div>
      </main>
    </div>
  );
}

/**
 * The tab a support session opens in: the owner console puts the session's token in the address's fragment (never
 * sent to a server); it is kept for this tab only and the hospital's admin console opens.
 */
export function SupportStartPage() {
  const t = useT();
  const { startSupport } = useAuth();
  const [state, setState] = useState<"starting" | "ready" | "failed">("starting");
  useEffect(() => {
    const params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    const token = params.get("t");
    const seconds = Number(params.get("e") ?? "0");
    window.history.replaceState(null, "", window.location.pathname);  // the token leaves the address bar at once
    if (!token || !seconds) {
      setState("failed");
      return;
    }
    if (!startSupport) {
      setState("failed");
      return;
    }
    startSupport(token, seconds).then(() => setState("ready")).catch(() => setState("failed"));
  }, [startSupport]);
  if (state === "ready") return <Navigate to="/admin" replace />;
  return (
    <div className="auth auth-single">
      <main id="main" className="auth-main">
        <div className="auth-center">
          <section className="auth-card">
            {state === "starting" ? <Spinner label={t("sup.starting")} /> : <p className="bk-error" role="alert">{t("sup.failed")}</p>}
          </section>
        </div>
      </main>
    </div>
  );
}
