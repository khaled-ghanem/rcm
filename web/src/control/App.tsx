import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useAuth } from "../app/auth";
import { MyMfaCard, SignInSecondStep } from "../app/components/mfa/Mfa";
import { json, type MfaChallenge } from "../shared/api/client";
import { Logo } from "../shared/brand/Logo";
import { LanguageToggle } from "../shared/components/LanguageToggle";
import { useT } from "../shared/i18n";
import DemoKeys from "./DemoKeys";
import Entitlements from "./Entitlements";
import ServerPage from "./ServerPage";
import { useControlText, type Word } from "./words";
import type { Alert, Audit, Customer, Deployment, Finance, Invoice, Overview, Page, UsageRow } from "./types";

const PAGES: Page[] = ["overview", "customers", "entitlements", "demoKeys", "server", "usage", "finance", "servers", "backups", "alerts", "audit", "account"];
type Action = "deployment" | "contract" | "invoice" | "cost" | "payment";
type Field = { name: string; label: Word; type?: string; options?: { value: string; label: string }[]; optional?: boolean };

export function amountMinor(value: string): number | null {
  const text = value.replace(/[٠-٩]/g, (digit) => String(digit.charCodeAt(0) - 1632)).trim();
  if (!/^\d+(\.\d{1,2})?$/.test(text)) return null;
  const amount = Math.round(Number(text) * 100);
  return Number.isSafeInteger(amount) && amount > 0 ? amount : null;
}

function Login() {
  const t = useControlText();
  const { signIn, startWith } = useAuth();
  const [challenge, setChallenge] = useState<MfaChallenge | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(false);
    const values = new FormData(event.currentTarget);
    try {
      const step = await signIn(String(values.get("username")), String(values.get("password")), "admin");
      if (step) setChallenge(step);
    } catch { setError(true); } finally { setBusy(false); }
  }
  return <div className="ctl-login"><div className="ctl-login-head"><Logo /><LanguageToggle /></div>
    <div className="ctl-login-form"><p className="ctl-eyebrow">{t("subtitle")}</p><h1>{t("brand")}</h1><p>{t("signinHint")}</p>
      {challenge ? <SignInSecondStep challenge={challenge} onRestart={() => setChallenge(null)}
        onSession={async (session) => { await startWith?.(session); }} /> : <form onSubmit={(e) => void submit(e)}>
        <label>{t("username")}<input name="username" dir="ltr" autoComplete="username" required autoFocus /></label>
        <label>{t("password")}<input name="password" type="password" autoComplete="current-password" required /></label>
        {error && <p role="alert" className="ctl-error">{t("error")}</p>}
        <button className="btn btn-primary" disabled={busy}>{busy ? t("loading") : t("signin")}</button>
      </form>}
    </div></div>;
}

function Table({ headers, children }: { headers: string[]; children: ReactNode }) {
  return <div className="ctl-table-wrap"><table className="ctl-table"><thead><tr>{headers.map((h, index) => <th key={index} scope="col">{h}</th>)}</tr></thead><tbody>{children}</tbody></table></div>;
}

