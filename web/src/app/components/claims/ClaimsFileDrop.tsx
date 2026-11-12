import { useState } from "react";
import { previewClaimsFile, uploadClaimsFile, uploadDoneKeys, type ColumnChoice, type MappingPreview, type UploadKind } from "../../../shared/api/claims";
import { errorMessage, LocalError } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";
import { Dropzone } from "../Dropzone";
import { ColumnMapper } from "./ColumnMapper";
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
  // a sheet in another layout: the mapper's proposal waits for the person (the file is kept here, never stored)
  const [asking, setAsking] = useState<{ file: File; preview: MappingPreview } | null>(null);

  async function send(kind: UploadKind, file: File, choice?: ColumnChoice) {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      const result = await uploadClaimsFile(token, kind, file, replace && kind === "claims", choice);
      setDone(uploadDoneKeys(kind, result).map((m) => t(m.key as MsgKey, m.values)).join(" "));
      setAsking(null);
      onLoaded?.(kind, result);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function load(file: File | undefined) {
    if (!token || !file) return;
    const kind: UploadKind | null = fhir && FHIR.test(file.name) ? "nphies" : TABLE.test(file.name) ? table : null;
    if (kind === null) {
      setError(new LocalError(fhir ? "intake.badType" : "upload.badType"));
      return;
    }
    setDone(null);
    setAsking(null);
    if (kind === "nphies") return send(kind, file);
    setBusy(true);
    setError(null);
    let preview: MappingPreview;
    try {
      preview = await previewClaimsFile(token, kind, file);
    } catch (e) {
      setError(e);
      setBusy(false);
      return;
    }
    setBusy(false);
    // our template or a layout confirmed before: no question (and an answer without the mapper's fields too)
    if (preview.ready || !Array.isArray(preview.fields)) return send(kind, file);
    setAsking({ file, preview });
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
      {asking && (
        <ColumnMapper preview={asking.preview} fileName={asking.file.name} busy={busy}
          onConfirm={(choice) => void send(asking.preview.kind, asking.file, choice)} onCancel={() => setAsking(null)} />
      )}
      {done && <p className="banner banner-info" role="status" data-testid="drop-done">{done}</p>}
    </div>
  );
}
