import { Navigate, Route } from "react-router-dom";
import { canApprove, canChange, desksOf } from "../../shared/roles";
import { useAuth } from "../auth";
import { CardsPanel } from "../components/claims/CardsPanel";
import { RecoverPanel } from "../components/claims/RecoverPanel";
import { BenchSettings, RecoverySettings } from "../components/claims/RecoverySettings";
import { ReportPanel } from "../components/claims/ReportPanel";
import { StylePanel } from "../components/claims/StylePanel";
import { TriagePanel } from "../components/claims/TriagePanel";
import { ServicePage } from "../components/ServicePage";
import { PrivacyPanel } from "../components/workspace/PrivacyPanel";
import { WorkspacePanel } from "../components/workspace/WorkspacePanel";
import { Has } from "./frame";

/** Denial Recovery's pages: the triage, the work list and its packages, the report, and the settings. */

function Triage() {
  const { me } = useAuth();
  return <TriagePanel canEdit={canChange(me, "recovery")} canApprove={canApprove(me, "recovery")} />;
}

function Recovery() {
  const { me } = useAuth();
  return <RecoverPanel canEdit={canChange(me, "recovery")} canApprove={desksOf(me).length > 0} reloadKey={0} />;
}

/** Recovery's settings, out of the daily tabs: the criteria cards and the letter style, reached from the action bar. */
/** The criteria cards: an organization's own are approved by its claims physician (C31). */
function Cards() {
  const { me } = useAuth();
  return <RecoverySettings at="cards"><CardsPanel decides={desksOf(me).includes("physician")} /></RecoverySettings>;
}

/** The organization's style guide for letters: edited and activated by the administrator (backlog 16). */
function Style() {
  const { me } = useAuth();
  return <RecoverySettings at="style"><StylePanel canEdit={me?.role === "admin"} /></RecoverySettings>;
}

/** The scorecard and the prevention report; by treating doctor only for the physicians and the administrator (C50). */
function Report() {
  const { me } = useAuth();
  return <ReportPanel doctors={me?.role === "admin" || desksOf(me).includes("physician")} canEdit={canChange(me, "recovery")}
    canApprove={me?.role === "admin" || desksOf(me).includes("specialist")} />;
}

export function recoveryRoutes() {
  return (
    <>
      <Route path="/recovery" element={<Has product="recovery"><ServicePage service="recovery" compact><Triage /></ServicePage></Has>} />
      <Route path="/recovery/queue" element={<Has product="recovery"><ServicePage service="recovery" compact><Recovery /></ServicePage></Has>} />
      {/* the old appeal cases from answer files: their lines are in the denied lines now (the data stays in Insights) */}
      <Route path="/recovery/cases" element={<Navigate to="/recovery" replace />} />
      <Route path="/recovery/settings" element={<Navigate to="/recovery/settings/cards" replace />} />
      <Route path="/recovery/settings/team" element={<Has product="recovery"><ServicePage service="recovery" compact><RecoverySettings at="team"><WorkspacePanel /></RecoverySettings></ServicePage></Has>} />
      <Route path="/recovery/settings/privacy" element={<Has product="recovery"><ServicePage service="recovery" compact><RecoverySettings at="privacy"><PrivacyPanel /></RecoverySettings></ServicePage></Has>} />
      <Route path="/recovery/settings/cards" element={<Has product="recovery"><ServicePage service="recovery" compact><Cards /></ServicePage></Has>} />
      <Route path="/recovery/settings/style" element={<Has product="recovery"><ServicePage service="recovery" compact><Style /></ServicePage></Has>} />
      <Route path="/recovery/settings/bench" element={<Has product="recovery"><ServicePage service="recovery" compact><RecoverySettings at="bench"><BenchSettings /></RecoverySettings></ServicePage></Has>} />
      {/* the old addresses of the two settings pages */}
      <Route path="/recovery/cards" element={<Navigate to="/recovery/settings/cards" replace />} />
      <Route path="/recovery/style" element={<Navigate to="/recovery/settings/style" replace />} />
      <Route path="/recovery/report" element={<Has product="recovery"><ServicePage service="recovery" compact><Report /></ServicePage></Has>} />
    </>
  );
}
