import { useEffect, useRef, useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { json, errorMessage, parseError } from "../../../shared/api/client";
import { useT } from "../../../shared/i18n";
import { useAuth } from "../../auth";
import { workspaceError, useWorkspaceText, type WorkspaceWord } from "./text";

type Policy = { version: string; agreement_reference: string; purpose: string; lawful_basis: string; retention_days: number; preserve_until: string | null; legal_hold: boolean; training_allowed: boolean; training_reference: string | null; four_eyes: boolean };
type PrivacyRequest = { id: string; kind: "export" | "delete"; subject_hint: string; state: string; due_on: string; verified_by: string | null; summary: Record<string, unknown>; export_expires_at: string | null };
type Step = "verify" | "approve" | "execute" | "complete-export" | "complete-erasure";
const STATES: Record<string, WorkspaceWord> = { retention_hold: "hold_state", awaiting_external_erasure: "awaiting_external", pending: "pending", verified: "verified", approved: "approved", processing: "processing", export_ready: "export_ready", export_partial: "export_partial", files_pending: "files_pending", completed: "completed", export_expired: "export_expired" };
export function PrivacyPanel() {
  const { token, me } = useAuth(); const t = useWorkspaceText(); const common = useT();
  const [policy, setPolicy] = useState<Policy | null>(null); const [rows, setRows] = useState<PrivacyRequest[]>([]);
  const [loaded, setLoaded] = useState(false); const [nonce, setNonce] = useState(0); const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null); const [saved, setSaved] = useState(false);
  const [action, setAction] = useState<{ row: PrivacyRequest; step: Step } | null>(null); const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const ctl = new AbortController(); if (!token) return;
    void Promise.all([json<{ policy: Policy | null }>("/v1/privacy/policy", { signal: ctl.signal }, token), json<{ requests: PrivacyRequest[] }>("/v1/privacy/requests", { signal: ctl.signal }, token)])
      .then(([p, r]) => { if (!ctl.signal.aborted) { setPolicy(p.policy); setRows(r.requests); setLoaded(true); } }).catch((e) => { if (!ctl.signal.aborted) setError(e); });
    return () => ctl.abort();
  }, [token, nonce]);
  useEffect(() => { if (action) dialog.current?.showModal?.(); }, [action]);
  if (me?.role !== "admin" || me.support) return <Navigate to="/account" replace />;
  async function mutate(path: string, body: unknown, method = "POST") {
    setBusy(true); setError(null); setSaved(false);
    try { await json(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, token!); setNonce((n) => n + 1); setSaved(true); return true; }
    catch (e) { setError(e); return false; } finally { setBusy(false); }
  }
  async function savePolicy(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = event.currentTarget; const v = new FormData(form);
    await mutate("/v1/privacy/policy", { agreement_reference: v.get("agreement_reference"), purpose: v.get("purpose"), lawful_basis: v.get("lawful_basis"), retention_days: Number(v.get("retention_days")), preserve_until: v.get("preserve_until") || null, legal_hold: v.has("legal_hold"), training_allowed: v.has("training_allowed"), training_reference: v.get("training_reference") || null, four_eyes: v.has("four_eyes"), accepted: true, expected_version: policy?.version ?? null }, "PUT");
  }
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = event.currentTarget;
    if (await mutate("/v1/privacy/requests", Object.fromEntries(new FormData(form).entries()))) form.reset();
  }
  async function step(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!action) return; const v = Object.fromEntries(new FormData(event.currentTarget).entries());
    const body = action.step === "approve" ? {} : action.step === "verify" ? { ...v, identity_verified: true }
      : action.step === "complete-export" ? { ...v, delivered_to_verified_subject: true }
      : { ...v, mfa_code: v.mfa_code || null, ...(action.step === "complete-erasure" ? { backups_and_processors_verified: true } : {}) };
    if (await mutate(`/v1/privacy/requests/${action.row.id}/${action.step}`, body)) setAction(null);
  }
  async function download(row: PrivacyRequest) {
    setError(null); try {
      const res = await fetch(`${import.meta.env.VITE_API_URL ?? ""}/v1/privacy/requests/${row.id}/export`, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
      if (!res.ok) throw await parseError(res); const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a"); a.href = url; a.download = `privacy-${row.id}.zip`; a.click(); window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { setError(e); }
  }
  const actionButton = (row: PrivacyRequest, step: Step, word: WorkspaceWord) => <button className="btn btn-sm" disabled={busy} onClick={() => { setError(null); setAction({ row, step }); }}>{t(word)}</button>;
  return <div className="workspace-settings">
    {error != null && <p role="alert">{workspaceError(error, common.lang === "ar") ?? errorMessage(error, common)}</p>}{saved && <p role="status">{t("saved")}</p>}
    <section className="panel"><h3>{t("policy")}</h3><p className="muted">{t("policyHint")}</p>
      {policy && <p><strong>{policy.agreement_reference}</strong> · {t("retention")}: {policy.retention_days}{policy.legal_hold && <> · {t("hold")}</>}</p>}
      <details open={!policy}><summary>{t("editPolicy")}</summary>
      {!loaded ? <p role="status">{t("loading")}</p> : <form key={policy?.version ?? "new"} className="workspace-form" onSubmit={(e) => void savePolicy(e)}>
        <label>{t("agreement")}<input name="agreement_reference" required minLength={3} maxLength={120} defaultValue={policy?.agreement_reference} /></label>
        <label>{t("purpose")}<textarea name="purpose" required minLength={10} maxLength={300} defaultValue={policy?.purpose} /></label>
        <label>{t("basis")}<select name="lawful_basis" required defaultValue={policy?.lawful_basis ?? ""}><option value="">{t("basis")}</option>{(["legal_obligation", "contractual_necessity", "explicit_consent", "other_authorized_basis"] as const).map((k) => <option key={k} value={k}>{t(k)}</option>)}</select></label>
        <label>{t("retention")}<input name="retention_days" type="number" min={1} max={36500} required defaultValue={policy?.retention_days} /></label>
        <label>{t("preserve")}<input name="preserve_until" type="date" defaultValue={policy?.preserve_until ?? ""} /></label>
        <label className="workspace-check"><input name="legal_hold" type="checkbox" defaultChecked={policy?.legal_hold} />{t("hold")}</label>
        <label className="workspace-check"><input name="four_eyes" type="checkbox" defaultChecked={policy?.four_eyes ?? true} />{t("fourEyes")}</label>
        <label className="workspace-check"><input name="training_allowed" type="checkbox" defaultChecked={policy?.training_allowed} />{t("training")}</label>
        <label>{t("trainingRef")}<input name="training_reference" maxLength={120} defaultValue={policy?.training_reference ?? ""} /></label>
        <label className="workspace-check"><input type="checkbox" required />{t("accepted")}</label>
        <button className="btn btn-primary" disabled={busy}>{t("save")}</button>
      </form>}</details>
    </section>
    <section className="panel"><h3>{t("requests")}</h3><p className="muted">{t("requestHint")}</p>
      <details><summary>{t("newRequest")}</summary><form className="workspace-form" onSubmit={(e) => void create(e)}>
        <label>{t("kind")}<select name="kind"><option value="export">{t("export")}</option><option value="delete">{t("delete")}</option></select></label>
        <label>{t("patient")}<input name="patient_id" autoComplete="off" required maxLength={100} /></label>
        <label>{t("reason")}<input name="reason" minLength={3} maxLength={300} required /></label><button className="btn" disabled={busy}>{t("newRequest")}</button>
      </form></details>
      <div className="table-wrap"><table><thead><tr><th>{t("kind")}</th><th>{t("subject")}</th><th>{t("status")}</th><th>{t("due")}</th><th>{t("actions")}</th></tr></thead><tbody>{rows.map((row) => <tr key={row.id}>
        <td>{t(row.kind)}<small dir="ltr">{row.id.slice(0, 8)}</small></td><td dir="ltr">{row.subject_hint}</td><td>{t(STATES[row.state] ?? "blocked")}</td><td dir="ltr">{row.due_on}</td><td><div className="row-actions">
          {row.state === "pending" && actionButton(row, "verify", "verify")}
          {["verified", "retention_hold", "export_expired"].includes(row.state) && actionButton(row, "approve", "approve")}
          {["approved", "files_pending"].includes(row.state) && actionButton(row, "execute", "execute")}
          {["export_ready", "export_partial"].includes(row.state) && <button className="btn btn-sm" onClick={() => void download(row)}>{t("download")}</button>}
          {row.state === "export_ready" && actionButton(row, "complete-export", "delivery")}
          {row.state === "awaiting_external_erasure" && actionButton(row, "complete-erasure", "eraseComplete")}
        </div>{Object.keys(row.summary ?? {}).length > 0 && <details><summary>{t("stateDetails")}</summary><ScopeSummary summary={row.summary} arabic={common.lang === "ar"} /></details>}</td>
      </tr>)}</tbody></table></div>
    </section>
    {action && <dialog ref={dialog} className="workspace-dialog" onCancel={() => setAction(null)} aria-label={t("actions")}><form className="workspace-form" onSubmit={(e) => void step(e)}>
      <h3>{t(action.row.kind)}</h3><p>{action.row.subject_hint}</p>
      {action.step === "verify" && <label>{t("method")}<select name="method"><option value="in_person">{t("in_person")}</option><option value="authorized_hospital_record">{t("authorized_hospital_record")}</option></select></label>}
      {["verify", "complete-export", "complete-erasure"].includes(action.step) && <label>{t("evidence")}<input name="evidence_reference" minLength={3} maxLength={200} required /></label>}
      {["execute", "complete-erasure"].includes(action.step) && <><label>{t("confirm")}<input name="confirm" required dir="ltr" autoComplete="off" /></label><label>{t("password")}<input name="password" type="password" autoComplete="current-password" required /></label><label>{t("mfa")}<input name="mfa_code" dir="ltr" autoComplete="one-time-code" /></label></>}
      {action.step === "complete-erasure" && <label className="workspace-check"><input type="checkbox" required />{t("external")}</label>}
      {error != null && <p role="alert">{workspaceError(error, common.lang === "ar") ?? errorMessage(error, common)}</p>}
      <div className="row-actions"><button type="button" className="btn" onClick={() => setAction(null)}>{t("close")}</button><button className="btn btn-primary" disabled={busy}>{t("save")}</button></div>
    </form></dialog>}
  </div>;
}

function ScopeSummary({ summary, arabic }: { summary: Record<string, unknown>; arabic: boolean }) {
  const names: Record<string, [string, string]> = {
    scored_lines: ["Prediction results", "نتائج التنبؤ"], unindexed_scored_lines: ["Unlinked prediction results", "نتائج تنبؤ غير مرتبطة بالمريض"],
    claims: ["Claims", "المطالبات"], claim_items: ["Service lines", "بنود الخدمة"], claim_documents: ["Supporting documents", "المستندات الداعمة"], claim_decisions: ["Payer responses", "ردود شركة التأمين"],
    recovery_packages: ["Recovery packages", "ردود الاسترداد"], recovery_chats: ["Package conversations", "محادثات الردود"],
    recovery_resolutions: ["Recovery outcomes", "نتائج الاسترداد"], recovery_line_states: ["Work status", "حالات العمل"],
    approval_links: ["Authorization links", "روابط الموافقات"], clinician_links: ["Physician responses", "ردود الأطباء"],
    reviewer_labels: ["Clinical reviews", "المراجعات الطبية"], work_events: ["Work events", "سجل العمل"],
    clinical_dictation_encounters: ["Clinical documentation", "التوثيق الطبي"], pa_records: ["Prior authorizations", "الموافقات المسبقة"], members: ["Patient records", "سجلات المريض"], member_events: ["Patient history", "تاريخ المريض"],
    retry_responses_cleared: ["Cached retries cleared", "نتائج إعادة المحاولة التي تم مسحها"], shared_batch_exports: ["Shared batch files", "ملفات نتائج مشتركة"], unindexed_training_models: ["Trained models needing scope review", "نماذج مدرّبة تحتاج مراجعة النطاق"], unindexed_training_files: ["Training uploads needing review", "ملفات تدريب تحتاج مراجعة"], unindexed_dictation_samples: ["Unlinked documentation uploads", "ملفات توثيق غير مرتبطة"],
  };
  const gaps = Object.entries((summary.coverage_gaps ?? {}) as Record<string, number>).filter(([, n]) => n > 0);
  const records = Object.entries((summary.records ?? summary.deleted ?? {}) as Record<string, number>).filter(([, n]) => n > 0);
  return <div className="workspace-scope">{gaps.length > 0 && <p>{arabic ? "ملفات تحتاج مراجعة حتى يكتمل نطاق الطلب:" : "Files needing review before coverage is complete:"}</p>}
    <dl>{[...gaps, ...records].map(([name, count]) => <div key={name}><dt>{names[name]?.[arabic ? 1 : 0] ?? (arabic ? "سجلات مرتبطة" : "Related records")}</dt><dd>{count}</dd></div>)}</dl></div>;
}
