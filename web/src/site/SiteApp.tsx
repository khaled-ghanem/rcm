import type { ReactNode } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { ScrollTop, SkipLink } from "../shared/components/PageFrame";
import { SiteFooter } from "./components/SiteFooter";
import { SiteHeader } from "./components/SiteHeader";
import { WhatsAppFloat } from "./components/WhatsApp";
import { BookPage } from "./pages/BookPage";
import { HomePage } from "./pages/HomePage";
import { LegalPage } from "./pages/LegalPage";
import { SignInPage } from "./pages/SignInPage";
import { ServiceIntroPage } from "./pages/ServiceIntroPage";

function Frame({ children }: { children: ReactNode }) {
  return (
    <div className="site">
      <SkipLink />
      <SiteHeader />
      <main id="main" className="site-main">{children}</main>
      <SiteFooter />
      <WhatsAppFloat />
    </div>
  );
}

/**
 * The marketing site: the home page, an introduction per service, booking a demo, and the privacy policy and terms. No sign-in here; signing in
 * and the services live on each service's own host, listed on /signin. Static files that call no API (site.config.ts
 * holds the public settings): Cloudflare Pages serves it (.github/workflows/pages.yml).
 */
export default function SiteApp() {
  return (
    <>
      <ScrollTop />
      <Frame>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/services/:slug" element={<ServiceIntroPage />} />
          <Route path="/book" element={<BookPage />} />
          <Route path="/privacy" element={<LegalPage kind="privacy" />} />
          <Route path="/terms" element={<LegalPage kind="terms" />} />
          <Route path="/signin" element={<SignInPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Frame>
    </>
  );
}
