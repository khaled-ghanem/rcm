import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useAuth } from "../app/auth";
import { ApiError, json } from "../shared/api/client";
import { useT } from "../shared/i18n";
import type { ControlKey, Deployment, KeyService, Organization, Service, ServiceSubscription } from "./types";
import { useControlText, type Word } from "./words";

/* Organizations, their service subscriptions and API keys, issued in Control and pulled by each deployment.
   A new key lives only in this page's state while its dialog is open: never stored, logged or kept after closing. */

const SERVICES: Service[] = ["recovery", "insights", "prior_auth", "claims", "documentation"];
const KEY_SERVICES: KeyService[] = ["prior_auth", "claims", "documentation"];
const KINDS: Word[] = ["hospital", "medical_complex", "clinic", "lab", "radiology", "group", "other"];
const SERVICE_PROFILES = new Set<string>(SERVICES);
const ERROR_WORDS: Record<string, Word> = {
  subscription_required: "subscriptionRequired", duplicate_organization: "duplicateOrganization",
  duplicate_subscription: "duplicateSubscription", api_key_expiry: "keyExpiry",
};
const MIN_REASON = 8;

type Form = { kind: "organization"; row?: Organization } | { kind: "subscription"; row?: ServiceSubscription }
  | { kind: "key" } | { kind: "revoke"; row: ControlKey };

/** The subscription's state today, as a deployment computes it from the same terms. */
export function subscriptionState(s: Pick<ServiceSubscription, "status" | "starts_on" | "ends_on" | "grace_days">,
  today = new Date().toISOString().slice(0, 10)): Word {
  if (s.status === "suspended" || s.status === "cancelled") return s.status;
  if (today < s.starts_on) return "scheduled";
  if (today <= s.ends_on) return s.status === "trial" ? "trial" : "active";
  const grace = new Date(s.ends_on + "T00:00:00Z");
  grace.setUTCDate(grace.getUTCDate() + s.grace_days);
  return today <= grace.toISOString().slice(0, 10) ? "grace" : "expired";
}

export function Dialog({ title, children, close }: { title: string; children: ReactNode; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const t = useControlText();
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog || dialog.open) return;
    if (typeof dialog.showModal === "function") dialog.showModal(); else dialog.setAttribute("open", "");  // older browsers
  }, []);
  return <dialog ref={ref} className="ctl-dialog" aria-label={title} onCancel={(e) => { e.preventDefault(); close(); }}>
    <header><h2>{title}</h2><button className="btn btn-sm" type="button" onClick={close}>{t("close")}</button></header>{children}</dialog>;
}

export function Table({ headers, children }: { headers: string[]; children: ReactNode }) {
  return <div className="ctl-table-wrap"><table className="ctl-table"><thead><tr>{headers.map((h, i) => <th key={i} scope="col">{h}</th>)}</tr></thead><tbody>{children}</tbody></table></div>;
}

export function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return <section className="ctl-section"><header><h2>{title}</h2>{action}</header>{children}</section>;
}