function Dialog({ title, children, close }: { title: string; children: ReactNode; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const t = useControlText();
  useEffect(() => { ref.current?.showModal?.(); }, []);
  return <dialog ref={ref} className="ctl-dialog" onCancel={(e) => { e.preventDefault(); close(); }} aria-label={title}>
    <header><h2>{title}</h2><button className="btn btn-sm" type="button" onClick={close}>{t("close")}</button></header>{children}</dialog>;
}

const AUDIT_ACTIONS: Record<string, [string, string]> = {
  notification_retry_requested: ["Failed notifications queued again", "طلب إعادة إرسال التنبيهات المتعذرة"],
  service_deploy_requested: ["Service deploy started", "بدء نشر خدمة"], deployment_enrolled: ["Service enrolled", "تسجيل خدمة لدى ترياق للإدارة"],
  enrollment_refused: ["Enrollment refused", "رفض تسجيل"], service_route_added: ["Service address added", "إضافة عنوان خدمة"],
  service_route_removed: ["Service address removed", "إزالة عنوان خدمة"], service_route_kept: ["Shared address kept", "إبقاء العنوان المشترك"],
  service_route_manual: ["Address left to the owner", "العنوان متروك للمالك"], service_route_failed: ["Service address failed", "تعذّر عنوان الخدمة"],
  service_running: ["Service running", "الخدمة تعمل"], service_failed: ["Service step failed", "تعثّر خطوة خدمة"],
  service_retire_requested: ["Service retire started", "بدء إيقاف خدمة"], service_retired: ["Service retired", "إيقاف خدمة"],
  restore_drill_recorded: ["Restore drill recorded", "تسجيل تجربة استرجاع"], server_result_unreadable: ["Server result not understood", "نتيجة من الخادم لم تُفهم"],
  organization_purge_requested: ["Organization purge started", "بدء حذف بيانات جهة"], organization_purged: ["Organization purged", "حذف بيانات جهة"],
  organization_purge_failed: ["Organization purge failed", "تعذّر حذف بيانات جهة"],
  server_action_requested: ["Server action sent", "إرسال إجراء إلى الخادم"], server_action_finished: ["Server action ended", "انتهاء إجراء على الخادم"],
  server_action_failed: ["Server action not sent", "تعذّر إرسال إجراء إلى الخادم"], server_start_requested: ["Server start", "تشغيل الخادم"],
  server_stop_requested: ["Server stop", "إيقاف الخادم"], server_start_failed: ["Server start refused", "رفض تشغيل الخادم"],
  server_stop_failed: ["Server stop refused", "رفض إيقاف الخادم"],
  demo_key_issued: ["Demo key issued", "إصدار مفتاح عرض تجريبي"], demo_key_revoked: ["Demo key revoked", "إلغاء مفتاح عرض تجريبي"],
  deployment_registered: ["Deployment registered", "تسجيل بيئة تشغيل"], agent_key_rotated: ["Agent key changed", "تغيير مفتاح الوكيل"], deployment_disabled: ["Agent disabled", "إيقاف الوكيل"], contract_recorded: ["Contract recorded", "تسجيل عقد"], contract_cancelled: ["Contract cancelled", "إلغاء عقد"], invoice_recorded: ["Invoice recorded", "تسجيل فاتورة"], invoice_payment: ["Payment recorded", "تسجيل تحصيل"], invoice_refund: ["Refund recorded", "تسجيل رد مبلغ"], invoice_voided: ["Invoice voided", "إلغاء فاتورة"], cost_recorded: ["Expense recorded", "تسجيل مصروف"], cost_voided: ["Expense voided", "إلغاء مصروف"], alert_acknowledged: ["Alert acknowledged", "تأكيد متابعة تنبيه"], organization_created: ["Organization added", "إضافة جهة"], organization_updated: ["Organization changed", "تعديل جهة"], subscription_created: ["Subscription added", "إضافة اشتراك"], subscription_updated: ["Subscription changed", "تعديل اشتراك"], api_key_issued: ["API key issued", "إصدار مفتاح API"], api_key_revoked: ["API key revoked", "إلغاء مفتاح API"],
};
const ALERTS: Record<string, [string, string]> = {
  stale_reservations: ["API processing reservations need review", "حجوزات استهلاك قديمة تحتاج مراجعة"],
  heartbeat_missing: ["Deployment report is missing", "تقرير بيئة التشغيل لا يصل"],
  disk_percent: ["Storage is nearly full", "مساحة التخزين قاربت الامتلاء"],
  memory_percent: ["Memory is nearly full", "الذاكرة قاربت الامتلاء"],
  database_unavailable: ["Database is unavailable", "قاعدة البيانات لا تستجيب"],
  api_unavailable: ["API is unavailable", "الخدمة لا تستجيب"],
  backup_overdue: ["A successful backup is overdue", "النسخة الاحتياطية الناجحة متأخرة"],
  backup_failed: ["The last backup failed", "فشلت آخر محاولة نسخ احتياطي"],
  backup_replica_missing: ["No backup replica is reported", "لا توجد نسخة إضافية مسجلة"],
  restore_unverified: ["Restore needs verification", "استرجاع النسخة يحتاج تحقق"],
  api_error_rate: ["API errors are elevated", "أخطاء الخدمة مرتفعة"],
  invoice_overdue: ["An invoice is overdue", "فاتورة متأخرة عن السداد"],
  api_quota: ["API quota is nearly exhausted", "حصة الخدمة قاربت الانتهاء"],
  monthly_overage: ["Usage is past the monthly plan (billed as overage; stops above 105%)", "الاستهلاك تجاوز الخطة الشهرية (يُحسب زيادة، ويتوقف بعد 105%)"],
  privacy_overdue: ["A privacy request needs attention", "طلب خصوصية متأخر يحتاج متابعة"],
  restore_drill_overdue: ["No successful restore drill in 30 days", "لا تجربة استرجاع ناجحة منذ 30 يوماً"],
  entitlements_not_pulled: ["The deployment is not pulling its subscriptions and keys", "بيئة التشغيل لا تسحب اشتراكاتها ومفاتيحها"],
};

export default function ControlApp() {
  const t = useControlText();
  const lang = useT().lang;
  const { status, token, me, signOut } = useAuth();
  const [page, setPage] = useState<Page>("overview");
  const [period, setPeriod] = useState(new Date().toISOString().slice(0, 7));
  const [overview, setOverview] = useState<Overview | null>(null);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [usageRows, setUsageRows] = useState<UsageRow[]>([]);
  const [correction, setCorrection] = useState<{ path: string; title: string } | null>(null);
  const [finance, setFinance] = useState<Finance | null>(null);
  const [events, setEvents] = useState<Audit[]>([]);
  const [nonce, setNonce] = useState(0);
  const [error, setError] = useState(false);
  const [action, setAction] = useState<Action | null>(null);
  const [credential, setCredential] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const refresh = () => setNonce((n) => n + 1);
  const money = (value: number) => new Intl.NumberFormat(lang === "ar" ? "ar-SA" : "en-SA", { style: "currency", currency: "SAR" }).format(value / 100);
  const number = (value: number) => new Intl.NumberFormat(lang).format(value);
  const date = (value?: string | null) => value ? new Intl.DateTimeFormat(lang === "ar" ? "ar-SA-u-ca-gregory" : "en-GB", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value.length === 10 ? value + "T12:00:00Z" : value)) : t("never");
  const label = (value: string) => (["production", "staging", "demo", "suite", "recovery", "prior_auth", "claims", "documentation", "insights", "hosting", "ai", "support", "other", "active", "trial", "grace", "expired", "suspended", "scheduled", "issued", "void", "control", "completed", "failed", "running", "cancelled"] as string[]).includes(value) ? t(value as Word) : value;
  useEffect(() => {
    document.title = `${t(page)} · ${t("brand")}`;
  }, [page, lang]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!token || !me?.platform_owner) return;
    const controller = new AbortController();
    setError(false);
    void Promise.all([
      json<Overview>(`/v1/control/overview?period=${period}`, { signal: controller.signal }, token),
      json<{ customers: Customer[] }>("/v1/control/customers", { signal: controller.signal }, token),
      json<Finance>(`/v1/control/finance?period=${period}`, { signal: controller.signal }, token),
      json<{ usage: UsageRow[] }>(`/v1/control/usage?period=${period}`, { signal: controller.signal }, token),
      json<{ events: Audit[] }>("/v1/control/audit", { signal: controller.signal }, token),
    ]).then(([next, clientRows, cash, usage, audit]) => {
      if (!controller.signal.aborted) { setOverview(next); setCustomers(clientRows.customers); setFinance(cash); setUsageRows(usage.usage); setEvents(audit.events); }
    }).catch(() => { if (!controller.signal.aborted) setError(true); });
    const timer = window.setInterval(() => { if (!document.hidden) refresh(); }, 30_000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [token, me?.platform_owner, period, nonce]);

  if (status === "loading") return <p role="status" className="ctl-center">{t("loading")}</p>;
  if (status !== "ready") return <Login />;
  if (!me?.platform_owner) return <div className="ctl-center"><p role="alert">{t("forbidden")}</p><button className="btn" onClick={signOut}>{t("signout")}</button></div>;

  const nodes = overview?.deployments ?? [];
  const nodeName = (id: string | null) => nodes.find((n) => n.id === id)?.name ?? t("finance");
  const customerName = (id: string) => customers.find((c) => c.id === id)?.name ?? id;
  const alertList = overview?.alerts ?? [];
  async function acknowledge(alert: Alert) {
    try { await json("/v1/control/alerts/acknowledge", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ fingerprint: alert.fingerprint }) }, token!); refresh(); }
    catch { setError(true); }
  }
  const alertRows = (rows: Alert[]) => rows.map((a) => <tr key={a.fingerprint}><td><span className={`ctl-state ${a.severity}`}>{a.severity === "critical" ? t("critical") : t("warning")}</span></td>
    <td>{ALERTS[a.code]?.[lang === "ar" ? 1 : 0] ?? a.code}<small>{nodeName(a.deployment_id)}</small></td><td>{date(a.last_seen)}</td>
    <td>{a.acknowledged_by ? <span>{t("acknowledged")}</span> : <button className="btn btn-sm" onClick={() => void acknowledge(a)}>{t("acknowledge")}</button>}</td></tr>);
  const health = (node: Deployment) => !node.enabled ? t("disabled") : node.stale ? t("stale") : t("healthy");
  const nodeActions = (node: Deployment) => <><button className="btn btn-sm" onClick={() => setCorrection({ path: `deployments/${node.id}/rotate-key`, title: t("rotateKey") })}>{t("rotateKey")}</button>{node.enabled && <button className="btn btn-sm" onClick={() => setCorrection({ path: `deployments/${node.id}/disable`, title: t("disableNode") })}>{t("disableNode")}</button>}</>;
  const headingAction = page === "servers" || page === "overview" ? "deployment" : page === "finance" ? "invoice" : null;
  return <div className="ctl-shell">
    <aside className="ctl-nav"><Logo tone="light" /><p>{t("subtitle")}</p><nav aria-label={t("brand")}>{PAGES.map((p) =>
      <button key={p} type="button" className={page === p ? "is-current" : ""} aria-current={page === p ? "page" : undefined} onClick={() => setPage(p)}>{t(p)}{p === "alerts" && alertList.length > 0 && <span>{number(alertList.length)}</span>}</button>)}</nav><span className="ctl-nav-account">{me.name}</span><button onClick={signOut}>{t("signout")}</button></aside>
    <div className="ctl-main"><header className="ctl-top"><span>{t("brand")}</span><LanguageToggle /></header>
      <main><div className="ctl-heading"><div><p className="ctl-eyebrow">{t("subtitle")}</p><h1>{t(page)}</h1></div><div className="ctl-actions">
        <label className="ctl-period"><span className="sr-only">{t("period")}</span><input type="month" value={period} onChange={(e) => { if (/^\d{4}-\d{2}$/.test(e.target.value)) setPeriod(e.target.value); }} /></label>
        <button className="btn" onClick={refresh}>{t("refresh")}</button>{headingAction && <button className="btn btn-primary" onClick={() => setAction(headingAction)}>{t(headingAction === "deployment" ? "register" : "invoice")}</button>}
      </div></div>
      {error && <p className="ctl-error" role="alert">{t("loadError")}</p>}
      {!overview && !error && <p role="status">{t("loading")}</p>}
      {(page === "overview" || page === "alerts") && overview && !overview.notifications.configured && <p className="ctl-notice">{t("notificationsOff")}</p>}
      {(page === "overview" || page === "alerts") && overview?.notifications.configured && overview.notifications.pending > 0 && <p className="ctl-notice">{t("notifyCount")}: {number(overview.notifications.pending)} <button className="btn btn-sm" onClick={() => setCorrection({ path: "notifications/retry-failed", title: t("retryNotifications") })}>{t("retryNotifications")}</button></p>}
      {page === "overview" && overview && <>
        <MoneyStrip values={overview.finance} money={money} />
        <Section title={t("alerts")} action={<button className="btn btn-sm" onClick={() => setPage("alerts")}>{t("alerts")} ({alertList.length})</button>}>
          {alertList.length ? <Table headers={[t("status"), t("description"), t("lastSeen"), ""]}>{alertRows(alertList.slice(0, 5))}</Table> : <p className="ctl-empty">{t("noAlerts")}</p>}
        </Section>
        <Section title={t("servers")}><ServerTable nodes={nodes} t={t} date={date} health={health} actions={nodeActions} />{nodes.length === 0 && <p className="ctl-empty">{t("noConnections")}</p>}</Section>
      </>}
      {page === "customers" && <Section title={`${t("customers")} (${customers.length})`}>
        <Table headers={[t("customer"), t("environment"), t("members"), t("subscription"), t("activated"), t("lastSeen")]}>{customers.map((c) => <tr key={c.id}><td><strong>{c.name}</strong><small dir="ltr">{c.tenant_id}</small></td><td>{nodeName(c.deployment_id)}</td><td>{number(c.members)}</td><td>{c.subscriptions.map((s) => <span className="ctl-subscription" key={s.service}>{label(s.service)}: {label(s.state)}</span>)}</td><td>{c.activation.length ? c.activation.map((a) => label(a.service)).join("، ") : t("none")}</td><td>{date(c.seen_at)}</td></tr>)}</Table>
        {!customers.length && <p className="ctl-empty">{t("empty")}</p>}
      </Section>}
      {page === "entitlements" && <Entitlements nodes={nodes} />}
      {page === "demoKeys" && <DemoKeys nodes={nodes} />}
      {page === "server" && <ServerPage />}
      {page === "usage" && <Section title={t("usage")}><p className="ctl-hint">{t("usageHint")}</p>
        <Table headers={[t("customer"), t("product"), t("period"), t("used"), t("reserved"), t("limit"), t("requests")]}>{usageRows.map((u) => <tr key={`${u.customer_id}-${u.service}`}><td>{customerName(u.customer_id)}</td><td>{label(u.service)}</td><td dir="ltr">{u.period}</td><td>{number(u.used)}</td><td>{number(u.reserved)}</td><td>{u.monthly_limit == null ? t("unlimited") : <><span>{number(u.monthly_limit)}</span><progress value={u.used + u.reserved} max={Math.max(1, u.monthly_limit)} aria-label={`${customerName(u.customer_id)}: ${label(u.service)}`} /></>}</td><td>{number(u.completed_requests)}</td></tr>)}</Table>
      </Section>}
      {page === "servers" && <><p className="ctl-hint">{t("monitoringHint")}</p><ServerTable nodes={nodes} t={t} date={date} health={health} actions={nodeActions} />
        <Section title={t("database")}><Table headers={[t("name"), t("apiHealth"), t("database"), t("size"), t("cpu"), t("memory"), t("disk"), t("region")]}>{nodes.map((n) => <tr key={n.id}><td>{n.name}</td><td>{n.stale ? t("stale") : n.snapshot.api_ready ? t("healthy") : t("awaiting")}</td><td>{n.stale ? t("stale") : n.snapshot.database?.reachable ? t("healthy") : t("awaiting")}</td><td dir="ltr">{n.snapshot.database ? `${(n.snapshot.database.size_bytes / 1048576).toFixed(1)} MB` : t("none")}</td>{[n.snapshot.host?.cpu_percent, n.snapshot.host?.memory_percent, n.snapshot.host?.disk_percent].map((v, i) => <td key={i}>{v == null ? t("none") : `${Math.round(v)}%`}</td>)}<td dir="auto" title={t("regionHint")}>{n.region}</td></tr>)}</Table></Section></>}
      {page === "backups" && <Section title={t("backups")}><p className="ctl-hint">{t("backupHint")}</p><Table headers={[t("name"), t("status"), t("lastBackup"), t("restored"), t("replicas"), t("size")]}>{nodes.map((n) => <tr key={n.id}><td>{n.name}</td><td>{n.stale ? t("stale") : label(n.snapshot.backup?.state ?? "none")}</td><td>{date(n.snapshot.backup?.last_success)}</td><td>{date(n.snapshot.backup?.last_restore_verified)}</td><td>{number(n.snapshot.backup?.replica_copies ?? 0)}</td><td dir="ltr">{((n.snapshot.backup?.size_bytes ?? 0) / 1048576).toFixed(1)} MB</td></tr>)}</Table></Section>}
      {page === "alerts" && <Section title={`${t("alerts")} (${alertList.length})`}><Table headers={[t("status"), t("description"), t("lastSeen"), ""]}>{alertRows(alertList)}</Table>{!alertList.length && <p className="ctl-empty">{t("noAlerts")}</p>}</Section>}
      {page === "finance" && finance && <><MoneyStrip values={finance.summary} money={money} /><p className="ctl-hint">{t("moneyHint")}</p><div className="ctl-actions"><button className="btn" onClick={() => setAction("contract")}>{t("contract")}</button><button className="btn" onClick={() => setAction("cost")}>{t("cost")}</button><button className="btn" onClick={() => setAction("payment")}>{t("payment")}</button></div>
        <Section title={t("invoice")}><Table headers={[t("reference"), t("customer"), t("status"), t("amount"), t("collected"), t("balance"), t("due"), ""]}>{finance.invoices.map((i) => <tr key={i.id}><td dir="auto">{i.number}</td><td>{customerName(i.customer_id)}</td><td>{i.state === "void" ? t("void") : i.outstanding_minor === 0 ? t("paidFull") : t("issued")}</td><td>{money(i.amount_minor)}</td><td>{money(i.collected_minor)}</td><td>{money(i.outstanding_minor)}</td><td>{date(i.due_on)}</td><td>{i.state === "issued" && i.collected_minor === 0 && <button className="btn btn-sm" onClick={() => setCorrection({ path: `invoices/${i.id}/void`, title: t("voidRecord") })}>{t("voidRecord")}</button>}</td></tr>)}</Table><p className="ctl-hint">{t("invoiceHint")}</p></Section>
        <Section title={t("contract")}><Table headers={[t("reference"), t("customer"), t("monthly"), t("starts"), t("ends"), t("status"), ""]}>{finance.contracts.map((c) => <tr key={c.id}><td>{c.reference}</td><td>{customerName(c.customer_id)}</td><td>{money(c.monthly_minor)}</td><td>{date(c.starts_on)}</td><td>{date(c.ends_on)}</td><td>{label(c.status)}</td><td>{c.status === "active" && <button className="btn btn-sm" onClick={() => setCorrection({ path: `contracts/${c.id}/cancel`, title: t("cancelContract") })}>{t("cancelContract")}</button>}</td></tr>)}</Table></Section>
        <Section title={t("expenses")}><Table headers={[t("reference"), t("category"), t("period"), t("amount"), ""]}>{finance.costs.map((c) => <tr key={c.id}><td>{c.reference}</td><td>{label(c.category)}</td><td dir="ltr">{c.period}</td><td>{money(c.amount_minor)}</td><td><button className="btn btn-sm" onClick={() => setCorrection({ path: `costs/${c.id}/void`, title: t("voidRecord") })}>{t("voidRecord")}</button></td></tr>)}</Table></Section></>}
      {page === "audit" && <Section title={t("audit")}><Table headers={[t("when"), t("actor"), t("action"), t("target")]}>{events.map((e) => <tr key={e.id}><td>{date(e.occurred_at)}</td><td dir="auto">{e.actor}</td><td dir="auto" title={e.action}>{AUDIT_ACTIONS[e.action]?.[lang === "ar" ? 1 : 0] ?? e.action}</td><td dir="auto">{e.object_id}</td></tr>)}</Table></Section>}
      {page === "account" && <Section title={t("account")}><MyMfaCard /><div className="ctl-actions"><button className="btn" onClick={signOut}>{t("signout")}</button></div></Section>}
      </main>
    </div>
    {correction && <Correction title={correction.title} path={correction.path} close={() => setCorrection(null)} saved={(key) => { setCorrection(null); if (key) { setCopied(false); setCredential(key); } refresh(); }} />}
    {action && <EntryForm action={action} customers={customers} invoices={finance?.invoices ?? []} period={period} close={() => setAction(null)} saved={(key) => { if (key) { setCopied(false); setCredential(key); } setAction(null); refresh(); }} />}
    {credential && <Dialog title={t("credentialTitle")} close={() => setCredential(null)}><p>{t("credentialHint")}</p><textarea value={credential} readOnly dir="ltr" aria-label={t("credentialTitle")} autoComplete="off" /><button className="btn btn-primary" onClick={() => { void navigator.clipboard.writeText(credential).then(() => setCopied(true)).catch(() => setError(true)); }}>{t(copied ? "copied" : "copy")}</button></Dialog>}
  </div>;
}

