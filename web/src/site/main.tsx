import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { LanguageProvider } from "../shared/i18n";
import SiteApp from "./SiteApp";
import "../shared/fonts";
// the CSS layers (docs/ARCHITECTURE.md, "Web app"): tokens, base, then the site's own
import "../shared/tokens.css";
import "../shared/base.css";
import "./site.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <LanguageProvider>
        <SiteApp />
      </LanguageProvider>
    </BrowserRouter>
  </StrictMode>,
);