export default function Entitlements({ nodes }: { nodes: Deployment[] }) {
  const t = useControlText();
  const lang = useT().lang;
  const { token } = useAuth();
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [subscriptions, setSubscriptions] = useState<ServiceSubscription[]>([]);
  const [keys, setKeys] = useState<ControlKey[]>([]);
  const [selected, setSelected] = useState("");
  const [form, setForm] = useState<Form | null>(null);
  const [issued, setIssued] = useState<{ key: string; prefix: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const refresh = () => setNonce((n) => n + 1);
  // new numbers and dates in Latin digits, in either language
  const locale = lang === "ar" ? "ar-SA-u-ca-gregory-nu-latn" : "en-GB";
  const number = (value: number | null) => value == null ? t("unlimited") : new Intl.NumberFormat(locale).format(value);
  const day = (value: string) => new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(value.length === 10 ? value + "T12:00:00Z" : value));
  const moment = (value?: string | null) => value ? new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : t("never");
  const orgName = (id: string) => organizations.find((o) => o.id === id)?.name ?? id;
  const message = (e: unknown) => e instanceof ApiError && ERROR_WORDS[e.code] ? t(ERROR_WORDS[e.code]) : t("error");

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    const init = { signal: controller.signal };
    void Promise.all([
      json<{ organizations: Organization[] }>("/v1/control/organizations", init, token),
      json<{ subscriptions: ServiceSubscription[] }>("/v1/control/subscriptions", init, token),
      json<{ keys: ControlKey[] }>("/v1/control/api-keys", init, token),
    ]).then(([o, s, k]) => {
      if (!controller.signal.aborted) { setOrganizations(o.organizations); setSubscriptions(s.subscriptions); setKeys(k.keys); }
    }).catch(() => { if (!controller.signal.aborted) setError(t("loadError")); });
    return () => controller.abort();
  }, [token, nonce]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send(path: string, method: string, body: Record<string, unknown>) {
    return json<Record<string, unknown>>(`/v1/control/${path}`, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, token!);
  }
  function closeIssued() { setIssued(null); setCopied(false); }

  const shownSubs = subscriptions.filter((s) => !selected || s.organization_id === selected);
  const shownKeys = keys.filter((k) => !selected || k.organization_id === selected);
  return <>
    <p className="ctl-hint">{t("entitlementsHint")}</p>
    {error && <p className="ctl-error" role="alert">{error}</p>}
    <Section title={t("organizations")} action={<button className="btn btn-sm btn-primary" onClick={() => setForm({ kind: "organization" })}>{t("addOrganization")}</button>}>
      <Table headers={[t("name"), t("tenantId"), t("kind"), t("status"), ""]}>{organizations.map((o) => <tr key={o.id}>
        <td><strong dir="auto">{o.name}</strong></td><td dir="ltr">{o.tenant_id}</td><td>{t(o.kind as Word) ?? o.kind}</td>
        <td><span className={`ctl-state ${o.status === "active" ? "ok" : "warning"}`}>{t(o.status)}</span></td>
        <td><button className="btn btn-sm" onClick={() => setForm({ kind: "organization", row: o })}>{t("edit")}</button></td></tr>)}</Table>
      {!organizations.length && <p className="ctl-empty">{t("empty")}</p>}
    </Section>
    <label className="ctl-filter">{t("organization")}<select value={selected} onChange={(e) => setSelected(e.target.value)}>
      <option value="">{t("allOrganizations")}</option>{organizations.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select></label>
    <Section title={t("subscriptions")} action={organizations.length > 0 && <button className="btn btn-sm" onClick={() => setForm({ kind: "subscription" })}>{t("addSubscription")}</button>}>
      <Table headers={[t("organization"), t("service"), t("plan"), t("state"), t("starts"), t("ends"), t("graceDays"), t("seats"), t("branches"), t("perMinute"), t("monthlyLimit"), t("maxLines"), t("providerId"), ""]}>
        {shownSubs.map((s) => { const state = subscriptionState(s); return <tr key={s.id}>
          <td dir="auto">{orgName(s.organization_id)}</td><td>{t(s.service)}</td><td>{t(s.plan)}</td>
          <td><span className={`ctl-state ${state === "active" || state === "trial" ? "ok" : "warning"}`}>{t(state)}</span></td>
          <td>{day(s.starts_on)}</td><td>{day(s.ends_on)}</td><td>{number(s.grace_days)}</td><td>{number(s.seats)}</td>
          <td>{number(s.sites_limit)}</td><td>{number(s.per_minute)}</td><td>{number(s.monthly_limit)}</td><td>{number(s.max_lines)}</td>
          <td dir="ltr">{s.provider_id ?? t("none")}</td>
          <td><button className="btn btn-sm" onClick={() => setForm({ kind: "subscription", row: s })}>{t("edit")}</button></td></tr>; })}
      </Table>
      {!shownSubs.length && <p className="ctl-empty">{t("empty")}</p>}
    </Section>
    <Section title={t("apiKeys")} action={organizations.length > 0 && <button className="btn btn-sm" onClick={() => setForm({ kind: "key" })}>{t("issueKey")}</button>}>
      <Table headers={[t("organization"), t("service"), t("prefix"), t("name"), t("role"), t("expires"), t("lastUse"), t("status"), ""]}>
        {shownKeys.map((k) => <tr key={k.id}>
          <td dir="auto">{orgName(k.organization_id)}</td><td>{t(k.service)}</td><td dir="ltr"><code>{k.prefix}</code></td>
          <td dir="auto">{k.name}</td><td>{t(k.role)}</td><td>{day(k.expires_at)}</td><td>{t("notReported")}</td>
          <td><span className={`ctl-state ${k.revoked_at ? "warning" : "ok"}`}>{k.revoked_at ? `${t("revoked")} ${moment(k.revoked_at)}` : t("active")}</span></td>
          <td>{!k.revoked_at && <button className="btn btn-sm" onClick={() => setForm({ kind: "revoke", row: k })}>{t("revokeKey")}</button>}</td></tr>)}
      </Table>
      {!shownKeys.length && <p className="ctl-empty">{t("empty")}</p>}
    </Section>
    <Section title={t("lastPull")}>
      <Table headers={[t("name"), t("service"), t("lastPull")]}>{nodes.map((n) => <tr key={n.id}>
        <td><strong dir="auto">{n.name}</strong></td><td>{t(n.product as Word) ?? n.product}</td>
        <td>{SERVICE_PROFILES.has(n.product) ? moment(n.entitlements_pulled_at) : t("notApplicable")}</td></tr>)}</Table>
      {!nodes.length && <p className="ctl-empty">{t("noConnections")}</p>}
    </Section>
    {form && <EntitlementForm form={form} organizations={organizations} selected={selected} close={() => setForm(null)} send={send} message={message}
      saved={(key) => { setForm(null); if (key) { setCopied(false); setIssued(key); } refresh(); }} />}
    {issued && <Dialog title={t("keyOnceTitle")} close={closeIssued}>
      <p className="ctl-notice" role="alert">{t("keyOnceWarning")}</p>
      <textarea value={issued.key} readOnly dir="ltr" aria-label={t("keyOnceTitle")} autoComplete="off" spellCheck={false} />
      <button className="btn btn-primary" type="button" onClick={() => { void navigator.clipboard.writeText(issued.key).then(() => setCopied(true)).catch(() => setError(t("error"))); }}>{t(copied ? "copied" : "copy")}</button>
    </Dialog>}
  </>;
}

