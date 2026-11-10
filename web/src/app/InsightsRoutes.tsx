import { Navigate, Route, Routes } from "react-router-dom";
import { AdminConsole, OwnerConsole } from "./routes/consoles";
import { AppFrame, personalRoutes } from "./routes/frame";
import { insightsRoutes } from "./routes/insights";

/*
 * The Denial Insights build (insights.teriaqhealth.com, shared/target.ts): the intelligence page with its answer-file
 * upload and the Denial X-ray, the person's own pages, and the console pages the insights profile publishes. "/" is
 * the service itself.
 */

export function OwnerRoutes() {
  return <OwnerConsole />;
}

export function AdminRoutes() {
  return <AdminConsole />;
}

export function AppRoutes() {
  return (
    <AppFrame>
      <Routes>
        <Route path="/" element={<Navigate to="/insights" replace />} />
        {personalRoutes()}
        {insightsRoutes()}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppFrame>
  );
}
