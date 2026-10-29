import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation } from "react-router-dom";
import { Logo } from "../../shared/brand/Logo";
import { Icon } from "../../shared/components/Icon";
import { LanguageToggle } from "../../shared/components/LanguageToggle";
import { ServiceGlyph } from "../../shared/components/ServiceGlyph";
import { menuKeys, useFocusFirst, usePopover } from "../../shared/hooks";
import { enumLabel, useT } from "../../shared/i18n";
import { SERVICES, productOf, productsOf, type Product } from "../../shared/products";
import { inAdminConsole, isManager, useAuth } from "../auth";
import { BranchSwitcher } from "./Branch";

/** The services this person has (the tenant's subscriptions they were given), recovery first. */
function useMyServices(): Product[] {
  const { me } = useAuth();
  return productsOf(me?.products);
}

/** The service switcher: the person's services, the one in use marked; the keyboard moves inside it. */
function ServicesMenu() {
  const t = useT();
  const { me } = useAuth();
  const list = useMyServices();
  const { open, setOpen, box, button } = usePopover();
  const here = productOf(useLocation().pathname);
  useFocusFirst(open, box);
  if (!list.length) return null;
  return (
    <div className="pop" ref={box} onKeyDown={open ? menuKeys : undefined}>
      <button ref={button} type="button" className={`nav-link${here ? " is-active" : ""}`} aria-expanded={open}
        aria-haspopup="true" onClick={() => setOpen((o) => !o)}>
        {here ? t(`svc.${here}.name`) : t("site.services")}<Icon name="down" size={16} />
      </button>
      {open && (
        <div className="pop-panel services-panel" role="menu" aria-label={t("site.services")}>
          {list.map((id) => (
            <Link key={id} role="menuitem" to={SERVICES[id].home} className={`svc-link${id === "recovery" ? " is-featured" : ""}`}
              aria-current={here === id ? "page" : undefined}>
              <ServiceGlyph id={id} />
              <span className="svc-link-text">
                <span className="svc-link-name">{t(`svc.${id}.name`)}</span>
                <span className="svc-link-lede">{t(`svc.${id}.tagline`)}</span>
              </span>
            </Link>
          ))}
          <div className="services-panel-foot">
            <Link role="menuitem" to="/" className="go-link">{t("app.workspace")}<Icon name="arrow" flip size={16} /></Link>
            {me?.role !== "viewer" && <Link role="menuitem" to="/upload" className="go-link">{t("site.upload")}<Icon name="arrow" flip size={16} /></Link>}
          </div>
        </div>
      )}
    </div>
  );
}

function AccountMenu() {
  const t = useT();
  const { me, signOut } = useAuth();
  const { open, setOpen, box, button } = usePopover();
  useFocusFirst(open, box);
  if (!me) return null;
  const name = me.name || me.user;
  return (
    <div className="pop" ref={box} onKeyDown={open ? menuKeys : undefined}>
      <button ref={button} type="button" className="avatar-btn" aria-expanded={open} aria-haspopup="true"
        aria-label={t("nav.account", { user: name, role: enumLabel(t, "role", me.role) })} onClick={() => setOpen((o) => !o)}>
        {name.slice(0, 1)}
      </button>
      {open && (
        <div className="pop-panel account-panel" role="menu">
          <div className="account-who">
            <span className="account-name" dir="auto">{name}</span>
            <span className="account-meta">{enumLabel(t, "role", me.role)} · <bdi>{me.tenant_name ?? me.tenant_id}</bdi></span>
          </div>
          <Link role="menuitem" className="menu-item" to="/"><Icon name="home" />{t("app.workspace")}</Link>
          {me.mfa && <Link role="menuitem" className="menu-item" to="/account"><Icon name="user" />{t("account.title")}</Link>}
          {inAdminConsole(me)
            ? <Link role="menuitem" className="menu-item" to="/admin"><Icon name="shield" />{t("site.adminConsole")}</Link>
            : isManager(me.role) && <Link role="menuitem" className="menu-item" to="/admin/login"><Icon name="shield" />{t("site.adminConsole")}</Link>}
          <button type="button" role="menuitem" className="menu-item is-danger" onClick={signOut}><Icon name="logout" flip />{t("site.signOut")}</button>
        </div>
      )}
    </div>
  );
}

function MobileSheet({ onClose }: { onClose: () => void }) {
  const t = useT();
  const { me, signOut } = useAuth();
  const list = useMyServices();
  const { pathname } = useLocation();
  const [first] = useState(pathname);
  useEffect(() => { if (pathname !== first) onClose(); }, [pathname, first, onClose]);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="sheet-layer">
      <div className="sheet-backdrop" onClick={onClose} />
      <div className="sheet" role="dialog" aria-modal="true" aria-label={t("site.menu")}>
        <div className="sheet-head">
          <Logo size={30} />
          <button type="button" className="icon-btn" aria-label={t("site.close")} onClick={onClose} autoFocus><Icon name="close" /></button>
        </div>
        <div className="sheet-body">
          <BranchSwitcher compact />
          <Link className="menu-item" to="/"><Icon name="home" />{t("app.workspace")}</Link>
          <p className="sheet-label">{t("site.services")}</p>
          {list.map((id) => (
            <Link key={id} to={SERVICES[id].home} className="svc-link">
              <ServiceGlyph id={id} />
              <span className="svc-link-text">
                <span className="svc-link-name">{t(`svc.${id}.name`)}</span>
                <span className="svc-link-lede">{t(`svc.${id}.tagline`)}</span>
              </span>
            </Link>
          ))}
          <p className="sheet-label">{t("site.account")}</p>
          {me?.role !== "viewer" && <Link className="menu-item" to="/upload"><Icon name="upload" />{t("site.upload")}</Link>}
          {me?.mfa && <Link className="menu-item" to="/account"><Icon name="user" />{t("account.title")}</Link>}
          {inAdminConsole(me) && <Link className="menu-item" to="/admin"><Icon name="shield" />{t("site.adminConsole")}</Link>}
          <button type="button" className="menu-item is-danger" onClick={signOut}><Icon name="logout" flip />{t("site.signOut")}</button>
          <div style={{ padding: "var(--s-3)" }}><LanguageToggle /></div>
        </div>
      </div>
    </div>
  );
}

/**
 * The platform's header: the logo (the workspace), the switcher of the person's services, upload, language and the
 * account. Nothing to sell here: the subscriber came to work.
 */
export function AppHeader() {
  const t = useT();
  const { me } = useAuth();
  const [sheet, setSheet] = useState(false);
  const closeSheet = useCallback(() => setSheet(false), []);
  return (
    <header className="site-header is-solid">
      <div className="site-header-row">
        <Logo />
        <nav className="site-nav" aria-label={t("nav.label")}>
          <ServicesMenu />
        </nav>
        <div className="header-actions">
          <span className="hide-sm"><BranchSwitcher /></span>
          {me?.role !== "viewer" && (
            <Link to="/upload" className="btn btn-outline btn-sm hide-sm"><Icon name="upload" size={16} />{t("site.upload")}</Link>
          )}
          <span className="hide-sm"><LanguageToggle /></span>
          <span className="hide-sm"><AccountMenu /></span>
          <button type="button" className="icon-btn menu-button" aria-label={t("site.menu")} aria-expanded={sheet}
            onClick={() => setSheet(true)}><Icon name="menu" /></button>
        </div>
      </div>
      {sheet && createPortal(<MobileSheet onClose={closeSheet} />, document.body)}
    </header>
  );
}
