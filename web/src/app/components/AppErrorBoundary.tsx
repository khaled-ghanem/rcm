import { Component, useEffect, useRef, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { useT } from "../../shared/i18n";
import { useAuth } from "../auth";

function LoadFailure({ reset }: { reset: () => void }) {
  const t = useT();
  const { signOut } = useAuth();
  const navigate = useNavigate();
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => { title.current?.focus(); }, []);
  return <main className="page app-load-error" role="alert">
    <h1 ref={title} tabIndex={-1}>{t("app.loadError.title")}</h1>
    <p className="lede">{t("app.loadError.lede")}</p>
    <div className="row-actions">
      <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>{t("app.loadError.reload")}</button>
      <button type="button" className="btn" onClick={() => { signOut(); reset(); navigate("/login", { replace: true }); }}>{t("app.loadError.signIn")}</button>
    </div>
  </main>;
}

/** A route or deferred module failure must leave a usable recovery screen instead of an empty root. */
export class AppErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <LoadFailure reset={() => this.setState({ failed: false })} /> : this.props.children;
  }
}
