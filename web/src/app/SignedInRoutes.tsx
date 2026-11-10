import { canChange } from "../shared/roles";
import { Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import { useAuth } from "./auth";
import { CheckPanel } from "./components/claims/CheckPanel";
import { CodesPanel } from "./components/claims/CodesPanel";
import { ServicePage } from "./components/ServicePage";
import { AdminDemosPage } from "./pages/admin/AdminDemosPage";
import { BatchPage } from "./pages/BatchPage";
import { DictationPage } from "./pages/DictationPage";
import { DictationSamplesPage } from "./pages/DictationSamplesPage";
import { LivePage } from "./pages/LivePage";
import { ModelPage } from "./pages/ModelPage";
import { PayersPage } from "./pages/PayersPage";
import { ReviewPage } from "./pages/ReviewPage";
import { RulesPage } from "./pages/RulesPage";
import { TodayPage } from "./pages/TodayPage";
import { WorkspacePage } from "./pages/WorkspacePage";
import { WorklistPage } from "./pages/WorklistPage";
import { INTAKE, type FileType } from "../shared/templates";
import { AdminConsole, OwnerConsole } from "./routes/consoles";
import { AppFrame, Has, personalRoutes } from "./routes/frame";
import { insightsRoutes } from "./routes/insights";
import { recoveryRoutes } from "./routes/recovery";

/*
 * The suite (the "app" build, also the demo): every service, the admin console and the owner console, loaded after
 * sign-in (their own chunk), so the sign-in pages stay small and open fast. The single-service builds load
 * RecoveryRoutes or InsightsRoutes instead (shared/target.ts).
 */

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

export function OwnerRoutes() {
  return <OwnerConsole><Route path="demos" element={<AdminDemosPage />} /></OwnerConsole>;
}

export function AdminRoutes() {
  return (
    <AdminConsole>
      <Route path="demos" element={<Navigate to="/owner/demos" replace />} />
      <Route path="payers" element={<PayersPage />} />
      <Route path="rules" element={<RulesPage />} />
      <Route path="names" element={<ReviewPage />} />
      <Route path="samples" element={<DictationSamplesPage />} />
      <Route path="model" element={<ModelPage />} />
    </AdminConsole>
  );
}

export function AppRoutes() {
  return (
    <AppFrame>
      <Routes>
        <Route path="/" element={<WorkspacePage />} />
        <Route path="/upload" element={<UploadMoved />} />
        {personalRoutes()}
        {recoveryRoutes()}
        <Route path="/prior-auth" element={<Has product="prior_auth"><ServicePage service="prior_auth"><TodayPage /></ServicePage></Has>} />
        <Route path="/prior-auth/worklist" element={<Has product="prior_auth"><ServicePage service="prior_auth"><WorklistPage /></ServicePage></Has>} />
        <Route path="/prior-auth/worklist/:id" element={<Has product="prior_auth"><ServicePage service="prior_auth"><WorklistPage /></ServicePage></Has>} />
        <Route path="/prior-auth/live" element={<Has product="prior_auth"><ServicePage service="prior_auth"><LivePage /></ServicePage></Has>} />
        <Route path="/batches/:id" element={<ServicePage service="prior_auth"><BatchPage /></ServicePage>} />
        <Route path="/claims" element={<Has product="claims"><Claims /></Has>} />
        <Route path="/documentation" element={<Has product="documentation"><ServicePage service="documentation" actions={null}><DictationPage /></ServicePage></Has>} />
        <Route path="/documentation/codes" element={<Has product="documentation"><ServicePage service="documentation" actions={null}><Codes /></ServicePage></Has>} />
        {insightsRoutes()}
        <Route path="/worklist" element={<OldWorklist />} />
        <Route path="/worklist/:id" element={<OldWorklist />} />
        <Route path="/files" element={<Navigate to="/prior-auth#intake" replace />} />
        <Route path="/live" element={<Navigate to="/prior-auth/live" replace />} />
        <Route path="/dictation" element={<Navigate to="/documentation" replace />} />
        <Route path="/dictation/samples" element={<Navigate to="/admin/samples" replace />} />
        <Route path="/model" element={<Navigate to="/admin/model" replace />} />
        <Route path="/review" element={<Navigate to="/admin/names" replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppFrame>
  );
}
