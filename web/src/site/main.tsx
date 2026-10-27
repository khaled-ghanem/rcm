import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { LanguageProvider } from "../shared/i18n";
import SiteApp from "./SiteApp";
import "../shared/fonts";
import "../shared/styles.css";
import "../shared/site.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <LanguageProvider>
        <SiteApp />
      </LanguageProvider>
    </BrowserRouter>
  </StrictMode>,
);
