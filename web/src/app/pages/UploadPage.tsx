import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  checkMapping,
  errorMessage,
  getBatch,
  getBatches,
  LocalError,
  uploadBatch,
  type BatchListItem,
  type BatchStatus,
  type MappingCheck,
} from "../../shared/api/client";
import { useAuth } from "../auth";
import { ErrorBanner, Spinner } from "../../shared/components/Common";
import { Dropzone } from "../components/Dropzone";
import { MappingPanel, SavedMappings } from "../components/MappingPanel";
import { enumLabel, useLang, useT } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";

type Phase = "idle" | "checking" | "mapping" | "uploading" | "processing" | "done" | "failed";

/** Files checked earlier by this tenant, newest first, each linking to its result page. */
export function RecentFiles() {
  const { token } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const [items, setItems] = useState<BatchListItem[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!token) return;
    let live = true;
    getBatches(token)
      .then((r) => live && setItems(r.batches))
      .catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [token]);

  // The list is a convenience: when it cannot be loaded the section is left out.
  if (failed) return null;
  return (
    <section className="recent" aria-labelledby="recent-h" data-testid="recent-files">
      <h2 id="recent-h">{t("upload.recent")}</h2>
      {items === null && <Spinner label={t("upload.recentLoading")} />}
      {items?.length === 0 && <p className="muted">{t("upload.recentEmpty")}</p>}
      {items && items.length > 0 && (
        <ul className="recent-list">
          {items.map((b) => (
            <li key={b.batch_id} className="recent-item" data-testid="recent-item">
              <div className="recent-main">
                <span className="recent-name" dir="auto">{b.filename}</span>
                <span className="muted small">
                  {fmt.dateTime(b.created_at)}
                  {b.rows_total != null && <> · {t("batch.rows", { rows: fmt.num(b.rows_total) })}</>}
                </span>
              </div>
              <span className={`status-chip status-${b.status}`} data-testid="status-chip">{enumLabel(t, "status", b.status)}</span>
              <Link className="btn" to={`/batches/${encodeURIComponent(b.batch_id)}`} aria-label={t("upload.openFile", { filename: b.filename })}>
                {t("upload.open")}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The requests-file flow: names pre-check, upload, progress, then the result page. `embedded`: inside the upload centre. */
export function UploadPage({ pollMs = 2000, embedded = false }: { pollMs?: number; embedded?: boolean }) {
  const { token } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const navigate = useNavigate();
  const [phase, setPhase] = useState<Phase>("idle");
  const [batch, setBatch] = useState<BatchStatus | null>(null);
  // Raw error, translated at render so it follows the current language.
  const [error, setError] = useState<unknown>(null);
  const lastFile = useRef<File | null>(null);
  const [unresolved, setUnresolved] = useState<MappingCheck["unresolved"]>([]);
  const [matchedLines, setMatchedLines] = useState<number | null>(null);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  function poll(id: string) {
    if (!token) return;
    getBatch(token, id)
      .then((b) => {
        setBatch(b);
        if (b.status === "done") {
          setPhase("done");
          navigate(`/batches/${encodeURIComponent(id)}`);
        }
        else if (b.status === "failed") {
          setPhase("failed");
          setError(b.error ? new Error(b.error) : new LocalError("upload.batchFailed"));
        } else timer.current = window.setTimeout(() => poll(id), pollMs);
      })
      .catch((e) => {
        setPhase("failed");
        setError(e);
      });
  }

  /** Pick a file: check its names first (advisory), then score it, or let the operator map names. */
  async function start(file: File | undefined) {
    if (!file || !token) return;
    if (!/\.(xlsx|csv)$/i.test(file.name)) {
      setError(new LocalError("upload.badType"));
      return;
    }
    window.clearTimeout(timer.current);
    lastFile.current = file;
    setError(null);
    setBatch(null);
    setUnresolved([]);
    setMatchedLines(null);
    setPhase("checking");
    let check: MappingCheck | null = null;
    try {
      const r = await checkMapping(token, file);
      check = Array.isArray(r?.unresolved) ? r : null;
    } catch {
      check = null; // the name check is advisory: any failure falls through to a normal upload
    }
    if (check && check.unresolved.length > 0) {
      setUnresolved(check.unresolved);
      setPhase("mapping");
      return;
    }
    setMatchedLines(check ? check.matched_lines : null);
    await submit(file);
  }

  async function submit(file: File | undefined) {
    if (!file || !token) return;
    setError(null);
    setPhase("uploading");
    try {
      const r = await uploadBatch(token, file, lang);
      setPhase("processing");
      poll(r.batch_id);
    } catch (e) {
      setPhase("failed");
      setError(e);
    }
  }

  const busy = phase === "checking" || phase === "uploading" || phase === "processing";
  const pct =
    batch?.rows_total && batch.rows_done != null ? Math.round((batch.rows_done / batch.rows_total) * 100) : null;

  return (
    <section aria-labelledby={embedded ? undefined : "upload-h"} className={embedded ? undefined : "page-narrow"}>
      {!embedded && <h1 id="upload-h">{t("upload.title")}</h1>}
      {!embedded && <p className="lede">{t("upload.lede")}</p>}

      <Dropzone onFile={(f) => void start(f)} disabled={busy || !token} title={embedded ? t("up.drop") : undefined} />

      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />

      {phase === "checking" && <Spinner label={t("upload.checking")} />}
      {phase === "mapping" && (
        <MappingPanel unresolved={unresolved} onScore={() => void submit(lastFile.current ?? undefined)} />
      )}
      {phase === "uploading" && <Spinner label={t("upload.uploading")} />}
      {(phase === "processing" || phase === "done") && matchedLines != null && matchedLines > 0 && (
        <p className="muted small" data-testid="matched-note">{t("upload.allMatched", { lines: matchedLines })}</p>
      )}
      {phase === "processing" && (
        <div className="status-block" role="status">
          <Spinner label={batch?.filename ? t("upload.scoringFile", { filename: batch.filename }) : t("common.scoring")} />
          {pct !== null && (
            <>
              <progress max={100} value={pct} aria-label={t("upload.progress")} />
              <span className="muted">{t("upload.rows", { done: batch?.rows_done ?? 0, total: batch?.rows_total ?? 0 })}</span>
            </>
          )}
        </div>
      )}
      {!embedded && <RecentFiles />}
      {!embedded && <SavedMappings />}
    </section>
  );
}
