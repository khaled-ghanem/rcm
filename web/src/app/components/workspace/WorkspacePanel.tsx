import { useEffect, useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { json, errorMessage } from "../../../shared/api/client";
import { useT } from "../../../shared/i18n";
import { useAuth } from "../../auth";
import { AdminUsersPage } from "../../pages/admin/AdminUsersPage";
import { workspaceError, useWorkspaceText } from "./text";

type Workspace = { id: string; name: string; role: string; owner: { id: number; name: string } | null; members: number };
export function WorkspacePanel() {
  const { token, me } = useAuth();
  const t = useWorkspaceText(); const common = useT();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [nonce, setNonce] = useState(0); const [busy, setBusy] = useState(false); const [error, setError] = useState<unknown>(null);
  useEffect(() => { const ctl = new AbortController(); if (token) void json<Workspace>("/v1/workspace", { signal: ctl.signal }, token).then(setWorkspace).catch((e) => { if (!ctl.signal.aborted) setError(e); }); return () => ctl.abort(); }, [token, nonce]);
  if (me?.role !== "admin" || me.support) return <Navigate to="/account" replace />;
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = event.currentTarget; setBusy(true); setError(null);
    const data = Object.fromEntries(new FormData(form).entries());
    const body = { ...data, mfa_code: data.mfa_code || null, ...(data.account_id ? { account_id: Number(data.account_id) } : {}) };
    try { await json(`/v1/workspace/${workspace?.owner ? "transfer" : "claim-ownership"}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, token!); form.reset(); setNonce((n) => n + 1); }
    catch (e) { setError(e); } finally { setBusy(false); }
  }
  return <div className="workspace-settings"><p className="muted">{t("teamHint")}</p>
    {error != null && <p role="alert">{workspaceError(error, common.lang === "ar") ?? errorMessage(error, common)}</p>}
    {workspace ? <section className="panel"><h3>{workspace.name}</h3><p>{t("owner")}: <strong>{workspace.owner?.name ?? t("noOwner")}</strong></p><p>{t("members")}: {workspace.members}</p><code dir="ltr">{workspace.id}</code>
      <p className="muted">{t("ownershipHint")}</p>{(!workspace.owner || workspace.role === "owner") && <details><summary>{t(workspace.owner ? "transfer" : "claim")}</summary><form className="workspace-form" onSubmit={(e) => void submit(e)}>
        {workspace.owner && <label>{t("target")}<input name="account_id" type="number" min="1" required /></label>}
        <label>{t("confirm")}<input name="confirm" dir="ltr" required autoComplete="off" /></label>
        <label>{t("password")}<input name="password" type="password" autoComplete="current-password" required /></label>
        <label>{t("mfa")}<input name="mfa_code" dir="ltr" inputMode="numeric" autoComplete="one-time-code" /></label>
        <button className="btn" disabled={busy}>{t(workspace.owner ? "transfer" : "claim")}</button>
      </form></details>}</section> : <p role="status">{t("loading")}</p>}
    <AdminUsersPage />
  </div>;
}
