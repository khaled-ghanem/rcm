import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { AuthProvider } from "../app/auth";
import { installChunkRecovery } from "../app/chunkRecovery";
import { AppErrorBoundary } from "../app/components/AppErrorBoundary";
import { LanguageProvider } from "../shared/i18n";
import "../shared/fonts";
// the CSS layers (docs/ARCHITECTURE.md, "Web app"): tokens, base, the platform's (sign-in, two-step, consoles), Control's
import "../shared/tokens.css";
import "../shared/base.css";
import "../app/app.css";
import "./control.css";
import ControlApp from "./App";

installChunkRecovery();
createRoot(document.getElementById("root")!).render(<StrictMode><BrowserRouter>
  <LanguageProvider><AuthProvider><AppErrorBoundary><ControlApp /></AppErrorBoundary></AuthProvider></LanguageProvider>
</BrowserRouter></StrictMode>);
