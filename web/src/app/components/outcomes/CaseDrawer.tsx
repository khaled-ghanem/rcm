import { useEffect, useRef, useState } from "react";
import { errorMessage } from "../../../shared/api/client";
import { CASE_STATUSES, draftLetter, setCaseStatus, type AppealLetter, type CaseStatus, type RecoveryCase } from "../../../shared/api/outcomes";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { DrawerShell } from "../DrawerShell";
import { Icon } from "../../../shared/components/Icon";

interface Props {
  item: RecoveryCase;
  canEdit: boolean;
  onSaved: () => void;
  onClose: () => void;
}

function Letter({ item, canEdit }: { item: RecoveryCase; canEdit: boolean }) {
  const { token } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const [letter, setLetter] = useState<AppealLetter | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [copied, setCopied] = useState(false);

  // a letter belongs to one case and one language
  useEffect(() => {
    setLetter(null);
    setText("");
    setError(null);
  }, [item.case_id, lang]);

  async function draft() {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      const l = await draftLetter(token, item.case_id, lang);
      setLetter(l);
      setText(`${l.subject}\n\n${l.body}`);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  return (
    <section className="drawer-section" aria-labelledby="cs-letter" data-testid="case-letter">
      <h4 id="cs-letter"><Icon name="claim" />{t("rec.letter.title")}</h4>
      <p className="muted small">{t("rec.letter.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {busy && <Spinner label={t("rec.letter.writing")} />}
      {!letter && !busy && (
        <button type="button" className="btn btn-primary" disabled={!canEdit} onClick={() => void draft()} data-testid="draft-letter">
          {t("rec.letter.draft")}
        </button>
      )}
      {letter && (
        <>
          <p className="muted small" data-testid="letter-source">
            {letter.source === "llm" ? t("rec.letter.fromModel") : t("rec.letter.fromTemplate")}
          </p>
          <textarea className="letter" value={text} onChange={(e) => setText(e.target.value)} rows={14} dir="auto" aria-label={t("rec.letter.title")} />
          <div className="row-actions">
            <button type="button" className="btn" onClick={() => void copy()}>{copied ? t("rec.letter.copied") : t("rec.letter.copy")}</button>
            <button type="button" className="btn btn-quiet" onClick={() => void draft()} disabled={busy}>{t("rec.letter.again")}</button>
          </div>
          <p className="muted small">{t("rec.letter.review")}</p>
        </>
      )}
    </section>
  );
}

/** One denied request and reason: what happened, what to gather, the status, and the appeal letter. */
export function CaseDrawer({ item, canEdit, onSaved, onClose }: Props) {
  const { token } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const [status, setStatus] = useState<CaseStatus>(item.status);
  const [recovered, setRecovered] = useState(item.recovered_amount != null ? String(item.recovered_amount) : "");
  const [note, setNote] = useState(item.note ?? "");
  const [done, setDone] = useState<Record<string, boolean>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const itemRef = useRef(item.case_id);
  itemRef.current = item.case_id;

  useEffect(() => {
    setStatus(item.status);
    setRecovered(item.recovered_amount != null ? String(item.recovered_amount) : "");
    setNote(item.note ?? "");
    setDone({});
    setSaved(false);
    setError(null);
  }, [item.case_id, item.status, item.recovered_amount, item.note]);

  const amount = Number(recovered);
  const invalid = status === "recovered" && recovered.trim() !== "" && (!Number.isFinite(amount) || amount < 0);

  async function save() {
    if (!token) return;
    setSaving(true);
    setError(null);
    try {
      await setCaseStatus(token, {
        case_id: item.case_id,
        status,
        recovered_amount: status === "recovered" && recovered.trim() !== "" ? amount : null,
        note: note.trim() || null,
      });
      setSaved(true);
      onSaved();
    } catch (e) {
      setError(e);
    } finally {
      setSaving(false);
    }
  }

  const title = item.request_id ? t("rec.drawer.title", { request: item.request_id }) : t("rec.drawer.titleNoId");
  const h = item.tracked_history;
  return (
    <DrawerShell
      onClose={onClose}
      labelledBy="case-title"
      testId="case-drawer"
      closeLabel={t("drawer.close")}
      scrollKey={item.case_id}
      restoreTo={() => document.querySelector<HTMLElement>(`tr[data-case="${CSS.escape(itemRef.current)}"] button`)}
      head={<><span className={`status-chip case-${item.status}`}>{enumLabel(t, "case", item.status)}</span><span className="muted small" dir="auto">{item.payer_label}</span></>}
    >
      <h3 id="case-title" className="drawer-title" dir="auto">{title}</h3>

      <section className="drawer-section" aria-labelledby="cs-what">
        <h4 id="cs-what"><Icon name="alert" />{t("rec.drawer.what")}</h4>
        <dl className="facts facts-grid">
          <div><dt>{t("rec.col.amount")}</dt><dd><Ltr>{fmt.amount(item.amount_denied)}</Ltr> {t("kpi.sar")}</dd></div>
          <div><dt>{t("rec.col.lines")}</dt><dd><Ltr>{fmt.num(item.lines)}</Ltr></dd></div>
          <div><dt>{t("rec.col.reason")}</dt><dd dir="auto">{item.reason_group_label}{item.reason_code && <> · <Ltr>{item.reason_code}</Ltr></>}</dd></div>
          <div><dt>{t("rec.drawer.outcome")}</dt><dd>{item.outcome_label}</dd></div>
          <div><dt>{t("rec.drawer.serviceDate")}</dt><dd><Ltr>{item.service_date || "-"}</Ltr></dd></div>
          <div><dt>{t("rec.drawer.decisionDate")}</dt><dd><Ltr>{item.decision_date || "-"}</Ltr></dd></div>
        </dl>
        {item.reason_text && <p dir="auto" data-testid="case-reason"><strong>{t("rec.drawer.payerSaid")}:</strong> {item.reason_text}</p>}
        {item.payer_remark && item.payer_remark !== item.reason_text && <p className="muted small" dir="auto"><strong>{t("rec.drawer.remark")}:</strong> {item.payer_remark}</p>}
        <p className="muted small" dir="auto">{t("rec.drawer.services")}: {item.services.join("، ")}</p>
      </section>

      <section className="drawer-section" aria-labelledby="cs-plan">
        <h4 id="cs-plan"><Icon name="review" />{t("rec.drawer.plan")}</h4>
        <p dir="auto"><strong>{item.action_label}</strong> <span className="muted">· {item.owner_label}</span></p>
        <h5>{t("rec.drawer.checklist")}</h5>
        <ul className="checklist" data-testid="case-checklist">
          {item.checklist.map((c) => (
            <li key={c.key}>
              <label>
                <input type="checkbox" checked={!!done[c.key]} onChange={(e) => setDone({ ...done, [c.key]: e.target.checked })} />
                <span dir="auto">{c.label}</span>
              </label>
            </li>
          ))}
        </ul>
        {item.late_approval && (
          <p className="evidence" data-testid="case-evidence">
            <Icon name="info" /> {t("rec.drawer.late", { share: fmt.pct(item.late_approval.share), late: fmt.num(item.late_approval.late_approved), total: fmt.num(item.late_approval.late_approved + item.late_approval.denied) })}
          </p>
        )}
        {h && (
          <p className="evidence" data-testid="case-history">
            <Icon name="ok" /> {t("rec.drawer.history", { recovered: fmt.num(h.recovered), closed: fmt.num(h.closed), got: fmt.amount(h.got) })}
          </p>
        )}
        {!item.late_approval && !h && <p className="muted small">{t("rec.drawer.noEvidence")}</p>}
      </section>

      <section className="drawer-section" aria-labelledby="cs-status">
        <h4 id="cs-status"><Icon name="outcome" />{t("rec.drawer.track")}</h4>
        <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
        <div className="field">
          <label htmlFor="case-status">{t("rec.drawer.status")}</label>
          <select id="case-status" value={status} disabled={!canEdit} onChange={(e) => { setStatus(e.target.value as CaseStatus); setSaved(false); }}>
            {CASE_STATUSES.map((s) => <option key={s} value={s}>{enumLabel(t, "case", s)}</option>)}
          </select>
        </div>
        {status === "recovered" && (
          <div className="field">
            <label htmlFor="case-recovered">{t("rec.drawer.recovered")}</label>
            <input id="case-recovered" type="number" min="0" step="any" inputMode="decimal" dir="ltr" value={recovered} disabled={!canEdit}
              onChange={(e) => { setRecovered(e.target.value); setSaved(false); }} aria-invalid={invalid} />
          </div>
        )}
        <div className="field">
          <label htmlFor="case-note">{t("rec.drawer.note")}</label>
          <textarea id="case-note" rows={3} maxLength={500} value={note} disabled={!canEdit} dir="auto" onChange={(e) => { setNote(e.target.value); setSaved(false); }} />
        </div>
        <div className="row-actions">
          <button type="button" className="btn btn-primary" disabled={!canEdit || saving || invalid} onClick={() => void save()} data-testid="save-status">{t("rec.drawer.save")}</button>
          {saved && <span role="status" className="muted">{t("rec.drawer.saved")}</span>}
          {!canEdit && <span className="muted small">{t("rec.drawer.readOnly")}</span>}
        </div>
      </section>

      <Letter item={item} canEdit={canEdit} />
    </DrawerShell>
  );
}