function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return <section className="ctl-section"><header><h2>{title}</h2>{action}</header>{children}</section>;
}
function MoneyStrip({ values, money }: { values: Overview["finance"]; money: (n: number) => string }) {
  const t = useControlText();
  return <dl className="ctl-money">{([ ["mrr", values.contracted_mrr_minor], ["collected", values.collected_minor], ["outstanding", values.outstanding_minor], ["expenses", values.recorded_costs_minor], ["net", values.net_cash_minor] ] as [Word, number][]).map(([key, amount]) => <div key={key}><dt>{t(key)}</dt><dd>{money(amount)}</dd></div>)}</dl>;
}
function ServerTable({ nodes, t, date, health, actions }: { nodes: Deployment[]; t: ReturnType<typeof useControlText>; date: (s: string | null) => string; health: (n: Deployment) => string; actions: (n: Deployment) => ReactNode }) {
  return <Table headers={[t("name"), t("environment"), t("product"), t("status"), t("lastSeen"), ""]}>{nodes.map((n) => <tr key={n.id}><td><strong>{n.name}</strong><small dir="ltr">{n.snapshot.release ?? t("awaiting")}</small></td><td>{t(n.environment as Word)}</td><td>{t(n.product as Word)}</td><td><span className={`ctl-state ${!n.enabled || n.stale ? "warning" : "ok"}`}>{health(n)}</span></td><td>{date(n.last_seen)}</td><td>{n.console_url && <a className="btn btn-sm" href={n.console_url} target="_blank" rel="noreferrer">{t("openAdmin")}</a>}{actions(n)}</td></tr>)}</Table>;
}

