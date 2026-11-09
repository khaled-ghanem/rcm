import { listSites, type Site } from "../../../shared/api/admin";
import { useCallback, useEffect, useState } from "react";
import { workspaceError, useWorkspaceText } from "../workspace/text";
import { json, errorMessage } from "../../../shared/api/client";
import { createApiKey, listApiKeys, revokeApiKey, type ApiKeyRow } from "../../../shared/api/live";
import { useAuth } from "../../auth";
import { useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";

/** Keys for hospital systems (the scoring and claim-check endpoints): made here, shown once, revoked here. */
export function ApiKeysPanel() {
  const { token, me } = useAuth();
  const t = useT();
  const w = useWorkspaceText();
  const available = (me?.products ?? []).filter((s) => ["prior_auth", "claims", "documentation"].includes(s));
  const [sites, setSites] = useState<Site[]>([]);
  const [site, setSite] = useState("");
  const [scope, setScope] = useState("");
  const [expires, setExpires] = useState("");
  const [provider, setProvider] = useState("");
  const [usage, setUsage] = useState<{ period: string; services: { service: "prior_auth" | "claims"; used: number; reserved: number; monthly_limit: number | null }[] } | null>(null);
  const fmt = useFmt();
  const [keys, setKeys] = useState<ApiKeyRow[] | null>(null);
  const [name, setName] = useState("");
  const [made, setMade] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(() => {
    if (token) {
      listSites(token).then((r) => setSites(r.sites)).catch(setError);
      listApiKeys(token).then((r) => setKeys(r.keys)).catch(setError);
      json<NonNullable<typeof usage>>("/v1/admin/api-usage", undefined, token).then(setUsage).catch(setError);
    }
  }, [token]);
  useEffect(load, [load]);

  async function create() {
    if (!token || !name.trim()) return;
    try {
      const r = await createApiKey(token, name.trim(), "operator", { services: [scope || available[0]], ...(site ? { site_id: Number(site) } : {}), ...(expires ? { expires_at: expires + "T23:59:59Z" } : {}), ...(provider.trim() ? { provider_id: provider.trim() } : {}) });
      setMade(r.key);
      setName("");
      load();
    } catch (e) {
      setError(e);
    }
  }

  return (
    <section className="panel" aria-labelledby="keys-h" data-testid="live-keys">
      <h2 id="keys-h">{t("live.keys.title")}</h2>
      <p className="muted small">{t("live.keys.lede")}</p>
      <ErrorBanner message={error == null ? null : workspaceError(error, t.lang === "ar") ?? errorMessage(error, t)} />
      {made && (
        <div className="evidence" role="status" data-testid="live-new-key">
          <div><strong>{t("live.keys.once")}</strong><div><Ltr><code>{made}</code></Ltr></div></div>
          <button type="button" className="btn" onClick={() => void navigator.clipboard?.writeText(made)}>{t("rec.letter.copy")}</button>
        </div>
      )}
      <p className="muted small">{w("keyHint")}</p>
      <form className="filter-row" onSubmit={(e) => { e.preventDefault(); void create(); }}>
        <label className="field grow"><span>{t("live.keys.name")}</span><input value={name} onChange={(e) => setName(e.target.value)} dir="auto" /></label>
        <label className="field"><span>{w("service")}</span><select value={scope || available[0] || ""} onChange={(e) => setScope(e.target.value)}>{available.map((s) => <option key={s} value={s}>{s === "documentation" ? w("documentation") : w(s as "prior_auth" | "claims")}</option>)}</select></label>
        {sites.length > 0 && <label className="field"><span>{t("adm.branches")}</span><select value={site} onChange={(e) => setSite(e.target.value)}><option value="">{t("adm.branches.allShort")}</option>{sites.filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>}
        <label className="field"><span>{w("expires")}</span><input type="date" value={expires} onChange={(e) => setExpires(e.target.value)} required /></label>
        <label className="field"><span>{w("provider")}</span><input value={provider} onChange={(e) => setProvider(e.target.value)} maxLength={100} /></label>
        <button type="submit" className="btn btn-primary" disabled={!name.trim() || !available.length || !expires}>{t("live.keys.create")}</button>
      </form>
      {keys === null ? <Spinner label={t("common.loading")} /> : keys.length === 0 ? <p className="muted">{t("live.keys.none")}</p> : (
        <div className="table-wrap">
          <table>
            <thead><tr><th>{t("live.keys.name")}</th><th>{t("live.keys.prefix")}</th><th>{w("service")}</th><th>{w("provider")}</th><th>{w("expires")}</th><th>{t("live.keys.lastUsed")}</th><th>{t("live.keys.state")}</th><th><span className="sr-only">{t("live.keys.revoke")}</span></th></tr></thead>
            <tbody>
              {keys.map((k) => (
                <tr key={k.id}>
                  <td dir="auto">{k.name}</td>
                  <td><Ltr><code>{k.prefix}…</code></Ltr></td>
                  <td>{k.services?.map((s) => s === "documentation" ? w("documentation") : w(s as "prior_auth" | "claims")).join("، ")}</td><td dir="ltr">{k.provider_id || "-"}</td><td>{k.expires_at ? fmt.dateTime(k.expires_at) : "-"}</td>
                  <td>{k.last_used_at ? fmt.dateTime(k.last_used_at) : "-"}</td>
                  <td>{k.revoked_at || (k.expires_at && new Date(k.expires_at).getTime() <= Date.now()) ? <span className="status-chip pkg-rejected">{k.revoked_at ? t("live.keys.revoked") : w("expired")}</span> : <span className="status-chip pkg-sent">{t("live.keys.active")}</span>}</td>
                  <td>{!k.revoked_at && <button type="button" className="btn" onClick={() => token && revokeApiKey(token, k.id).then(load).catch(setError)}>{t("live.keys.revoke")}</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {usage && <><h3>{w("usage")} <small dir="ltr">{usage.period}</small></h3><div className="table-wrap"><table><thead><tr><th>{w("service")}</th><th>{w("used")}</th><th>{w("reserved")}</th><th>{w("limit")}</th></tr></thead><tbody>{usage.services.map((u) => <tr key={u.service}><td>{w(u.service)}</td><td>{u.used}</td><td>{u.reserved}</td><td>{u.monthly_limit ?? w("unlimited")}</td></tr>)}</tbody></table></div></>}
    </section>
  );
}

