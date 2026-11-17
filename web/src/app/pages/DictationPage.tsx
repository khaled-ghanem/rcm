import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { canApprove, canChange } from "../../shared/roles";
import { useSearchParams } from "react-router-dom";
import { codeMessage, errorMessage } from "../../shared/api/client";
import {
  FORM_SECTIONS, NOT_DOCUMENTED, approveAndPredict, getEncounter, getEncounterClaims, linkEncounter, listEncounters,
  processDictation, type ClinicalForm, type CodeSuggestion, type Encounter, type EncounterRow, type LinkResult,
  type LinkableClaim,
} from "../../shared/api/dictation";
import { useAuth } from "../auth";
import { ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { Icon } from "../../shared/components/Icon";
import { NameCombobox } from "../components/NameCombobox";
import { TrafficLight } from "../components/TrafficLight";
import { CodePicker, type Picked } from "../components/dictation/CodePicker";
import { Recorder } from "../components/dictation/Recorder";
import { enumLabel, useLang, useT, type MsgKey } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";

function StepOne({ onDone }: { onDone: (e: Encounter) => void }) {
  const { token } = useAuth();
  const t = useT();
  const [text, setText] = useState("");
  const [audio, setAudio] = useState<{ blob: Blob; name: string } | null>(null);
  const [payer, setPayer] = useState("");
  const [department, setDepartment] = useState("");
  const [member, setMember] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const submit = async () => {
    if (!token || (!text.trim() && !audio)) return;
    setBusy(true);
    setError(null);
    try {
      onDone(await processDictation(token, { text, audio: audio?.blob, filename: audio?.name, payer, department, member_id: member }));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="card" aria-labelledby="step1-h">
      <h2 id="step1-h" className="card-title"><span className="step-no">1</span> {t("dict.step1")}</h2>
      <p className="muted small">{t("dict.step1.lede")}</p>
      <div className="dict-inputs">
        <Recorder onRecorded={(blob, name) => setAudio({ blob, name })} />
        <label className="btn">
          {t("dict.upload")}
          <input type="file" accept="audio/*" className="sr-only" onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) setAudio({ blob: f, name: f.name });
          }} />
        </label>
        {audio && <span className="pill mark-done">{t("dict.audioReady", { name: audio.name })}</span>}
      </div>
      <div className="field">
        <label htmlFor="dict-text">{t("dict.text")}</label>
        <textarea id="dict-text" rows={5} dir="auto" value={text} placeholder={t("dict.text.ph")} onChange={(e) => setText(e.target.value)} />
      </div>
      <div className="grid">
        <div className="field"><label htmlFor="dict-payer">{t("dict.payer")}</label>
          <NameCombobox id="dict-payer" field="payer" value={payer} onChange={setPayer} showHint={false} /></div>
        <div className="field"><label htmlFor="dict-dept">{t("dict.department")}</label>
          <NameCombobox id="dict-dept" field="department" value={department} onChange={setDepartment} showHint={false} /></div>
        <div className="field"><label htmlFor="dict-member">{t("dict.member")}</label>
          <input id="dict-member" dir="ltr" value={member} autoComplete="off" onChange={(e) => setMember(e.target.value)} /></div>
      </div>
      <p className="muted small">{t("dict.privacy")}</p>
      <div className="form-actions">
        <button type="button" className="btn btn-primary btn-lg" disabled={busy || (!text.trim() && !audio)} onClick={() => void submit()}>
          {t("dict.process")}
        </button>
        {busy && <Spinner label={t("dict.processing")} />}
      </div>
      <ErrorBanner message={error ? errorMessage(error, t) : null} />
    </section>
  );
}

