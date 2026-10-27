import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  addSite, changeSite, discardHistory, endSupportSession, invite, revokeInvitation, setNetworkMode, setSupportAccess,
  startTraining, uploadHistory,
  type AuditEvent, type HospitalModel, type HospitalSettings, type Invitation, type MadeInvitation, type NetworkMode, type Scope, type Site,
  type SupportSession, type TrainingRun,
} from "../../../shared/api/admin";
import { codeMessage, errorMessage, type Account, type AssignableService, type ServiceRoles } from "../../../shared/api/client";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { Dropzone } from "../Dropzone";
import { ServiceRolesEditor } from "./ServiceRoles";
import { setMfaPolicy } from "../../../shared/api/mfa";
import { enumLabel, useT, type MsgKey } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { useAuth } from "../../auth";

const ZONES = ["Asia/Riyadh", "Asia/Dubai", "Asia/Qatar", "Asia/Kuwait", "Asia/Bahrain", "Asia/Muscat", "Africa/Cairo"];
const ROLES: Account["role"][] = ["operator", "branch_admin", "admin"];  // staff work by their service roles

/** An error from a panel, in the page's language (the server's code when the interface knows it). */
export function useFailure() {
  const t = useT();
  const [error, setError] = useState<unknown>(null);
  const message = error == null ? null : codeMessage(error, t) ?? errorMessage(error, t);
  return { error, setError, message };
}

const ranges = (text: string) => text.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);

/** Name, city, time zone and address ranges of one branch (adding one, or changing one). */
function SiteForm({ initial, address, busy, onSave, onCancel }: {
  initial: Partial<Site>; address: string | null | undefined; busy: boolean;
  onSave: (v: { name: string; city: string; timezone: string; ip_ranges: string[] }) => void; onCancel?: () => void;
}) {
  const t = useT();
  const [name, setName] = useState(initial.name ?? "");
  const [city, setCity] = useState(initial.city ?? "");
  const [zone, setZone] = useState(initial.timezone ?? "Asia/Riyadh");
  const [text, setText] = useState((initial.ip_ranges ?? []).join("\n"));
  const prefix = `site-${initial.id ?? "new"}`;
  return (
    <form className="branch-form" onSubmit={(e) => { e.preventDefault(); onSave({ name: name.trim(), city: city.trim(), timezone: zone, ip_ranges: ranges(text) }); }}>
      <div className="nt-grid">
        <label className="field"><span>{t("adm.site.name")}</span><input dir="auto" value={name} onChange={(e) => setName(e.target.value)} required maxLength={120} /></label>
        <label className="field"><span>{t("adm.site.city")}</span><input dir="auto" value={city} onChange={(e) => setCity(e.target.value)} maxLength={120} /></label>
        <label className="field"><span>{t("adm.site.zone")}</span>
          <select value={zone} onChange={(e) => setZone(e.target.value)}>
            {[...new Set([zone, ...ZONES])].map((z) => <option key={z} value={z}>{z}</option>)}
          </select></label>
      </div>
      <div className="field">
        <label htmlFor={`${prefix}-ranges`}>{t("adm.site.ranges")}</label>
        <textarea id={`${prefix}-ranges`} dir="ltr" rows={3} value={text} onChange={(e) => setText(e.target.value)}
          placeholder="10.20.0.0/16" aria-describedby={`${prefix}-hint`} />
        <small id={`${prefix}-hint`} className="muted">{t("adm.site.rangesHint")}</small>
        {address && (
          <button type="button" className="btn btn-sm btn-quiet branch-mine" onClick={() => setText((x) => (x.trim() ? `${x.trim()}\n${address}` : address))}>
            <Icon name="plus" size={14} />{t("adm.site.addMine", { ip: address })}
          </button>
        )}
      </div>
      <span className="row-actions">
        <button type="submit" className="btn btn-sm btn-primary" disabled={busy || !name.trim()}>{t("users.save")}</button>
        {onCancel && <button type="button" className="btn btn-sm btn-quiet" onClick={onCancel}>{t("users.cancel")}</button>}
      </span>
    </form>
  );
}

