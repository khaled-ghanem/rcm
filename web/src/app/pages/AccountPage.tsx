import { useState } from "react";
import { enumLabel, useT, useTitle } from "../../shared/i18n";
import { Icon } from "../../shared/components/Icon";
import { ErrorBanner } from "../../shared/components/Common";
import { errorMessage } from "../../shared/api/client";
import { signOutEverywhere } from "../../shared/api/mfa";
import { useAuth } from "../auth";
import { MyMfaCard } from "../components/mfa/Mfa";

/** Staying signed in (rcm.api.grants): the person ends every browser's sign-in when a device is lost or shared. */
function SessionsCard() {
  const t = useT();
  const { token, signOut } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  if (!token) return null;
  async function endAll() {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      await signOutEverywhere(token);
      signOut();
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }
  return (
    <section className="card adm-card" aria-labelledby="sessions-h" data-testid="sessions-card">
      <h2 id="sessions-h" className="card-title"><Icon name="lock" />{t("account.sessions.title")}</h2>
      <p className="muted small">{t("account.sessions.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      <span className="row-actions">
        <button type="button" className="btn btn-sm btn-outline" disabled={busy} onClick={() => void endAll()}>
          {t("account.sessions.button")}
        </button>
      </span>
    </section>
  );
}

/** The signed-in person's own account: who they are here, their two-step sign-in and their signed-in browsers. */
export function AccountPage() {
  const t = useT();
  const { me } = useAuth();
  useTitle(t("account.title"));
  if (!me) return null;
  return (
    <section aria-labelledby="acc-h" className="adm-page account-page">
      <h1 id="acc-h">{t("account.title")}</h1>
      <p className="lede">{t("account.lede")}</p>
      <section className="card adm-card" aria-label={t("account.who")}>
        <dl className="account-facts">
          <div><dt>{t("users.displayName")}</dt><dd><bdi>{me.name || me.user}</bdi></dd></div>
          <div><dt>{t("auth.username")}</dt><dd><bdi dir="ltr">{me.user}</bdi></dd></div>
          <div><dt>{t("users.role")}</dt><dd>{enumLabel(t, "role", me.role)}</dd></div>
          <div><dt>{t("adm.audit.hospital")}</dt><dd><bdi>{me.tenant_name ?? me.tenant_id}</bdi></dd></div>
        </dl>
      </section>
      {me.mfa ? <><MyMfaCard /><SessionsCard /></> : <p className="muted"><Icon name="info" size={16} />{t("account.noAccount")}</p>}
    </section>
  );
}
