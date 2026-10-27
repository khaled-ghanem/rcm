import { useCallback, useEffect, useState } from "react";
import {
  getHospitalSettings, listAudit, listSites, listSupportSessions,
  type HospitalSettings, type Site, type SupportSession,
} from "../../../shared/api/admin";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";
import { useT } from "../../../shared/i18n";
import { useAuth } from "../../auth";
import { SsoCard } from "../../components/sso/Sso";
import { AuditList, MfaPolicyCard, NetworkCard, SitesPanel, SupportAccessCard, useFailure } from "../../components/admin/AdminPanels";

/**
 * The hospital's branches and its security: the branches and their address ranges, whether sign-in is limited to them
 * (monitor first, then enforce; never locking the admin out), and whether Teriaq's support may open a session.
 */
export function AdminSecurityPage() {
  const t = useT();
  const { token, me } = useAuth();
  const { setError, message } = useFailure();
  const [settings, setSettings] = useState<HospitalSettings | null>(null);
  const [sites, setSites] = useState<Site[] | null>(null);
  const [sessions, setSessions] = useState<SupportSession[]>([]);
  const branchAdmin = me?.role === "branch_admin";  // their own branches only: the organization's security is the admin's
  const load = useCallback(() => {
    if (!token) return;
    getHospitalSettings(token).then(setSettings).catch(setError);
    listSites(token).then((r) => setSites(r.sites)).catch(setError);
    if (!me?.support && me?.role !== "branch_admin") listSupportSessions(token).then((r) => setSessions(r.sessions)).catch(setError);
  }, [token, me?.support, setError]);
  useEffect(load, [load]);
  if (!settings || !sites) return message ? <ErrorBanner message={message} /> : <Spinner label={t("common.loading")} />;
  const hasRanges = sites.some((s) => s.active && s.ip_ranges.length > 0);
  return (
    <section aria-labelledby="sec-h" className="adm-page">
      <h1 id="sec-h">{t("adm.security")}</h1>
      <p className="lede">{t("adm.security.lede")}</p>
      <ErrorBanner message={message} />
      <SitesPanel scope={{ kind: "admin" }} sites={sites} address={settings.address} onChanged={load} canAdd={!branchAdmin} />
      {!branchAdmin && (
        <>
          {settings.mfa && <MfaPolicyCard mfa={settings.mfa} onChanged={load} />}
          <SsoCard />
          <NetworkCard scope={{ kind: "admin" }} mode={settings.network.mode} address={settings.address} hasRanges={hasRanges} onChanged={load} />
          {!me?.support && (
            <SupportAccessCard allowed={settings.support.allowed} until={settings.support.until} sessions={sessions} onChanged={load} />
          )}
        </>
      )}
    </section>
  );
}

/** Who did what in this hospital: sign-ins, people, branches, settings, keys, Teriaq's support sessions. */
export function AdminActivityPage() {
  const t = useT();
  const { token } = useAuth();
  const load = useCallback((before?: number) => listAudit(token ?? "", { kind: "admin" }, before), [token]);
  return (
    <section aria-labelledby="act-h" className="adm-page">
      <h1 id="act-h">{t("adm.activity")}</h1>
      <p className="lede">{t("adm.activity.lede")}</p>
      <AuditList load={load} />
    </section>
  );
}
