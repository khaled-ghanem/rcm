import { type ReactNode } from "react";
import { NavLink, Navigate, useNavigate } from "react-router-dom";
import { desksOf } from "../../../shared/roles";
import { useAuth } from "../../auth";
import { useT } from "../../../shared/i18n";
import { useWorkspaceText } from "../workspace/text";
import "../workspace/workspace.css";
import { BenchPanel } from "./BenchPanel";

/** Letter settings for staff, with clinical criteria reserved for the physician's desk. */
export function RecoverySettings({ at, children }: { at: "cards" | "style" | "bench" | "team" | "privacy"; children: ReactNode }) {
  const t = useT();
  const { me } = useAuth();
  const w = useWorkspaceText();
  const clinical = desksOf(me).includes("physician");
  if (at === "bench" || (at === "cards" && !clinical)) return <Navigate to="/recovery/settings/style" replace />;
  const items: { key: typeof at; to: string; label: string }[] = [
    ...(clinical ? [{ key: "cards" as const, to: "/recovery/settings/cards", label: t("svc.recovery.view.cards") }] : []),
    ...(me?.role === "admin" && !me.support ? [{ key: "team" as const, to: "/recovery/settings/team", label: w("team") }, { key: "privacy" as const, to: "/recovery/settings/privacy", label: w("privacy") }] : []),
    { key: "style", to: "/recovery/settings/style", label: t("svc.recovery.view.style") },
  ];
  return (
    <div className="settings-layout" data-testid="recovery-settings">
      <nav className="tri-nav settings-nav" aria-label={t("tri.settings")}>
        <ul role="list">
          {items.map((i) => (
            <li key={i.key}>
              <NavLink to={i.to} className={`tri-nav-item${at === i.key ? " is-on" : ""}`} aria-current={at === i.key ? "page" : undefined}>
                <span>{i.label}</span>
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <div className="settings-main">
        <h2 className="settings-title">{items.find((i) => i.key === at)?.label}</h2>
        {children}
      </div>
    </div>
  );
}

/** The test cases as a settings page: "show" opens the work list on that claim. */
export function BenchSettings() {
  const navigate = useNavigate();
  return <BenchPanel plain onCases={() => undefined} onShow={(ref) => navigate(`/recovery?q=${encodeURIComponent(ref)}`)} />;
}
