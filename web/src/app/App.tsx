import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Boot, ScrollTop } from "../shared/components/PageFrame";
import { inAdminConsole, useAuth } from "./auth";
import { InvitePage, SupportStartPage } from "./pages/InvitePage";
import { AskPage } from "./pages/AskPage";
import { SsoReturnPage } from "./components/sso/Sso";
import { LoginPage } from "./pages/LoginPage";
import { SERVICE } from "../shared/target";

// The suite loads every service; a single-service build only its own routes (the others are not in its bundle).
const routes = () => (SERVICE === "recovery" ? import("./RecoveryRoutes")
  : SERVICE === "insights" ? import("./InsightsRoutes") : import("./SignedInRoutes"));
const AppRoutes = lazy(() => routes().then((m) => ({ default: m.AppRoutes })));
const AdminRoutes = lazy(() => routes().then((m) => ({ default: m.AdminRoutes })));
const OwnerRoutes = lazy(() => routes().then((m) => ({ default: m.OwnerRoutes })));

function RequireSignIn({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const { pathname, search } = useLocation();
  if (status !== "ready") return <Navigate to={`/login?next=${encodeURIComponent(pathname + search)}`} replace />;
  return <>{children}</>;
}

function RequireAdmin({ children }: { children: ReactNode }) {
  const { status, me } = useAuth();
  const { pathname, search } = useLocation();
  if (status !== "ready" || !inAdminConsole(me)) return <Navigate to={`/admin/login?next=${encodeURIComponent(pathname + search)}`} replace />;
  return <>{children}</>;
}

/** Teriaq's owner console: the platform owner through the admin sign-in; a hospital's admin lands on their console. */
function RequireOwner({ children }: { children: ReactNode }) {
  const { status, me } = useAuth();
  const { pathname, search } = useLocation();
  if (status !== "ready" || !inAdminConsole(me)) return <Navigate to={`/admin/login?next=${encodeURIComponent(pathname + search)}`} replace />;
  if (!me?.platform_owner) return <Navigate to="/admin" replace />;
  return <>{children}</>;
}

/**
 * The platform (the subscribers' services): two sign-in doors, the owner console, the admin console, and the services. No marketing
 * here: the site is its own build (src/site), and "/" is the person's workspace.
 */
export default function App() {
  const { status } = useAuth();
  if (status === "loading") return <Boot />;
  return (
    <>
      <ScrollTop />
      <Routes>
        <Route path="/login" element={<LoginPage console="app" />} />
        <Route path="/admin/login" element={<LoginPage console="admin" />} />
        <Route path="/invite/:token" element={<InvitePage />} />
        {/* the doctor's link answers a Recovery question: not in the Insights build */}
        {SERVICE !== "insights" && <Route path="/ask/:token" element={<AskPage />} />}
        <Route path="/support" element={<SupportStartPage />} />
        <Route path="/sso" element={<SsoReturnPage />} />
        <Route path="/owner/*" element={<RequireOwner><Suspense fallback={<Boot />}><OwnerRoutes /></Suspense></RequireOwner>} />
        <Route path="/admin/*" element={<RequireAdmin><Suspense fallback={<Boot />}><AdminRoutes /></Suspense></RequireAdmin>} />
        <Route path="*" element={<RequireSignIn><Suspense fallback={<Boot />}><AppRoutes /></Suspense></RequireSignIn>} />
      </Routes>
    </>
  );
}
