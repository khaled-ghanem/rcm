import { useEffect, useRef, useState } from "react";
import {
  benchPaper, confirmApproval, decideLines, downloadPortalPdf, readPaper, workOpened, type BenchCase, type FoundQuote, type PaperReading, type TriageLine,
} from "../../../shared/api/claims";
import { ApiError, errorMessage, saveBlob } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useNameIn, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { DrawerShell } from "../DrawerShell";
import { Dropzone } from "../Dropzone";
import { RowDeadline } from "./Deadline";
import {
  AskDoctor, Checklist, DaysTable, DoctorQuestions, LinePaper, PayerCondition, PhysicianActions, ReviewerTrial, Split,
} from "./PhysicianDesk";

interface Props {
  line: TriageLine;
  /** Reading a paper writes for a real organization: the recovery preparer's. */
  canEdit: boolean;
  onRead: (line: TriageLine, reading: PaperReading) => void;
  onOpenPackage: (line: TriageLine) => void;
  onClose: () => void;
  /** a demo test case: its sample papers, to download or read in one click */
  sample?: BenchCase;
  /** opened from the row's "upload the paper": go straight to where the paper is dropped */
  focusPaper?: boolean;
  /** the organization's output: portal (copy and one PDF, the default) or fhir (the NPHIES message first) */
  output?: "portal" | "fhir";
  /** something about the line changed (an approval confirmed): the list reloads */
  onChanged?: () => void;
  /** the person decides this line's desk (C8): the approver the specialist's lines, the claims physician the clinical */
  decides?: boolean;
}

/** One denied line: what the payer said, what to do, and, when it waits for one, the paper it needs, read on the spot
 * (stage 2 of the two-stage intake): the justification and the NPHIES message, or the question to the doctor. */
