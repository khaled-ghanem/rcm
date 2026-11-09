import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { AuthProvider } from "../app/auth";
import { installChunkRecovery } from "../app/chunkRecovery";
import { AppErrorBoundary } from "../app/components/AppErrorBoundary";
import { LanguageProvider } from "../shared/i18n";
import "../shared/fonts";
import "../shared/styles.css";
import "../shared/site.css";
import "./control.css";
import ControlApp from "./App";

installChunkRecovery();
createRoot(document.getElementById("root")!).render(<StrictMode><BrowserRouter>
  <LanguageProvider><AuthProvider><AppErrorBoundary><ControlApp /></AppErrorBoundary></AuthProvider></LanguageProvider>
</BrowserRouter></StrictMode>);
