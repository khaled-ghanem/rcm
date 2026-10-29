import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import type { OwnerHospital } from "../../../shared/api/admin";
import { codeMessage, errorMessage } from "../../../shared/api/client";
import { getSso, ownerSso, removeSso, saveSso, startSso, type SsoInput, type SsoProvider, type SsoSettings } from "../../../shared/api/sso";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { enumLabel, useT, type MsgKey } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { goTo } from "../../../shared/navigate";
import { useAuth, type Console } from "../../auth";

const PROVIDERS: SsoProvider[] = ["entra", "google", "oidc"];

function useProblem() {
  const t = useT();
  const [error, setError] = useState<unknown>(null);
  return { setError, message: error == null ? null : codeMessage(error, t) ?? errorMessage(error, t) };
}

/** On the sign-in page: the work e-mail, then off to the hospital's own sign-in (Microsoft, Google, ...). */
export function OrgSignIn({ console }: { console: Console }) {
  const t = useT();
  const { setError, message } = useProblem();
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  async function go(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { url } = await startSso(email.trim(), console);
      goTo(url);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }
  if (!open) {
    return (
      <button type="button" className="btn btn-outline sso-open" onClick={() => setOpen(true)}>
        <Icon name="building" size={16} />{t("sso.button")}
      </button>
    );
  }
  return (
    <form className="auth-form sso-form" onSubmit={(e) => void go(e)} noValidate>
      <ErrorBanner message={message} />
      <div className="field">
        <label htmlFor="sso-email">{t("sso.email")}</label>
        <input id="sso-email" type="email" dir="ltr" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)}
          placeholder="name@hospital.sa" autoFocus required />
      </div>
      <button type="submit" className="btn btn-outline" disabled={busy || !/.+@.+\..+/.test(email.trim())}>
        <Icon name="arrow" flip size={16} />{busy ? t("auth.busy") : t("sso.continue")}
      </button>
      <p className="note-line"><Icon name="info" size={16} />{t("sso.note")}</p>
    </form>
  );
}

/**
 * Where the hospital's provider sends the person back: the session is in the address's fragment (never sent to a
 * server); it leaves the address bar at once and the app opens.
 */
export function SsoReturnPage() {
  const t = useT();
  const { startWith } = useAuth();
  const [done, setDone] = useState<"starting" | "app" | "admin" | "failed">("starting");
  useEffect(() => {
    const params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    window.history.replaceState(null, "", window.location.pathname);
    const token = params.get("t");
    const seconds = Number(params.get("e") ?? "0");
    const console = params.get("c") === "admin" ? "admin" : "app";
    if (!token || !seconds || !startWith) {
      setDone("failed");
      return;
    }
    startWith({ access_token: token, token_type: "bearer", expires_in: seconds, role: params.get("r") ?? "viewer", console })
      .then(() => setDone(console)).catch(() => setDone("failed"));
  }, [startWith]);
  if (done === "app") return <Navigate to="/" replace />;
  if (done === "admin") return <Navigate to="/admin" replace />;
  if (done === "failed") return <Navigate to="/login?sso=sso_failed" replace />;
  return (
    <div className="auth auth-single">
      <main id="main" className="auth-main"><div className="auth-center"><section className="auth-card"><Spinner label={t("sso.signingIn")} /></section></div></main>
    </div>
  );
}

const split = (text: string) => text.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean);