/** The hospital's branches and their address ranges. */
export function SitesPanel({ scope, sites, address, onChanged, canAdd = true }: {
  scope: Scope; sites: Site[]; address?: string | null; onChanged: () => void;
  /** Add, open and close branches (the organization's admin); a branch admin edits their own only. */
  canAdd?: boolean;
}) {
  const t = useT();
  const { token } = useAuth();
  const { setError, message } = useFailure();
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const [busy, setBusy] = useState(false);
  async function save(id: number | "new", body: Parameters<typeof addSite>[2]) {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      if (id === "new") await addSite(token, scope, body);
      else await changeSite(token, scope, id, body);
      setEditing(null);
      onChanged();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function toggle(s: Site) {
    if (!token) return;
    setError(null);
    try {
      await changeSite(token, scope, s.id, { active: !s.active });
      onChanged();
    } catch (e) {
      setError(e);
    }
  }
  return (
    <section className="card adm-card" aria-labelledby="sites-h">
      <header className="adm-card-head">
        <h2 id="sites-h" className="card-title"><Icon name="building" />{t("adm.sites")}</h2>
        {editing !== "new" && canAdd && <button type="button" className="btn btn-sm btn-outline" onClick={() => setEditing("new")}><Icon name="plus" size={14} />{t("adm.site.add")}</button>}
      </header>
      <p className="muted small">{t("adm.sites.lede")}</p>
      <ErrorBanner message={message} />
      {editing === "new" && <SiteForm initial={{}} address={address} busy={busy} onSave={(v) => void save("new", v)} onCancel={() => setEditing(null)} />}
      {sites.length === 0 && editing !== "new" ? <p className="muted">{t("adm.sites.none")}</p> : (
        <ul className="branch-list">
          {sites.map((s) => (
            <li key={s.id} className={`branch-row${s.active ? "" : " is-off"}`}>
              {editing === s.id ? (
                <SiteForm initial={s} address={address} busy={busy} onSave={(v) => void save(s.id, v)} onCancel={() => setEditing(null)} />
              ) : (
                <>
                  <div className="branch-main">
                    <strong><bdi>{s.name}</bdi></strong>
                    <span className="muted small">{[s.city, s.timezone].filter(Boolean).join(" · ")}{!s.active && ` · ${t("adm.site.off")}`}</span>
                    <span className="branch-ranges">
                      {s.ip_ranges.length ? s.ip_ranges.map((r) => <code key={r} dir="ltr">{r}</code>) : <span className="muted small">{t("adm.site.noRanges")}</span>}
                    </span>
                  </div>
                  <span className="row-actions" style={{ marginTop: 0 }}>
                    <button type="button" className="btn btn-sm" onClick={() => setEditing(s.id)}>{t("owner.edit")}</button>
                    {canAdd && <button type="button" className="btn btn-sm btn-quiet" onClick={() => void toggle(s)}>{t(s.active ? "adm.site.deactivate" : "adm.site.activate")}</button>}
                  </span>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Who must sign in in two steps: administrators always; the hospital may ask it of everyone. */
export function MfaPolicyCard({ mfa, onChanged }: { mfa: HospitalSettings["mfa"]; onChanged: () => void }) {
  const t = useT();
  const { token, me } = useAuth();
  const { setError, message } = useFailure();
  const [busy, setBusy] = useState(false);
  async function save(policy: "admins" | "all") {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      await setMfaPolicy(token, policy);
      onChanged();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card adm-card" aria-labelledby="mfa-pol-h">
      <h2 id="mfa-pol-h" className="card-title"><Icon name="shield" />{t("mfa.policy.title")}</h2>
      <p className="muted small">{t("mfa.policy.lede")}</p>
      {mfa.people != null && (
        <p className={`sup-state${mfa.missing ? "" : " is-on"}`}>
          <Icon name={mfa.missing ? "alert" : "check"} size={16} />
          {t("mfa.policy.count", { n: mfa.enabled ?? 0, total: mfa.people })}
          {mfa.missing ? ` · ${t("mfa.policy.missing", { n: mfa.missing })}` : ""}
        </p>
      )}
      <ErrorBanner message={message} />
      <div className="net-modes" role="radiogroup" aria-labelledby="mfa-pol-h">
        {(["admins", "all"] as const).map((p) => (
          <label key={p} className={`net-mode${mfa.policy === p ? " is-on is-current" : ""}`}>
            <input type="radio" name="mfa-policy" checked={mfa.policy === p} disabled={busy || !!me?.support}
              onChange={() => void save(p)} />
            <span className="net-mode-name">{t(`mfa.policy.${p}` as MsgKey)}</span>
            <span className="muted small">{t(`mfa.policy.${p}.lede` as MsgKey)}</span>
          </label>
        ))}
      </div>
    </section>
  );
}

const MODES: NetworkMode[] = ["off", "monitor", "enforce"];

/** Off, monitor (note what would be refused) or enforce: for the hospital's admin (with the lock-out check) or the owner. */
export function NetworkCard({ scope, mode, address, owner = false, hasRanges, onChanged }: {
  scope: Scope; mode: NetworkMode; address?: string | null; owner?: boolean; hasRanges: boolean; onChanged: () => void;
}) {
  const t = useT();
  const { token } = useAuth();
  const { setError, message } = useFailure();
  const [picked, setPicked] = useState<NetworkMode>(mode);
  const [busy, setBusy] = useState(false);
  useEffect(() => setPicked(mode), [mode]);
  async function save(next: NetworkMode) {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      await setNetworkMode(token, scope, next);
      onChanged();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card adm-card" aria-labelledby="net-h">
      <h2 id="net-h" className="card-title"><Icon name="lock" />{t("adm.net")}</h2>
      <p className="muted small">{t(owner ? "adm.net.ownerLede" : "adm.net.lede")}</p>
      {address && !owner && <p className="small">{t("adm.net.yours")} <Ltr>{address}</Ltr></p>}
      <ErrorBanner message={message} />
      <div className="net-modes" role="radiogroup" aria-labelledby="net-h">
        {MODES.map((m) => (
          <label key={m} className={`net-mode${picked === m ? " is-on" : ""}${m === mode ? " is-current" : ""}`}>
            <input type="radio" name={`net-${scope.kind}`} checked={picked === m} onChange={() => setPicked(m)} />
            <span className="net-mode-name">{t(`adm.net.${m}` as MsgKey)}{m === mode && <small className="muted"> · {t("adm.net.now")}</small>}</span>
            <span className="muted small">{t(`adm.net.${m}.lede` as MsgKey)}</span>
          </label>
        ))}
      </div>
      {picked === "enforce" && !hasRanges && <p className="bk-error">{t("adm.net.noRanges")}</p>}
      <span className="row-actions">
        <button type="button" className={`btn btn-sm ${owner && picked === "off" && mode !== "off" ? "btn-gold" : "btn-primary"}`}
          disabled={busy || picked === mode} onClick={() => void save(picked)}>
          {owner && picked === "off" && mode !== "off" ? t("adm.net.breakGlass") : t("users.save")}
        </button>
      </span>
    </section>
  );
}

/** The hospital's admin allows (or stops) Teriaq's support sessions, and sees and ends them. */
export function SupportAccessCard({ allowed, until, sessions, onChanged }: {
  allowed: boolean; until: string | null; sessions: SupportSession[]; onChanged: () => void;
}) {
  const t = useT();
  const fmt = useFmt();
  const { token } = useAuth();
  const { setError, message } = useFailure();
  const [date, setDate] = useState(until ?? "");
  async function save(next: boolean) {
    if (!token) return;
    setError(null);
    try {
      await setSupportAccess(token, next, next && date ? date : null);
      onChanged();
    } catch (e) {
      setError(e);
    }
  }
  async function end(id: number) {
    if (!token) return;
    try {
      await endSupportSession(token, { kind: "admin" }, id);
      onChanged();
    } catch (e) {
      setError(e);
    }
  }
  return (
    <section className="card adm-card" aria-labelledby="sup-h">
      <h2 id="sup-h" className="card-title"><Icon name="shield" />{t("adm.support")}</h2>
      <p className="muted small">{t("adm.support.lede")}</p>
      <ErrorBanner message={message} />
      <p className={`sup-state${allowed ? " is-on" : ""}`}>
        <Icon name={allowed ? "check" : "lock"} size={16} />
        {allowed ? (until ? t("adm.support.onUntil", { date: fmt.date(until) }) : t("adm.support.on")) : t("adm.support.off")}
      </p>
      <div className="row-actions sup-actions">
        {!allowed && (
          <label className="field sup-until"><span>{t("adm.support.until")}</span>
            <input type="date" value={date} onChange={(e) => setDate(e.target.value)} /></label>
        )}
        <button type="button" className={`btn btn-sm ${allowed ? "btn-outline" : "btn-primary"}`} onClick={() => void save(!allowed)}>
          {t(allowed ? "adm.support.stop" : "adm.support.allow")}
        </button>
      </div>
      {sessions.length > 0 && <SessionsTable sessions={sessions} onEnd={(id) => void end(id)} />}
    </section>
  );
}

export function SessionsTable({ sessions, onEnd }: { sessions: SupportSession[]; onEnd?: (id: number) => void }) {
  const t = useT();
  const fmt = useFmt();
  return (
    <div className="table-wrap">
      <table className="adm-table">
        <thead><tr><th>{t("adm.support.col.when")}</th><th>{t("adm.support.col.who")}</th><th>{t("adm.support.col.why")}</th><th>{t("users.col.status")}</th><th><span className="sr-only">{t("users.col.actions")}</span></th></tr></thead>
        <tbody>
          {sessions.map((s) => (
            <tr key={s.id}>
              <td>{fmt.dateTime(s.started_at)}</td>
              <td><bdi dir="ltr">{s.opened_by}</bdi></td>
              <td><bdi>{s.reason}</bdi></td>
              <td>{s.active ? <span className="phase phase-active">{t("adm.support.live", { time: fmt.dateTime(s.ends_at) })}</span>
                : <span className="muted small">{t("adm.support.ended")}</span>}</td>
              <td>{s.active && onEnd && <button type="button" className="btn btn-sm btn-quiet" onClick={() => onEnd(s.id)}>{t("adm.support.end")}</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The link a person opens to join (the server's, or this platform's address + the token). */
export function invitationLink(made: MadeInvitation): string {
  if (made.link) return made.link;
  const root = `${window.location.origin}${import.meta.env.BASE_URL ?? "/"}`;
  return new URL(`invite/${made.token}`, root.endsWith("/") ? root : `${root}/`).toString();
}

export function ShowLink({ made, onClose }: { made: MadeInvitation; onClose: () => void }) {
  const t = useT();
  const link = invitationLink(made);
  const [copied, setCopied] = useState(false);
  return (
    <div className="inv-made" role="status">
      <p><Icon name="check" size={16} />{t(made.mailed ? "adm.inv.mailed" : "adm.inv.copy", { email: made.invitation.email })}</p>
      <div className="inv-link">
        <input readOnly dir="ltr" value={link} aria-label={t("adm.inv.link")} onFocus={(e) => e.target.select()} />
        <button type="button" className="btn btn-sm btn-primary" onClick={() => {
          void navigator.clipboard?.writeText(link).then(() => setCopied(true)).catch(() => undefined);
        }}>{t(copied ? "adm.inv.copied" : "adm.inv.copyBtn")}</button>
      </div>
      <small className="muted">{t("adm.inv.once")}</small>
      <button type="button" className="btn btn-sm btn-quiet" onClick={onClose}>{t("owner.model.hide")}</button>
    </div>
  );
}

/** Invite a person (role, services, branches) and see the invitations; the owner invites a hospital's admins only. */
export function InvitationsPanel({ scope, invitations, services = [], sites = [], adminOnly = false, onChanged }: {
  scope: Scope; invitations: Invitation[]; services?: AssignableService[]; sites?: Site[]; adminOnly?: boolean; onChanged: () => void;
}) {
  const t = useT();
  const fmt = useFmt();
  const { token, me } = useAuth();
  const { setError, message } = useFailure();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState<Account["role"]>(adminOnly ? "admin" : "operator");
  const [picked, setPicked] = useState<ServiceRoles>({});
  const [branches, setBranches] = useState<number[] | null>(null);
  const branchAdmin = me?.role === "branch_admin";  // invites staff to their own branches only
  const roles: Account["role"][] = branchAdmin ? ["operator"] : ROLES;
  const staff = role === "operator" || role === "viewer";
  const needBranches = branchAdmin || role === "branch_admin";
  const [made, setMade] = useState<MadeInvitation | null>(null);
  const [busy, setBusy] = useState(false);
  const active = sites.filter((s) => s.active);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      const out = await invite(token, scope, {
        email: email.trim(), display_name: name.trim(), role, sites: branches,
        service_roles: staff && !adminOnly ? picked : undefined,
      });
      setMade(out);
      setEmail("");
      setName("");
      onChanged();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  async function revoke(id: number) {
    if (!token) return;
    try {
      await revokeInvitation(token, scope, id);
      onChanged();
    } catch (err) {
      setError(err);
    }
  }
  // the owner invites a hospital's admins only; the hospital's own staff invitations stay the hospital's business
  const waiting = invitations.filter((i) => (i.state === "pending" || i.state === "expired") && (!adminOnly || i.role === "admin"));
  return (
    <section className="card adm-card" aria-labelledby="inv-h">
      <h2 id="inv-h" className="card-title"><Icon name="letter" />{t(adminOnly ? "adm.inv.adminTitle" : "adm.inv.title")}</h2>
      <p className="muted small">{t("adm.inv.lede")}</p>
      <ErrorBanner message={message} />
      {made && <ShowLink made={made} onClose={() => setMade(null)} />}
      <form className="auth-form inv-form" onSubmit={(e) => void submit(e)}>
        <div className="nt-grid">
          <label className="field"><span>{t("adm.inv.email")}</span>
            <input dir="ltr" type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
          <label className="field"><span>{t("users.displayName")}</span>
            <input dir="auto" value={name} onChange={(e) => setName(e.target.value)} maxLength={100} /></label>
          {!adminOnly && (
            <label className="field"><span>{t("users.role")}</span>
              <select value={role} onChange={(e) => setRole(e.target.value as Account["role"])}>
                {roles.map((r) => <option key={r} value={r}>{enumLabel(t, "role", r)}</option>)}
              </select></label>
          )}
        </div>
        {!adminOnly && staff && services.length > 0 && (
          <ServiceRolesEditor services={services} value={picked} onChange={setPicked} idPrefix="inv-role" />
        )}
        {(active.length > 1 || (needBranches && active.length > 0)) && (
          <BranchPicker sites={active} value={branches} onChange={setBranches} name="inv-sites" required={needBranches} />
        )}
        <button type="submit" className="btn btn-primary"
          disabled={busy || !email.trim() || (branches !== null && !branches.length) || (needBranches && !branches?.length)}>
          <Icon name="letter" size={16} />{t("adm.inv.send")}
        </button>
      </form>
      {waiting.length > 0 && (
        <div className="table-wrap">
          <table className="adm-table">
            <thead><tr><th>{t("adm.inv.email")}</th><th>{t("users.role")}</th><th>{t("users.col.status")}</th><th>{t("adm.inv.expires")}</th><th><span className="sr-only">{t("users.col.actions")}</span></th></tr></thead>
            <tbody>
              {waiting.map((i) => (
                <tr key={i.id}>
                  <td dir="ltr">{i.email}</td>
                  <td>{enumLabel(t, "role", i.role)}</td>
                  <td><span className={`phase ${i.state === "pending" ? "phase-scheduled" : "phase-expired"}`}>{t(`adm.inv.state.${i.state}` as MsgKey)}</span></td>
                  <td>{fmt.date(i.expires_at)}</td>
                  <td>{i.state === "pending" && <button type="button" className="btn btn-sm btn-quiet" onClick={() => void revoke(i.id)}>{t("adm.inv.revoke")}</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/** All branches, or some: where a person works (their network ranges apply). */
export function BranchPicker({ sites, value, onChange, name, required = false }: {
  sites: Site[]; value: number[] | null; onChange: (v: number[] | null) => void; name: string;
  /** Branches must be named (a branch admin's people, or a branch admin): no "all branches" choice. */
  required?: boolean;
}) {
  const t = useT();
  const list = value ?? (required ? [] : null);
  return (
    <fieldset className="svc-picker">
      <legend>{t("adm.branches")}</legend>
      {!required && <label className="svc-picker-mode"><input type="radio" name={name} checked={value === null} onChange={() => onChange(null)} />{t("adm.branches.all")}</label>}
      {!required && <label className="svc-picker-mode"><input type="radio" name={name} checked={value !== null} onChange={() => onChange(value ?? [])} />{t("adm.branches.some")}</label>}
      {list !== null && (
        <div className="svc-picker-list">
          {sites.map((s) => (
            <label key={s.id} className="svc-picker-item">
              <input type="checkbox" checked={list.includes(s.id)} onChange={(e) => onChange(e.target.checked ? [...list, s.id] : list.filter((x) => x !== s.id))} />
              <span dir="auto">{s.name}</span>
            </label>
          ))}
        </div>
      )}
    </fieldset>
  );
}

const KNOWN_ACTIONS = new Set([
  "signed_in_app", "signed_in_admin", "signed_in_demo", "account_created", "account_changed", "invitation_created",
  "invitation_accepted", "invitation_revoked", "site_created", "site_changed", "network_mode", "network_would_block",
  "support_access", "support_opened", "support_ended", "support_change", "api_key_created", "api_key_revoked",
  "tenant_created", "subscription_set", "subscription_removed", "model_promote", "model_rollback", "history_uploaded",
  "history_discarded", "training_started", "training_done", "training_failed", "mfa_enabled", "mfa_disabled",
  "mfa_reset", "mfa_policy", "mfa_recovery_used", "mfa_codes_renewed", "sso_set", "sso_removed", "sso_refused", "pricing_set",
  "tenant_changed", "subscription_sites", "four_eyes",
]);

/** Who did what and when (newest first), with more on request. */
export function AuditList({ load, showTenant = false }: {
  load: (before?: number) => Promise<{ events: AuditEvent[] }>; showTenant?: boolean;
}) {
  const t = useT();
  const fmt = useFmt();
  const { setError, message } = useFailure();
  const [events, setEvents] = useState<AuditEvent[] | null>(null);
  const [more, setMore] = useState(true);
  const first = useCallback(() => {
    load().then((r) => { setEvents(r.events); setMore(r.events.length === 50); }).catch(setError);
  }, [load, setError]);
  useEffect(first, [first]);
  const next = () => {
    const last = events?.[events.length - 1];
    if (!last) return;
    load(last.id).then((r) => { setEvents([...(events ?? []), ...r.events]); setMore(r.events.length === 50); }).catch(setError);
  };
  const who = (u: string) => (u.startsWith("teriaq:") ? t("adm.audit.teriaq", { name: u.slice(7) })
    : u.startsWith("support:") ? t("adm.audit.support") : u.startsWith("invitation:") ? t("adm.audit.invitation") : u);
  return (
    <div className="audit">
      <ErrorBanner message={message} />
      {events === null ? <Spinner label={t("common.loading")} /> : events.length === 0 ? <p className="muted">{t("adm.audit.none")}</p> : (
        <div className="table-wrap">
          <table className="adm-table" data-testid="audit">
            <thead><tr><th>{t("adm.audit.when")}</th>{showTenant && <th>{t("adm.audit.hospital")}</th>}<th>{t("adm.audit.who")}</th><th>{t("adm.audit.what")}</th><th>{t("adm.audit.where")}</th></tr></thead>
            <tbody>
              {events.map((e) => (
                <tr key={e.id}>
                  <td>{fmt.dateTime(e.at)}</td>
                  {showTenant && <td><bdi dir="ltr">{e.tenant_id}</bdi></td>}
                  <td><bdi>{who(e.user)}</bdi></td>
                  <td>
                    {KNOWN_ACTIONS.has(e.action) ? t(`adm.audit.a.${e.action}` as MsgKey) : <code dir="ltr">{e.action}</code>}
                    {e.detail && typeof e.detail.reason === "string" && <span className="muted small"> · <bdi>{e.detail.reason}</bdi></span>}
                    {e.detail && typeof e.detail.mode === "string" && <span className="muted small"> · {t(`adm.net.${e.detail.mode}` as MsgKey)}</span>}
                    {e.detail && typeof e.detail.policy === "string" && <span className="muted small"> · {t(`mfa.policy.${e.detail.policy}` as MsgKey)}</span>}
                    {e.detail && typeof e.detail.mfa === "string" && <span className="muted small"> · {t(e.detail.mfa === "recovery" ? "mfa.audit.recovery" : e.detail.mfa === "sso" ? "mfa.audit.sso" : "mfa.audit.otp")}</span>}
                    {e.action === "support_change" && <span className="muted small"> · <code dir="ltr">{String(e.detail?.method ?? "")} {e.object_id}</code></span>}
                  </td>
                  <td>{e.ip ? <Ltr>{e.ip}</Ltr> : <span className="muted">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {events && more && <button type="button" className="btn btn-sm btn-quiet" onClick={next}>{t("adm.audit.more")}</button>}
    </div>
  );
}

const pct = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 1000) / 10}%`);

/** The hospital's own model: which model serves it, the last comparison, the history uploads and (owner) training. */
export function HistoryPanel({ scope, model, owner = false, onChanged }: {
  scope: Scope; model: HospitalModel; owner?: boolean; onChanged: () => void;
}) {
  const t = useT();
  const fmt = useFmt();
  const { token, me } = useAuth();
  const { setError, message } = useFailure();
  // the history is the hospital's data: a Teriaq support session sees the runs but neither uploads nor deletes
  const handles = !me?.support;
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const training = model.runs.some((r) => r.status === "training");
  useEffect(() => {
    if (!training) return undefined;
    const timer = window.setInterval(onChanged, 10000); // the training reports itself done; look again meanwhile
    return () => window.clearInterval(timer);
  }, [training, onChanged]);
  async function act(work: () => Promise<unknown>) {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      await work();
      onChanged();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  const r = model.report;
  return (
    <section className="card adm-card" aria-labelledby="hist-h">
      <h2 id="hist-h" className="card-title"><Icon name="model" />{t(owner ? "owner.model.title" : "adm.model")}</h2>
      <p className="model-line-main">
        <strong>{t(model.own ? "owner.model.own" : "owner.model.general")}</strong>
        {model.own && model.version && <span className="muted small"><Ltr>{model.version}</Ltr></span>}
      </p>
      {r && (
        <div className="model-detail">
          <p className="small">
            <span className={`phase ${r.passed ? "phase-active" : "phase-grace"}`}>{t(r.passed ? "owner.model.ready" : "owner.model.notBetter")}</span>{" "}
            {r.held_out_lines != null && t("owner.model.compared", { n: fmt.num(r.held_out_lines) })}
          </p>
          <table className="model-table">
            <thead><tr><th /><th>{t("owner.model.candidate")}</th><th>{t("owner.model.generalCol")}</th></tr></thead>
            <tbody>
              <tr><th scope="row">PR-AUC</th><td>{pct(r.candidate_metrics.pr_auc)}</td><td>{pct(r.general_metrics.pr_auc)}</td></tr>
              <tr><th scope="row">ROC-AUC</th><td>{pct(r.candidate_metrics.roc_auc)}</td><td>{pct(r.general_metrics.roc_auc)}</td></tr>
              <tr><th scope="row">{t("owner.model.ece")}</th><td>{pct(r.candidate_metrics.ece)}</td><td>{pct(r.general_metrics.ece)}</td></tr>
            </tbody>
          </table>
          {!r.passed && r.reasons.length > 0 && <ul className="model-why">{r.reasons.map((x) => <li key={x} dir="ltr">{x}</li>)}</ul>}
        </div>
      )}
      <ErrorBanner message={message} />
      {handles && <div className="hist-upload">
        <h3>{t("adm.hist.upload")}</h3>
        <p className="muted small">{t("adm.hist.lede")}</p>
        <Dropzone onFile={(f) => setFile(f ?? null)} disabled={busy} title={t("adm.hist.drop")} />
        {file && (
          <div className="row-actions">
            <span className="pill"><Icon name="folder" size={14} /><bdi dir="ltr">{file.name}</bdi></span>
            <button type="button" className="btn btn-sm btn-primary" disabled={busy}
              onClick={() => void act(() => uploadHistory(token!, scope, file).then(() => setFile(null)))}>
              <Icon name="upload" size={14} />{t("adm.hist.send")}
            </button>
          </div>
        )}
      </div>}
      {model.runs.length > 0 && (
        <div className="table-wrap">
          <table className="adm-table" data-testid="runs">
            <thead><tr><th>{t("adm.hist.col.file")}</th><th>{t("adm.hist.col.rows")}</th><th>{t("users.col.status")}</th><th>{t("adm.audit.when")}</th><th><span className="sr-only">{t("users.col.actions")}</span></th></tr></thead>
            <tbody>
              {model.runs.map((run: TrainingRun) => (
                <tr key={run.id}>
                  <td><bdi dir="ltr">{run.filename}</bdi></td>
                  <td>{fmt.num(run.rows)}</td>
                  <td><span className={`phase phase-${run.status === "done" ? "active" : run.status === "failed" ? "expired" : run.status === "training" ? "trial" : "scheduled"}`}>
                    {t(`adm.hist.state.${run.status}` as MsgKey)}</span>
                    {run.error && <small className="muted"> · {run.error}</small>}</td>
                  <td>{fmt.dateTime(run.finished_at ?? run.started_at ?? run.created_at)}</td>
                  <td>
                    {run.status === "uploaded" && handles && (
                      <span className="row-actions" style={{ marginTop: 0 }}>
                        {owner && scope.kind === "owner" && (
                          <button type="button" className="btn btn-sm btn-primary" disabled={busy || training}
                            onClick={() => void act(() => startTraining(token!, scope.tenant, run.id))}>{t("adm.hist.train")}</button>
                        )}
                        <button type="button" className="btn btn-sm btn-quiet" disabled={busy}
                          onClick={() => void act(() => discardHistory(token!, scope, run.id))}>{t("adm.hist.discard")}</button>
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!owner && model.runs.some((x) => x.status === "uploaded") && <p className="muted small">{t("adm.hist.waiting")}</p>}
    </section>
  );
}
