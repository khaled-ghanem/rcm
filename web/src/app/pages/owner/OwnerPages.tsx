import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link, NavLink, useLocation, useParams, useSearchParams } from "react-router-dom";
import {
  endSupportSession, getOwnerHospital, getOwnerModel, listAudit, openSupportSession,
  type HospitalModel, type OwnerHospital,
} from "../../../shared/api/admin";
import { changeTenantModel } from "../../../shared/api/client";
import { resetMfa } from "../../../shared/api/mfa";
import { Logo } from "../../../shared/brand/Logo";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { LanguageToggle } from "../../../shared/components/LanguageToggle";
import { useT, useTitle, type MsgKey } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { useAuth } from "../../auth";
import {
  AuditList, HistoryPanel, InvitationsPanel, NetworkCard, SessionsTable, SitesPanel, useFailure,
} from "../../components/admin/AdminPanels";
import { ORG_KINDS, SubscriptionPanel } from "../admin/OwnerTenantsPage";
import { changeOrganization } from "../../../shared/api/plan";
import type { OrgKind } from "../../../shared/api/client";
import { OwnerSsoCard } from "../../components/sso/Sso";

/**
 * Teriaq's owner console (docs/admin.md): the platform's control plane, apart from any hospital's admin console. Only
 * an admin of the platform tenant who came through the admin sign-in sees it.
 */
export function OwnerLayout({ children }: { children: ReactNode }) {
  const t = useT();
  const { me, signOut } = useAuth();
  useTitle(t("owner.console"));
  const { pathname } = useLocation();
  const tab = ({ isActive }: { isActive: boolean }) => `svc-tab${isActive ? " is-active" : ""}`;
  // a hospital's own page belongs to the hospitals tab
  const hospitals = () => tab({ isActive: pathname === "/owner" || pathname.startsWith("/owner/hospitals/") });
  return (
    <div className="app-shell console-shell">
      <header className="site-header admin-bar owner-bar">
        <div className="site-header-row">
          <Logo to="/owner" tone="light" />
          <span className="admin-tag owner-tag"><Icon name="key" size={14} /><span className="hide-xs">{t("owner.console")}</span></span>
          <div className="header-actions">
            <Link to="/admin" className="btn btn-outline btn-sm" title={t("owner.teamHint")}>
              <Icon name="users" size={16} /><span className="hide-xs">{t("owner.team")}</span>
            </Link>
            <LanguageToggle />
            <Link to="/owner/account" className="nav-link hide-sm" title={t("account.title")}><Icon name="user" size={16} /><bdi>{me?.name || me?.user}</bdi></Link>
            <button type="button" className="nav-link" onClick={signOut} aria-label={t("site.signOut")}>
              <Icon name="logout" size={16} flip /><span className="hide-xs">{t("site.signOut")}</span>
            </button>
          </div>
        </div>
      </header>
      <nav className="admin-tabs" aria-label={t("owner.console")}>
        <div className="admin-tabs-inner">
          <NavLink to="/owner" end className={hospitals}>{t("owner.tab.hospitals")}</NavLink>
          <NavLink to="/owner/pricing" className={tab}>{t("pricing.title")}</NavLink>
          <NavLink to="/owner/demos" className={tab}>{t("admin.demos")}</NavLink>
          <NavLink to="/owner/activity" className={tab}>{t("owner.tab.activity")}</NavLink>
        </div>
      </nav>
      <main id="main" className="site-main">
        <div className="page">{children}</div>
      </main>
    </div>
  );
}

const TABS = ["subscription", "branches", "admins", "model", "support", "activity"] as const;
type Tab = (typeof TABS)[number];

/** Promote the candidate that passed its comparison, or go back to the general model. */
function ModelActions({ tenant, candidate, passed, own, onDone }: {
  tenant: string; candidate: boolean; passed: boolean; own: boolean; onDone: () => void;
}) {
  const t = useT();
  const { token } = useAuth();
  const { setError, message } = useFailure();
  const [busy, setBusy] = useState(false);
  if (!candidate && !own) return null;
  const act = async (action: "promote" | "rollback") => {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      await changeTenantModel(token, tenant, action);
      onDone();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="card adm-card">
      <ErrorBanner message={message} />
      <span className="row-actions" style={{ marginTop: 0 }}>
        {candidate && passed && <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void act("promote")}>{t("owner.model.promote")}</button>}
        {candidate && !passed && <span className="muted small">{t("owner.model.notBetter")}</span>}
        {own && <button type="button" className="btn" disabled={busy} onClick={() => void act("rollback")}>{t("owner.model.rollback")}</button>}
      </span>
    </div>
  );
}