function ReviewAndCheck({ encounter, onChecked, onFresh }: { encounter: Encounter; onChecked: (e: Encounter) => void; onFresh: (e: Encounter) => void }) {
  const { token, me } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const { lang } = useLang();
  const [form, setForm] = useState<ClinicalForm>(encounter.clinical_form);
  const [dx, setDx] = useState<Picked[]>(encounter.approved?.diagnoses ?? []);
  const [px, setPx] = useState<Picked[]>(encounter.approved?.procedures ?? []);
  const [payer, setPayer] = useState(encounter.payer ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const flags = encounter.verification.flags ?? [];
  const gaps = encounter.verification.gaps ?? [];
  const canEdit = canChange(me, "documentation");  // a coder edits; only a clinician approves the codes
  const canSign = canApprove(me, "documentation");
  const toggle = (list: Picked[], set: (p: Picked[]) => void) => (s: CodeSuggestion) =>
    set(list.some((p) => p.code === s.code) ? list.filter((p) => p.code !== s.code) : [...list, { ...s, doctor_approved: true, quantity: 1, amount: 0 }]);
  // the doctor said more than the unspecified code: it gives way to the specific one (picked, approved by this click)
  const replaceDx = (from: string, to: CodeSuggestion) =>
    setDx((list) => [...list.filter((p) => p.code !== from && p.code !== to.code), { ...to, doctor_approved: true, quantity: 1, amount: 0 }]);
  const run = async () => {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      onChecked(await approveAndPredict(token, encounter.encounter_id, {
        clinical_form: form, diagnoses: dx.map((d) => d.code), payer: payer || undefined, lang,
        procedures: px.map((p) => ({ code: p.code, quantity: p.quantity ?? 1, amount: p.amount ?? 0 })) }));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const check = encounter.check;
  const notePending = encounter.necessity_note?.source === "pending";
  usePoll(encounter.encounter_id, notePending, onFresh);
  return (
    <>
      <section className="card" aria-labelledby="step2-h">
        <h2 id="step2-h" className="card-title"><span className="step-no">2</span> {t("dict.step2")}</h2>
        <p className="muted small">
          {encounter.structured_by === "none" ? t("dict.noModel") : t("dict.byModel", { model: encounter.structured_by ?? "-" })}
        </p>
        <details className="disclosure" open={(encounter.low_confidence?.length ?? 0) + (encounter.corrections?.length ?? 0) > 0}>
          <summary><span className="disclosure-title">{t("dict.transcription")}</span></summary>
          <div className="disclosure-body"><Heard encounter={encounter} /></div>
        </details>
        <div className="clinical-form">
          {FORM_SECTIONS.map((s) => {
            const mine = flags.filter((f) => f.section === s);
            return (
              <div key={s} className={`field wide${mine.length ? " needs-review" : ""}`}>
                <label htmlFor={`sec-${s}`}>{t(`dict.section.${s}`)}</label>
                <textarea id={`sec-${s}`} rows={s === "history_of_present_illness" ? 4 : 2} lang="en" dir="ltr"
                  className={form[s] === NOT_DOCUMENTED ? "is-empty" : undefined} value={form[s]} readOnly={!canEdit}
                  onChange={(e) => setForm((f) => ({ ...f, [s]: e.target.value }))} />
                {mine.map((f, i) => (
                  <p key={i} className="flag small">{enumLabel(t, "dict.flag", f.kind)}: <Ltr>{f.text}</Ltr></p>
                ))}
              </div>
            );
          })}
        </div>
        {gaps.length > 0 && (
          <div className="gaps">
            <h3>{t("dict.gaps")}</h3>
            <ul>{gaps.map((g) => <li key={g.key}>{lang === "ar" ? g.text_ar : g.text_en}</li>)}</ul>
          </div>
        )}
      </section>
      <div className="dict-codes">
        <CodePicker title={t("dict.diagnoses")} system="icd10am" groups={encounter.suggested_diagnoses} picked={dx} onToggle={toggle(dx, setDx)} onReplace={replaceDx} />
        <CodePicker title={t("dict.procedures")} system="sbs" groups={encounter.suggested_procedures} picked={px} onToggle={toggle(px, setPx)}
          withAmounts onAmount={(code, field, value) => setPx((list) => list.map((p) => (p.code === code ? { ...p, [field]: value } : p)))} />
      </div>
      <section className="card" aria-labelledby="step3-h">
        <h2 id="step3-h" className="card-title"><span className="step-no">3</span> {t("dict.step3")}</h2>
        <div className="grid">
          <div className="field"><label htmlFor="dict-payer2">{t("dict.payer")}</label>
            <NameCombobox id="dict-payer2" field="payer" value={payer} onChange={setPayer} showHint={false} /></div>
        </div>
        {canEdit && !canSign && <p className="muted">{t("dict.clinicianApproves")}</p>}
        {canSign && (
          <div className="form-actions">
            <button type="button" className="btn btn-primary btn-lg" disabled={busy || dx.length + px.length === 0} onClick={() => void run()}>
              {t("dict.approveCheck")}
            </button>
            {busy && <Spinner label={t("dict.checking")} />}
          </div>
        )}
        <ErrorBanner message={error ? errorMessage(error, t) : null} />
        {check && (
          <div className="check-result" data-testid="dict-check">
            {check.risk != null ? (
              <p className={`risk-line ${check.risk >= 0.5 ? "is-high" : "is-low"}`}>
                {t("dict.risk", { p: fmt.pct(check.risk) })}
              </p>
            ) : (
              <p className="muted">{check.note === "no_services" ? t("dict.noServices") : t("dict.notScored")}</p>
            )}
            <ul className="issue-list">
              {check.lines.map((l) => (
                <li key={l.code} className="issue-card">
                  <div className="issue-top"><span className="issue-kind"><Ltr>{l.code}</Ltr> · <span lang="en" dir="ltr">{l.description}</span></span>
                    <TrafficLight light={l.light} /></div>
                  {l.headline && <p className="issue-title">{l.headline}</p>}
                  {l.next_steps.length > 0 && <ul>{l.next_steps.map((s, i) => <li key={i}>{s}</li>)}</ul>}
                </li>
              ))}
            </ul>
            {notePending && <Spinner label={t("dict.note.pending")} />}
            {encounter.necessity_note && !notePending && (
              <div className="note-box">
                <h3>{t("dict.note")}</h3>
                <p lang="en" dir="ltr">{encounter.necessity_note.text}</p>
                <p className="muted small">{encounter.necessity_note.source === "model" ? t("dict.note.model") : t("dict.note.template")}</p>
                <button type="button" className="btn" onClick={() => void navigator.clipboard?.writeText(encounter.necessity_note!.text)}>
                  {t("rec.letter.copy")}
                </button>
              </div>
            )}
          </div>
        )}
      </section>
      {(encounter.status === "approved" || encounter.status === "checked") && <ClaimLink encounter={encounter} onFresh={onFresh} />}
    </>
  );
}

/**
 * Step 4: the approved note joins the patient's claim (the claim check counts it as a document, the recovery agent
 * cites it). Only for a hospital that works with claims; the patient's claims are proposed, nearest date first.
 */
export function ClaimLink({ encounter, onFresh }: { encounter: Encounter; onFresh: (e: Encounter) => void }) {
  const t = useT();
  const fmt = useFmt();
  const { token, me } = useAuth();
  const works = (me?.products ?? []).some((p) => p === "claims" || p === "recovery");
  const [claims, setClaims] = useState<LinkableClaim[] | null>(null);
  const [picked, setPicked] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<LinkResult | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    if (!token || !works) return;
    getEncounterClaims(token, encounter.encounter_id).then((r) => {
      setClaims(r.claims);
      const first = r.claims.find((c) => !c.linked);
      if (first) setPicked(first.claim_ref);
    }).catch(() => setClaims([]));
  }, [token, works, encounter.encounter_id]);
  if (!works) return null;
  async function link() {
    if (!token || !picked.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const r = await linkEncounter(token, encounter.encounter_id, picked.trim());
      setDone(r);
      onFresh({ ...encounter, claim_ref: r.claim_ref });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card claim-link" aria-labelledby="step4-h">
      <h2 id="step4-h" className="card-title"><span className="step-no">4</span> {t("dict.link.title")}</h2>
      <p className="muted">{t("dict.link.lede")}</p>
      {done && (
        <div className="banner banner-info" role="status">
          {t(done.attached ? "dict.link.attached" : "dict.link.onFile", { claim: done.claim_ref })}
        </div>
      )}
      {!done && encounter.claim_ref && <p className="claim-link-now"><Icon name="link" size={16} />{t("dict.link.already", { claim: encounter.claim_ref })}</p>}
      <ErrorBanner message={error ? codeMessage(error, t) ?? errorMessage(error, t) : null} />
      {claims === null ? <Spinner label={t("common.loading")} /> : (
        <form className="claim-link-form" onSubmit={(e) => { e.preventDefault(); void link(); }}>
          {claims.length > 0 ? (
            <fieldset className="claim-link-list">
              <legend>{t("dict.link.patientClaims")}</legend>
              {claims.map((c) => (
                <label key={c.claim_ref} className={`claim-link-item${picked === c.claim_ref ? " is-on" : ""}`}>
                  <input type="radio" name="link-claim" value={c.claim_ref} checked={picked === c.claim_ref} onChange={() => setPicked(c.claim_ref)} />
                  <span className="claim-link-ref"><Ltr>{c.claim_ref}</Ltr></span>
                  <span className="muted small">{fmt.date(c.service_date)} · <bdi>{c.payer}</bdi></span>
                  <span className={`phase ${c.answered ? "phase-scheduled" : "phase-trial"}`}>{t(c.answered ? "dict.link.answered" : "dict.link.notSent")}</span>
                  {c.has_note && <span className="muted small">{t("dict.link.hasNote")}</span>}
                </label>
              ))}
            </fieldset>
          ) : (
            <p className="muted small">{t(encounter.has_member ? "dict.link.noClaims" : "dict.link.noPatient")}</p>
          )}
          <div className="field">
            <label htmlFor="link-ref">{t("dict.link.ref")}</label>
            <input id="link-ref" dir="ltr" value={picked} onChange={(e) => setPicked(e.target.value)} placeholder="CLM-…" />
          </div>
          <button type="submit" className="btn btn-primary" disabled={busy || !picked.trim()}><Icon name="link" size={16} />{t("dict.link.go")}</button>
        </form>
      )}
    </section>
  );
}

const POLL_MS = 3000;
const FAILURES: Record<string, MsgKey> = {
  "nothing could be heard in the recording": "dict.err.silent",
  "the recording could not be transcribed": "dict.err.transcribe",
  "speech recognition is not installed on this server; send the text": "dict.err.noSpeech",
  "processing was interrupted; send it again": "dict.err.interrupted",
};

/** The transcript with the words the recognizer was unsure of marked, then what was corrected or is to check. */
export function Heard({ encounter }: { encounter: Encounter }) {
  const t = useT();
  const text = encounter.transcription;
  const parts: { text: string; unsure: boolean }[] = [];
  let at = 0;
  const lower = text.toLowerCase();
  for (const span of encounter.low_confidence ?? []) {
    const found = lower.indexOf(span.text.toLowerCase(), at);
    if (found < 0) continue;
    if (found > at) parts.push({ text: text.slice(at, found), unsure: false });
    parts.push({ text: text.slice(found, found + span.text.length), unsure: true });
    at = found + span.text.length;
  }
  parts.push({ text: text.slice(at), unsure: false });
  const fixes = encounter.corrections ?? [];
  const unsure = parts.some((p) => p.unsure);
  return (
    <div className="heard" data-testid="dict-heard">
      <p dir="auto">
        {parts.map((p, i) => (p.unsure
          ? <mark key={i} className="stt-unsure" title={t("dict.heard.unsureTip")}>{p.text}</mark>
          : <span key={i}>{p.text}</span>))}
      </p>
      {unsure && <p className="small muted">{t("dict.heard.unsure")}</p>}
      {fixes.length > 0 && (
        <ul className="small heard-fixes" aria-label={t("dict.heard.fixes")}>
          {fixes.map((f, i) => (
            <li key={i}>{t(`dict.fix.${f.kind}` as MsgKey, { from: f.from, to: f.to ?? "" })}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Asks for the encounter again every few seconds while `waiting`, and hands the fresh copy on. */
function usePoll(id: string, waiting: boolean, onFresh: (e: Encounter) => void) {
  const { token } = useAuth();
  useEffect(() => {
    if (!token || !waiting) return;
    let live = true;
    const timer = window.setInterval(() => {
      getEncounter(token, id).then((e) => { if (live) onFresh(e); }).catch(() => undefined);
    }, POLL_MS);
    return () => { live = false; window.clearInterval(timer); };
  }, [token, id, waiting, onFresh]);
}

/** A dictation being written in the background (CPU servers): what is happening, for how long, then the form. */
function Working({ encounter, onFresh, onRetry }: { encounter: Encounter; onFresh: (e: Encounter) => void; onRetry: () => void }) {
  const t = useT();
  const [seconds, setSeconds] = useState(0);
  const waiting = encounter.status === "processing";
  usePoll(encounter.encounter_id, waiting, onFresh);
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => window.clearInterval(timer);
  }, [waiting]);
  if (!waiting) {
    const reason = encounter.verification.error ?? "";
    return (
      <section className="card" aria-labelledby="dict-failed-h" data-testid="dict-failed">
        <h2 id="dict-failed-h" className="card-title">{t("dict.failed.title")}</h2>
        <p className="muted">{t(FAILURES[reason] ?? "dict.err.generic")}</p>
        <button type="button" className="btn btn-primary" onClick={onRetry}>{t("dict.failed.again")}</button>
      </section>
    );
  }
  const heard = encounter.stage === "structuring" && encounter.transcription;
  return (
    <section className="card" aria-labelledby="dict-working-h" aria-live="polite" data-testid="dict-working">
      <h2 id="dict-working-h" className="card-title"><span className="spinner" aria-hidden="true" /> {t("dict.working.title")}</h2>
      <p className="muted">{t(heard ? "dict.working.heard" : "dict.working.body")}</p>
      {heard && <Heard encounter={encounter} />}
      <p className="small muted"><Ltr>{t("dict.working.elapsed", { s: seconds })}</Ltr></p>
    </section>
  );
}

/** Documentation and coding: from the doctor's voice to a faithful English form, ticked codes and the check before sending. */
export function DictationPage() {
  const { token } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const [params, setParams] = useSearchParams();
  const [encounter, setEncounter] = useState<Encounter | null>(null);
  const [rows, setRows] = useState<EncounterRow[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const id = params.get("encounter");

  const loadList = useCallback(() => {
    if (token) listEncounters(token).then((r) => setRows(r.encounters)).catch(setError);
  }, [token]);
  useEffect(loadList, [loadList]);
  useEffect(() => {
    if (!token || !id) { setEncounter(null); return; }
    if (encounter?.encounter_id === id) return;
    getEncounter(token, id).then(setEncounter).catch(setError);
  }, [token, id]);  // eslint-disable-line react-hooks/exhaustive-deps
  const open = (e: Encounter) => { setEncounter(e); setParams({ encounter: e.encounter_id }); loadList(); };
  const current = useRef<Encounter | null>(null);
  useEffect(() => { current.current = encounter; }, [encounter]);
  // a background result replaces the open encounter only when it moved on (status, or the note written)
  const refresh = useCallback((e: Encounter) => {
    const cur = current.current;
    if (cur && cur.encounter_id === e.encounter_id && (cur.status !== e.status || cur.stage !== e.stage
        || cur.necessity_note?.source !== e.necessity_note?.source)) {
      setEncounter(e);
      loadList();
    }
  }, [loadList]);
  const recent = useMemo(() => (rows ?? []).slice(0, 10), [rows]);

  return (
    <section aria-labelledby="dict-h" className="dictation">
      <div className="worklist-head">
        <div>
          <h2 id="dict-h" className="view-title">{t("nav.dictation")}</h2>
          <p className="lede">{t("dict.lede")}</p>
        </div>
        {encounter && <button type="button" className="btn" onClick={() => { setEncounter(null); setParams({}); }}>{t("dict.new")}</button>}
      </div>
      <ErrorBanner message={error ? errorMessage(error, t) : null} />
      {!encounter && <StepOne onDone={open} />}
      {encounter && (encounter.status === "processing" || encounter.status === "failed") && (
        <Working encounter={encounter} onFresh={refresh} onRetry={() => { setEncounter(null); setParams({}); }} />
      )}
      {encounter && encounter.status !== "processing" && encounter.status !== "failed" && (
        <ReviewAndCheck key={`${encounter.encounter_id}|${encounter.status}`} encounter={encounter} onChecked={open} onFresh={refresh} />
      )}
      {recent.length > 0 && (
        <section className="card" aria-labelledby="recent-h">
          <h2 id="recent-h" className="card-title">{t("dict.recent")}</h2>
          <ul className="running-list">
            {recent.map((r) => (
              <li key={r.encounter_id}>
                <button type="button" className="link-btn" onClick={() => setParams({ encounter: r.encounter_id })}><Ltr>{r.encounter_id}</Ltr></button>
                <span className="small muted">
                  {enumLabel(t, "dict.status", r.status)}{r.payer ? <> · <bdi>{r.payer}</bdi></> : null}
                  {r.denial_risk_score != null ? <> · <Ltr>{fmt.pct(r.denial_risk_score)}</Ltr></> : null} · <Ltr>{fmt.dateTime(r.created_at)}</Ltr>
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </section>
  );
}