function EntitlementForm({ form, organizations, selected, close, send, message, saved }: {
  form: Form; organizations: Organization[]; selected: string; close: () => void;
  send: (path: string, method: string, body: Record<string, unknown>) => Promise<Record<string, unknown>>;
  message: (e: unknown) => string; saved: (key?: { key: string; prefix: string }) => void;
}) {
  const t = useControlText();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const editing = form.kind !== "key" && form.kind !== "revoke" ? form.row : undefined;
  const title = t(form.kind === "organization" ? (editing ? "editOrganization" : "addOrganization")
    : form.kind === "subscription" ? (editing ? "editSubscription" : "addSubscription") : form.kind === "key" ? "issueKey" : "revokeKey");
  const today = new Date().toISOString().slice(0, 10);
  const nextYear = new Date(Date.now() + 365 * 86_400_000).toISOString().slice(0, 10);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(null);
    const values = Object.fromEntries(new FormData(event.currentTarget).entries()) as Record<string, string>;
    const reason = (values.reason ?? "").trim();
    if ((form.kind === "revoke" || editing) && reason.length < MIN_REASON) { setError(t("reasonRequired")); return; }
    const whole = (name: string) => values[name] === "" || values[name] == null ? null : Number(values[name]);
    let path = ""; let method = "POST"; let body: Record<string, unknown> = {};
    if (form.kind === "organization") {
      path = editing ? `organizations/${editing.id}` : "organizations"; method = editing ? "PUT" : "POST";
      body = editing ? { name: values.name, kind: values.kind, status: values.status, reason } : { tenant_id: values.tenant_id, name: values.name, kind: values.kind };
    } else if (form.kind === "subscription") {
      const terms = { plan: values.plan, status: values.status, starts_on: values.starts_on, ends_on: values.ends_on, grace_days: whole("grace_days"),
        seats: whole("seats"), sites_limit: whole("sites_limit"), per_minute: whole("per_minute"), monthly_limit: whole("monthly_limit"),
        max_lines: whole("max_lines"), provider_id: values.provider_id || null };
      path = editing ? `subscriptions/${editing.id}` : "subscriptions"; method = editing ? "PUT" : "POST";
      body = editing ? { ...terms, reason } : { ...terms, organization_id: values.organization_id, service: values.service };
    } else if (form.kind === "key") {
      path = "api-keys";
      body = { organization_id: values.organization_id, service: values.service, name: values.name, role: values.role,
        ...(values.expires_on ? { expires_at: new Date(values.expires_on + "T23:59:00Z").toISOString() } : {}) };
    } else {
      path = `api-keys/${form.row.id}/revoke`; body = { reason };
    }
    setBusy(true);
    try {
      const result = await send(path, method, body);
      saved(typeof result.key === "string" ? { key: result.key, prefix: String(result.prefix) } : undefined);
    } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }

  const sub = form.kind === "subscription" ? form.row : undefined;
  const org = form.kind === "organization" ? form.row : undefined;
  const select = (name: string, label: Word, options: { value: string; label: string }[], value?: string) =>
    <label key={name}>{t(label)}<select name={name} defaultValue={value ?? options[0]?.value} required>{options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>;
  const field = (name: string, label: Word, value?: string | number | null, type = "text", optional = false) =>
    <label key={name}>{t(label)}{optional && <small> ({t("optional")})</small>}<input name={name} type={type} defaultValue={value ?? undefined} required={!optional}
      dir={type === "text" ? "auto" : "ltr"} inputMode={type === "number" ? "numeric" : undefined} min={type === "number" ? 0 : undefined} autoComplete="off" /></label>;
  const words = (keys: Word[]) => keys.map((k) => ({ value: k, label: t(k) }));
  const orgOptions = organizations.map((o) => ({ value: o.id, label: o.name }));

  return <Dialog title={title} close={close}><form className="ctl-entry" noValidate={form.kind === "revoke"} onSubmit={(e) => void submit(e)}>
    {form.kind === "organization" && <>{!org && field("tenant_id", "tenantId")}{field("name", "name", org?.name)}{select("kind", "kind", words(KINDS), org?.kind)}
      {org && select("status", "status", words(["active", "suspended"]), org.status)}</>}
    {form.kind === "subscription" && <>{!sub && select("organization_id", "organization", orgOptions, selected || undefined)}
      {!sub && select("service", "service", words(SERVICES))}
      {select("plan", "plan", words(["standard", "enterprise"]), sub?.plan)}{select("status", "status", words(["active", "trial", "suspended", "cancelled"]), sub?.status)}
      {field("starts_on", "starts", sub?.starts_on ?? today, "date")}{field("ends_on", "ends", sub?.ends_on ?? nextYear, "date")}
      {field("grace_days", "graceDays", sub?.grace_days ?? 14, "number")}{field("seats", "seats", sub?.seats, "number", true)}
      {field("sites_limit", "branches", sub?.sites_limit, "number", true)}{field("per_minute", "perMinute", sub?.per_minute ?? 600, "number")}
      {field("monthly_limit", "monthlyLimit", sub?.monthly_limit, "number", true)}{field("max_lines", "maxLines", sub?.max_lines ?? 200, "number")}
      {field("provider_id", "providerId", sub?.provider_id, "text", true)}</>}
    {form.kind === "key" && <>{select("organization_id", "organization", orgOptions, selected || undefined)}{select("service", "service", words(KEY_SERVICES))}
      {field("name", "name")}{select("role", "role", words(["operator", "viewer"]))}{field("expires_on", "keyExpiryHint", null, "date", true)}</>}
    {(form.kind === "revoke" || editing) && <label>{t(form.kind === "revoke" ? "revokeReason" : "changeReason")}<input name="reason" maxLength={300} autoComplete="off" dir="auto" /></label>}
    {error && <p role="alert" className="ctl-error">{error}</p>}
    <footer><button type="button" className="btn" onClick={close}>{t("cancel")}</button><button className="btn btn-primary" disabled={busy}>{busy ? t("loading") : t("save")}</button></footer>
  </form></Dialog>;
}
