import type { ReactNode } from "react";
import { Navigate, Route } from "react-router-dom";
import { SkipLink } from "../../shared/components/PageFrame";
import { productsOf, type Product } from "../../shared/products";
import { SERVICE } from "../../shared/target";
import { useT } from "../../shared/i18n";
import { useAuth } from "../auth";
import { AppFooter } from "../components/AppFooter";
import { AppHeader } from "../components/AppHeader";
import { BranchKeyed, BranchProvider } from "../components/Branch";
import { SubscriptionBanner } from "../components/SubscriptionBanner";
import { PrivacyPanel } from "../components/workspace/PrivacyPanel";
import { WorkspacePanel } from "../components/workspace/WorkspacePanel";
import { AccountPage } from "../pages/AccountPage";

/*
 * The pieces every platform build shares (the suite and the single-service builds, shared/target.ts): the signed-in
 * frame, the service guard, and the person's own pages.
 */

/** In a demo key's own trial space: what is uploaded is kept and Teriaq sees it, so only test files belong here. */
function TrialBanner() {
  const t = useT();
  const { me } = useAuth();
  if (!me?.trial_space) return null;
  return <p className="note-box trial-banner" role="note" data-testid="trial-banner">{t("trial.banner")}</p>;
}

/** The signed-in frame: the same header, solid, and a slim footer. */
export function AppFrame({ children }: { children: ReactNode }) {
  return (
    <BranchProvider>
      <div className="site app-shell">
        <SkipLink />
        <AppHeader />
        <SubscriptionBanner />
        <TrialBanner />
        <main id="main" className="site-main"><BranchKeyed>{children}</BranchKeyed></main>
        <AppFooter />
      </div>
    </BranchProvider>
  );
}

/**
 * A service the tenant does not have is never shown: its paths go to the home page. A single-service build has no
 * other page to send them to ("/" is the service); there the API refuses the data and the subscription banner says why.
 */
export function Has({ product, children }: { product: Product; children: ReactNode }) {
  const { me } = useAuth();
  if (!SERVICE && !productsOf(me?.products).includes(product)) return <Navigate to="/" replace />;
  return <>{children}</>;
}

/** The person's account and the organization's team and privacy pages, in every platform build. */
export function personalRoutes() {
  return (
    <>
      <Route path="/account" element={<AccountPage />} />
      <Route path="/settings/privacy" element={<PrivacyPanel />} />
      <Route path="/settings/workspace" element={<WorkspacePanel />} />
    </>
  );
}
