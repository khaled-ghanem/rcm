import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { installChunkRecovery } from "./chunkRecovery";
import { AppErrorBoundary } from "./components/AppErrorBoundary";
import { AuthProvider } from "./auth";
import { LanguageProvider } from "../shared/i18n";
import "../shared/fonts";
import "../shared/styles.css";
import "../shared/site.css";

installChunkRecovery();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter basename={import.meta.env.BASE_URL.replace(/\/$/, "") || undefined}>
      <LanguageProvider>
        <AuthProvider>
          <AppErrorBoundary><App /></AppErrorBoundary>
        </AuthProvider>
      </LanguageProvider>
    </BrowserRouter>
  </StrictMode>,
);