function EntryForm({ action, customers, invoices, period, close, saved }: { action: Action; customers: Customer[]; invoices: Invoice[]; period: string; close: () => void; saved: (key?: string) => void }) {
  const t = useControlText();
  const { token } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const options = (keys: Word[]) => keys.map((key) => ({ value: key, label: t(key) }));
  const customerField: Field = { name: "customer_id", label: "customer", options: customers.map((c) => ({ value: c.id, label: c.name })) };
  const fields: Field[] = action === "deployment" ? [
    { name: "name", label: "name" }, { name: "environment", label: "environment", options: options(["production", "staging", "demo"]) },
    { name: "product", label: "product", options: options(["recovery", "insights", "prior_auth", "claims", "documentation", "suite", "control"]) },
    { name: "region", label: "region" }, { name: "console_url", label: "consoleUrl", type: "url", optional: true },
  ] : action === "contract" ? [customerField, { name: "reference", label: "reference" }, { name: "amount", label: "monthly" }, { name: "starts_on", label: "starts", type: "date" }, { name: "ends_on", label: "ends", type: "date" }]
    : action === "invoice" ? [customerField, { name: "number", label: "reference" }, { name: "period", label: "period", type: "month" }, { name: "amount", label: "amount" }, { name: "due_on", label: "due", type: "date" }, { name: "description", label: "description" }]
    : action === "cost" ? [{ name: "reference", label: "reference" }, { name: "period", label: "period", type: "month" }, { name: "category", label: "category", options: options(["hosting", "ai", "support", "other"]) }, { name: "amount", label: "amount" }]
    : [{ name: "invoice_id", label: "invoice", options: invoices.filter((i) => i.state === "issued").map((i) => ({ value: i.id, label: `${i.number}: ${customers.find((c) => c.id === i.customer_id)?.name ?? ""}` })) }, { name: "reference", label: "reference" }, { name: "kind", label: "kind", options: [{ value: "payment", label: t("cashPayment") }, { value: "refund", label: t("refund") }] }, { name: "amount", label: "amount" }, { name: "paid_on", label: "paid", type: "date" }];
  const title = t(action === "deployment" ? "register" : action);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(null);
    const body: Record<string, string | number | null> = Object.fromEntries(new FormData(event.currentTarget).entries()) as Record<string, string>;
    if ("amount" in body) {
      const minor = action === "contract" && /^0(?:\.0{1,2})?$/.test(String(body.amount)) ? 0 : amountMinor(String(body.amount));
      if (minor == null) { setError(t("incompleteAmount")); return; }
      delete body.amount; body[action === "contract" ? "monthly_minor" : "amount_minor"] = minor;
    }
    if (body.console_url === "") body.console_url = null;
    const path = action === "deployment" ? "deployments" : action === "contract" ? "contracts" : action === "invoice" ? "invoices" : action === "cost" ? "costs" : `invoices/${String(body.invoice_id)}/payments`;
    delete body.invoice_id; setBusy(true);
    try { const result = await json<{ agent_key?: string }>(`/v1/control/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, token!); saved(result.agent_key); }
    catch { setError(t("error")); } finally { setBusy(false); }
  }
  return <Dialog title={title} close={close}><form onSubmit={(e) => void submit(e)} className="ctl-entry">{fields.map((field) => <label key={field.name}>{t(field.label)}{field.options ? <select name={field.name} required><option value="">{t(field.label)}</option>{field.options.map((o) => <option value={o.value} key={o.value}>{o.label}</option>)}</select>
    : <input name={field.name} type={field.type ?? "text"} required={!field.optional} autoComplete="off" inputMode={field.name === "amount" ? "decimal" : undefined} dir={field.type === "date" || field.type === "month" || field.type === "url" || field.name === "amount" ? "ltr" : "auto"} defaultValue={field.type === "month" ? period : field.type === "date" ? new Date().toISOString().slice(0, 10) : undefined} maxLength={field.name === "description" ? 300 : 100} />}</label>)}
    {error && <p role="alert" className="ctl-error">{error}</p>}<footer><button type="button" className="btn" onClick={close}>{t("cancel")}</button><button className="btn btn-primary" disabled={busy}>{busy ? t("loading") : t("save")}</button></footer></form></Dialog>;
}

function Correction({ title, path, close, saved }: { title: string; path: string; close: () => void; saved: (key?: string) => void }) {
  const t = useControlText(); const { token } = useAuth(); const [error, setError] = useState(false); const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const reason = String(new FormData(event.currentTarget).get("reason")); setBusy(true);
    try { const result = await json<{ agent_key?: string }>(`/v1/control/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reason }) }, token!); saved(result.agent_key); }
    catch { setError(true); } finally { setBusy(false); }
  }
  return <Dialog title={title} close={close}><form className="ctl-entry" onSubmit={(e) => void submit(e)}><label>{t("reason")}<input name="reason" minLength={5} maxLength={200} required /></label>{error && <p role="alert">{t("error")}</p>}<footer><button className="btn btn-primary" disabled={busy}>{t("save")}</button></footer></form></Dialog>;
}
