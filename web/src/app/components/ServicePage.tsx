import type { ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { useAuth } from "../auth";
import { useT, useTitle, type MsgKey } from "../../shared/i18n";
import { SERVICES, type Product } from "../../shared/products";
import { Icon } from "../../shared/components/Icon";
import { ServiceGlyph } from "../../shared/components/ServiceGlyph";

/**
 * Every service page starts the same way: where you are (Home / service), what the service does in one line, its
 * main action, and its views as tabs. The page content follows in the standard frame.
 */
export function ServicePage({ service, children, actions, title }: {
  service: Product;
  children: ReactNode;
  /** Replaces the service's main action (e.g. a page that is itself that action). */
  actions?: ReactNode;
  /** A more specific title than the service name (a result page). */
  title?: string;
}) {
  const t = useT();
  const { me } = useAuth();
  const svc = SERVICES[service];
  const views = svc.views;
  const canAct = me?.role !== "viewer";
  useTitle(title ?? t(`svc.${service}.name` as MsgKey));
  const action = actions !== undefined ? actions : canAct && (
    <Link to={svc.action.to} className={`btn ${service === "recovery" ? "btn-gold" : "btn-primary"}`}>
      <Icon name={svc.action.icon} size={18} />{t(svc.action.label)}
    </Link>
  );
  return (
    <>
      <div className={`svc-head${service === "recovery" ? " is-gold" : ""}`}>
        <div className={`svc-head-inner${views.length ? "" : " no-tabs"}`}>
          <nav className="crumbs" aria-label={t("site.breadcrumbs")}>
            <Link to="/">{t("app.workspace")}</Link>
            <Icon name="chevron" size={14} flip />
            <span aria-current={title ? undefined : "page"}>{t(`svc.${service}.name` as MsgKey)}</span>
            {title && <><Icon name="chevron" size={14} flip /><span aria-current="page" dir="auto">{title}</span></>}
          </nav>
          <div className="svc-head-main">
            <ServiceGlyph id={service} size="lg" />
            <div className="svc-head-text">
              <h1 dir="auto">{title ?? t(`svc.${service}.name` as MsgKey)}</h1>
              <p>{t(`svc.${service}.tagline` as MsgKey)}</p>
            </div>
            {action && <div className="svc-head-actions">{action}</div>}
          </div>
          {views.length > 0 && (
            <nav className="svc-tabs" aria-label={t(`svc.${service}.name` as MsgKey)}>
              {views.map((v) => (
                <NavLink key={v.to} to={v.to} end={v.end} className={({ isActive }) => `svc-tab${isActive ? " is-active" : ""}`}>
                  {t(v.label)}
                </NavLink>
              ))}
            </nav>
          )}
        </div>
      </div>
      <div className="page">{children}</div>
    </>
  );
}