/** Open a support session (only while the hospital allows it): a reason and a duration; it opens in a new tab. */
function SupportPanel({ hospital, onChanged }: { hospital: OwnerHospital; onChanged: () => void }) {
  const t = useT();
  const fmt = useFmt();
  const { token } = useAuth();
  const { setError, message } = useFailure();
  const [reason, setReason] = useState("");
  const [minutes, setMinutes] = useState(60);
  const s = hospital.settings.support;
  async function open(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setError(null);
    try {
      const made = await openSupportSession(token, hospital.id, reason.trim(), minutes);
      const root = `${window.location.origin}${import.meta.env.BASE_URL ?? "/"}`.replace(/\/?$/, "/");
      window.open(`${root}support#t=${encodeURIComponent(made.access_token)}&e=${made.expires_in}`, "_blank", "noopener");
      setReason("");
      onChanged();
    } catch (err) {
      setError(err);
    }
  }
  async function end(id: number) {
    if (!token) return;
    try {
      await endSupportSession(token, { kind: "owner", tenant: hospital.id }, id);
      onChanged();
    } catch (err) {
      setError(err);
    }
  }
  return (
    <section className="card adm-card" aria-labelledby="osup-h">
      <h2 id="osup-h" className="card-title"><Icon name="shield" />{t("adm.support")}</h2>
      <p className={`sup-state${s.open_now ? " is-on" : ""}`}>
        <Icon name={s.open_now ? "check" : "lock"} size={16} />
        {s.open_now ? (s.until ? t("owner.support.allowedUntil", { date: fmt.date(s.until) }) : t("owner.support.allowed")) : t("owner.support.notAllowed")}
      </p>
      <ErrorBanner message={message} />
      {s.open_now && (
        <form className="auth-form sup-open" onSubmit={(e) => void open(e)}>
          <label className="field"><span>{t("owner.support.reason")}</span>
            <input dir="auto" value={reason} onChange={(e) => setReason(e.target.value)} minLength={5} maxLength={300} required
              placeholder={t("owner.support.reasonHint")} /></label>
          <label className="field"><span>{t("owner.support.minutes")}</span>
            <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
              {[15, 30, 60, 120].map((m) => <option key={m} value={m}>{t("owner.support.min", { n: m })}</option>)}
            </select></label>
          <button type="submit" className="btn btn-primary" disabled={reason.trim().length < 5}><Icon name="arrow" flip size={16} />{t("owner.support.open")}</button>
          <small className="muted">{t("owner.support.note")}</small>
        </form>
      )}
      {hospital.support_sessions.length > 0 && <SessionsTable sessions={hospital.support_sessions} onEnd={(id) => void end(id)} />}
    </section>
  );
}