/** The hospital's admin connects its provider: which one, the client Teriaq is registered as, the domains, who joins. */
export function SsoCard() {
  const t = useT();
  const fmt = useFmt();
  const { token, me } = useAuth();
  const { setError, message } = useProblem();
  const [data, setData] = useState<SsoSettings | null>(null);
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<SsoInput & { domainsText: string }>({
    provider: "entra", directory: "", issuer: "", client_id: "", client_secret: "", domains: [], domainsText: "",
    join: "invited", default_role: "viewer", enforce: false, active: true,
  });
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const load = useCallback(() => { if (token) getSso(token).then(setData).catch(setError); }, [token, setError]);
  useEffect(load, [load]);
  if (!data) return message ? <ErrorBanner message={message} /> : null;
  const c = data.connection;
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const edit = () => {
    if (c) set({ provider: c.provider, directory: c.directory ?? "", issuer: c.provider === "oidc" ? c.issuer : "", client_id: c.client_id,
      client_secret: "", domainsText: c.domains.join(", "), join: c.join, default_role: c.default_role, enforce: c.enforce, active: c.active });
    setEditing(true);
  };
  async function save(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      const { domainsText, ...rest } = form;
      setData(await saveSso(token, { ...rest, domains: split(domainsText), client_secret: form.client_secret || null }));
      setEditing(false);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (!token || !window.confirm(t("sso.removeConfirm"))) return;
    try {
      await removeSso(token);
      load();
    } catch (err) {
      setError(err);
    }
  }
  const readonly = !!me?.support;
  return (
    <section className="card adm-card" aria-labelledby="sso-h">
      <header className="adm-card-head">
        <h2 id="sso-h" className="card-title"><Icon name="building" />{t("sso.title")}</h2>
        {!editing && !readonly && <button type="button" className="btn btn-sm btn-outline" onClick={edit}>{t(c ? "owner.edit" : "sso.setUp")}</button>}
      </header>
      <p className="muted small">{t("sso.lede")}</p>
      <ErrorBanner message={message} />
      {c && !editing && (
        <>
          <p className={`sup-state${c.active ? " is-on" : ""}`}>
            <Icon name={c.active ? "check" : "lock"} size={16} />
            {t(c.active ? "sso.on" : "sso.off", { provider: t(`sso.provider.${c.provider}` as MsgKey) })}
            {c.active && c.enforce && <span className="phase phase-active">{t("sso.enforced")}</span>}
          </p>
          <dl className="account-facts">
            <div><dt>{t("sso.domains")}</dt><dd><Ltr>{c.domains.join(", ")}</Ltr></dd></div>
            <div><dt>{t("sso.join")}</dt><dd>{c.join === "domain" ? t("sso.join.domain", { role: enumLabel(t, "role", c.default_role) }) : t("sso.join.invited")}</dd></div>
            <div><dt>{t("sso.lastUsed")}</dt><dd>{c.last_used_at ? fmt.dateTime(c.last_used_at) : t("users.never")}</dd></div>
          </dl>
        </>
      )}
      {!c && !editing && <p className="muted">{t("sso.none")}</p>}
      {(editing || c) && (
        <div className="sso-redirect">
          <span className="muted small">{t("sso.redirect")}</span>
          <span className="inv-link">
            <input readOnly dir="ltr" value={data.redirect_uri} aria-label={t("sso.redirect")} onFocus={(e) => e.target.select()} />
            <button type="button" className="btn btn-sm btn-quiet" onClick={() => {
              void navigator.clipboard?.writeText(data.redirect_uri).then(() => setCopied(true)).catch(() => undefined);
            }}>{t(copied ? "adm.inv.copied" : "adm.inv.copyBtn")}</button>
          </span>
        </div>
      )}
      {editing && (
        <form className="auth-form sso-edit" onSubmit={(e) => void save(e)} noValidate>
          <fieldset className="net-modes" aria-label={t("sso.provider")}>
            {PROVIDERS.map((p) => (
              <label key={p} className={`net-mode${form.provider === p ? " is-on" : ""}`}>
                <input type="radio" name="sso-provider" checked={form.provider === p} onChange={() => set({ provider: p })} />
                <span className="net-mode-name">{t(`sso.provider.${p}` as MsgKey)}</span>
                <span className="muted small">{t(`sso.provider.${p}.lede` as MsgKey)}</span>
              </label>
            ))}
          </fieldset>
          <div className="nt-grid">
            {form.provider === "entra" && (
              <label className="field"><span>{t("sso.directory")}</span>
                <input dir="ltr" value={form.directory ?? ""} onChange={(e) => set({ directory: e.target.value })} placeholder="0f1e2d3c-…" required /></label>
            )}
            {form.provider === "oidc" && (
              <label className="field"><span>{t("sso.issuer")}</span>
                <input dir="ltr" value={form.issuer ?? ""} onChange={(e) => set({ issuer: e.target.value })} placeholder="https://id.hospital.sa" required /></label>
            )}
            <label className="field"><span>{t("sso.clientId")}</span>
              <input dir="ltr" value={form.client_id} onChange={(e) => set({ client_id: e.target.value })} required /></label>
            <label className="field"><span>{t(c?.has_secret ? "sso.secretKeep" : "sso.secret")}</span>
              <input dir="ltr" type="password" autoComplete="off" value={form.client_secret ?? ""} onChange={(e) => set({ client_secret: e.target.value })} /></label>
          </div>
          <div className="field">
            <label htmlFor="sso-domains">{t("sso.domains")}</label>
            <input id="sso-domains" dir="ltr" value={form.domainsText} onChange={(e) => set({ domainsText: e.target.value })}
              placeholder="hospital.sa, hospital.com.sa" aria-describedby="sso-domains-hint" required />
            <small id="sso-domains-hint" className="muted">{t("sso.domainsHint")}</small>
          </div>
          <fieldset className="svc-picker">
            <legend>{t("sso.join")}</legend>
            <label className="svc-picker-mode"><input type="radio" name="sso-join" checked={form.join === "invited"} onChange={() => set({ join: "invited" })} />{t("sso.join.invited")}</label>
            <label className="svc-picker-mode"><input type="radio" name="sso-join" checked={form.join === "domain"} onChange={() => set({ join: "domain" })} />
              {t("sso.join.domainAs")}
              <select aria-label={t("users.role")} value={form.default_role} onChange={(e) => set({ default_role: e.target.value as "viewer" | "operator" })}
                disabled={form.join !== "domain"} style={{ width: "auto" }}>
                {(["viewer", "operator"] as const).map((r) => <option key={r} value={r}>{enumLabel(t, "role", r)}</option>)}
              </select></label>
          </fieldset>
          <label className="mfa-kept"><input type="checkbox" checked={form.enforce} onChange={(e) => set({ enforce: e.target.checked })} />{t("sso.enforce")}</label>
          <small className="muted">{t("sso.enforceNote")}</small>
          <label className="mfa-kept"><input type="checkbox" checked={form.active} onChange={(e) => set({ active: e.target.checked })} />{t("sso.active")}</label>
          <span className="row-actions">
            <button type="submit" className="btn btn-primary" disabled={busy || !form.client_id.trim() || !form.domainsText.trim() || (!c && !form.client_secret)}>
              {busy ? t("sso.checking") : t("users.save")}
            </button>
            <button type="button" className="btn btn-quiet" onClick={() => setEditing(false)}>{t("users.cancel")}</button>
            {c && <button type="button" className="btn btn-quiet sso-remove" onClick={() => void remove()}>{t("sso.remove")}</button>}
          </span>
        </form>
      )}
    </section>
  );
}

