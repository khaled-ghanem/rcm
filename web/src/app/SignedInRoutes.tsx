import { WorkspacePanel } from "./components/workspace/WorkspacePanel";
import { PrivacyPanel } from "./components/workspace/PrivacyPanel";
import type { ReactNode } from "react";
import { canApprove, canChange, desksOf } from "../shared/roles";
import { Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import { useAuth } from "./auth";
import { CheckPanel } from "./components/claims/CheckPanel";
import { CodesPanel } from "./components/claims/CodesPanel";
import { RecoverPanel } from "./components/claims/RecoverPanel";
import { TriagePanel } from "./components/claims/TriagePanel";
import { CardsPanel } from "./components/claims/CardsPanel";
import { StylePanel } from "./components/claims/StylePanel";
import { ReportPanel } from "./components/claims/ReportPanel";
import { BenchSettings, RecoverySettings } from "./components/claims/RecoverySettings";
import { ServicePage } from "./components/ServicePage";
import { AppFooter } from "./components/AppFooter";
import { AppHeader } from "./components/AppHeader";
import { SubscriptionBanner } from "./components/SubscriptionBanner";
import { SkipLink } from "../shared/components/PageFrame";
import { AdminHome, AdminLayout } from "./pages/admin/AdminLayout";
import { AdminDemosPage } from "./pages/admin/AdminDemosPage";
import { AdminUsersPage } from "./pages/admin/AdminUsersPage";
import { OwnerTenantsPage } from "./pages/admin/OwnerTenantsPage";
import { AdminActivityPage, AdminSecurityPage } from "./pages/admin/AdminSecurityPage";
import { AccountPage } from "./pages/AccountPage";
import { AdminSubscriptionPage } from "./pages/admin/AdminSubscriptionPage";
import { BranchKeyed, BranchProvider } from "./components/Branch";
import { OwnerActivityPage, OwnerHospitalPage, OwnerLayout } from "./pages/owner/OwnerPages";
import { OwnerPricingPage } from "./pages/owner/OwnerPricingPage";
import { BatchPage } from "./pages/BatchPage";
import { DictationPage } from "./pages/DictationPage";
import { DictationSamplesPage } from "./pages/DictationSamplesPage";
import { IntelligencePage } from "./pages/IntelligencePage";
import { LivePage } from "./pages/LivePage";
import { ModelPage } from "./pages/ModelPage";
import { PayersPage } from "./pages/PayersPage";
import { ReviewPage } from "./pages/ReviewPage";
import { RulesPage } from "./pages/RulesPage";
import { TodayPage } from "./pages/TodayPage";
import { WorkspacePage } from "./pages/WorkspacePage";
import { WorklistPage } from "./pages/WorklistPage";
import { productsOf, type Product } from "../shared/products";
import { INTAKE, type FileType } from "../shared/templates";

/*
 * The signed-in app and the admin console, loaded after sign-in (their own chunk): the home page and the sign-in
 * pages stay small and open fast.
 */

/** The signed-in frame: the same header, solid, and a slim footer. */
function AppFrame({ children }: { children: ReactNode }) {
  return (
    <BranchProvider>
      <div className="site app-shell">
        <SkipLink />
        <AppHeader />
        <SubscriptionBanner />
        <main id="main" className="site-main"><BranchKeyed>{children}</BranchKeyed></main>
        <AppFooter />
      </div>
    </BranchProvider>
  );
}

/** A service the tenant does not have is never shown: its paths go to the home page. */
function Has({ product, children }: { product: Product; children: ReactNode }) {
  const { me } = useAuth();
  if (!productsOf(me?.products).includes(product)) return <Navigate to="/" replace />;
  return <>{children}</>;
}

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

function Codes() {
  const { me } = useAuth();
  return <CodesPanel canEdit={canChange(me, "documentation") || canChange(me, "claims")} />;
}

/** The old upload centre: each file now goes to the service that reads it, in that service's own intake. */
export function UploadMoved() {
  const { search } = useLocation();
  const type = new URLSearchParams(search).get("type") as FileType | "nphies" | null;
  return <Navigate to={type && type in INTAKE ? INTAKE[type] : "/"} replace />;
}

/** Old addresses (bookmarks, links in e-mails) keep working. */
function OldWorklist() {
  const { id } = useParams();
  const { search } = useLocation();
  return <Navigate to={`/prior-auth/worklist${id ? `/${encodeURIComponent(id)}` : ""}${search}`} replace />;
}

function Claims() {
  const { search } = useLocation();
  const tab = new URLSearchParams(search).get("tab");
  if (tab === "codes") return <Navigate to="/documentation/codes" replace />;
  if (tab === "data") return <Navigate to="/claims#intake" replace />;
  if (tab === "recover") return <Navigate to="/recovery" replace />;
  return <ServicePage service="claims" actions={null}><CheckPanel /></ServicePage>;
}

/** Teriaq's owner console (docs/ARCHITECTURE.md, "Owner console and organization admin"): hospitals, each hospital's page, demo keys, the console's own activity. */
export function OwnerRoutes() {
  return (
    <OwnerLayout>
      <Routes>
        <Route index element={<OwnerTenantsPage />} />
        <Route path="hospitals/:id" element={<OwnerHospitalPage />} />
        <Route path="pricing" element={<OwnerPricingPage />} />
        <Route path="demos" element={<AdminDemosPage />} />
        <Route path="activity" element={<OwnerActivityPage />} />
        <Route path="account" element={<AccountPage />} />
        <Route path="*" element={<Navigate to="/owner" replace />} />
      </Routes>
    </OwnerLayout>
  );
}

export function AdminRoutes() {
  return (
    <AdminLayout>
      <Routes>
        <Route index element={<AdminHome />} />
        <Route path="users" element={<AdminUsersPage />} />
        <Route path="workspace" element={<WorkspacePanel />} />
        <Route path="privacy" element={<PrivacyPanel />} />
        <Route path="subscription" element={<AdminSubscriptionPage />} />
        <Route path="security" element={<AdminSecurityPage />} />
        <Route path="activity" element={<AdminActivityPage />} />
        <Route path="account" element={<AccountPage />} />
        <Route path="demos" element={<Navigate to="/owner/demos" replace />} />
        <Route path="tenants" element={<Navigate to="/owner" replace />} />
        <Route path="payers" element={<PayersPage />} />
        <Route path="rules" element={<RulesPage />} />
        <Route path="names" element={<ReviewPage />} />
        <Route path="samples" element={<DictationSamplesPage />} />
        <Route path="model" element={<ModelPage />} />
        <Route path="*" element={<Navigate to="/admin" replace />} />
      </Routes>
    </AdminLayout>
  );
}

export function AppRoutes() {
  return (
    <AppFrame>
      <Routes>
        <Route path="/" element={<WorkspacePage />} />
        <Route path="/upload" element={<UploadMoved />} />
        <Route path="/account" element={<AccountPage />} />
        <Route path="/recovery" element={<Has product="recovery"><ServicePage service="recovery" compact><Triage /></ServicePage></Has>} />
        <Route path="/recovery/queue" element={<Has product="recovery"><ServicePage service="recovery" compact><Recovery /></ServicePage></Has>} />
        {/* the old appeal cases from answer files: their lines are in the denied lines now (the data stays in Insights) */}
        <Route path="/recovery/cases" element={<Navigate to="/recovery" replace />} />
        <Route path="/recovery/settings" element={<Navigate to="/recovery/settings/cards" replace />} />
        <Route path="/settings/privacy" element={<PrivacyPanel />} />
        <Route path="/settings/workspace" element={<WorkspacePanel />} />
        <Route path="/recovery/settings/team" element={<Has product="recovery"><ServicePage service="recovery" compact><RecoverySettings at="team"><WorkspacePanel /></RecoverySettings></ServicePage></Has>} />
        <Route path="/recovery/settings/privacy" element={<Has product="recovery"><ServicePage service="recovery" compact><RecoverySettings at="privacy"><PrivacyPanel /></RecoverySettings></ServicePage></Has>} />
        <Route path="/recovery/settings/cards" element={<Has product="recovery"><ServicePage service="recovery" compact><Cards /></ServicePage></Has>} />
        <Route path="/recovery/settings/style" element={<Has product="recovery"><ServicePage service="recovery" compact><Style /></ServicePage></Has>} />
        <Route path="/recovery/settings/bench" element={<Has product="recovery"><ServicePage service="recovery" compact><RecoverySettings at="bench"><BenchSettings /></RecoverySettings></ServicePage></Has>} />
        {/* the old addresses of the two settings pages */}
        <Route path="/recovery/cards" element={<Navigate to="/recovery/settings/cards" replace />} />
        <Route path="/recovery/style" element={<Navigate to="/recovery/settings/style" replace />} />
        <Route path="/recovery/report" element={<Has product="recovery"><ServicePage service="recovery" compact><Report /></ServicePage></Has>} />
        <Route path="/prior-auth" element={<Has product="prior_auth"><ServicePage service="prior_auth"><TodayPage /></ServicePage></Has>} />
        <Route path="/prior-auth/worklist" element={<Has product="prior_auth"><ServicePage service="prior_auth"><WorklistPage /></ServicePage></Has>} />
        <Route path="/prior-auth/worklist/:id" element={<Has product="prior_auth"><ServicePage service="prior_auth"><WorklistPage /></ServicePage></Has>} />
        <Route path="/prior-auth/live" element={<Has product="prior_auth"><ServicePage service="prior_auth"><LivePage /></ServicePage></Has>} />
        <Route path="/batches/:id" element={<ServicePage service="prior_auth"><BatchPage /></ServicePage>} />
        <Route path="/claims" element={<Has product="claims"><Claims /></Has>} />
        <Route path="/documentation" element={<Has product="documentation"><ServicePage service="documentation" actions={null}><DictationPage /></ServicePage></Has>} />
        <Route path="/documentation/codes" element={<Has product="documentation"><ServicePage service="documentation" actions={null}><Codes /></ServicePage></Has>} />
        <Route path="/insights" element={<Has product="insights"><ServicePage service="insights"><IntelligencePage /></ServicePage></Has>} />
        <Route path="/worklist" element={<OldWorklist />} />
        <Route path="/worklist/:id" element={<OldWorklist />} />
        <Route path="/files" element={<Navigate to="/prior-auth#intake" replace />} />
        <Route path="/live" element={<Navigate to="/prior-auth/live" replace />} />
        <Route path="/intelligence" element={<Navigate to="/insights" replace />} />
        <Route path="/dictation" element={<Navigate to="/documentation" replace />} />
        <Route path="/dictation/samples" element={<Navigate to="/admin/samples" replace />} />
        <Route path="/model" element={<Navigate to="/admin/model" replace />} />
        <Route path="/review" element={<Navigate to="/admin/names" replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppFrame>
  );
}

