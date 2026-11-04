import { useEffect, useState, type ReactNode } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { getBench } from "../../../shared/api/claims";
import { useAuth } from "../../auth";
import { useT } from "../../../shared/i18n";
import { BenchPanel } from "./BenchPanel";

/**
 * Recovery's settings, one place for them (a SaaS settings area: its sections listed beside the content, the current one
 * marked): the criteria cards, the organization's letter style, and in a demonstration organization the test cases.
 * The test cases used to sit under the work list; they check the agent, they are not daily work.
 */
export function RecoverySettings({ at, children }: { at: "cards" | "style" | "bench"; children: ReactNode }) {
  const t = useT();
  const { token } = useAuth();
  const [bench, setBench] = useState(at === "bench");
  useEffect(() => {  // the test cases exist only in a demonstration organization (the server answers 409 elsewhere)
    if (token && !bench) getBench(token).then((b) => setBench(b.written)).catch(() => setBench(false));
  }, [token, bench]);
  const items: { key: typeof at; to: string; label: string }[] = [
    { key: "cards", to: "/recovery/settings/cards", label: t("svc.recovery.view.cards") },
    { key: "style", to: "/recovery/settings/style", label: t("svc.recovery.view.style") },
    ...(bench ? [{ key: "bench" as const, to: "/recovery/settings/bench", label: t("bench.title") }] : []),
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