export function TriageDrawer({ line, canEdit, onRead, onOpenPackage, onClose, sample, focusPaper = false, output = "portal", onChanged,
  decides = canEdit }: Props) {
  const { token } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const nameIn = useNameIn();
  const fmt = useFmt();
  const [reading, setReading] = useState<PaperReading | null>(line.resolution);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [text, setText] = useState("");
  const [asking, setAsking] = useState(false);
  const [asked, setAsked] = useState(0);
  const [decisionReason, setDecisionReason] = useState("");
  const paperBox = useRef<HTMLElement>(null);
  const key = `${line.claim_ref}|${line.item_seq}`;
  const physician = line.queue === "physician";

  useEffect(() => {  // staff time (C47): the moment this line was opened; a failure is not the person's concern
    if (token) void workOpened(token, line.claim_ref, line.item_seq).catch(() => undefined);
  }, [token, line.claim_ref, line.item_seq]);

  useEffect(() => {
    if (!focusPaper) return;
    paperBox.current?.scrollIntoView?.({ block: "start" });
    paperBox.current?.querySelector<HTMLButtonElement>(".dropzone button")?.focus();
  }, [focusPaper, key]);

  useEffect(() => {
    setReading(line.resolution);
    setError(null);
    setText("");
    setAsking(false);
    setDecisionReason("");
  }, [key]); // another line, not a fresh copy of the same one

  const ar = lang === "ar";
  const req = line.request;
  const contract = req?.doc_type === "contract";

  async function read(which: string, paper: { file?: File; text?: string; docRef?: string }) {
    if (!token) return;
    setBusy(which);
    setError(null);
    try {
      const r = await readPaper(token, line.claim_ref, line.item_seq, paper);
      setReading(r);
      onRead(line, r);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  async function download(paper: BenchCase["papers"][number]) {
    if (!token) return;
    try {
      const file = await benchPaper(token, paper);
      saveBlob(file, file.name);
    } catch (e) {
      setError(e);
    }
  }

  async function trySample(paper: BenchCase["papers"][number]) {
    if (!token) return;
    try {
      await read(paper.key, { file: await benchPaper(token, paper) });
    } catch (e) {
      setError(e);
    }
  }

  const problem = error == null ? null
    : error instanceof ApiError && error.code === "unreadable_document" && ar
      && typeof (error.details[0] as { ar?: unknown } | undefined)?.ar === "string"
      ? String((error.details[0] as { ar: string }).ar)
      : errorMessage(error, t);

  const [confirming, setConfirming] = useState(false);
  async function confirm() {
    if (!token || !line.candidate) return;
    setConfirming(true);
    setError(null);
    try {
      await confirmApproval(token, line.claim_ref, line.item_seq, line.candidate.pa_ref);
      onChanged?.();
    } catch (e) {
      setError(e);
    } finally {
      setConfirming(false);
    }
  }

  async function resolveReview(action: "writeoff" | "patient") {
    if (!token || !decides || decisionReason.trim().length < 5) return;
    setBusy(action); setError(null);
    try {
      await decideLines(token, action, { lines: [{ claim_ref: line.claim_ref, item_seq: line.item_seq }], reason: decisionReason.trim() });
      onChanged?.(); onClose();
    } catch (e) { setError(e); } finally { setBusy(null); }
  }

  const ready = line.bucket === "ready" || line.action === "correct" || Boolean(line.package);
  const what = (
      <section className={`drawer-section${line.bucket === "ready" ? " fix-box" : ""}`} aria-labelledby="tri-what-h" data-testid="tri-what">
        <h4 id="tri-what-h"><Icon name="review" />{t(line.bucket === "ready" ? "tri.fix.title" : "tri.what")}</h4>
        <p dir="auto">{ar ? line.summary_ar : line.summary_en}</p>
        {(ar ? line.fix_ar : line.fix_en) && (ar ? line.fix_ar : line.fix_en) !== (ar ? line.summary_ar : line.summary_en) && (
          <p dir="auto" className="evidence"><Icon name="info" /> {ar ? line.fix_ar : line.fix_en}</p>
        )}
        {line.candidate && (
          <div className="evidence" data-testid="tri-candidate">
            <p>{t("tri.candidate.lede", { pa: line.candidate.pa_ref, issued: fmt.date(line.candidate.decided_on), until: fmt.date(line.candidate.valid_until) })}</p>
            {canEdit && (
              <button type="button" className="btn btn-primary" disabled={confirming} onClick={() => void confirm()} data-testid="tri-candidate-confirm">
                {t("tri.candidate.confirm", { pa: line.candidate.pa_ref })}
              </button>
            )}
          </div>
        )}
        <div className="chip-row">
          <span className={`status-chip act-${line.action}`}>{enumLabel(t, "action", line.action)}</span>
          {line.waiting && <span className="status-chip pkg-sent">{t("tri.waiting")}</span>}
          {line.package && <span className={`status-chip pkg-${line.package.status}`}>{enumLabel(t, "pkgStatus", line.package.status)}</span>}
        </div>
      </section>
  );
  const paperSection = (
    <>

      {req && (
        <section ref={paperBox} className={`drawer-section${line.bucket === "document" ? " paper-ask" : ""}`} aria-labelledby="tri-paper-h" data-testid="tri-paper">
          <h4 id="tri-paper-h"><Icon name="folder" />{t(line.bucket === "document" ? "tri.paper.onlyOne" : "tri.paper.title")}</h4>
          <p className="tri-paper-label" dir="auto"><strong>{ar ? req.label_ar : req.label_en}</strong>
            {req.named_by_payer && <span className="badge badge-sm">{t("tri.paper.named")}</span>}</p>
          <p className="muted small" dir="auto">{t("tri.paper.why")}: {ar ? req.why_ar : req.why_en}</p>
          {req.look_for.some((x) => x.required) && (
            <>
              <p className="small"><strong>{t("tri.paper.lookFor")}</strong></p>
              <ul className="tri-look" data-testid="tri-look">
                {req.look_for.filter((x) => x.required).map((x) => <li key={x.key} dir="auto">{ar ? x.ar : x.en}</li>)}
              </ul>
            </>
          )}
          {req.look_for.some((x) => !x.required) && (
            <p className="muted small" data-testid="tri-extras">
              {t("tri.paper.extras", { list: req.look_for.filter((x) => !x.required).map((x) => (ar ? x.ar : x.en)).join(ar ? "، " : "; ") })}
            </p>
          )}
          {sample && sample.papers.length > 0 && (
            <div className="tri-samples" data-testid="tri-samples">
              <p className="small"><strong>{t("bench.samples")}</strong></p>
              <p className="muted small" dir="auto">{ar ? sample.lesson_ar : sample.lesson_en}</p>
              <ul className="plain">
                {sample.papers.map((p) => (
                  <li key={p.key} data-testid="tri-sample">
                    <span className="badge badge-sm">{enumLabel(t, "bench.kind", p.kind)}</span>{" "}
                    <span dir="auto">{ar ? p.title_ar : p.title_en}</span>{" "}
                    <span className="muted small">({t("bench.expect", { verdict: enumLabel(t, "bench.verdict", p.expected) })})</span>
                    <span className="row-actions">
                      <button type="button" className="link-btn" onClick={() => void download(p)}>{t("bench.download")}</button>
                      {canEdit && (
                        <button type="button" className="link-btn" disabled={busy != null} onClick={() => void trySample(p)}>
                          {t("bench.tryIt")}
                        </button>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {contract ? <p className="muted">{t("tri.paper.contract")}</p> : !canEdit ? <p className="muted">{t("tri.paper.readOnly")}</p> : (
            <>
              {line.on_file.length > 0 && (
                <div className="tri-onfile">
                  <p className="small"><strong>{t("tri.paper.onFile")}</strong></p>
                  <ul className="plain">
                    {line.on_file.map((d) => (
                      <li key={d.doc_ref}>
                        <Ltr>{d.doc_ref}</Ltr> <span dir="auto">{d.title}</span>{" "}
                        <button type="button" className="link-btn" disabled={busy != null} onClick={() => void read(d.doc_ref, { docRef: d.doc_ref })}>
                          {t("tri.paper.readOnFile")}
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <Dropzone accept=".pdf,.docx,.txt,.png,.jpg,.jpeg,.tif,.tiff,.webp" title={t("tri.paper.upload")} hint={t("tri.paper.formats")} disabled={busy != null}
                onFile={(file) => file && void read("file", { file })} />
              <Disclosure title={t("tri.paper.pasteInstead")} icon="letter" testId="tri-paste">
                <label className="field tri-paste">
                  <span>{t("tri.paper.paste")}</span>
                  <textarea rows={4} dir="auto" value={text} onChange={(e) => setText(e.target.value)} />
                </label>
                <button type="button" className="btn" disabled={busy != null || !text.trim()} onClick={() => void read("text", { text: text.trim() })}>
                  {t("tri.paper.read")}
                </button>
              </Disclosure>
            </>
          )}
          {busy && <Spinner label={t("tri.paper.reading")} />}
        </section>
      )}
    </>
  );

  // the line's one decision, in the drawer's footer: the physician's verdict, or the package (letter or correction)
  const footer = physician ? (canEdit ? (
    <div className="desk-actions-bar" data-testid="desk-actions-bar">
      <PhysicianActions line={line} reading={reading} decides={decides} onChanged={() => onChanged?.()} onAsk={() => setAsking(true)} />
    </div>
  ) : null) : ready ? (
    <div className="drawer-actions">
      <button type="button" className={`btn${line.bucket === "ready" && canEdit ? " btn-primary" : ""}`} onClick={() => onOpenPackage(line)} data-testid="tri-open-package">
        <Icon name="letter" size={16} />{t(line.bucket === "ready" && canEdit ? "tri.fix.go" : "tri.openPackage")}
      </button>
    </div>
  ) : null;
  return (
    <DrawerShell
      footer={footer}
      onClose={onClose}
      labelledBy="tri-title"
      testId="triage-drawer"
      closeLabel={t("drawer.close")}
      scrollKey={key}
      wide={physician}
      restoreTo={() => document.querySelector<HTMLElement>(`tr[data-line="${CSS.escape(key)}"] button`)}
      head={<>
        <span className={`status-chip tri-${line.bucket}`}>{enumLabel(t, "tri.bucket", line.bucket)}</span>
        <span className="muted small" dir="auto">{nameIn(line.payer, line.payer_ar)}</span>
      </>}
    >
      <h3 id="tri-title" className="drawer-title">{t("tri.drawer.title", { claim: line.claim_ref, seq: line.item_seq })}</h3>
      <dl className="facts facts-grid">
        <div><dt>{t("tri.facts.service")}</dt><dd><Ltr>{line.service_code}</Ltr> <span dir="auto">{line.service_name}</span></dd></div>
        <div><dt>{t("tri.facts.code")}</dt><dd>{line.code ? <><Ltr>{line.code}</Ltr> <span className="muted small" dir="auto">{(ar ? line.meaning_ar : line.meaning_en) ?? ""}</span></> : t("tri.noCode")}</dd></div>
        <div><dt>{t("tri.facts.amount")}</dt><dd><Ltr>{fmt.amount(line.at_stake)}</Ltr></dd></div>
        <div><dt>{t("tri.facts.deadline")}</dt><dd><RowDeadline row={line} /></dd></div>
        <div><dt>{t("tri.facts.visit")}</dt><dd>{enumLabel(t, "tri.visit", line.encounter_class)}</dd></div>
        <div><dt>{t("tri.facts.pathway")}</dt><dd>{enumLabel(t, "tri.pathway", line.pathway)}</dd></div>
        <div><dt>{t("tri.facts.owner")}</dt><dd>{enumLabel(t, "tri.owner", line.owner)}</dd></div>
      </dl>
      {line.bucket === "ready" && (line.ready_reason_en || line.ready_reason_ar) && <section className="reply-readiness"><strong>{t("reply.readyReason")}</strong><p dir="auto">{ar ? line.ready_reason_ar : line.ready_reason_en}</p></section>}
      {(line.claim_overview?.length ?? 0) > 1 && <details className="disclosure"><summary>{t("reply.overview")}</summary><ul className="plain claim-overview">{line.claim_overview?.map((x) => <li key={x.item_seq}><Ltr>{x.item_seq}</Ltr> <bdi>{x.service_name}</bdi><span className="status-chip">{x.in_followup ? t("svc.recovery.view.queue") : enumLabel(t, "tri.bucket", x.bucket)}</span></li>)}</ul></details>}
      {line.payer_note && <p className="evidence"><Icon name="payer" /> <span>{t("tri.facts.payerNote")}: «<bdi dir="auto">{line.payer_note}</bdi>»</span></p>}
      {line.supply && (
        <p className="muted small" data-testid="tri-supply">{t("tri.supply", { qty: fmt.num(line.supply.quantity),
          days: fmt.num(line.supply.days_supply), per: fmt.num(line.supply.per_day) })}</p>
      )}
      {line.sfda && <p className="evidence small" data-testid="tri-sfda"><Icon name="info" size={14} /> {ar ? line.sfda.ar : line.sfda.en}</p>}
      {line.benefits && (line.benefits.length > 0 ? (
        <div className="evidence small" data-testid="tri-benefits"><p><strong>{t("cov.rows")}</strong></p>
          <ul className="plain">{line.benefits.map((b, i) => (
            <li key={i} dir="auto">{b.benefit}: <Ltr>{b.limit}</Ltr> {b.unit} {b.period}{b.policy_class && b.policy_class !== "all" ? ` (${b.policy_class})` : ""}{b.note ? ` ; ${b.note}` : ""}</li>
          ))}</ul></div>
      ) : <p className="muted small" data-testid="tri-benefits">{t("cov.noRow")}</p>)}
      <ErrorBanner message={problem} />
      {line.bucket === "review" && !line.state && canEdit && decides && <section className="drawer-section">
        <label className="field"><span>{t("review.reason")}</span><textarea rows={3} value={decisionReason} onChange={(e) => setDecisionReason(e.target.value)} maxLength={2000} /><small>{t("review.reasonHint")}</small></label>
        <div className="row-actions"><button type="button" className="btn" disabled={busy != null || decisionReason.trim().length < 5} onClick={() => void resolveReview("writeoff")}>{t("review.writeoff")}</button><button type="button" className="btn" disabled={busy != null || decisionReason.trim().length < 5} onClick={() => void resolveReview("patient")}>{t("review.patient")}</button></div>
      </section>}

      {physician ? (
        <Split
          start={<>{reading && <LinePaper line={line} reading={reading} />}{paperSection}</>}
          end={<>
            {reading?.days && <DaysTable days={reading.days} />}
            {reading?.review && <Checklist review={reading.review} />}
            {asking && canEdit && <AskDoctor line={line} onMade={() => { setAsked((n) => n + 1); onChanged?.(); }} />}
            <DoctorQuestions line={line} decides={decides} canEdit={canEdit} reloadKey={asked}
              onChanged={(r) => { if (r) { setReading(r); onRead(line, r); } onChanged?.(); }} />
            {reading && <Reading reading={reading} line={line} output={output} />}
            {what}
            {/* what is rarely needed stays closed: the reviewer's trial (a supervised pilot) and a payer's own condition */}
            {reading?.review?.mode === "supervised" && (
              <Disclosure title={t("desk.more.reviewer")} icon="review" testId="desk-more-reviewer">
                <ReviewerTrial line={line} review={reading.review} decides={decides} />
              </Disclosure>
            )}
            {reading?.review && canEdit && (
              <Disclosure title={t("desk.more.payer")} icon="payer" testId="desk-more-payer">
                <PayerCondition cardKey={reading.review.card.key} payer={line.payer}
                  label={nameIn(line.payer, line.payer_ar)} onSaved={() => undefined} />
              </Disclosure>
            )}
          </>}
        />
      ) : line.bucket === "document" ? <>{paperSection}{what}</> : <>{what}{paperSection}</>}

      {!physician && reading && <Reading reading={reading} line={line} output={output} />}
    </DrawerShell>
  );
}

/** One sentence may state several elements (the complaint and how long, say): shown once, with all of them. */
function grouped(found: FoundQuote[]): { quote: string; section: string; labels: FoundQuote[] }[] {
  const out = new Map<string, { quote: string; section: string; labels: FoundQuote[] }>();
  for (const q of found) {
    const k = `${q.section}|${q.quote}`;
    const g = out.get(k) ?? { quote: q.quote, section: q.section, labels: [] };
    g.labels.push(q);
    out.set(k, g);
  }
  return [...out.values()];
}

/** What the agent made of a paper: its verdict, the sentences it found (as written), what is missing, and the text to
 * send (the justification with its NPHIES message, the correction, or the question to the doctor). */
function Reading({ reading, line, output }: { reading: PaperReading; line: TriageLine; output: "portal" | "fhir" }) {
  const t = useT();
  const fmt = useFmt();
  const { lang } = useLang();
  const { token } = useAuth();
  const [out, setOut] = useState<"en" | "ar">(lang);
  const [copied, setCopied] = useState<string | null>(null);
  const [pdfNotes, setPdfNotes] = useState<string[] | null>(null);
  const [pdfError, setPdfError] = useState<unknown>(null);
  const portalPdf = reading.stored && reading.sufficient && Boolean(reading.justification ?? reading.correction);

  async function downloadPdf() {
    if (!token) return;
    setPdfError(null);
    try {
      const r = await downloadPortalPdf(token, line.claim_ref, line.item_seq);
      saveBlob(r.blob, r.filename);
      setPdfNotes(r.notes);
    } catch (e) {
      setPdfError(e);
    }
  }
  const ar = lang === "ar";
  const text = reading.correction ?? reading.justification ?? reading.cdi_query;
  const heading = reading.correction ? "tri.result.correction" : reading.justification ? "tri.result.justification" : "tri.result.cdi";
  const message = reading.communication ? JSON.stringify(reading.communication, null, 2) : null;

  function copy(name: string, value: string) {
    void navigator.clipboard?.writeText(value).then(() => {
      setCopied(name);
      window.setTimeout(() => setCopied(null), 2000);
    }).catch(() => undefined);
  }

  return (
    <section className="drawer-section" aria-labelledby="tri-result-h" data-testid="tri-result">
      <h4 id="tri-result-h"><Icon name="outcome" />{t("tri.result.title")}</h4>
      <div className="chip-row">
        <span className={`status-chip ${reading.sufficient ? "pkg-sent" : "pkg-draft"}`} data-testid="tri-verdict">
          {t(reading.sufficient ? "tri.result.enough" : "tri.result.notEnough")}
        </span>
        <span className="muted small" dir="auto">{t("tri.result.from", { title: reading.title })}</span>
      </div>
      <p className="muted small">{t(reading.stored ? "tri.result.kept" : "tri.result.notKept")}</p>
      {reading.quantity_check && reading.quantity_check.status !== "not_readable" && (
        <p className={`evidence small${reading.quantity_check.status === "covered" ? "" : " warn"}`} data-testid="tri-qty">
          {t(reading.quantity_check.status === "covered" ? "tri.qty.covered" : "tri.qty.more", {
            covers: fmt.num(reading.quantity_check.covers ?? 0), qty: fmt.num(reading.quantity_check.quantity) })}</p>
      )}
      {reading.scan && (
        <p className="evidence small" data-testid="tri-scan"><Icon name="info" size={14} /> {t("tri.result.scan", {
          pct: fmt.num(Math.round(reading.scan.confidence)) })}</p>
      )}
      {reading.found.length > 0 && (
        <>
          <p className="small"><strong>{t("tri.result.found")}</strong></p>
          <ul className="tri-quotes" data-testid="tri-quotes">
            {grouped(reading.found).map(({ quote, section, labels }) => (
              <li key={`${section}|${quote}`}>
                <span className="muted small">{labels.map((q) => (ar ? q.ar : q.en)).join(ar ? "؛ " : "; ")}</span>
                <blockquote dir="auto">{quote}</blockquote>
                <span className="muted small"><Ltr>{section}</Ltr></span>
              </li>
            ))}
          </ul>
        </>
      )}
      {reading.missing.length > 0 && (
        <>
          <p className="small"><strong>{t("tri.result.missing")}</strong></p>
          <ul className="tri-look" data-testid="tri-missing">
            {reading.missing.map((m) => <li key={m.key} className="is-missing" dir="auto">{ar ? m.ar : m.en}</li>)}
          </ul>
        </>
      )}
      {reading.unsupported.length > 0 && (
        <p className="banner banner-error" role="alert">{t("tri.result.unsupported", { tokens: reading.unsupported.join(", ") })}</p>
      )}
      {text && (
        <>
          <p className="small"><strong>{t(heading)}</strong></p>
          <div className="segmented" role="group" aria-label={t(heading)}>
            <button type="button" className={out === "ar" ? "on" : ""} aria-pressed={out === "ar"} onClick={() => setOut("ar")}>{t("tri.lang.ar")}</button>
            <button type="button" className={out === "en" ? "on" : ""} aria-pressed={out === "en"} onClick={() => setOut("en")}>{t("tri.lang.en")}</button>
          </div>
          <textarea className="letter" rows={10} readOnly dir={out === "ar" ? "rtl" : "ltr"} value={text[out]} data-testid="tri-text"
            aria-label={`${t(heading)} (${t(out === "ar" ? "tri.lang.ar" : "tri.lang.en")})`} />
          <div className="row-actions">
            <button type="button" className="btn" onClick={() => copy("text", text[out])}>
              {copied === "text" ? t("tri.result.copied") : t("tri.result.copy")}
            </button>
            {portalPdf && output === "portal" && (
              <button type="button" className="btn btn-primary" onClick={() => void downloadPdf()} data-testid="tri-portal-pdf">
                <Icon name="download" size={16} />{t("tri.result.portalPdf")}
              </button>
            )}
          </div>
          {pdfNotes?.includes("arabic_original") && <p className="muted small">{t("tri.result.pdfArabic")}</p>}
          {pdfNotes?.includes("trimmed") && <p className="muted small">{t("tri.result.pdfTrimmed")}</p>}
          {pdfError != null && <ErrorBanner message={errorMessage(pdfError, t)} />}
        </>
      )}
      {message && (
        <Disclosure title={t(output === "fhir" ? "tri.result.communication" : "tri.result.communicationIt")} icon="data"
          testId="tri-message" defaultOpen={output === "fhir"}>
          <pre className="fhir" dir="ltr">{message}</pre>
          <div className="row-actions">
            <button type="button" className="btn" onClick={() => copy("message", message)}>
              {copied === "message" ? t("tri.result.copied") : t("tri.result.copy")}
            </button>
          </div>
          {reading.communication_notes.length > 0 && (
            <>
              <p className="muted small">{t("tri.result.integrationLine")}</p>
              <Disclosure title={t("tri.result.integration")} icon="data" testId="tri-integration">
                <ul className="plain small">{reading.communication_notes.map((n, i) => <li key={i} dir="auto">{ar ? n.ar : n.en}</li>)}</ul>
              </Disclosure>
            </>
          )}
        </Disclosure>
      )}
    </section>
  );
}
