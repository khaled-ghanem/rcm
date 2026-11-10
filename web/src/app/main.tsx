import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { installChunkRecovery } from "./chunkRecovery";
import { AppErrorBoundary } from "./components/AppErrorBoundary";
import { AuthProvider } from "./auth";
import { LanguageProvider } from "../shared/i18n";
import "../shared/fonts";
// the CSS layers (docs/ARCHITECTURE.md, "Web app"): tokens, base, then the platform's own (also recovery and insights)
import "../shared/tokens.css";
import "../shared/base.css";
import "./app.css";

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
