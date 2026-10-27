import { useState } from "react";
import { canApprove, canChange } from "../../shared/roles";
import { useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";
import { CheckPanel } from "../components/claims/CheckPanel";
import { CodesPanel } from "../components/claims/CodesPanel";
import { DataPanel } from "../components/claims/DataPanel";
import { RecoverPanel } from "../components/claims/RecoverPanel";
import { useT } from "../../shared/i18n";

const TABS = ["recover", "check", "codes", "data"] as const;
type Tab = (typeof TABS)[number];

/** Claims: recover what payers denied (the agent and its review), check a claim before it goes, load the data. */
export function ClaimsPage() {
  const { me } = useAuth();
  const t = useT();
  const [params, setParams] = useSearchParams();
  const [reloadKey, setReloadKey] = useState(0);
  const tab: Tab = TABS.includes(params.get("tab") as Tab) ? (params.get("tab") as Tab) : "recover";
  const canEdit = canChange(me, "claims") || canChange(me, "recovery");

  return (
    <section aria-labelledby="claims-h" className="page-wide">
      <h1 id="claims-h">{t("claims.title")}</h1>
      <p className="lede">{t("claims.lede")}</p>
      <div className="tabs" role="tablist" aria-label={t("claims.tabs")}>
        {TABS.map((x) => (
          <button key={x} type="button" role="tab" id={`tab-${x}`} aria-selected={tab === x} aria-controls={`panel-${x}`}
            className={tab === x ? "tab is-active" : "tab"} onClick={() => setParams(x === "recover" ? {} : { tab: x })}>
            {t(`claims.tab.${x}`)}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="tab-panel">
        {tab === "recover" && <RecoverPanel canEdit={canChange(me, "recovery")} canApprove={canApprove(me, "recovery")} reloadKey={reloadKey} />}
        {tab === "check" && <CheckPanel />}
        {tab === "codes" && <CodesPanel canEdit={canEdit} />}
        {tab === "data" && <DataPanel canEdit={canEdit} onLoaded={() => setReloadKey((k) => k + 1)} />}
      </div>
    </section>
  );
}
