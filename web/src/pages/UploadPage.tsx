import { useEffect, useRef, useState, type DragEvent } from "react";
import {
  downloadBatchResult,
  errorMessage,
  getBatch,
  saveBlob,
  uploadBatch,
  type BatchStatus,
} from "../api/client";
import { useAuth } from "../auth";
import { ErrorBanner, Spinner } from "../components/Common";

type Phase = "idle" | "uploading" | "processing" | "done" | "failed";

export function UploadPage({ pollMs = 2000 }: { pollMs?: number }) {
  const { token } = useAuth();
  const [phase, setPhase] = useState<Phase>("idle");
  const [batch, setBatch] = useState<BatchStatus | null>(null);
  const [batchId, setBatchId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  function poll(id: string) {
    if (!token) return;
    getBatch(token, id)
      .then((b) => {
        setBatch(b);
        if (b.status === "done") setPhase("done");
        else if (b.status === "failed") {
          setPhase("failed");
          setError(b.error ?? "The batch failed.");
        } else timer.current = window.setTimeout(() => poll(id), pollMs);
      })
      .catch((e) => {
        setPhase("failed");
        setError(errorMessage(e));
      });
  }

  async function start(file: File | undefined) {
    if (!file || !token) return;
    if (!/\.(xlsx|csv)$/i.test(file.name)) {
      setError("Choose an .xlsx or .csv file.");
      return;
    }
    window.clearTimeout(timer.current);
    setError(null);
    setBatch(null);
    setPhase("uploading");
    try {
      const r = await uploadBatch(token, file);
      setBatchId(r.batch_id);
      setPhase("processing");
      poll(r.batch_id);
    } catch (e) {
      setPhase("failed");
      setError(errorMessage(e));
    }
  }

  async function download() {
    if (!token || !batchId) return;
    setDownloading(true);
    setError(null);
    try {
      const { blob, filename } = await downloadBatchResult(token, batchId);
      saveBlob(blob, filename);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setDownloading(false);
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    void start(e.dataTransfer.files[0]);
  }

  const busy = phase === "uploading" || phase === "processing";
  const pct =
    batch?.rows_total && batch.rows_done != null ? Math.round((batch.rows_done / batch.rows_total) * 100) : null;

  return (
    <section aria-labelledby="upload-h">
      <h1 id="upload-h">Review a batch of claims</h1>
      <p className="lede">Upload a spreadsheet of requested services. You get the same file back with a risk reading on every line.</p>

      <div
        className={`dropzone${dragging ? " is-drag" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <p>Drop an .xlsx or .csv file here</p>
        <p className="muted">or</p>
        <button type="button" className="btn" disabled={busy || !token} onClick={() => input.current?.click()}>
          Choose file
        </button>
        <input
          ref={input}
          type="file"
          hidden
          accept=".xlsx,.csv"
          aria-label="Claims file"
          data-testid="file-input"
          onChange={(e) => {
            void start(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
      </div>

      <ErrorBanner message={error} />

      {phase === "uploading" && <Spinner label="Uploading file" />}
      {phase === "processing" && (
        <div className="status-block" role="status">
          <Spinner label={`Scoring${batch?.filename ? ` ${batch.filename}` : ""}`} />
          {pct !== null && (
            <>
              <progress max={100} value={pct} aria-label="Scoring progress" />
              <span className="muted">
                {batch?.rows_done} of {batch?.rows_total} rows
              </span>
            </>
          )}
        </div>
      )}
      {phase === "done" && (
        <div className="status-block">
          <p role="status">
            Scoring finished{batch?.rows_total != null ? ` for ${batch.rows_total} rows` : ""}.
          </p>
          <button type="button" className="btn btn-primary" onClick={download} disabled={downloading}>
            {downloading ? "Downloading" : "Download result"}
          </button>
        </div>
      )}
    </section>
  );
}
