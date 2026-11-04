import { useCallback, useEffect, useRef, useState } from "react";
import {
  OUTCOMES, getClaim, getPackage, preparePackage, recordAnswer, reviewPackage,
  type AnswerItem, type ClaimDetail, type DrawerRow, type Outcome, type PackageDetail,
} from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { PackageChat } from "./PackageChat";
import { enumLabel, useLang, useNameIn, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { DrawerShell } from "../DrawerShell";
import { Icon } from "../../../shared/components/Icon";
import { RowDeadline } from "./Deadline";

interface Props {
  row: DrawerRow;
  canEdit: boolean;
  /** Approve, reject and mark sent: the recovery approver's (docs/access_model.md). */
  canApprove?: boolean;
  onChanged: () => void;
  onClose: () => void;
}

interface AnswerDraft {
  outcome: Outcome;
  paid: string;
  codes: string;
  remark: string;
}

const SENDING = new Set(["appeal", "request_reason", "correct"]);
const today = () => new Date().toISOString().slice(0, 10);

/** The one sentence a person reads first: who does what now with this package (#5 of the recovery backlog). */
function nextKey(actions: string[], status: string) {
  if (status === "sent") return "pkg.next.sent" as const;
  if (status === "approved") return "pkg.next.approved" as const;
  if (actions.includes("appeal")) return "pkg.next.appeal" as const;
  if (actions.includes("correct")) return "pkg.next.correct" as const;
  if (actions.includes("request_reason")) return "pkg.next.ask" as const;
  return "pkg.next.nothing" as const;
}

/** One denied claim: the agent's package (actions, tasks, letters, evidence), the review, and the payer's answer. */
export function PackageDrawer({ row, canEdit, canApprove = canEdit, onChanged, onClose }: Props) {
  const { token } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const nameIn = useNameIn();
  const fmt = useFmt();
  const [claim, setClaim] = useState<ClaimDetail | null>(null);
  const [pkg, setPkg] = useState<PackageDetail | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [letterLang, setLetterLang] = useState<"en" | "ar">(lang);
  const [letters, setLetters] = useState({ en: "", ar: "" });
  const note = "";  // the conversation with the agent replaced the review note (PackageChat)
  const [sentOn, setSentOn] = useState(today());
  const [decidedOn, setDecidedOn] = useState(today());
  const [answers, setAnswers] = useState<Record<number, AnswerDraft>>({});
  // the rules' package is shown at once; a language model may refine it in the background (docs/recovery_agent.md)
  const [refining, setRefining] = useState(false);
  const [refinedReady, setRefinedReady] = useState(false);
  const refRef = useRef(row.claim_ref);
  refRef.current = row.claim_ref;

  const load = useCallback(async (packageId: number | null) => {
    if (!token) return;
    setError(null);
    try {
      const [c, p] = await Promise.all([getClaim(token, row.claim_ref), packageId ? getPackage(token, packageId) : Promise.resolve(null)]);
      setClaim(c);
      setPkg(p);
      setLetters({ en: p?.body.letter_en ?? "", ar: p?.body.letter_ar ?? "" });
      setAnswers(Object.fromEntries((p?.actions ?? []).filter((a) => SENDING.has(a.action)).map((a) => [
        a.item_seq, { outcome: "approved" as Outcome, paid: String(a.at_stake), codes: "", remark: "" }])));
    } catch (e) {
      setError(e);
    }
  }, [token, row.claim_ref]);

  useEffect(() => {
    void load(row.package?.id ?? null);
  }, [load, row.package?.id]);

  async function act(name: string, call: () => Promise<unknown>, nextPackage?: (r: unknown) => number | null) {
    setBusy(name);
    setError(null);
    try {
      const r = await call();
      await load(nextPackage ? nextPackage(r) : pkg?.id ?? null);
      onChanged();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  const item = (seq: number) => claim?.items.find((i) => i.seq === seq);
  const answeredRound = pkg && claim?.items.some((i) => i.decisions.some((d) => d.round === pkg.round + 1));
  const sending = pkg ? pkg.actions.some((a) => SENDING.has(a.action)) : false;
  const draft = pkg?.status === "draft";
  const edited = pkg != null && (letters.en !== pkg.body.letter_en || letters.ar !== pkg.body.letter_ar);
  const canPrepare = canEdit && (!pkg || pkg.status === "rejected" || draft || (pkg.status === "sent" && answeredRound) ||
    (pkg.status === "approved" && !pkg.sending));

  const prepare = () => token && void act("prepare", () => preparePackage(token, row.claim_ref), (r) => {
    const made = r as { id: number; refining?: boolean };
    setRefining(Boolean(made.refining));
    setRefinedReady(false);
    return made.id;
  });

  // while the model refines the package, look every few seconds; take its version at once unless the person has
  // started editing the letters (then offer it), and stop after a few minutes or once the package is reviewed
  useEffect(() => {
    if (!refining || !pkg || !token) return;
    if (pkg.status !== "draft") { setRefining(false); return; }
    const id = pkg.id;
    const first = pkg.agent;
    let tries = 0;
    const timer = window.setInterval(() => {
      tries += 1;
      if (tries > 30) { setRefining(false); return; }
      getPackage(token, id).then((p) => {
        if (p.agent === first && p.status === "draft") return;
        setRefining(false);
        if (edited) setRefinedReady(true);
        else void load(id);
      }).catch(() => undefined);
    }, 6000);
    return () => window.clearInterval(timer);
  }, [refining, pkg, token, edited, load]);
  const approve = () => token && pkg && void act("approve", () => reviewPackage(token, pkg.id, "approve", {
    note: note.trim() || undefined,
    ...(letters.en !== pkg.body.letter_en ? { letter_en: letters.en } : {}),
    ...(letters.ar !== pkg.body.letter_ar ? { letter_ar: letters.ar } : {}),
  }));
  const reject = () => token && pkg && void act("reject", () => reviewPackage(token, pkg.id, "reject", { note: note.trim() || undefined }));
  const markSent = () => token && pkg && void act("sent", () => reviewPackage(token, pkg.id, "sent", { sent_on: sentOn }));
  const saveAnswer = () => {
    if (!token || !pkg) return;
    const items: AnswerItem[] = Object.entries(answers).map(([seq, a]) => ({
      item_seq: Number(seq), outcome: a.outcome, approved_amount: a.outcome === "denied" ? 0 : Number(a.paid) || 0,
      reason_codes: a.codes.split(/[,،\s]+/).map((c) => c.trim()).filter(Boolean), remark: a.remark.trim() || undefined,
    }));
    void act("answer", () => recordAnswer(token, row.claim_ref, decidedOn, items));
  };

  // the decisions live in the drawer's footer: always in view however long the letter is
  const footer = !pkg ? (busy !== "prepare" ? (
    <button type="button" className="btn btn-primary" disabled={!canEdit || busy != null} onClick={prepare}>{t("pkg.prepare")}</button>
  ) : null) : (
    <div className="drawer-actions" data-testid="pkg-decide">
      {pkg.status === "approved" && pkg.sending && (
        <>
          <label className="field field-inline"><span>{t("pkg.sentOn")}</span><input type="date" value={sentOn} onChange={(e) => setSentOn(e.target.value)} /></label>
          <button type="button" className="btn btn-primary" disabled={!canApprove || busy != null} onClick={markSent} data-testid="pkg-sent">{t("pkg.markSent")}</button>
        </>
      )}
      {draft && canApprove && sending && <button type="button" className="btn btn-primary" disabled={busy != null} onClick={approve} data-testid="pkg-approve">{t(pkg.actions.some((a) => a.action === "appeal" || a.action === "request_reason") ? "pkg.approve" : "pkg.approveCorrection")}{edited ? " *" : ""}</button>}
      {(draft || pkg.status === "approved") && canApprove && <button type="button" className="btn" disabled={busy != null} onClick={reject}>{t("pkg.reject")}</button>}
      {draft && !canApprove && <span className="muted small">{t("pkg.awaitsApprover")}</span>}
      {canPrepare && <button type="button" className="btn btn-quiet drawer-actions-end" disabled={busy != null} onClick={prepare}>{pkg.status === "sent" ? t("pkg.prepareNext") : t("pkg.prepareAgain")}</button>}
    </div>
  );
  return (
    <DrawerShell
      footer={footer}
      onClose={onClose}
      labelledBy="pkg-title"
      testId="package-drawer"
      closeLabel={t("drawer.close")}
      scrollKey={row.claim_ref}
      restoreTo={() => document.querySelector<HTMLElement>(`tr[data-claim="${CSS.escape(refRef.current)}"] button`)}
      head={<>
        {pkg ? <span className={`status-chip pkg-${pkg.status}`}>{enumLabel(t, "pkgStatus", pkg.status)}</span>
          : <span className="status-chip">{t("agent.status.new")}</span>}
        <span className="muted small" dir="auto">{nameIn(row.payer, row.payer_ar)}</span>
      </>}
    >
      <h3 id="pkg-title" className="drawer-title">{t("pkg.title", { claim: row.claim_ref })}{pkg && <span className="muted small"> · {t("pkg.round", { round: pkg.round })}</span>}</h3>
      <dl className="facts facts-grid">
        <div><dt>{t("agent.col.stake")}</dt><dd><Ltr>{fmt.amount(row.at_stake)}</Ltr></dd></div>
        <div><dt>{t("agent.col.items")}</dt><dd><Ltr>{fmt.num(row.denied_items)}</Ltr></dd></div>
        {pkg && <div><dt>{t("agent.col.expected")}</dt><dd><Ltr>{fmt.amount(pkg.priority)}</Ltr></dd></div>}
        {(row.deadline || row.payer_due) && <div><dt>{t("agent.col.deadline")}</dt><dd><RowDeadline row={row} /></dd></div>}
      </dl>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {refining && <p className="muted small" role="status"><Icon name="clock" size={14} /> {t("pkg.refining")}</p>}
      {refinedReady && pkg && (
        <p className="small" role="status">{t("pkg.refinedReady")}{" "}
          <button type="button" className="link-btn" onClick={() => { setRefinedReady(false); void load(pkg.id); }}>{t("pkg.refinedShow")}</button>
        </p>
      )}
      {busy === "prepare" && <Spinner label={t("pkg.preparing")} />}

      {!pkg && busy !== "prepare" && (
        <section className="drawer-section" data-testid="pkg-none">
          <p>{t("pkg.notPrepared")}</p>
        </section>
      )}

      {pkg && (
        <>
          <section className="drawer-section fix-box" aria-labelledby="pkg-next-h" data-testid="pkg-next">
            <h4 id="pkg-next-h"><Icon name="review" />{t("pkg.next.title")}</h4>
            <p>{t(nextKey(pkg.actions.map((a) => a.action), pkg.status))}</p>
          </section>

          <section className="drawer-section" aria-labelledby="pkg-items-h">
            <h4 id="pkg-items-h"><Icon name="review" />{t("pkg.items")}</h4>
            <ul className="action-list" data-testid="pkg-actions">
              {pkg.actions.map((a) => {
                const it = item(a.item_seq);
                return (
                  <li key={a.item_seq} className={`action action-${a.action}`} data-testid="pkg-action">
                    <div className="action-head">
                      <strong>{t("pkg.item", { seq: a.item_seq })}</strong>
                      {it && <span className="muted"> · <Ltr>{it.service_code}</Ltr> <span dir="auto">{it.service_name}</span></span>}
                    </div>
                    <div className="chip-row">
                      <span className={`status-chip act-${a.action}`}>{enumLabel(t, "action", a.action)}</span>
                      {a.route && <span className="badge">{enumLabel(t, "route", a.route)}</span>}
                      {a.reason_code && <span className="muted small">{t("pkg.reason")}: <Ltr>{a.reason_code}</Ltr></span>}
                      <span className="muted small">{t("pkg.stake", { amount: fmt.amount(a.at_stake) })}</span>
                      {SENDING.has(a.action) && a.confidence > 0 && <span className="muted small">{t("pkg.chance", { pct: fmt.pct(a.confidence) })}</span>}
                    </div>
                    <p dir="auto" className="action-note">{lang === "ar" ? a.note_ar || a.note : a.note}</p>
                  </li>
                );
              })}
            </ul>
          </section>

          {pkg.tasks.length > 0 && (
            <section className="drawer-section" aria-labelledby="pkg-tasks-h">
              <h4 id="pkg-tasks-h"><Icon name="alert" />{t("pkg.tasks")}</h4>
              <ul className="checklist" data-testid="pkg-tasks">
                {pkg.tasks.map((task, i) => (
                  <li key={i}><strong>{enumLabel(t, "owner", task.owner)}</strong>{task.item_seq != null && <span className="muted"> · {t("pkg.item", { seq: task.item_seq })}</span>}: <span dir="auto">{lang === "ar" ? task.text_ar || task.text : task.text}</span></li>
                ))}
              </ul>
            </section>
          )}

          {sending && (pkg.body.sheet?.length ?? 0) > 0 && (
            <section className="drawer-section" aria-labelledby="pkg-sheet-h" data-testid="pkg-sheet">
              <h4 id="pkg-sheet-h"><Icon name="review" />{t("pkg.sheet")}</h4>
              <p className="muted small">{t("pkg.sheetHint")}</p>
              <ol className="sheet-steps">
                {pkg.body.sheet!.map((step) => (
                  <li key={step.kind} className={`sheet-step sheet-${step.kind}`}>
                    <strong>{lang === "ar" ? step.title_ar : step.title_en}</strong>
                    <ul className="plain">
                      {step.lines.map((line, i) => <li key={i} dir="auto">{lang === "ar" ? line.ar : line.en}</li>)}
                    </ul>
                  </li>
                ))}
              </ol>
            </section>
          )}

          <section className="drawer-section" aria-labelledby="pkg-letter-h" data-testid="pkg-letter">
            <h4 id="pkg-letter-h"><Icon name="claim" />{t("pkg.letter")}</h4>
            {!sending ? <p className="muted">{t("pkg.noLetter")}</p> : (
              <>
                {pkg.body.corrections.pa_refs?.length ? <p className="evidence"><Icon name="info" /> {t("pkg.corrections", { refs: pkg.body.corrections.pa_refs.join(", ") })}</p> : null}
                {pkg.body.attachments.length > 0 && <p className="muted small">{t("pkg.attachments", { docs: pkg.body.attachments.join(", ") })}</p>}
                {pkg.deadline && <p className="muted small">{t("pkg.deadline", { date: fmt.date(pkg.deadline) })}</p>}
                <div className="segmented" role="group" aria-label={t("pkg.letter")}>
                  <button type="button" className={letterLang === "ar" ? "on" : ""} aria-pressed={letterLang === "ar"} onClick={() => setLetterLang("ar")}>{t("pkg.letterAr")}</button>
                  <button type="button" className={letterLang === "en" ? "on" : ""} aria-pressed={letterLang === "en"} onClick={() => setLetterLang("en")}>{t("pkg.letterEn")}</button>
                </div>
                <textarea className="letter" rows={14} dir={letterLang === "ar" ? "rtl" : "ltr"} value={letters[letterLang]} readOnly={!draft || !canEdit}
                  aria-label={`${t("pkg.letter")} (${letterLang === "ar" ? t("pkg.letterAr") : t("pkg.letterEn")})`}
                  onChange={(e) => setLetters((l) => ({ ...l, [letterLang]: e.target.value }))} />
                {draft && <p className="muted small">{t("pkg.letterHint")}</p>}
              </>
            )}
            <Disclosure title={t("pkg.evidence", { n: pkg.body.evidence.length })} icon="data" testId="pkg-evidence">
              <ol className="evidence-list">
                {pkg.body.evidence.map((e) => <li key={e.id}><Ltr><code>{e.id}</code></Ltr> <span dir="ltr">{e.summary}</span></li>)}
              </ol>
              <p className="muted small">{t("pkg.usage", { tools: fmt.num(Number(pkg.body.usage.tool_calls ?? 0)), calls: fmt.num(Number(pkg.body.usage.llm_calls ?? 0)) })}</p>
            </Disclosure>
          </section>

          <section className="drawer-section" aria-labelledby="pkg-review-h" data-testid="pkg-review">
            <h4 id="pkg-review-h"><Icon name="outcome" />{t("pkg.review")}</h4>
            {!canEdit && <p className="muted">{t("pkg.readOnly")}</p>}
            <PackageChat packageId={pkg.id} canEdit={canEdit} draft={draft} onApplied={() => void load(pkg.id)} />
          </section>

          {pkg.status === "sent" && (
            <section className="drawer-section" aria-labelledby="pkg-answer-h" data-testid="pkg-answer">
              <h4 id="pkg-answer-h"><Icon name="payer" />{t("pkg.answer")}</h4>
              {answeredRound ? <p className="ok-note">{t("pkg.answered", { round: pkg.round })}</p> : (
                <>
                  <p className="muted small">{t("pkg.answerLede")}</p>
                  <label className="field"><span>{t("pkg.decidedOn")}</span><input type="date" value={decidedOn} onChange={(e) => setDecidedOn(e.target.value)} /></label>
                  {Object.entries(answers).map(([seq, a]) => (
                    <fieldset key={seq} className="answer-row">
                      <legend>{t("pkg.item", { seq })}</legend>
                      <label className="field"><span>{t("pkg.outcome")}</span>
                        <select value={a.outcome} onChange={(e) => setAnswers((x) => ({ ...x, [seq]: { ...a, outcome: e.target.value as Outcome } }))}>
                          {OUTCOMES.map((o) => <option key={o} value={o}>{enumLabel(t, "outcome", o)}</option>)}
                        </select>
                      </label>
                      {a.outcome !== "denied" && (
                        <label className="field narrow"><span>{t("pkg.paid")}</span><input type="number" min="0" step="any" value={a.paid} onChange={(e) => setAnswers((x) => ({ ...x, [seq]: { ...a, paid: e.target.value } }))} /></label>
                      )}
                      {a.outcome !== "approved" && (
                        <>
                          <label className="field"><span>{t("pkg.codes")}</span><input value={a.codes} dir="ltr" onChange={(e) => setAnswers((x) => ({ ...x, [seq]: { ...a, codes: e.target.value } }))} /></label>
                          <label className="field grow"><span>{t("pkg.remark")}</span><input value={a.remark} dir="auto" onChange={(e) => setAnswers((x) => ({ ...x, [seq]: { ...a, remark: e.target.value } }))} /></label>
                        </>
                      )}
                    </fieldset>
                  ))}
                  <button type="button" className="btn btn-primary" disabled={!canEdit || busy != null} onClick={saveAnswer} data-testid="pkg-save-answer">{t("pkg.saveAnswer")}</button>
                </>
              )}
            </section>
          )}
        </>
      )}
    </DrawerShell>
  );
}