/** The owner's view of a hospital's own sign-in: what it is, and switching it off or stopping enforcing it. */
export function OwnerSsoCard({ hospital, onChanged }: { hospital: OwnerHospital; onChanged: () => void }) {
  const t = useT();
  const { token } = useAuth();
  const { setError, message } = useProblem();
  const c = hospital.sso;
  async function change(body: { active?: boolean; enforce?: boolean }) {
    if (!token) return;
    try {
      await ownerSso(token, hospital.id, body);
      onChanged();
    } catch (err) {
      setError(err);
    }
  }
  return (
    <section className="card adm-card" aria-labelledby="osso-h">
      <h2 id="osso-h" className="card-title"><Icon name="building" />{t("sso.title")}</h2>
      <ErrorBanner message={message} />
      {!c ? <p className="muted small">{t("sso.ownerNone")}</p> : (
        <>
          <p className={`sup-state${c.active ? " is-on" : ""}`}>
            <Icon name={c.active ? "check" : "lock"} size={16} />
            {t(c.active ? "sso.on" : "sso.off", { provider: t(`sso.provider.${c.provider}` as MsgKey) })}
            {c.active && c.enforce && <span className="phase phase-active">{t("sso.enforced")}</span>}
          </p>
          <p className="muted small"><Ltr>{c.domains.join(", ")}</Ltr></p>
          <span className="row-actions">
            {c.active && c.enforce && <button type="button" className="btn btn-sm btn-gold" onClick={() => void change({ enforce: false })}>{t("sso.stopEnforcing")}</button>}
            <button type="button" className="btn btn-sm btn-outline" onClick={() => void change({ active: !c.active })}>{t(c.active ? "sso.turnOff" : "sso.turnOn")}</button>
          </span>
        </>
      )}
    </section>
  );
}
