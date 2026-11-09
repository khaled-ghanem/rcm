import { workspaceError } from "../../components/workspace/text";
import { useCallback, useEffect, useState } from "react";
import { listInvitations, listSites, type Invitation, type Site } from "../../../shared/api/admin";
import { resetMfa } from "../../../shared/api/mfa";
import {
  codeMessage, errorMessage, listAccounts, updateAccount, type Account, type AssignableService, type ServiceRoles,
} from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { BranchPicker, InvitationsPanel } from "../../components/admin/AdminPanels";
import { ApiKeysPanel } from "../../components/admin/ApiKeysPanel";
import { ServiceRoleChips, ServiceRolesEditor } from "../../components/admin/ServiceRoles";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { enumLabel, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";

// staff work in the services by their service roles; a branch admin also manages their branches' staff
const ROLES: Account["role"][] = ["operator", "branch_admin", "admin"];

function BranchChips({ value, sites }: { value: number[] | null | undefined; sites: Site[] }) {
  const t = useT();
  if (!value) return <span className="muted small">{t("adm.branches.allShort")}</span>;
  const names = value.map((id) => sites.find((s) => s.id === id)?.name).filter(Boolean) as string[];
  return <span className="svc-chips">{names.map((n) => <span key={n} className="svc-chip" dir="auto">{n}</span>)}</span>;
}

function AccountRow({ a, self, services, sites, onChanged, onError }: {
  a: Account; self: boolean; services: AssignableService[]; sites: Site[]; onChanged: () => void; onError: (e: unknown) => void;
}) {
  const t = useT();
  const fmt = useFmt();
  const { token, me } = useAuth();
  const [setting, setSetting] = useState(false);
  const [password, setPassword] = useState("");
  const [choosing, setChoosing] = useState(false);
  const [picked, setPicked] = useState<ServiceRoles>(a.service_roles ?? {});
  const branchAdmin = me?.role === "branch_admin";
  const roles = branchAdmin ? (["viewer", "operator"] as Account["role"][]) : ROLES;
  // a branch admin manages staff only: their own row (and any manager's) is shown, not changed (the API refuses it)
  const locked = branchAdmin && !roles.includes(a.role);
  const [placing, setPlacing] = useState(false);
  const [branches, setBranches] = useState<number[] | null>(a.sites ?? null);

  /** Save a change; true when it went through (an editor stays open on a refusal such as no seats left). */
  async function change(body: Parameters<typeof updateAccount>[2]): Promise<boolean> {
    if (!token) return false;
    try {
      await updateAccount(token, a.id, body);
      onChanged();
      return true;
    } catch (e) {
      onError(e);
      return false;
    }
  }

  return (
    <tr className={a.active ? undefined : "is-off"}>
      <td>
        <span className="user-cell">
          <span className="user-initial" aria-hidden="true">{(a.display_name || a.username).slice(0, 1)}</span>
          <span><span dir="auto">{a.display_name}</span>{self && <span className="muted"> {t("users.you")}</span>}<small dir="ltr">#{a.id} · {a.username}{a.email ? ` · ${a.email}` : ""}</small></span>
        </span>
      </td>
      <td>
        {locked ? enumLabel(t, "role", a.role) : (
          <select aria-label={t("users.roleOf", { name: a.username })} value={a.role} style={{ width: "auto" }}
            onChange={(e) => void change({ role: e.target.value as Account["role"] })}>
            {[...new Set([a.role, ...roles])].map((r) => <option key={r} value={r}>{enumLabel(t, "role", r)}</option>)}
          </select>
        )}
      </td>
      <td className="svc-cell">
        {a.role === "admin" ? <span className="muted small">{t("roles.allTop")}</span> : choosing ? (
          <form onSubmit={(e) => { e.preventDefault(); void change({ service_roles: picked }).then((ok) => ok && setChoosing(false)); }}>
            <ServiceRolesEditor services={services} value={picked} onChange={setPicked} idPrefix={`u${a.id}`} />
            <span className="row-actions">
              <button type="submit" className="btn btn-sm btn-primary">{t("users.save")}</button>
              <button type="button" className="btn btn-sm btn-quiet" onClick={() => { setPicked(a.service_roles ?? {}); setChoosing(false); }}>{t("users.cancel")}</button>
            </span>
          </form>
        ) : (
          <span className="svc-cell-view">
            <ServiceRoleChips value={a.service_roles} legacy={a.services} />
            {!self && (
              <button type="button" className="btn btn-sm btn-quiet" onClick={() => setChoosing(true)}
                aria-label={t("users.services.changeFor", { name: a.username })}>{t("users.services.change")}</button>
            )}
          </span>
        )}
      </td>
      {sites.length > 0 && (
        <td className="svc-cell">
          {placing ? (
            <form onSubmit={(e) => {
              e.preventDefault();
              void change(branches === null ? { all_sites: true } : { sites: branches }).then((ok) => ok && setPlacing(false));
            }}>
              <BranchPicker sites={sites.filter((s) => s.active)} value={branches} onChange={setBranches} name={`b${a.id}`}
                required={branchAdmin || a.role === "branch_admin"} />
              <span className="row-actions">
                <button type="submit" className="btn btn-sm btn-primary" disabled={branches !== null && !branches.length}>{t("users.save")}</button>
                <button type="button" className="btn btn-sm btn-quiet" onClick={() => { setBranches(a.sites ?? null); setPlacing(false); }}>{t("users.cancel")}</button>
              </span>
            </form>
          ) : (
            <span className="svc-cell-view">
              <BranchChips value={a.sites} sites={sites} />
              {!self && (
                <button type="button" className="btn btn-sm btn-quiet" onClick={() => setPlacing(true)}
                  aria-label={t("adm.branches.changeFor", { name: a.username })}>{t("users.services.change")}</button>
              )}
            </span>
          )}
        </td>
      )}
      <td>
        <span className={`status-chip ${a.active ? "pkg-sent" : ""}`}>{t(a.active ? "users.active" : "users.inactive")}</span>
        {a.mfa && <span className="mfa-chip" title={t("mfa.title")}><Icon name="shield" size={12} />{t("mfa.chip")}</span>}
      </td>
      <td>{a.last_login_at ? fmt.dateTime(a.last_login_at) : <span className="muted">{t("users.never")}</span>}</td>
      <td>
        {locked ? null : setting ? (
          <form className="row-actions" style={{ marginTop: 0 }} onSubmit={(e) => { e.preventDefault(); void change({ password }).then(() => { setSetting(false); setPassword(""); }); }}>
            <input aria-label={t("users.newPassword")} dir="ltr" type="text" value={password} onChange={(e) => setPassword(e.target.value)} minLength={10} style={{ width: "12rem" }} />
            <button type="submit" className="btn btn-sm btn-primary" disabled={password.length < 10}>{t("users.save")}</button>
            <button type="button" className="btn btn-sm btn-quiet" onClick={() => setSetting(false)}>{t("users.cancel")}</button>
          </form>
        ) : (
          <span className="row-actions" style={{ marginTop: 0 }}>
            <button type="button" className="btn btn-sm" onClick={() => setSetting(true)}>{t("users.resetPassword")}</button>
            {!self && (
              <button type="button" className="btn btn-sm btn-quiet" onClick={() => void change({ active: !a.active })}>
                {t(a.active ? "users.suspend" : "users.restore")}
              </button>
            )}
            {!self && a.mfa && !me?.support && (
              <button type="button" className="btn btn-sm btn-quiet" onClick={() => {
                if (!token || !window.confirm(t("mfa.reset.confirm", { name: a.display_name || a.username }))) return;
                resetMfa(token, { kind: "admin" }, a.id).then(onChanged).catch(onError);
              }}>{t("mfa.reset")}</button>
            )}
          </span>
        )}
      </td>
    </tr>
  );
}

/** Who may use Teriaq at this hospital, with what role; and the keys hospital systems call it with. */
export function AdminUsersPage() {
  const t = useT();
  const { token, me } = useAuth();
  const [accounts, setAccounts] = useState<Account[] | null>(null);
  const [services, setServices] = useState<AssignableService[]>([]);
  const [sites, setSites] = useState<Site[]>([]);
  const [invitations, setInvitations] = useState<Invitation[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!token) return;
    listAccounts(token).then((r) => { setAccounts(r.users); setServices(r.services ?? []); }).catch(setError);
    listSites(token).then((r) => setSites(r.sites)).catch(setError);
    listInvitations(token).then((r) => setInvitations(r.invitations)).catch(setError);
  }, [token]);
  useEffect(load, [load]);

  const message = error == null ? null : workspaceError(error, t.lang === "ar") ?? codeMessage(error, t) ?? errorMessage(error, t);
  return (
    <section aria-labelledby="users-h">
      <h1 id="users-h">{t("users.title")}</h1>
      <p className="lede">{t("users.lede")}</p>
      <ErrorBanner message={message} />
      {note && <div className="banner banner-info" role="status">{note}</div>}
      <div className="users-layout">
        <div>
          {accounts === null ? <Spinner label={t("common.loading")} /> : (
            <div className="table-wrap">
              <table data-testid="accounts">
                <thead><tr><th>{t("users.col.user")}</th><th>{t("users.role")}</th><th>{t("roles.title")}</th>{sites.length > 0 && <th>{t("adm.branches")}</th>}<th>{t("users.col.status")}</th><th>{t("users.col.last")}</th><th><span className="sr-only">{t("users.col.actions")}</span></th></tr></thead>
                <tbody>
                  {accounts.map((a) => (
                    <AccountRow key={a.id} a={a} self={a.username === me?.user} services={services} sites={sites} onChanged={() => { setError(null); setNote(t("users.saved")); load(); }}
                      onError={(e) => { setNote(null); setError(e); }} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
        <InvitationsPanel scope={{ kind: "admin" }} invitations={invitations} services={services} sites={sites} onChanged={load} />
      </div>
      {me?.role === "admin" && (!me.products || me.products.some((s) => ["prior_auth", "claims", "documentation"].includes(s))) && <div style={{ marginTop: "var(--s-7)" }}><ApiKeysPanel /></div>}
    </section>
  );
}
