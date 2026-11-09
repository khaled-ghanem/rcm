import { Fragment, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { decideLines, preparePackage, reviewPackage, type DayReading, type Finding, type PaperReading, type Review, type TriageLine } from "../../../shared/api/claims";
import {
  addPayerCondition, askDoctor, closeQuestion, getClinicians, getLinePaper, getLinks, getPaperOriginal, labelLine, linkUrl, revokeQuestion,
  takeAddendum, type ClinicianRow, type LinkRow, type MadeLink,
} from "../../../shared/api/desk";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { PdfPages } from "./PdfPages";
import { enumLabel, useLang, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";

/*
 * The claims physician's desk inside the line drawer (docs/recovery_change_plan.md C34, C35, C41, C43, C51): the paper
 * with what was quoted marked, beside the criteria card's checklist; the one approve; asking the treating doctor; the
 * doctor's answer and its late entry (taken only once copied into the medical record); the reviewer's trial verdict in
 * a supervised pilot; a payer's own condition.
 */

const norm = (s: string) => s.replace(/\s+/g, " ").trim();
const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** A paper's text with the quoted sentences marked (whitespace may differ between the quote and the text). */
export function PaperText({ sections, quotes }: { sections: { ref: string; text: string }[]; quotes: string[] }) {
  const t = useT();
  const pattern = useMemo(() => {
    const parts = [...new Set(quotes.map(norm).filter((q) => q.length >= 8))]
      .sort((a, b) => b.length - a.length).map((q) => escape(q).replace(/ /g, "\\s+"));
    return parts.length ? new RegExp(`(${parts.join("|")})`, "g") : null;
  }, [quotes]);
  if (!sections.length) return <p className="muted small">{t("desk.paper.none")}</p>;
  return (
    <div className="paper-text" data-testid="desk-paper">
      {sections.map((s, i) => (
        <section key={`${s.ref}-${i}`} className="paper-section">
          <p className="muted small"><Ltr>{s.ref}</Ltr></p>
          <p dir="auto" className="paper-body">
            {pattern ? s.text.split(pattern).map((piece, j) => (j % 2 === 1 ? <mark key={j}>{piece}</mark> : <Fragment key={j}>{piece}</Fragment>))
              : s.text}
          </p>
        </section>
      ))}
    </div>
  );
}

const MARK: Record<Finding["status"], { icon: "check" | "close" | "alert" | "info"; cls: string }> = {
  met: { icon: "check", cls: "is-met" }, not_met: { icon: "close", cls: "is-not-met" },
  not_found: { icon: "alert", cls: "is-not-found" }, check: { icon: "info", cls: "is-check" },
};

/** The criteria card read against the paper, criterion by criterion (C33): met with its sentence, contradicted, or not
 * found; the card used, and the payer's own conditions. */
export function Checklist({ review }: { review: Review }) {
  const t = useT();
  const { lang } = useLang();
  const ar = lang === "ar";
  const card = review.card;
  return (
    <section className="drawer-section" aria-labelledby="desk-check-h" data-testid="desk-checklist">
      <h4 id="desk-check-h"><Icon name="ready" />{t("desk.check.title")}</h4>
      <p className="small">
        <strong dir="auto">{card.key === "generic" ? t("desk.check.generic") : ar ? card.title_ar : card.title_en}</strong>{" "}
        <span className={`status-chip card-${card.status}`}>{enumLabel(t, "desk.cardStatus", card.status)}</span>
      </p>
      {card.status === "generic" && <p className="muted small">{t("desk.check.genericHint")}</p>}
      <ul className="checklist">
        {review.findings.map((f) => (
          <li key={f.key} className={MARK[f.status].cls} data-testid="desk-finding" data-status={f.status}>
            <span className="check-mark" aria-hidden="true"><Icon name={MARK[f.status].icon} size={14} /></span>
            <div>
              <p className="small"><strong dir="auto">{ar ? f.ar : f.en}</strong>{" "}
                <span className="muted small">{enumLabel(t, "desk.status", f.status)}</span>
                {f.by === "payer" && <span className="badge badge-sm">{t("desk.check.payer")}</span>}</p>
              {f.quote && <blockquote dir="auto">{f.quote}</blockquote>}
              {f.quote && f.section && <p className="muted small"><Ltr>{f.section}</Ltr></p>}
              {f.status === "not_found" && (ar ? f.evidence_ar : f.evidence_en) && (
                <p className="muted small" dir="auto">{t("desk.check.lookFor")}: {ar ? f.evidence_ar : f.evidence_en}</p>
              )}
            </div>
          </li>
        ))}
      </ul>
      <p className="muted small">{t(review.read_by === "rules" ? "desk.check.byRules" : "desk.check.byModel")}</p>
    </section>
  );
}

/** A stay's denied days (C27): each day with the sentence of that day, or nothing found. */
export function DaysTable({ days }: { days: DayReading[] }) {
  const t = useT();
  const fmt = useFmt();
  return (
    <div className="table-wrap" data-testid="desk-days">
      <table>
        <thead><tr><th>{t("desk.days.day")}</th><th>{t("desk.days.date")}</th><th>{t("desk.days.found")}</th></tr></thead>
        <tbody>
          {days.map((d) => (
            <tr key={d.day} className={d.status === "met" ? undefined : "is-missing"}>
              <td><Ltr>{fmt.num(d.day)}</Ltr></td><td>{fmt.date(d.date)}</td>
              <td dir="auto">{d.quote ?? <span className="muted">{t("desk.days.none")}</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The paper as the physician reads it: the text kept with the reading, or fetched for a kept one. */
export function LinePaper({ line, reading }: { line: TriageLine; reading: PaperReading }) {
  const { token } = useAuth();
  const t = useT();
  const [sections, setSections] = useState(reading.paper ?? null);
  const quotes = useMemo(() => (reading.found ?? []).map((q) => q.quote)
    .concat((reading.review?.findings ?? []).map((f) => f.quote ?? "").filter(Boolean)), [reading]);  // stable for the page view
  useEffect(() => {
    if (reading.paper) { setSections(reading.paper); return; }
    if (!token || !reading.stored) return;
    getLinePaper(token, line.claim_ref, line.item_seq).then((p) => setSections(p.sections)).catch(() => setSections([]));
  }, [token, line.claim_ref, line.item_seq, reading]);
  const [pages, setPages] = useState<ArrayBuffer | null>(null);
  const [view, setView] = useState<"text" | "pages">("text");
  const [noPages, setNoPages] = useState(false);
  const onFail = useCallback(() => { setNoPages(true); setView("text"); }, []);
  async function showPages() {
    if (!token) return;
    setView("pages");
    if (pages) return;
    try {
      setPages(await getPaperOriginal(token, line.claim_ref, line.item_seq));
    } catch {
      onFail();
    }
  }
  return (
    <section className="drawer-section" aria-labelledby="desk-paper-h">
      <h4 id="desk-paper-h"><Icon name="folder" />{t("desk.paper.title")}</h4>
      <p className="muted small" dir="auto">{reading.title}</p>
      {reading.stored && !noPages && (
        <div className="segmented" role="group" aria-label={t("desk.paper.title")}>
          <button type="button" className={view === "text" ? "on" : ""} aria-pressed={view === "text"} onClick={() => setView("text")}>{t("desk.paper.text")}</button>
          <button type="button" className={view === "pages" ? "on" : ""} aria-pressed={view === "pages"} onClick={() => void showPages()} data-testid="desk-pages">{t("desk.paper.pages")}</button>
        </div>
      )}
      {noPages && <p className="muted small">{t("desk.paper.noPages")}</p>}
      {view === "pages" && pages ? <PdfPages data={pages} quotes={quotes} onFail={onFail} />
        : view === "pages" ? <Spinner label={t("common.loading")} />
        : sections === null ? <Spinner label={t("common.loading")} /> : <PaperText sections={sections} quotes={quotes} />}
    </section>
  );
}

/** The physician's actions on a clinical line: approve the appeal (prepared then approved), or confirm the denial. */
export function PhysicianActions({ line, reading, decides, onChanged, onAsk }: {
  line: TriageLine; reading: PaperReading | null; decides: boolean; onChanged: () => void; onAsk: () => void;
}) {
  const { token } = useAuth();
  const t = useT();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<string | null>(null);
  const ready = line.bucket === "ready" || Boolean(reading?.sufficient);

  async function approve() {
    if (!token) return;
    setBusy("approve");
    setError(null);
    try {
      const pkg = line.package?.status === "draft" ? { id: line.package.id } : await preparePackage(token, line.claim_ref);
      await reviewPackage(token, pkg.id, "approve", { note: "approved by the claims physician" });
      setDone(t("desk.act.approved"));
      onChanged();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  async function valid() {
    if (!token) return;
    setBusy("valid");
    setError(null);
    try {
      await decideLines(token, "valid", { lines: [{ claim_ref: line.claim_ref, item_seq: line.item_seq }] });
      setDone(t("desk.act.validDone"));
      onChanged();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  if (line.state) return null;
  return (
    <section className="drawer-section desk-actions" aria-labelledby="desk-act-h" data-testid="desk-actions">
      <h4 id="desk-act-h"><Icon name="review" />{t("desk.act.title")}</h4>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {done && <p className="ok-note" role="status">{done}</p>}
      {!decides && <p className="muted small">{t("desk.act.notYours")}</p>}
      <div className="row-actions">
        {ready && decides && (
          <button type="button" className="btn btn-primary" disabled={busy != null} onClick={() => void approve()} data-testid="desk-approve">
            <Icon name="check" size={16} />{t("desk.act.approve")}
          </button>
        )}
        {!ready && (
          <button type="button" className="btn btn-primary" disabled={busy != null} onClick={onAsk} data-testid="desk-ask-open">
            <Icon name="user" size={16} />{t("desk.act.ask")}
          </button>
        )}
        {decides && (
          <button type="button" className="btn" disabled={busy != null} onClick={() => void valid()} data-testid="desk-valid">
            {t("desk.act.valid")}
          </button>
        )}
      </div>
    </section>
  );
}

/** Ask the treating doctor (C9, C43): who (the claim's doctor, the directory, or a new one), then the link and the PIN,
 * shown once, with the message to send (no patient data in it). */
export function AskDoctor({ line, onMade }: { line: TriageLine; onMade: () => void }) {
  const { token } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const fmt = useFmt();
  const [directory, setDirectory] = useState<ClinicianRow[] | null>(null);
  const [pick, setPick] = useState<string>("claim");
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [made, setMade] = useState<MadeLink | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [copied, setCopied] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    getClinicians(token).then((r) => setDirectory(r.clinicians)).catch(() => setDirectory([]));
  }, [token]);

  async function send() {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      const who = pick === "new" ? { clinician: { name: name.trim(), department: line.department, phone: phone.trim() || undefined } }
        : pick === "claim" ? {} : { clinician_id: Number(pick) };
      setMade(await askDoctor(token, line.claim_ref, line.item_seq, who));
      onMade();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  function copy(what: string, value: string) {
    void navigator.clipboard?.writeText(value).then(() => { setCopied(what); window.setTimeout(() => setCopied(null), 2000); }).catch(() => undefined);
  }

  if (made) {
    const url = linkUrl(made);
    const message = lang === "ar"
      ? t("desk.ask.messageAr", { url }) : t("desk.ask.messageEn", { url });
    return (
      <section className="drawer-section paper-ask" aria-labelledby="desk-made-h" data-testid="desk-made">
        <h4 id="desk-made-h"><Icon name="link" />{t("desk.ask.madeTitle")}</h4>
        <p className="small">{t("desk.ask.madeLede", { who: made.clinician ?? t("desk.ask.theDoctor"), until: fmt.dateTime(made.expires_at) })}</p>
        <label className="field"><span>{t("desk.ask.link")}</span><input readOnly dir="ltr" value={url} data-testid="desk-link-url" /></label>
        <p className="pin-box" data-testid="desk-pin"><span className="muted small">{t("desk.ask.pin")}</span> <Ltr><strong>{made.pin}</strong></Ltr></p>
        <p className="muted small">{t("desk.ask.pinOnce")}</p>
        <div className="row-actions">
          <button type="button" className="btn btn-primary" onClick={() => copy("message", message)}>{copied === "message" ? t("tri.result.copied") : t("desk.ask.copyMessage")}</button>
          <button type="button" className="btn" onClick={() => copy("pin", made.pin)}>{copied === "pin" ? t("tri.result.copied") : t("desk.ask.copyPin")}</button>
        </div>
      </section>
    );
  }
  const options = (directory ?? []).filter((c) => c.active && c.name !== line.doctor);
  return (
    <section className="drawer-section" aria-labelledby="desk-ask-h" data-testid="desk-ask">
      <h4 id="desk-ask-h"><Icon name="user" />{t("desk.ask.title")}</h4>
      <p className="muted small">{t("desk.ask.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      <label className="field">
        <span>{t("desk.ask.who")}</span>
        <select value={pick} onChange={(e) => setPick(e.target.value)} data-testid="desk-ask-who">
          {line.doctor && <option value="claim">{line.doctor} ({t("desk.ask.fromClaim")})</option>}
          {!line.doctor && <option value="claim">{t("desk.ask.unnamed")}</option>}
          {options.map((c) => <option key={c.id} value={String(c.id)}>{c.name}{c.department ? ` · ${c.department}` : ""}</option>)}
          <option value="new">{t("desk.ask.new")}</option>
        </select>
      </label>
      {pick === "new" && (
        <div className="intake-pair">
          <label className="field"><span>{t("desk.ask.name")}</span><input value={name} dir="auto" onChange={(e) => setName(e.target.value)} /></label>
          <label className="field"><span>{t("desk.ask.phone")}</span><input value={phone} dir="ltr" inputMode="tel" onChange={(e) => setPhone(e.target.value)} /></label>
        </div>
      )}
      <button type="button" className="btn btn-primary" disabled={busy || (pick === "new" && name.trim().length < 2)} onClick={() => void send()} data-testid="desk-ask-send">
        <Icon name="link" size={16} />{t("desk.ask.make")}
      </button>
    </section>
  );
}

/** The questions about the line and what the doctors answered: the late entry is taken only once copied into the
 * medical record; "not assessed" is confirmed as a right denial. */
export function DoctorQuestions({ line, decides, canEdit, reloadKey, onChanged }: {
  line: TriageLine; decides: boolean; canEdit: boolean; reloadKey: number; onChanged: (reading?: PaperReading) => void;
}) {
  const { token } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const fmt = useFmt();
  const [links, setLinks] = useState<LinkRow[] | null>(null);
  const [emr, setEmr] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [out, setOut] = useState<"ar" | "en">(lang);

  const load = useCallback(() => {
    if (!token) return;
    getLinks(token, line.claim_ref, line.item_seq).then((r) => setLinks(r.links)).catch(setError);
  }, [token, line.claim_ref, line.item_seq]);
  useEffect(load, [load, reloadKey]);

  async function act(call: () => Promise<unknown>, reading = false) {
    setBusy(true);
    setError(null);
    try {
      const r = await call();
      load();
      onChanged(reading ? (r as PaperReading) : undefined);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  if (links === null || links.length === 0) return null;
  return (
    <section className="drawer-section" aria-labelledby="desk-q-h" data-testid="desk-questions">
      <h4 id="desk-q-h"><Icon name="clock" />{t("desk.q.title")}</h4>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      <ul className="plain desk-links">
        {links.map((l) => (
          <li key={l.id} data-testid="desk-link" data-state={l.state}>
            <p className="small">
              <span className={`status-chip link-${l.state}${l.state === "open" && l.hours_open >= 48 ? " is-overdue" : ""}`}>{enumLabel(t, "desk.linkState", l.state)}</span>{" "}
              <span dir="auto">{l.clinician ?? t("desk.ask.theDoctor")}</span>{" · "}
              <span className="muted">{t("desk.q.asked", { when: fmt.dateTime(l.created_at) })}</span>
              {l.state === "open" && <span className={l.hours_open >= 48 ? "overdue small" : "muted small"}> · {t("desk.q.open", { h: fmt.num(Math.round(l.hours_open)) })}</span>}
            </p>
            {l.answer && (
              <div className="desk-answer">
                <ul className="plain small">
                  {l.answer.answers.map((a) => {
                    const q = l.questions.find((x) => x.key === a.key);
                    return <li key={a.key}><strong dir="auto">{q ? (lang === "ar" ? q.ar : q.en) : a.key}</strong>: {enumLabel(t, "desk.choice", a.choice)}{a.words && <> · <bdi dir="auto">{a.words}</bdi></>}{a.value && <> (<bdi dir="auto">{a.value}</bdi>)</>}</li>;
                  })}
                </ul>
                {l.answer.addendum && l.state === "answered" && (
                  <>
                    <div className="segmented" role="group" aria-label={t("desk.q.addendum")}>
                      <button type="button" className={out === "ar" ? "on" : ""} aria-pressed={out === "ar"} onClick={() => setOut("ar")}>{t("tri.lang.ar")}</button>
                      <button type="button" className={out === "en" ? "on" : ""} aria-pressed={out === "en"} onClick={() => setOut("en")}>{t("tri.lang.en")}</button>
                    </div>
                    <textarea className="letter" rows={6} readOnly dir={out === "ar" ? "rtl" : "ltr"} value={l.answer.addendum[out]} aria-label={t("desk.q.addendum")} data-testid="desk-addendum" />
                    {decides ? (
                      <>
                        <label className="check"><input type="checkbox" checked={emr} onChange={(e) => setEmr(e.target.checked)} data-testid="desk-emr" />{t("desk.q.emr")}</label>
                        <button type="button" className="btn btn-primary" disabled={busy || !emr} onClick={() => token && void act(() => takeAddendum(token, l.id, emr), true)} data-testid="desk-take">
                          {t("desk.q.take")}
                        </button>
                      </>
                    ) : <p className="muted small">{t("desk.act.notYours")}</p>}
                  </>
                )}
                {l.answer.none_assessed && l.state === "answered" && (
                  <>
                    <p className="small">{t("desk.q.notAssessed")}</p>
                    {decides && <button type="button" className="btn" disabled={busy} onClick={() => token && void act(() => closeQuestion(token, l.id))} data-testid="desk-close">{t("desk.q.close")}</button>}
                  </>
                )}
              </div>
            )}
            {l.state === "open" && canEdit && (
              <button type="button" className="link-btn" disabled={busy} onClick={() => token && void act(() => revokeQuestion(token, l.id))}>{t("desk.q.revoke")}</button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** In a supervised pilot (C51): the reviewer's verdict as a trial, and the physician's own verdict kept beside it. */
export function ReviewerTrial({ line, review, decides }: { line: TriageLine; review: Review; decides: boolean }) {
  const { token } = useAuth();
  const t = useT();
  const [given, setGiven] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  if (review.mode !== "supervised") return null;
  const verdict = review.model?.verdict ?? review.verdict;
  async function label(v: "agree" | "ask" | "valid") {
    if (!token) return;
    setError(null);
    try {
      await labelLine(token, line.claim_ref, line.item_seq, v);
      setGiven(v);
    } catch (e) {
      setError(e);
    }
  }
  return (
    <section className="drawer-section trial" aria-labelledby="desk-trial-h" data-testid="desk-trial">
      <h4 id="desk-trial-h"><Icon name="model" />{t("desk.trial.title")}</h4>
      <p className="small"><span className="status-chip pkg-draft">{t("desk.trial.badge")}</span>{" "}{enumLabel(t, "desk.verdict", verdict)}</p>
      <p className="muted small">{t("desk.trial.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {decides && (given ? <p className="ok-note" role="status">{t("desk.trial.saved", { v: enumLabel(t, "desk.label", given) })}</p> : (
        <div className="row-actions">
          {(["agree", "ask", "valid"] as const).map((v) => (
            <button key={v} type="button" className="btn btn-sm" onClick={() => void label(v)} data-testid={`desk-label-${v}`}>{enumLabel(t, "desk.label", v)}</button>
          ))}
        </div>
      ))}
    </section>
  );
}

/** A payer's own condition on the line's card (C36), from what the payer wrote, with that source. */
export function PayerCondition({ cardKey, payer, label = payer, onSaved }: {
  cardKey: string; payer: string; label?: string; onSaved: () => void;
}) {
  const { token } = useAuth();
  const t = useT();
  const [kind, setKind] = useState<"diagnosis" | "note">("note");
  const [text, setText] = useState("");
  const [codes, setCodes] = useState("");
  const [source, setSource] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  async function save() {
    if (!token) return;
    setError(null);
    try {
      await addPayerCondition(token, cardKey, { payer, kind, text: text.trim(), source: source.trim(),
        codes: codes.split(/[,،\s]+/).map((c) => c.trim()).filter(Boolean) });
      setSaved(true);
      onSaved();
    } catch (e) {
      setError(e);
    }
  }
  return (
    <Disclosure title={t("desk.payer.title", { payer: label })} icon="payer" testId="desk-payer-condition">
      <p className="muted small">{t("desk.payer.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {saved ? <p className="ok-note" role="status">{t("desk.payer.saved")}</p> : (
        <>
          <label className="field"><span>{t("desk.payer.kind")}</span>
            <select value={kind} onChange={(e) => setKind(e.target.value as "diagnosis" | "note")}>
              <option value="note">{t("desk.payer.note")}</option><option value="diagnosis">{t("desk.payer.diagnosis")}</option>
            </select></label>
          <label className="field"><span>{t("desk.payer.text")}</span><textarea rows={2} dir="auto" value={text} onChange={(e) => setText(e.target.value)} /></label>
          {kind === "diagnosis" && <label className="field"><span>{t("desk.payer.codes")}</span><input dir="ltr" value={codes} onChange={(e) => setCodes(e.target.value)} placeholder="M81, N18" /></label>}
          <label className="field"><span>{t("desk.payer.source")}</span><input dir="auto" value={source} onChange={(e) => setSource(e.target.value)} /></label>
          <button type="button" className="btn" disabled={text.trim().length < 3 || source.trim().length < 3} onClick={() => void save()}>{t("desk.payer.save")}</button>
        </>
      )}
    </Disclosure>
  );
}

/** The two sides of the split screen: on a wide screen the paper beside the checklist, else one above the other. */
export function Split({ start, end }: { start: ReactNode; end: ReactNode }) {
  return <div className="desk-split"><div>{start}</div><div>{end}</div></div>;
}
