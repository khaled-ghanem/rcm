import { enumLabel, useT, useTitle } from "../../shared/i18n";
import { Icon } from "../../shared/components/Icon";
import { useAuth } from "../auth";
import { MyMfaCard } from "../components/mfa/Mfa";

/** The signed-in person's own account: who they are here, and their two-step sign-in. */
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
      {me.mfa ? <MyMfaCard /> : <p className="muted"><Icon name="info" size={16} />{t("account.noAccount")}</p>}
    </section>
  );
}
