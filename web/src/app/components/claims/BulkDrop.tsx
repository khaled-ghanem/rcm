import { useEffect, useRef, useState, type DragEvent } from "react";
import { dropPapers, dropStatus, readPaper, type DropCandidate, type DropJob, type DropResult } from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";

const POLL_MS = 2000;

/**
 * A folder of papers dropped at once (docs/recovery_change_plan.md C10): files or zips go to the server, which matches
 * each paper to the line waiting for it and reads it there when the match is sure. A paper that could belong to more
 * than one line is placed by the person (the browser still holds a file dropped on its own, so it is sent to the line
 * chosen); nothing is attached by a guess.
 */
export function BulkDrop({ onDone }: { onDone: () => void }) {
  const { token } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const fmt = useFmt();
  const [job, setJob] = useState<DropJob | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [placed, setPlaced] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const [dragging, setDragging] = useState(false);
  const held = useRef<Map<string, File>>(new Map());
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!token || !jobId) return;
    let stop = false;
    const tick = () => {
      dropStatus(token, jobId).then((j) => {
        if (stop) return;
        setJob(j);
        if (j.status === "running") window.setTimeout(tick, POLL_MS);
        else onDone();
      }).catch((e) => { if (!stop) setError(e); });
    };
    tick();
    return () => { stop = true; };
  }, [token, jobId, onDone]);

  async function send(files: File[]) {
    if (!token || files.length === 0) return;
    setError(null);
    setJob(null);
    setPlaced({});
    held.current = new Map(files.filter((f) => !f.name.toLowerCase().endsWith(".zip")).map((f) => [f.name, f]));
    try {
      const r = await dropPapers(token, files);
      setJob({ status: "running", papers: r.papers, results: null, summary: null });
      setJobId(r.job);
    } catch (e) {
      setError(e);
    }
  }

  async function place(row: DropResult, c: DropCandidate) {
    const file = held.current.get(row.file);
    if (!token || !file) return;
    try {
      const reading = await readPaper(token, c.claim_ref, c.item_seq, { file });
      setPlaced((p) => ({ ...p, [row.file]: t(reading.sufficient ? "drop.placedEnough" : "drop.placedNot", { claim: c.claim_ref }) }));
      onDone();
    } catch (e) {
      setError(e);
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    void send(Array.from(e.dataTransfer.files));
  }

  const running = job?.status === "running";
  const s = job?.summary;
  return (
    <section className="bulk-drop" aria-labelledby="drop-h" data-testid="bulk-drop">
      <h3 id="drop-h"><Icon name="upload" size={16} /> {t("drop.title")}</h3>
      <p className="muted small">{t("drop.lede")}</p>
      <div className={`dropzone dropzone-compact${dragging ? " is-drag" : ""}`} onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)} onDrop={onDrop}>
        <button type="button" className="btn" disabled={running} onClick={() => input.current?.click()}>{t("drop.choose")}</button>
        <span className="muted small">{t("drop.hint")}</span>
        <input ref={input} type="file" hidden multiple accept=".pdf,.docx,.txt,.png,.jpg,.jpeg,.tif,.tiff,.webp,.zip"
          aria-label={t("drop.choose")} data-testid="drop-input" onChange={(e) => { void send(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
      </div>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {running && <Spinner label={t("drop.reading", { n: fmt.num(job?.papers ?? 0) })} />}
      {job?.status === "failed" && <p className="banner banner-warn">{t("drop.failed")}</p>}
      {s && (
        <p className="tri-summary" data-testid="drop-summary">{t("drop.summary", {
          papers: fmt.num(s.papers), read: fmt.num(s.read), enough: fmt.num(s.enough), place: fmt.num(s.ambiguous + s.unmatched),
          unreadable: fmt.num(s.unreadable) })}</p>
      )}
      {job?.results && job.results.some((r) => r.status !== "read") && (
        <ul className="plain drop-list" data-testid="drop-list">
          {job.results.filter((r) => r.status !== "read").map((r) => (
            <li key={r.file}>
              <strong dir="auto"><bdi>{r.file}</bdi></strong>{" "}
              <span className={`status-chip drop-${r.status}`}>{enumLabel(t, "drop.status", r.status)}</span>
              {placed[r.file] ? <span className="small"> {placed[r.file]}</span> : (
                <>
                  {(lang === "ar" ? r.message_ar : r.message_en) && <span className="muted small" dir="auto"> {lang === "ar" ? r.message_ar : r.message_en}</span>}
                  {r.status === "ambiguous" && (
                    held.current.has(r.file) ? (
                      <span className="row-actions">{r.candidates.map((c) => (
                        <button key={`${c.claim_ref}-${c.item_seq}`} type="button" className="btn btn-sm" onClick={() => void place(r, c)}>
                          {t("drop.placeOn", { claim: c.claim_ref, item: c.item_seq })} <span className="muted small" dir="auto">{c.service_name}</span>
                        </button>
                      ))}</span>
                    ) : <span className="muted small"> {t("drop.fromZip", { claims: r.candidates.map((c) => `${c.claim_ref}/${c.item_seq}`).join("، ") })}</span>
                  )}
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      {job?.results && job.results.some((r) => r.status === "read") && (
        <p className="muted small" data-testid="drop-read"><Ltr>{job.results.filter((r) => r.status === "read")
          .map((r) => `${r.claim_ref}/${r.item_seq}`).join(" · ")}</Ltr></p>
      )}
    </section>
  );
}
