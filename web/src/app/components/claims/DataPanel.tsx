import { useState } from "react";
import { uploadClaimsFile, uploadDoneKeys, type UploadKind } from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { useT, type MsgKey } from "../../../shared/i18n";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";

const KINDS: UploadKind[] = ["claims", "approvals", "coverage"];

function UploadCard({ kind, canEdit, onLoaded }: { kind: UploadKind; canEdit: boolean; onLoaded: () => void }) {
  const { token } = useAuth();
  const t = useT();
  const [file, setFile] = useState<File | null>(null);
  const [replace, setReplace] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const label = t(`data.kind.${kind}` as MsgKey);

  async function load() {
    if (!token || !file) return;
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const r = await uploadClaimsFile(token, kind, file, replace);
      setDone(uploadDoneKeys(kind, r).map((m) => t(m.key as MsgKey, m.values)).join(" "));
      onLoaded();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel upload-card" aria-labelledby={`data-${kind}`} data-testid={`data-${kind}`}>
      <h3 id={`data-${kind}`}>{label}</h3>
      <p className="muted small" dir="auto">{t(`data.cols.${kind}` as MsgKey)}</p>
      <label className="field">
        <span className="sr-only">{t("data.file", { kind: label })}</span>
        <input type="file" accept=".csv,.xlsx" disabled={!canEdit} onChange={(e) => { setFile(e.target.files?.[0] ?? null); setDone(null); }} />
      </label>
      {kind === "claims" && (
        <label className="check-inline"><input type="checkbox" checked={replace} disabled={!canEdit} onChange={(e) => setReplace(e.target.checked)} /> {t("data.replace")}</label>
      )}
      <div className="row-actions">
        <button type="button" className="btn btn-primary" disabled={!canEdit || !file || busy} onClick={() => void load()}>{t("data.upload")}</button>
      </div>
      {busy && <Spinner label={t("data.loading")} />}
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {done && <p className="ok-note" role="status">{done}</p>}
    </section>
  );
}

/** Load the hospital's claims (with answers when they exist), its approvals and its members' coverage. */
export function DataPanel({ canEdit, onLoaded }: { canEdit: boolean; onLoaded: () => void }) {
  const t = useT();
  return (
    <section aria-labelledby="data-h">
      <h2 id="data-h">{t("data.title")}</h2>
      <p className="lede">{t("data.lede")}</p>
      {!canEdit && <p className="muted">{t("data.readOnly")}</p>}
      <div className="upload-grid">
        {KINDS.map((k) => <UploadCard key={k} kind={k} canEdit={canEdit} onLoaded={onLoaded} />)}
      </div>
    </section>
  );
}
