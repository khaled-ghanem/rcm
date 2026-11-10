import { useWorkspaceText } from "../../components/workspace/text";
import type { ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { endSupportSession } from "../../../shared/api/admin";
import { useFmt } from "../../../shared/i18n/format";
import { useAuth } from "../../auth";
import { Logo } from "../../../shared/brand/Logo";
import { Icon, type IconName } from "../../../shared/components/Icon";
import { LanguageToggle } from "../../../shared/components/LanguageToggle";
import { useT, useTitle, type MsgKey } from "../../../shared/i18n";
import { SERVICE } from "../../../shared/target";

export interface AdminSection {
  to: string;
  label: MsgKey;
  lede: MsgKey;
  icon: IconName;
  /** Teriaq's own console (the platform owner only), not a hospital's. */
  owner?: boolean;
  /** Shown only to a hospital that has one of these services (the API refuses the section otherwise). */
  services?: string[];
  /** Holds the hospital's own data: never shown to a Teriaq support session (the API refuses it too). */
  data?: boolean;
  /** A branch admin sees it too (their branches' people, their branches, their people's activity). */
  branch?: boolean;
}

/** The sections this admin sees: the owner's console for the owner, and the sections of the hospital's services (a
 * single-service build has only its own service's sections). */
export function adminSections(me: { platform_owner?: boolean; products?: string[]; support?: unknown; role?: string } | null | undefined): AdminSection[] {
  return ADMIN_SECTIONS.filter((s) => (!s.owner || me?.platform_owner) && !(s.data && me?.support)
    && (me?.role !== "branch_admin" || s.branch) && (!SERVICE || !s.services || s.services.includes(SERVICE))
    && (!s.services || !me?.products || s.services.some((x) => me.products!.includes(x))));
}

/** The console's sections, in the order an administrator sets a hospital up. */
export const ADMIN_SECTIONS: AdminSection[] = [
  { to: "/admin/users", label: "admin.users", lede: "admin.users.lede", icon: "users", branch: true },
  { to: "/admin/subscription", label: "plan.title", lede: "plan.tile", icon: "calendar" },
  { to: "/admin/security", label: "adm.security", lede: "adm.security.tile", icon: "lock", branch: true },
  { to: "/admin/payers", label: "admin.payers", lede: "admin.payers.lede", icon: "payer", services: ["recovery", "claims", "prior_auth"] },
  { to: "/admin/rules", label: "admin.rules", lede: "admin.rules.lede", icon: "sliders", services: ["prior_auth"] },
  { to: "/admin/names", label: "admin.names", lede: "admin.names.lede", icon: "tag", services: ["prior_auth"] },
  { to: "/admin/samples", label: "admin.samples", lede: "admin.samples.lede", icon: "mic", services: ["documentation"], data: true },
  { to: "/admin/model", label: "admin.model", lede: "admin.model.lede", icon: "model", services: ["prior_auth"] },
  { to: "/admin/activity", label: "adm.activity", lede: "adm.activity.tile", icon: "review", branch: true },
];

/** A Teriaq support session in this console: why, until when, that every change is in the log; ending it now. */
function SupportBanner() {
  const t = useT();
  const fmt = useFmt();
  const { me, token, signOut } = useAuth();
  if (!me?.support) return null;
  const end = () => {
    if (token) endSupportSession(token, { kind: "admin" }, me.support!.session_id).catch(() => undefined).finally(signOut);
  };
  return (
    <div className="support-banner" role="status">
      <Icon name="shield" size={18} />
      <span>{t("sup.banner", { reason: me.support.reason, time: fmt.dateTime(me.support.ends_at) })}</span>
      <button type="button" className="btn btn-sm btn-outline" onClick={end}>{t("adm.support.end")}</button>
    </div>
  );
}

/**
 * The admin console: its own dark bar (so nobody mistakes it for the services), the sections as tabs, and a way back
 * to the services. Only a session that came through the admin sign-in sees it.
 */
export function AdminLayout({ children }: { children: ReactNode }) {
  const t = useT();
  const { me, token, signOut } = useAuth();
  const w = useWorkspaceText();
  useTitle(t("site.adminConsole"));
  // leaving a support session ends it on the server too, so it does not stay open until it runs out
  const leave = () => {
    if (me?.support && token) endSupportSession(token, { kind: "admin" }, me.support.session_id).catch(() => undefined).finally(signOut);
    else signOut();
  };
  return (
    <div className="app-shell console-shell">
      <header className="site-header admin-bar">
        <div className="site-header-row">
          <Logo to="/admin" tone="light" />
          <span className="admin-tag"><Icon name="shield" size={14} /><span className="hide-xs">{t("site.adminConsole")}</span></span>
          <div className="header-actions">
            {/* no button to the owner console: only Teriaq's owner uses it, and the admin sign-in takes them there */}
            {!me?.support && (  // a support session reaches the administration only
              <Link to="/" className="btn btn-outline btn-sm" aria-label={t("admin.openServices")}>
                <Icon name="grid" size={16} /><span className="hide-xs">{t("admin.openServices")}</span>
              </Link>
            )}
            <LanguageToggle />
            {me?.mfa ? (
              <Link to="/admin/account" className="nav-link hide-sm" title={t("account.title")}><Icon name="user" size={16} /><bdi>{me.name || me.user}</bdi></Link>
            ) : <span className="nav-link hide-sm" style={{ cursor: "default" }}><Icon name="user" size={16} /><bdi>{me?.name || me?.user}</bdi></span>}
            <button type="button" className="nav-link" onClick={leave} aria-label={t("site.signOut")}>
              <Icon name="logout" size={16} flip /><span className="hide-xs">{t("site.signOut")}</span>
            </button>
          </div>
        </div>
      </header>
      <nav className="admin-tabs" aria-label={t("site.adminConsole")}>
        <div className="admin-tabs-inner">
          <NavLink to="/admin" end className={({ isActive }) => `svc-tab${isActive ? " is-active" : ""}`}>{t("admin.overview")}</NavLink>
          {adminSections(me).map((s) => (
            <NavLink key={s.to} to={s.to} className={({ isActive }) => `svc-tab${isActive ? " is-active" : ""}`}>{t(s.label)}</NavLink>
          ))}
          {me?.role === "admin" && !me.support && <><NavLink to="/admin/workspace" className={({ isActive }) => `svc-tab${isActive ? " is-active" : ""}`}>{w("team")}</NavLink><NavLink to="/admin/privacy" className={({ isActive }) => `svc-tab${isActive ? " is-active" : ""}`}>{w("privacy")}</NavLink></>}
        </div>
      </nav>
      <SupportBanner />
      <main id="main" className="site-main">
        <div className="page">{children}</div>
      </main>
    </div>
  );
}

/** The console's front page: one tile per section, plus the upload centre. */
export function AdminHome() {
  const t = useT();
  const { me } = useAuth();
  return (
    <section aria-labelledby="admin-h">
      <header className="admin-home-head">
        <span className="admin-chip"><Icon name="shield" size={14} />{me?.tenant_name ?? me?.tenant_id}</span>
        <h1 id="admin-h" style={{ marginTop: "var(--s-3)" }}>{t("admin.title")}</h1>
        <p className="lede">{t("admin.lede")}</p>
      </header>
      <div className="tile-grid">
        {adminSections(me).map((s) => (
          <Link key={s.to} to={s.to} className="tile">
            <span className="svc-glyph is-lg" aria-hidden="true"><Icon name={s.icon} size={22} /></span>
            <h2>{t(s.label)}</h2>
            <p>{t(s.lede)}</p>
            <span className="go-link">{t("admin.open")}<Icon name="arrow" flip size={16} /></span>
          </Link>
        ))}
      </div>
    </section>
  );
}
