import { useState } from "react";
import { uploadClaimsFile, type UploadKind } from "../../../shared/api/claims";
import { errorMessage, LocalError } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";
import { Dropzone } from "../Dropzone";
import { useT, type MsgKey } from "../../../shared/i18n";

const FHIR = /\.(json|ndjson)$/i;
const TABLE = /\.(xlsx|csv)$/i;

/**
 * One drop for the claims data a service reads, loaded whole or not at all (rcm/claims/ingest.py). `table` is what an
 * Excel or CSV file holds; with `fhir`, a JSON file is read as the payers' NPHIES messages (ClaimResponse,
 * CommunicationRequest) instead, so the person never picks a "file type".
 */
export function ClaimsFileDrop({ table, fhir = false, onLoaded, title, hint, replaceable = false, compact = false }: {
  table: Exclude<UploadKind, "nphies">;
  fhir?: boolean;
  onLoaded?: (kind: UploadKind, result: Record<string, number | string>) => void;
  title?: string;
  hint?: string;
  /** Offer "replace what is loaded" (claims only). */
  replaceable?: boolean;
  compact?: boolean;
}) {
  const { token } = useAuth();
  const t = useT();
  const [replace, setReplace] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function load(file: File | undefined) {
    if (!token || !file) return;
    const kind: UploadKind | null = fhir && FHIR.test(file.name) ? "nphies" : TABLE.test(file.name) ? table : null;
    if (kind === null) {
      setError(new LocalError(fhir ? "intake.badType" : "upload.badType"));
      return;
    }
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const result = await uploadClaimsFile(token, kind, file, replace && kind === "claims");
      setDone(t(`data.done.${kind}` as MsgKey, result as Record<string, number>));
      onLoaded?.(kind, result);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`intake-drop${compact ? " is-compact" : ""}`} data-testid={`drop-${table}`}>
      <Dropzone onFile={(f) => void load(f)} disabled={busy || !token} title={title ?? t("up.drop")}
        hint={hint ?? t("up.dates")} accept={fhir ? ".json,.ndjson,.xlsx,.csv,application/json,application/fhir+json" : ".xlsx,.csv"} />
      {replaceable && (
        <label className="check-inline"><input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} /> {t("data.replace")}</label>
      )}
      {busy && <Spinner label={t("data.loading")} />}
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {done && <p className="banner banner-info" role="status" data-testid="drop-done">{done}</p>}
    </div>
  );
}
