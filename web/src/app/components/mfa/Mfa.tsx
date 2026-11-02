import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiError, codeMessage, errorMessage, type MfaChallenge, type Session } from "../../../shared/api/client";
import {
  activateMfaAtSignIn, activateMyMfa, disableMyMfa, forgetTrustedBrowsers, getMyMfa, renewRecoveryCodes, setupMfaAtSignIn,
  setupMyMfa, verifyMfa, type MfaSetup, type MfaState,
} from "../../../shared/api/mfa";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { useAuth } from "../../auth";

/** The error of a step, in the page's language. */
function useProblem() {
  const t = useT();
  const [error, setError] = useState<unknown>(null);
  return { error, setError, message: error == null ? null : codeMessage(error, t) ?? errorMessage(error, t) };
}

/** Six digits from the app (or, when asked for, a recovery code): one field, the phone's keypad, the code filled in. */
function CodeField({ id, value, onChange, recovery = false }: { id: string; value: string; onChange: (v: string) => void; recovery?: boolean }) {
  const t = useT();
  return (
    <div className="field">
      <label htmlFor={id}>{t(recovery ? "mfa.recoveryCode" : "mfa.code")}</label>
      <input id={id} className="mfa-code" dir="ltr" autoComplete={recovery ? "off" : "one-time-code"} autoCapitalize="none" spellCheck={false}
        inputMode={recovery ? "text" : "numeric"} maxLength={recovery ? 20 : 7} placeholder={recovery ? "abcde-fghjk" : "123456"}
        value={value} onChange={(e) => onChange(recovery ? e.target.value : e.target.value.replace(/[^\d]/g, ""))} autoFocus required />
    </div>
  );
}

const ready = (code: string, recovery = false) => (recovery ? code.replace(/[\s-]/g, "").length === 10 : /^\d{6}$/.test(code));

/** The QR code to scan, and the key to type in when scanning is not possible. */
function QrSetup({ setup }: { setup: MfaSetup }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  const grouped = setup.secret.replace(/(.{4})/g, "$1 ").trim();
  return (
    <div className="mfa-qr">
      <ol className="mfa-steps">
        <li>{t("mfa.step.app")}</li>
        <li>{t("mfa.step.scan")}</li>
        <li>{t("mfa.step.code")}</li>
      </ol>
      <div className="mfa-qr-row">
        <img className="mfa-qr-img" src={setup.qr.startsWith("data:image/") ? setup.qr : ""} alt={t("mfa.qrAlt")} width={190} height={190} />
        <div className="mfa-key">
          <span className="muted small">{t("mfa.cantScan")}</span>
          <code dir="ltr" data-testid="mfa-secret">{grouped}</code>
          <button type="button" className="btn btn-sm btn-quiet" onClick={() => {
            void navigator.clipboard?.writeText(setup.secret).then(() => setCopied(true)).catch(() => undefined);
          }}><Icon name="link" size={14} />{t(copied ? "adm.inv.copied" : "mfa.copyKey")}</button>
        </div>
      </div>
    </div>
  );
}

