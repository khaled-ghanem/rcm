import type { ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { useT, useTitle, type MsgKey } from "../../shared/i18n";
import { SERVICES, type Product } from "../../shared/products";
import { Icon } from "../../shared/components/Icon";

/**
 * Every service page starts the same plain way: its name, what it does in one line, and its views as tabs. The header
 * above already says where you are, and each service takes its file in its own intake below, so there is no
 * breadcrumb, no icon tile and no second upload button here. A result page names itself (`title`) and links back.
 */
export function ServicePage({ service, children, actions, title, compact = false }: {
  service: Product;
  children: ReactNode;
  /** An action of this page only (rare: most pages act inside their content). */
  actions?: ReactNode;
  /** A more specific title than the service name (a result page). */
  title?: string;
  /** A work page used all day (Recovery): the name, the tabs and the page's own actions (`#svc-actions`, filled by the
   * page through a portal) on one short row, no sentence about the service, and the full width of the screen. */
  compact?: boolean;
}) {
  const t = useT();
  const svc = SERVICES[service];
  const views = svc.views;
  const name = t(`svc.${service}.name` as MsgKey);
  useTitle(title ?? name);
  return (
    <>
      <div className={`svc-head${compact ? " is-compact" : ""}`}>
        <div className={`svc-head-inner${views.length && !title ? "" : " no-tabs"}`}>
          <div className="svc-head-main">
            <div className="svc-head-text">
              {title && (
                <Link to={svc.home} className="svc-back"><Icon name="chevron" size={14} />{name}</Link>
              )}
              <h1 dir="auto">{title ?? name}</h1>
              {!title && !compact && <p>{t(`svc.${service}.work` as MsgKey)}</p>}
            </div>
            {actions && <div className="svc-head-actions">{actions}</div>}
          </div>
          {views.length > 0 && !title && (
            <nav className="svc-tabs" aria-label={name}>
              {views.map((v) => (
                <NavLink key={v.to} to={v.to} end={v.end} className={({ isActive }) => `svc-tab${isActive ? " is-active" : ""}`}>
                  {t(v.label)}
                </NavLink>
              ))}
            </nav>
          )}
          {compact && <div className="svc-head-actions svc-slot" id="svc-actions" />}
        </div>
      </div>
      <div className={`page${compact ? " is-wide" : ""}`}>{children}</div>
    </>
  );
}
