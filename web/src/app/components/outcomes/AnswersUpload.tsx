import { useEffect, useRef, useState } from "react";
import { errorMessage, getBatch, getBatches, LocalError, uploadBatch, type BatchListItem, type BatchStatus } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";
import { Dropzone } from "../Dropzone";

type Phase = "idle" | "uploading" | "processing" | "failed";

/**
 * Upload of a file that carries the payers' answers (status, approved amount, reason). Several files can be loaded:
 * the sections analyse all of them together. `reloadKey` changes after each finished file so the page can refresh.
 */
export function AnswersUpload({ onLoaded, pollMs = 1500 }: { onLoaded: () => void; pollMs?: number }) {
  const { token } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const fmt = useFmt();
  const [phase, setPhase] = useState<Phase>("idle");
  const [batch, setBatch] = useState<BatchStatus | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [files, setFiles] = useState<BatchListItem[] | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const refresh = () => {
    if (!token) return;
    getBatches(token, "adjudicated").then((r) => setFiles(r.batches)).catch(() => setFiles(null));
  };
  useEffect(refresh, [token]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => window.clearTimeout(timer.current), []);

  function poll(id: string) {
    if (!token) return;
    getBatch(token, id)
      .then((b) => {
        setBatch(b);
        if (b.status === "done") {
          setPhase("idle");
          refresh();
          onLoaded();
        } else if (b.status === "failed") {
          setPhase("failed");
          setError(b.error ? new Error(b.error) : new LocalError("upload.batchFailed"));
          refresh();
        } else timer.current = window.setTimeout(() => poll(id), pollMs);
      })
      .catch((e) => {
        setPhase("failed");
        setError(e);
      });
  }

  async function start(file: File | undefined) {
    if (!file || !token) return;
    if (!/\.(xlsx|csv)$/i.test(file.name)) {
      setError(new LocalError("upload.badType"));
      return;
    }
    window.clearTimeout(timer.current);
    setError(null);
    setBatch(null);
    setPhase("uploading");
    try {
      const r = await uploadBatch(token, file, lang, "adjudicated");
      setPhase("processing");
      poll(r.batch_id);
    } catch (e) {
      setPhase("failed");
      setError(e);
    }
  }

  const busy = phase === "uploading" || phase === "processing";
  return (
    <div className="answers-upload" data-testid="answers-upload">
      <Dropzone onFile={(f) => void start(f)} disabled={busy || !token} hint={t("answers.formats")} title={t("up.drop")} />
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {busy && (
        <div className="status-block" role="status">
          <Spinner label={phase === "uploading" ? t("upload.uploading") : t("answers.reading", { filename: batch?.filename ?? "" })} />
        </div>
      )}
      {files && files.length > 0 && (
        <section aria-labelledby="answers-files-h" className="answers-files">
          <h3 id="answers-files-h">{t("answers.loaded")}</h3>
          <ul className="recent-list">
            {files.map((b) => (
              <li key={b.batch_id} className="recent-item" data-testid="answers-file">
                <div className="recent-main">
                  <span className="recent-name" dir="auto">{b.filename}</span>
                  <span className="muted small">
                    {fmt.dateTime(b.created_at)}
                    {b.rows_total != null && <> · {t("batch.rows", { rows: fmt.num(b.rows_total) })}</>}
                  </span>
                </div>
                <span className={`status-chip status-${b.status}`}>{enumLabel(t, "status", b.status)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
