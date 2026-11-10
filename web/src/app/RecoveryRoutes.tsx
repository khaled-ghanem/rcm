import { Navigate, Route, Routes } from "react-router-dom";
import { PayersPage } from "./pages/PayersPage";
import { AdminConsole, OwnerConsole } from "./routes/consoles";
import { AppFrame, personalRoutes } from "./routes/frame";
import { recoveryRoutes } from "./routes/recovery";

/*
 * The Denial Recovery build (recovery.teriaqhealth.com, shared/target.ts): Recovery's pages, the person's own pages,
 * and the console pages the recovery profile publishes (src/rcm/api/products.py). "/" is the service itself.
 */

export function OwnerRoutes() {
  return <OwnerConsole />;
}

export function AdminRoutes() {
  return <AdminConsole><Route path="payers" element={<PayersPage />} /></AdminConsole>;
}

export function AppRoutes() {
  return (
    <AppFrame>
      <Routes>
        <Route path="/" element={<Navigate to="/recovery" replace />} />
        {personalRoutes()}
        {recoveryRoutes()}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppFrame>
  );
}