/** The recovery codes, shown once: copy, download, and say they are kept before going on. */
export function RecoveryCodes({ codes, onDone, doneLabel }: { codes: string[]; onDone: () => void; doneLabel: string }) {
  const t = useT();
  const [kept, setKept] = useState(false);
  const [copied, setCopied] = useState(false);
  const text = codes.join("\n");
  const download = () => {
    const url = URL.createObjectURL(new Blob([`${t("mfa.codes.fileTitle")}\n\n${text}\n`], { type: "text/plain" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "teriaq-recovery-codes.txt";
    a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="mfa-codes" role="region" aria-label={t("mfa.codes.title")}>
      <h2 className="card-title"><Icon name="key" />{t("mfa.codes.title")}</h2>
      <p className="muted small">{t("mfa.codes.lede")}</p>
      <ul className="mfa-code-list" dir="ltr" data-testid="recovery-codes">{codes.map((c) => <li key={c}><code>{c}</code></li>)}</ul>
      <span className="row-actions">
        <button type="button" className="btn btn-sm btn-outline" onClick={() => {
          void navigator.clipboard?.writeText(text).then(() => setCopied(true)).catch(() => undefined);
        }}><Icon name="link" size={14} />{t(copied ? "adm.inv.copied" : "mfa.codes.copy")}</button>
        <button type="button" className="btn btn-sm btn-outline" onClick={download}><Icon name="download" size={14} />{t("mfa.codes.download")}</button>
      </span>
      <label className="mfa-kept"><input type="checkbox" checked={kept} onChange={(e) => setKept(e.target.checked)} />{t("mfa.codes.kept")}</label>
      <button type="button" className="btn btn-primary" disabled={!kept} onClick={onDone}>{doneLabel}</button>
    </div>
  );
}

/**
 * The second step of signing in (on the sign-in page, after a right password): a code from the app, or a recovery
 * code; or, when the organization requires it and it is not set up yet, setting the app up first.
 */
export function SignInSecondStep({ challenge, onSession, onRestart }: {
  challenge: MfaChallenge; onSession: (session: Session) => Promise<void> | void; onRestart: () => void;
}) {
  const t = useT();
  const { error, setError, message } = useProblem();
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState(false);
  const [busy, setBusy] = useState(false);
  const [setup, setSetup] = useState<MfaSetup | null>(null);
  const [made, setMade] = useState<{ codes: string[]; session: Session } | null>(null);
  const [byRecovery, setByRecovery] = useState<{ session: Session; left: number } | null>(null);
  const trustDays = challenge.trust_days ?? 0;
  const [remember, setRemember] = useState(trustDays > 0);
  const enrol = challenge.mfa === "enroll";

  useEffect(() => {
    if (!enrol) return;
    let live = true;
    setupMfaAtSignIn(challenge.mfa_token).then((s) => live && setSetup(s)).catch((e) => live && setError(e));
    return () => { live = false; };
  }, [enrol, challenge.mfa_token, setError]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (enrol) {
        const done = await activateMfaAtSignIn(challenge.mfa_token, code, remember && trustDays > 0);
        setMade({ codes: done.recovery_codes, session: done.session });
        setBusy(false);
      } else {
        const session = await verifyMfa(challenge.mfa_token, code, remember && trustDays > 0);
        if (session.mfa_used === "recovery") {  // say how many are left before going on
          setByRecovery({ session, left: session.recovery_left });
          setBusy(false);
        } else {
          await onSession(session);
        }
      }
    } catch (err) {
      setError(err);
      setCode("");
      setBusy(false);
    }
  }

  if (made) return <RecoveryCodes codes={made.codes} doneLabel={t("mfa.continue")} onDone={() => void onSession(made.session)} />;
  if (byRecovery) {
    return (
      <div className="mfa-step" role="status">
        <span className="eyebrow"><Icon name="key" size={16} />{t("mfa.eyebrow")}</span>
        <h1>{t("mfa.usedRecovery.title")}</h1>
        <p className="lede">{t("mfa.recoveryLeft", { n: byRecovery.left })}</p>
        <button type="button" className="btn btn-primary" onClick={() => void onSession(byRecovery.session)}>{t("mfa.continue")}</button>
      </div>
    );
  }
  const expired = error instanceof ApiError && error.code === "mfa_ticket";
  return (
    <div className="mfa-step">
      <span className="eyebrow"><Icon name="shield" size={16} />{t("mfa.eyebrow")}</span>
      <h1>{t(enrol ? "mfa.enroll.title" : "mfa.verify.title")}</h1>
      <p className="lede">{t(enrol ? "mfa.enroll.lede" : recovery ? "mfa.verify.recoveryLede" : "mfa.verify.lede")}</p>
      <ErrorBanner message={message} />
      {enrol && !setup && !message && <Spinner label={t("common.loading")} />}
      {enrol && setup && <QrSetup setup={setup} />}
      {(!enrol || setup) && (
        <form className="auth-form" onSubmit={(e) => void submit(e)} noValidate>
          <CodeField id="mfa-code" value={code} onChange={setCode} recovery={recovery} />
          {trustDays > 0 && (
            <label className="mfa-trust" data-testid="mfa-trust">
              <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
              <span>
                <span>{t("mfa.trust", { n: trustDays })}</span>
                <span className="muted small">{t("mfa.trustHint")}</span>
              </span>
            </label>
          )}
          <button type="submit" className="btn btn-primary" disabled={busy || !ready(code, recovery)}>
            {busy ? t("auth.busy") : t(enrol ? "mfa.enroll.submit" : "mfa.verify.submit")}
          </button>
        </form>
      )}
      <div className="auth-links">
        {!enrol && (
          <button type="button" className="link-btn" onClick={() => { setRecovery((r) => !r); setCode(""); setError(null); }}>
            {t(recovery ? "mfa.useApp" : "mfa.useRecovery")}
          </button>
        )}
        <button type="button" className="link-btn" onClick={onRestart}>{t(expired ? "mfa.signInAgain" : "mfa.back")}</button>
      </div>
      {!enrol && <p className="muted small">{t("mfa.lost")}</p>}
    </div>
  );
}

/** The person's own two-step sign-in: turn it on (scan, first code, recovery codes), new recovery codes, turn it off. */
export function MyMfaCard() {
  const t = useT();
  const fmt = useFmt();
  const { token } = useAuth();
  const { setError, message } = useProblem();
  const [state, setState] = useState<MfaState | null>(null);
  const [setup, setSetup] = useState<MfaSetup | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [asking, setAsking] = useState<"renew" | "disable" | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [forgot, setForgot] = useState(false);

  const load = useCallback(() => { if (token) getMyMfa(token).then(setState).catch(setError); }, [token, setError]);
  useEffect(load, [load]);

  async function act(work: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(e);
      setCode("");
    } finally {
      setBusy(false);
    }
  }
  if (!token) return null;
  if (!state) return message ? <ErrorBanner message={message} /> : <Spinner label={t("common.loading")} />;
  const finish = () => { setCodes(null); setSetup(null); setAsking(null); setCode(""); load(); };
  return (
    <section className="card adm-card" aria-labelledby="mfa-h">
      <h2 id="mfa-h" className="card-title"><Icon name="shield" />{t("mfa.title")}</h2>
      <p className="muted small">{t("mfa.lede")}</p>
      <p className={`sup-state${state.enabled ? " is-on" : ""}`}>
        <Icon name={state.enabled ? "check" : "lock"} size={16} />
        {state.enabled ? t("mfa.on", { date: fmt.date(state.enabled_at ?? "") }) : t("mfa.off")}
        {state.required && <span className="phase phase-scheduled">{t("mfa.requiredTag")}</span>}
      </p>
      <ErrorBanner message={message} />
      {codes ? <RecoveryCodes codes={codes} doneLabel={t("mfa.done")} onDone={finish} /> : !state.enabled ? (
        setup ? (
          <form className="auth-form mfa-form" onSubmit={(e) => { e.preventDefault(); void act(async () => setCodes((await activateMyMfa(token, code)).recovery_codes)); }} noValidate>
            <QrSetup setup={setup} />
            <CodeField id="my-mfa-code" value={code} onChange={setCode} />
            <span className="row-actions">
              <button type="submit" className="btn btn-primary" disabled={busy || !ready(code)}>{t("mfa.enroll.submit")}</button>
              <button type="button" className="btn btn-quiet" onClick={() => setSetup(null)}>{t("users.cancel")}</button>
            </span>
          </form>
        ) : (
          <span className="row-actions">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void act(async () => setSetup(await setupMyMfa(token)))}>
              <Icon name="shield" size={16} />{t("mfa.turnOn")}
            </button>
          </span>
        )
      ) : (
        <>
          <p className="small">{t("mfa.codesLeft", { n: state.recovery_left })}</p>
          {(state.trusted_browsers ?? 0) > 0 && !asking && (
            <p className="small row-actions" data-testid="mfa-trusted">
              {t("mfa.trusted", { n: state.trusted_browsers ?? 0 })}
              <button type="button" className="btn btn-sm btn-quiet" disabled={busy}
                onClick={() => void act(async () => { setState(await forgetTrustedBrowsers(token)); setForgot(true); })}>
                {t("mfa.forget")}
              </button>
            </p>
          )}
          {forgot && <p className="small muted" role="status">{t("mfa.forgotten")}</p>}
          {asking ? (
            <form className="auth-form mfa-form" onSubmit={(e) => {
              e.preventDefault();
              void act(async () => {
                if (asking === "renew") setCodes((await renewRecoveryCodes(token, code)).recovery_codes);
                else { await disableMyMfa(token, code); finish(); }
              });
            }} noValidate>
              <p className="small">{t(asking === "renew" ? "mfa.renew.lede" : "mfa.disable.lede")}</p>
              <CodeField id="my-mfa-confirm" value={code} onChange={setCode} />
              <span className="row-actions">
                <button type="submit" className={`btn ${asking === "disable" ? "btn-outline" : "btn-primary"}`} disabled={busy || !ready(code)}>
                  {t(asking === "renew" ? "mfa.renew" : "mfa.turnOff")}
                </button>
                <button type="button" className="btn btn-quiet" onClick={() => { setAsking(null); setCode(""); setError(null); }}>{t("users.cancel")}</button>
              </span>
            </form>
          ) : (
            <span className="row-actions">
              <button type="button" className="btn btn-sm btn-outline" onClick={() => setAsking("renew")}><Icon name="key" size={14} />{t("mfa.renew")}</button>
              {!state.required && <button type="button" className="btn btn-sm btn-quiet" onClick={() => setAsking("disable")}>{t("mfa.turnOff")}</button>}
            </span>
          )}
          {state.required && <p className="muted small">{t("mfa.requiredNote")}</p>}
        </>
      )}
    </section>
  );
}