/** One hospital: its subscription, branches and network, admins, model, support sessions and audit log. */
export function OwnerHospitalPage() {
  const t = useT();
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const { token } = useAuth();
  const { setError, message } = useFailure();
  const [hospital, setHospital] = useState<OwnerHospital | null>(null);
  const [model, setModel] = useState<(HospitalModel & { candidate: boolean }) | null>(null);
  const tab: Tab = (TABS as readonly string[]).includes(params.get("tab") ?? "") ? (params.get("tab") as Tab) : "subscription";
  const load = useCallback(() => {
    if (!token || !id) return;
    getOwnerHospital(token, id).then(setHospital).catch(setError);
    getOwnerModel(token, id).then(setModel).catch(setError);
  }, [token, id, setError]);
  useEffect(load, [load]);
  const audit = useCallback((before?: number) => listAudit(token ?? "", { kind: "owner", tenant: id }, before), [token, id]);
  useTitle(hospital?.name ?? t("owner.console"));
  if (!hospital) return message ? <ErrorBanner message={message} /> : <Spinner label={t("common.loading")} />;
  const scope = { kind: "owner" as const, tenant: hospital.id };
  const hasRanges = hospital.sites.some((s) => s.active && s.ip_ranges.length > 0);
  return (
    <section aria-labelledby="oh-h" className="adm-page">
      <nav className="intro-crumbs owner-crumbs" aria-label={t("site.breadcrumbs")}>
        <Link to="/owner">{t("owner.tab.hospitals")}</Link><Icon name="chevron" size={14} flip /><span aria-current="page"><bdi>{hospital.name}</bdi></span>
      </nav>
      <header className="owner-head">
        <div>
          <h1 id="oh-h"><bdi>{hospital.name}</bdi></h1>
          <p className="muted"><bdi dir="ltr">{hospital.id}</bdi> · {t("owner.people", { n: hospital.people })} · {t("owner.branchesN", { n: hospital.sites.filter((s) => s.active).length })}</p>
          <label className="org-kind">
            <span className="muted small">{t("org.kind")}</span>
            <select value={hospital.kind ?? "hospital"} onChange={(e) => {
              if (token) changeOrganization(token, hospital.id, { kind: e.target.value as OrgKind }).then(load).catch(setError);
            }}>
              {ORG_KINDS.map((k) => <option key={k} value={k}>{t(`org.kind.${k}` as MsgKey)}</option>)}
            </select>
          </label>
        </div>
      </header>
      <ErrorBanner message={message} />
      <div className="tabs owner-tabs" role="tablist" aria-label={hospital.name}>
        {TABS.map((x) => (
          <button key={x} type="button" role="tab" aria-selected={tab === x} className={`tab${tab === x ? " is-active" : ""}`}
            onClick={() => setParams(x === "subscription" ? {} : { tab: x }, { replace: true })}>{t(`owner.tab.${x}` as MsgKey)}</button>
        ))}
      </div>
      {tab === "subscription" && <SubscriptionPanel tenant={hospital} onDone={load} onError={setError} />}
      {tab === "branches" && (
        <>
          <SitesPanel scope={scope} sites={hospital.sites} onChanged={load} />
          <NetworkCard scope={scope} mode={hospital.settings.network.mode} owner hasRanges={hasRanges} onChanged={load} />
          <OwnerSsoCard hospital={hospital} onChanged={load} />
        </>
      )}
      {tab === "admins" && (
        <>
          <section className="card adm-card" aria-labelledby="oa-h">
            <h2 id="oa-h" className="card-title"><Icon name="users" />{t("owner.admins")}</h2>
            <p className="muted small">{t("owner.mfa", { n: hospital.settings.mfa.enabled ?? 0, total: hospital.settings.mfa.people ?? 0 })}
              {" · "}{t(`mfa.policy.${hospital.settings.mfa.policy}` as MsgKey)}</p>
            {hospital.admins.length === 0 ? <p className="muted">{t("owner.admins.none")}</p> : (
              <ul className="admin-list">
                {hospital.admins.map((a) => (
                  <li key={a.username}><strong><bdi>{a.display_name}</bdi></strong> <span className="muted small" dir="ltr">{a.username}</span>
                    {a.mfa ? <span className="mfa-chip"><Icon name="shield" size={12} />{t("mfa.chip")}</span>
                      : <span className="phase phase-grace">{t("owner.mfaMissing")}</span>}
                    {!a.has_email && <span className="phase phase-grace">{t("owner.adminNoEmail")}</span>}
                    {a.mfa && a.id != null && (
                      <button type="button" className="btn btn-sm btn-quiet" onClick={() => {
                        if (!token || !window.confirm(t("owner.mfaReset.confirm", { name: a.display_name || a.username }))) return;
                        resetMfa(token, { kind: "owner", tenant: hospital.id }, a.id!).then(load).catch(setError);
                      }}>{t("mfa.reset")}</button>
                    )}</li>
                ))}
              </ul>
            )}
          </section>
          <InvitationsPanel scope={scope} invitations={hospital.invitations} adminOnly onChanged={load} />
        </>
      )}
      {tab === "model" && model && (
        <>
          <ModelActions tenant={hospital.id} candidate={model.candidate} passed={!!model.report?.passed} own={model.own} onDone={load} />
          <HistoryPanel scope={scope} model={model} owner onChanged={load} />
        </>
      )}
      {tab === "support" && <SupportPanel hospital={hospital} onChanged={load} />}
      {tab === "activity" && <AuditList load={audit} />}
    </section>
  );
}

/** What the owner console did, across hospitals. */
export function OwnerActivityPage() {
  const t = useT();
  const { token } = useAuth();
  const load = useCallback((before?: number) => listAudit(token ?? "", { kind: "platform" }, before), [token]);
  return (
    <section aria-labelledby="oact-h" className="adm-page">
      <h1 id="oact-h">{t("owner.activity")}</h1>
      <p className="lede">{t("owner.activity.lede")}</p>
      <AuditList load={load} showTenant />
    </section>
  );
}
