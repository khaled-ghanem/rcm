import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../../../shared/api/client";
import { createApiKey, listApiKeys, revokeApiKey, type ApiKeyRow } from "../../../shared/api/live";
import { useAuth } from "../../auth";
import { useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";

/** Keys for hospital systems (the scoring and claim-check endpoints): made here, shown once, revoked here. */
export function ApiKeysPanel() {
  const { token } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const [keys, setKeys] = useState<ApiKeyRow[] | null>(null);
  const [name, setName] = useState("");
  const [made, setMade] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(() => {
    if (token) listApiKeys(token).then((r) => setKeys(r.keys)).catch(setError);
  }, [token]);
  useEffect(load, [load]);

  async function create() {
    if (!token || !name.trim()) return;
    try {
      const r = await createApiKey(token, name.trim());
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
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {made && (
        <div className="evidence" role="status" data-testid="live-new-key">
          <div><strong>{t("live.keys.once")}</strong><div><Ltr><code>{made}</code></Ltr></div></div>
          <button type="button" className="btn" onClick={() => void navigator.clipboard?.writeText(made)}>{t("rec.letter.copy")}</button>
        </div>
      )}
      <form className="filter-row" onSubmit={(e) => { e.preventDefault(); void create(); }}>
        <label className="field grow"><span>{t("live.keys.name")}</span><input value={name} onChange={(e) => setName(e.target.value)} dir="auto" /></label>
        <button type="submit" className="btn btn-primary" disabled={!name.trim()}>{t("live.keys.create")}</button>
      </form>
      {keys === null ? <Spinner label={t("common.loading")} /> : keys.length === 0 ? <p className="muted">{t("live.keys.none")}</p> : (
        <div className="table-wrap">
          <table>
            <thead><tr><th>{t("live.keys.name")}</th><th>{t("live.keys.prefix")}</th><th>{t("live.keys.lastUsed")}</th><th>{t("live.keys.state")}</th><th><span className="sr-only">{t("live.keys.revoke")}</span></th></tr></thead>
            <tbody>
              {keys.map((k) => (
                <tr key={k.id}>
                  <td dir="auto">{k.name}</td>
                  <td><Ltr><code>{k.prefix}…</code></Ltr></td>
                  <td>{k.last_used_at ? fmt.dateTime(k.last_used_at) : "-"}</td>
                  <td>{k.revoked_at ? <span className="status-chip pkg-rejected">{t("live.keys.revoked")}</span> : <span className="status-chip pkg-sent">{t("live.keys.active")}</span>}</td>
                  <td>{!k.revoked_at && <button type="button" className="btn" onClick={() => token && revokeApiKey(token, k.id).then(load).catch(setError)}>{t("live.keys.revoke")}</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

