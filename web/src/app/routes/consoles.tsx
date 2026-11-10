import type { ReactNode } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { PrivacyPanel } from "../components/workspace/PrivacyPanel";
import { WorkspacePanel } from "../components/workspace/WorkspacePanel";
import { AccountPage } from "../pages/AccountPage";
import { AdminHome, AdminLayout } from "../pages/admin/AdminLayout";
import { AdminActivityPage, AdminSecurityPage } from "../pages/admin/AdminSecurityPage";
import { AdminSubscriptionPage } from "../pages/admin/AdminSubscriptionPage";
import { AdminUsersPage } from "../pages/admin/AdminUsersPage";
import { OwnerTenantsPage } from "../pages/admin/OwnerTenantsPage";
import { OwnerActivityPage, OwnerHospitalPage, OwnerLayout } from "../pages/owner/OwnerPages";
import { OwnerPricingPage } from "../pages/owner/OwnerPricingPage";

/*
 * The two consoles, with the pages every profile publishes (the shared administration, src/rcm/api/products.py);
 * each build adds its services' own pages as children.
 */

/** Teriaq's owner console (docs/ARCHITECTURE.md, "Owner console and organization admin"): hospitals, each hospital's page, pricing, the console's own activity. */
export function OwnerConsole({ children }: { children?: ReactNode }) {
  return (
    <OwnerLayout>
      <Routes>
        <Route index element={<OwnerTenantsPage />} />
        <Route path="hospitals/:id" element={<OwnerHospitalPage />} />
        <Route path="pricing" element={<OwnerPricingPage />} />
        <Route path="activity" element={<OwnerActivityPage />} />
        <Route path="account" element={<AccountPage />} />
        {children}
        <Route path="*" element={<Navigate to="/owner" replace />} />
      </Routes>
    </OwnerLayout>
  );
}

/** An organization's admin console: people, team, privacy, subscription, security, activity, account. */
export function AdminConsole({ children }: { children?: ReactNode }) {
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
        <Route path="tenants" element={<Navigate to="/owner" replace />} />
        {children}
        <Route path="*" element={<Navigate to="/admin" replace />} />
      </Routes>
    </AdminLayout>
  );
}
