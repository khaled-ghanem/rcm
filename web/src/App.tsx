import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { useState } from "react";
import { useAuth } from "./auth";
import { ErrorBanner, Spinner } from "./components/Common";
import { UploadPage } from "./pages/UploadPage";
import { ScorePage } from "./pages/ScorePage";
import { ModelPage } from "./pages/ModelPage";

function TokenGate() {
  const { setToken, error } = useAuth();
  const [value, setValue] = useState("");
  return (
    <form
      className="gate"
      onSubmit={(e) => {
        e.preventDefault();
        setToken(value);
      }}
    >
      <h1>Sign in</h1>
      <p className="lede">The dev token service is not available. Paste a JWT to continue.</p>
      <ErrorBanner message={error} />
      <div className="field">
        <label htmlFor="jwt">Access token (JWT)</label>
        <textarea id="jwt" rows={4} value={value} onChange={(e) => setValue(e.target.value)} required />
      </div>
      <button type="submit" className="btn btn-primary">Use token</button>
    </form>
  );
}

export default function App() {
  const { status, me } = useAuth();
  return (
    <>
      <header className="topbar">
        <span className="brand">Claims Review</span>
        <nav aria-label="Main">
          <NavLink to="/" end>Upload</NavLink>
          <NavLink to="/claim">Single claim</NavLink>
          <NavLink to="/model">Model</NavLink>
        </nav>
        {me && <span className="who muted">{me.user} / {me.tenant_id} / {me.role}</span>}
      </header>
      <main>
        {status === "loading" && <Spinner label="Signing in" />}
        {status === "needs_token" && <TokenGate />}
        {status === "ready" && (
          <Routes>
            <Route path="/" element={<UploadPage />} />
            <Route path="/claim" element={<ScorePage />} />
            <Route path="/model" element={<ModelPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        )}
      </main>
    </>
  );
}
