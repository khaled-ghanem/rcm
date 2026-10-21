import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { useState } from "react";
import { useAuth } from "./auth";
import { ErrorBanner, Ltr, Spinner } from "./components/Common";
import { LanguageToggle } from "./components/LanguageToggle";
import { useT } from "./i18n";
import { UploadPage } from "./pages/UploadPage";
import { BatchPage } from "./pages/BatchPage";
import { ModelPage } from "./pages/ModelPage";
import { ReviewPage } from "./pages/ReviewPage";

function TokenGate() {
  const { setToken, error } = useAuth();
  const t = useT();
  const [value, setValue] = useState("");
  return (
    <form
      className="gate"
      onSubmit={(e) => {
        e.preventDefault();
        setToken(value);
      }}
    >
      <h1>{t("gate.title")}</h1>
      <p className="lede">{t("gate.lede")}</p>
      <ErrorBanner message={error} />
      <div className="field">
        <label htmlFor="jwt">{t("gate.label")}</label>
        <textarea id="jwt" dir="ltr" rows={4} value={value} onChange={(e) => setValue(e.target.value)} required />
      </div>
      <button type="submit" className="btn btn-primary">{t("gate.submit")}</button>
    </form>
  );
}

export default function App() {
  const { status, me } = useAuth();
  const t = useT();
  return (
    <>
      <header className="topbar">
        <span className="brand">{t("app.title")}</span>
        <nav aria-label={t("nav.label")}>
          <NavLink to="/" end>{t("nav.upload")}</NavLink>
          <NavLink to="/model">{t("nav.model")}</NavLink>
          <NavLink to="/review">{t("nav.review")}</NavLink>
        </nav>
        {me && (
          <span className="who muted">
            <Ltr>{me.user} / {me.tenant_id} / {me.role}</Ltr>
          </span>
        )}
        <LanguageToggle />
      </header>
      <main>
        {status === "loading" && <Spinner label={t("common.signingIn")} />}
        {status === "needs_token" && <TokenGate />}
        {status === "ready" && (
          <Routes>
            <Route path="/" element={<UploadPage />} />
            <Route path="/batches/:id" element={<BatchPage />} />
            <Route path="/model" element={<ModelPage />} />
            <Route path="/review" element={<ReviewPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        )}
      </main>
    </>
  );
}
