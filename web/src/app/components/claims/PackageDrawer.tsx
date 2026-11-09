import { useCallback, useEffect, useRef, useState } from "react";
import {
  OUTCOMES, getClaim, getPackage, preparePackage, recordAnswer, reviewPackage,
  type AnswerItem, type ClaimDetail, type CorrectionReview, type DrawerRow, type Outcome, type PackageDetail, type FollowupRow,
} from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { desksOf } from "../../../shared/roles";
import { Link } from "react-router-dom";
import { PackageChat } from "./PackageChat";
import { enumLabel, useLang, useNameIn, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { DrawerShell } from "../DrawerShell";
import { Icon } from "../../../shared/components/Icon";
import { RowDeadline, saudiToday } from "./Deadline";

interface Props {
  row: DrawerRow;
  canEdit: boolean;
  /** Clinical or administrative review authority. Recording sending requires preparation access. */
  canApprove?: boolean;
  onChanged: () => void;
  onClose: () => void;
  onApproved?: () => void;
  autoPrepare?: boolean;
  fourEyes?: boolean;
  timeline?: FollowupRow["timeline"];
  onReviewLine?: () => void;
}

interface AnswerDraft {
  selected: boolean;
  outcome: Outcome;
  paid: string;
  codes: string;
  remark: string;
}

const SENDING = new Set(["appeal", "request_reason", "correct"]);
const today = saudiToday;

/** The one sentence a person reads first: who does what now with this package (#5 of the recovery backlog). */
function nextKey(actions: string[], status: string, answered = false) {
  if (status === "rejected") return "ux.reply.rejected" as const;
  if (status === "sent" && answered) return "ux.reply.completed" as const;
  if (status === "approved" && !actions.some((action) => SENDING.has(action))) return "ux.reply.closed" as const;
  if (status === "sent") return "pkg.next.sent" as const;
  if (status === "approved") return "pkg.next.approved" as const;
  if (actions.includes("appeal")) return "pkg.next.appeal" as const;
  if (actions.includes("correct")) return "pkg.next.correct" as const;
  if (actions.includes("request_reason")) return "pkg.next.ask" as const;
  return "pkg.next.nothing" as const;
}

/** One denied claim: the agent's package (actions, tasks, letters, evidence), the review, and the payer's answer. */
export function PackageDrawer({ row, canEdit, canApprove = canEdit, onChanged, onClose, onApproved, autoPrepare = false, fourEyes = false, timeline, onReviewLine }: Props) {
  const { token, me } = useAuth();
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
  const [receivedOn, setReceivedOn] = useState("");
  const initialPrepare = useRef(false);
  const answerSection = useRef<HTMLElement>(null);
  const errorSection = useRef<HTMLDivElement>(null);
  const [answers, setAnswers] = useState<Record<number, AnswerDraft>>({});
  const [corrections, setCorrections] = useState<Record<number, CorrectionReview>>({});
  const loadingId = useRef(0);
  // the rules' package is shown at once; a language model may refine it in the background (docs/services/recovery.md)
  const [refining, setRefining] = useState(false);
  const [refinedReady, setRefinedReady] = useState(false);
  const refRef = useRef(row.claim_ref);
  refRef.current = row.claim_ref;

  const load = useCallback(async (packageId: number | null) => {
    if (!token) return;
    const id = ++loadingId.current;
    setError(null);
    try {
      const [c, p] = await Promise.all([getClaim(token, row.claim_ref), packageId ? getPackage(token, packageId) : Promise.resolve(null)]);
      if (id !== loadingId.current) return;
      setClaim(c);
      setPkg(p);
      setLetters({ en: p?.body.letter_en ?? "", ar: p?.body.letter_ar ?? "" });
      setCorrections(Object.fromEntries((p?.actions ?? []).filter((a) => a.action === "correct").map((a) => {
        const saved = p?.body.correction_reviews?.find((r) => r.item_seq === a.item_seq);
        return [a.item_seq, saved ?? { item_seq: a.item_seq, source_reference: "", change: "", confirmed: false }];
      })));
      setAnswers(Object.fromEntries((p?.actions ?? []).filter((a) => SENDING.has(a.action) && !c.items.find((i) => i.seq === a.item_seq)?.decisions.some((d) => d.round > (p?.round ?? 0))).map((a) => [
        a.item_seq, { selected: false, outcome: "approved" as Outcome, paid: "", codes: "", remark: "" }])));
    } catch (e) {
      if (id === loadingId.current) setError(e);
    }
  }, [token, row.claim_ref]);
  useEffect(() => () => { loadingId.current += 1; }, [row.claim_ref]);

  useEffect(() => {
    if (autoPrepare && canEdit && token && !row.package && !initialPrepare.current) {
      initialPrepare.current = true;
      setBusy("prepare");
      preparePackage(token, row.claim_ref).then((made) => { setRefining(Boolean(made.refining)); return load(made.id); })
        .catch(setError).finally(() => setBusy(null));
    } else if (!initialPrepare.current || row.package) void load(row.package?.id ?? null);
  }, [load, row.package, row.claim_ref, token, autoPrepare, canEdit]);

  useEffect(() => {
    if (error) errorSection.current?.scrollIntoView?.({ block: "nearest" });
  }, [error]);

  async function act(name: string, call: () => Promise<unknown>, nextPackage?: (r: unknown) => number | null) {
    setBusy(name);
    setError(null);
    try {
      const r = await call();
      await load(nextPackage ? nextPackage(r) : pkg?.id ?? null);
      onChanged();
      if (name === "approve") onApproved?.();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  const item = (seq: number) => claim?.items.find((i) => i.seq === seq);
  const answeredRound = Boolean(pkg && claim && pkg.actions.filter((a) => SENDING.has(a.action)).every((a) =>
    claim.items.find((i) => i.seq === a.item_seq)?.decisions.some((d) => d.round > pkg.round)));
  const approvalAllowed = canApprove && (!pkg?.desk || desksOf(me).includes(pkg.desk)) && !(fourEyes && pkg?.created_by === me?.user);
  const sending = pkg ? pkg.actions.some((a) => SENDING.has(a.action)) : false;
  const currentStep = pkg?.status === "sent" ? 2 : pkg?.status === "approved" ? 1 : 0;
  const draft = pkg?.status === "draft";
  const stale = Boolean(pkg && (!pkg.readiness || pkg.readiness.state === "stale"));
  const blocked = Boolean(pkg && (stale || pkg.readiness?.blockers.length));
  const correctionRows = Object.values(corrections);
  const focusAction = pkg?.actions.find((a) => a.item_seq === row.focus_item) ?? pkg?.actions[0];
  const focusLine = focusAction && item(focusAction.item_seq);
  const otherTasks = pkg?.tasks.filter((task) => task.kind !== "correction") ?? [];
  const correctionsComplete = correctionRows.every((c) => c.confirmed && c.source_reference.trim().length >= 3 && c.change.trim().length >= 10);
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
  const approve = () => token && pkg && !blocked && correctionsComplete && void act("approve", () => reviewPackage(token, pkg.id, "approve", {
    version: pkg.version,
    correction_reviews: correctionRows,
    note: note.trim() || undefined,
    ...(letters.en !== pkg.body.letter_en ? { letter_en: letters.en } : {}),
    ...(letters.ar !== pkg.body.letter_ar ? { letter_ar: letters.ar } : {}),
  }));
  const reject = () => token && pkg && void act("reject", () => reviewPackage(token, pkg.id, "reject", { version: pkg.version, note: note.trim() || undefined }));
  const markSent = () => token && pkg && void act("sent", () => reviewPackage(token, pkg.id, "sent", { version: pkg.version, sent_on: sentOn }));
  const saveAnswer = () => {
    if (!token || !pkg) return;
    const items: AnswerItem[] = Object.entries(answers).filter(([, a]) => a.selected).map(([seq, a]) => ({
      item_seq: Number(seq), outcome: a.outcome, approved_amount: Number(a.paid),
      reason_codes: a.codes.split(/[,،\s]+/).map((c) => c.trim()).filter(Boolean), remark: a.remark.trim() || undefined,
    }));
    void act("answer", () => recordAnswer(token, row.claim_ref, decidedOn, items, receivedOn));
  };

  // the decisions live in the drawer's footer: always in view however long the letter is
  const footer = !pkg ? (busy !== "prepare" ? (
    <button type="button" className="btn btn-primary" disabled={!canEdit || busy != null} onClick={prepare}>{t("pkg.prepare")}</button>
  ) : null) : (
    <div className="drawer-actions" data-testid="pkg-decide">
      {busy && <span className="muted small" role="status">{t("ux.reply.saving")}</span>}
      {pkg.status === "sent" && !answeredRound && <button type="button" className="btn btn-primary" onClick={() => { answerSection.current?.scrollIntoView({ block: "start" }); answerSection.current?.focus({ preventScroll: true }); }}>{t(canEdit ? "ux.followup.action.follow_up" : "agent.open")}</button>}
      {pkg.status === "approved" && pkg.sending && (
        <>
          <label className="field field-inline"><span>{t("pkg.sentOn")}</span><input disabled={!canEdit} type="date" max={today()} value={sentOn} onChange={(e) => setSentOn(e.target.value)} /></label>
          <button type="button" className="btn btn-primary" disabled={!canEdit || busy != null || !sentOn || blocked} onClick={markSent} data-testid="pkg-sent">{t("pkg.markSent")}</button>
        </>
      )}
      {draft && approvalAllowed && sending && !blocked && <button type="button" className="btn btn-primary" disabled={busy != null || !correctionsComplete} onClick={approve} data-testid="pkg-approve">{t(pkg.actions.some((a) => a.action === "appeal" || a.action === "request_reason") ? "pkg.approve" : "pkg.approveCorrection")}{edited ? " *" : ""}</button>}
      {(draft || pkg.status === "approved") && approvalAllowed && <button type="button" className="btn" disabled={busy != null} onClick={reject}>{t("pkg.reject")}</button>}
      {draft && !approvalAllowed && <span className="muted small">{t("pkg.awaitsApprover")}</span>}
      {canPrepare && <button type="button" className={`btn ${stale ? "btn-primary" : "btn-quiet drawer-actions-end"}`} disabled={busy != null} onClick={prepare}>{stale ? t("quality.reply.refresh") : pkg.status === "sent" ? t("pkg.prepareNext") : t("pkg.prepareAgain")}</button>}
    </div>
  );
  return (
    <DrawerShell
      wide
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
      {focusLine && focusAction && !stale && <section className="reply-line-context" data-testid="reply-line-context">
        <div className="chip-row"><span className="badge">{t("pkg.item", { seq: focusAction.item_seq })}</span><Ltr>{focusLine.service_code}</Ltr><bdi>{focusLine.service_name}</bdi></div>
        {focusAction.reason_code && <p className="small">{t("pkg.reason")}: <Ltr>{focusAction.reason_code}</Ltr> <span dir="auto">{lang === "ar" ? row.denial_meaning?.ar : row.denial_meaning?.en}</span></p>}
        <p dir="auto">{lang === "ar" ? focusAction.note_ar || focusAction.note : focusAction.note}</p>
      </section>}
      {pkg && <>
        {sending && <ol className="reply-progress" aria-label={t("ux.reply.progress")}>
          {(["review", "send", "response"] as const).map((step, index) => {
            const complete = index < currentStep || answeredRound;
            return <li key={step} className={complete ? "is-complete" : index === currentStep ? "is-current" : ""} aria-current={!answeredRound && index === currentStep ? "step" : undefined}><span aria-hidden="true">{complete ? "✓" : fmt.num(index + 1)}</span>{t(`ux.reply.${step}`)}</li>;
          })}
        </ol>}
        <section className={`drawer-section reply-next ${blocked ? "reply-blocked" : correctionRows.length && draft ? "reply-correction" : "fix-box"}`} aria-labelledby="pkg-next-h" data-testid="pkg-next">
          <h4 id="pkg-next-h"><Icon name={blocked ? "alert" : "review"} />{t(stale ? "quality.reply.staleTitle" : blocked ? "quality.reply.blockedTitle" : correctionRows.length && draft ? "quality.correction.title" : "pkg.next.title")}</h4>
          <p>{t(stale ? "quality.reply.staleHint" : blocked ? "quality.reply.blockedHint" : correctionRows.length && draft ? "quality.correction.hint" : nextKey(pkg.actions.map((a) => a.action), pkg.status, answeredRound))}</p>
          {stale && pkg.status === "approved" && <p>{t("quality.reply.returnApproved")}</p>}
          {pkg.status === "approved" && sending && <p className="small">{t("ux.reply.manualSend")}</p>}
        </section>
      </>}
      <dl className="facts facts-grid reply-facts">
        <div><dt>{t("agent.col.stake")}</dt><dd><Ltr>{fmt.amount(row.at_stake)}</Ltr></dd></div>
        <div><dt>{t("agent.col.items")}</dt><dd><Ltr>{fmt.num(row.denied_items)}</Ltr></dd></div>
        {(row.deadline || row.payer_due) && <div><dt>{t("agent.col.deadline")}</dt><dd><RowDeadline row={row} /></dd></div>}
      </dl>
      {timeline && timeline.length > 0 && <details className="disclosure reply-history"><summary>{t("followup.timeline")}</summary><ol className="reply-timeline" aria-label={t("followup.timeline")}>{timeline.map((step) => <li key={step.event}><strong>{t(`followup.event.${step.event}`)}</strong><span>{fmt.date(step.at)}</span></li>)}</ol></details>}
      {pkg && sending && !stale && <p className="reply-coverage">{t("reply.coverage", { items: pkg.actions.filter((a) => SENDING.has(a.action)).map((a) => a.item_seq).join("، ") })}</p>}
      {claim && <details className="disclosure" data-testid="reply-claim-overview"><summary>{t("reply.claimOverview")}</summary>
        <ul className="plain claim-overview">{claim.items.map((line) => {
          const decision = [...line.decisions].sort((a, b) => b.round - a.round)[0];
          const included = pkg?.actions.some((a) => a.item_seq === line.seq && SENDING.has(a.action));
          return <li key={line.seq}><Ltr>{line.seq}</Ltr><bdi>{line.service_name || line.service_code}</bdi>
            {decision && <span className="status-chip">{enumLabel(t, "outcome", decision.outcome)} · {t("pkg.paid")}: {fmt.amount(decision.approved_amount)}</span>}
            {included && <small>{t("reply.included")}</small>}</li>;
        })}</ul>
      </details>}
      {otherTasks.length > 0 && <p className="notice">{t("reply.remaining", { n: otherTasks.length })}</p>}
      {pkg?.status === "sent" && answeredRound && <p className="notice">{t("followup.moneyNote")} <Link to={`/recovery?q=${encodeURIComponent(row.claim_ref)}`}>{t("reply.return")}</Link></p>}
      <div ref={errorSection}><ErrorBanner message={error == null ? null : errorMessage(error, t)} /></div>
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
          {!stale && correctionRows.length > 0 && <section className="drawer-section correction-review" aria-labelledby="correction-review-title" data-testid="correction-review">
            <h4 id="correction-review-title">{t("quality.correction.record")}</h4>
            <p className="muted small">{t("quality.correction.sourceHint")}</p>
            {onReviewLine && draft && <button type="button" className="link-btn" onClick={onReviewLine}>{t("quality.correction.noChange")}</button>}
            {correctionRows.map((c) => <fieldset key={c.item_seq} disabled={!draft || !approvalAllowed || busy != null}>
              <legend>{t("pkg.item", { seq: c.item_seq })}</legend>
              <label className="field"><span>{t("quality.correction.source")}</span><input dir="auto" value={c.source_reference} maxLength={200} onChange={(e) => setCorrections((all) => ({ ...all, [c.item_seq]: { ...c, source_reference: e.target.value, confirmed: false } }))} /></label>
              <label className="field"><span>{t("quality.correction.change")}</span><textarea dir="auto" value={c.change} minLength={10} maxLength={2000} rows={3} onChange={(e) => setCorrections((all) => ({ ...all, [c.item_seq]: { ...c, change: e.target.value, confirmed: false } }))} /></label>
              <label className="correction-attestation"><input type="checkbox" checked={c.confirmed} onChange={(e) => setCorrections((all) => ({ ...all, [c.item_seq]: { ...c, confirmed: e.target.checked } }))} /><span>{t("quality.correction.confirm")}</span></label>
            </fieldset>)}
          </section>}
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
            <details className="drawer-section disclosure reply-section" open={pkg.status === "approved"} data-testid="pkg-sheet">
              <summary id="pkg-sheet-h">{t("pkg.sheet")}</summary>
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
            </details>
          )}

          <details className="drawer-section disclosure reply-section" open={draft || pkg.status === "approved"} data-testid="pkg-letter">
            <summary id="pkg-letter-h">{t("pkg.letter")}</summary>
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
              <p className="muted small">{t("ux.estimate")}: {fmt.amount(pkg.priority)}. {t("ux.reply.estimateHint")}</p>
            </Disclosure>
          </details>

          <details className="drawer-section disclosure reply-section" data-testid="pkg-review">
            <summary id="pkg-review-h">{t(draft ? "ux.reply.assistance" : "pkg.review")}</summary>
            {!canEdit && <p className="muted">{t("pkg.readOnly")}</p>}
            <PackageChat packageId={pkg.id} canEdit={canEdit} draft={draft} onApplied={() => void load(pkg.id)} />
          </details>

          {pkg.status === "sent" && (
            <section ref={answerSection} tabIndex={-1} className="drawer-section reply-answer" aria-labelledby="pkg-answer-h" data-testid="pkg-answer">
              <h4 id="pkg-answer-h"><Icon name="payer" />{t("pkg.answer")}</h4>
              {answeredRound ? <p className="ok-note">{t("pkg.answered", { round: pkg.round })}</p> : (
                <>
                  <p className="muted small">{t("pkg.answerLede")}</p>
                  <div className="form-grid"><label className="field"><span>{t("pkg.decidedOn")}</span><input disabled={!canEdit} type="date" value={decidedOn} onChange={(e) => setDecidedOn(e.target.value)} /></label>
                  <label className="field"><span>{t("reply.receivedOn")}</span><input disabled={!canEdit} type="date" value={receivedOn} min={decidedOn} onChange={(e) => setReceivedOn(e.target.value)} /><small>{t("reply.receiptHint")}</small></label></div>
                  {Object.entries(answers).map(([seq, a]) => (
                    <fieldset key={seq} className={`answer-row${a.selected ? " is-selected" : ""}`} disabled={!canEdit}>
                      <legend><label className="check"><input type="checkbox" checked={a.selected} onChange={(e) => setAnswers((x) => ({ ...x, [seq]: { ...a, selected: e.target.checked } }))} />{t("pkg.item", { seq })}</label></legend>
                      <label className="field"><span>{t("pkg.outcome")}</span>
                        <select disabled={!a.selected} value={a.outcome} onChange={(e) => setAnswers((x) => ({ ...x, [seq]: { ...a, outcome: e.target.value as Outcome } }))}>
                          {OUTCOMES.map((o) => <option key={o} value={o}>{enumLabel(t, "outcome", o)}</option>)}
                        </select>
                      </label>
                      <label className="field narrow"><span>{t("pkg.paid")}</span><input disabled={!a.selected} type="number" min="0" step="any" value={a.paid} onChange={(e) => setAnswers((x) => ({ ...x, [seq]: { ...a, paid: e.target.value } }))} /></label>
                      {a.outcome !== "approved" && (
                        <>
                          <label className="field"><span>{t("pkg.codes")}</span><input disabled={!a.selected} value={a.codes} dir="ltr" onChange={(e) => setAnswers((x) => ({ ...x, [seq]: { ...a, codes: e.target.value } }))} /></label>
                          <label className="field grow"><span>{t("pkg.remark")}</span><input disabled={!a.selected} value={a.remark} dir="auto" onChange={(e) => setAnswers((x) => ({ ...x, [seq]: { ...a, remark: e.target.value } }))} /></label>
                        </>
                      )}
                    </fieldset>
                  ))}
                  <button type="button" className="btn btn-primary" disabled={!canEdit || busy != null || !Object.values(answers).some((a) => a.selected) || Object.values(answers).some((a) => a.selected && (!a.paid.trim() || !Number.isFinite(Number(a.paid)) || Number(a.paid) < 0)) || !decidedOn || (Boolean(receivedOn) && receivedOn < decidedOn)} onClick={saveAnswer} data-testid="pkg-save-answer">{t("pkg.saveAnswer")}</button>
                </>
              )}
            </section>
          )}
        </>
      )}
    </DrawerShell>
  );
}
