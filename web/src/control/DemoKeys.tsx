import { useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../app/auth";
import { json } from "../shared/api/client";
import { useT } from "../shared/i18n";
import { Dialog, Section, Table } from "./Entitlements";
import type { DemoInvite, Deployment } from "./types";
import { useControlText, type Word } from "./words";

/* The owner's demo keys: issued here, pulled by the demo deployment (src/rcm/control/demo_keys.py). A new key lives only
   in this page's state while its dialog is open: never stored, logged or kept after closing. */

const MIN_REASON = 8;
type Form = { kind: "issue" } | { kind: "revoke"; row: DemoInvite };
const STATE_WORDS: Record<DemoInvite["state"], Word> = { active: "active", expired: "expired", revoked: "revoked" };

export default function DemoKeys({ nodes }: { nodes: Deployment[] }) {
  const t = useControlText();
  const lang = useT().lang;
  const { token } = useAuth();
  const [invites, setInvites] = useState<DemoInvite[]>([]);
  const [form, setForm] = useState<Form | null>(null);
  const [issued, setIssued] = useState<{ key: string; prefix: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  // dates in Latin digits, in either language
  const locale = lang === "ar" ? "ar-SA-u-ca-gregory-nu-latn" : "en-GB";
  const moment = (value?: string | null) => value ? new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : t("never");
  const demo = nodes.find((n) => n.environment === "demo" && n.product === "suite");

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    json<{ invites?: DemoInvite[] }>("/v1/control/demo-invites", { signal: controller.signal }, token)
      .then((r) => { if (!controller.signal.aborted) setInvites(r.invites ?? []); })
      .catch(() => { if (!controller.signal.aborted) setError(t("loadError")); });
    return () => controller.abort();
  }, [token, nonce]); // eslint-disable-line react-hooks/exhaustive-deps

  function closeIssued() { setIssued(null); setCopied(false); }

  return <>
    <p className="ctl-hint">{t("demoKeysHint")}</p>
    {!demo ? <p className="ctl-notice">{t("demoMissing")}</p>
      : !demo.entitlements_pulled_at ? <p className="ctl-notice">{t("demoNotPulled")}</p>
      : <p className="ctl-hint">{t("demoPulled")}: {moment(demo.entitlements_pulled_at)}</p>}
    {error && <p className="ctl-error" role="alert">{error}</p>}
    <Section title={t("demoKeys")} action={<button className="btn btn-sm btn-primary" onClick={() => setForm({ kind: "issue" })}>{t("issueDemoKey")}</button>}>
      <Table headers={[t("prospect"), t("organization"), t("email"), t("prefix"), t("expires"), t("status"), ""]}>
        {invites.map((i) => <tr key={i.id}>
          <td><strong dir="auto">{i.name}</strong></td><td dir="auto">{i.organization}</td><td dir="ltr">{i.email}</td>
          <td dir="ltr"><code>{i.prefix}</code></td><td>{moment(i.expires_at)}</td>
          <td><span className={`ctl-state ${i.state === "active" ? "ok" : "warning"}`}>{t(STATE_WORDS[i.state])}{i.revoked_at ? ` ${moment(i.revoked_at)}` : ""}</span></td>
          <td>{i.state === "active" && <button className="btn btn-sm" onClick={() => setForm({ kind: "revoke", row: i })}>{t("revokeKey")}</button>}</td>
        </tr>)}
      </Table>
      {!invites.length && <p className="ctl-empty">{t("empty")}</p>}
    </Section>
    {form && <DemoForm form={form} close={() => setForm(null)} token={token!}
      saved={(key) => { setForm(null); if (key) { setCopied(false); setIssued(key); } setNonce((n) => n + 1); }} />}
    {issued && <Dialog title={t("demoKeyOnceTitle")} close={closeIssued}>
      <p className="ctl-notice" role="alert">{t("demoKeyOnceWarning")}</p>
      <textarea value={issued.key} readOnly dir="ltr" aria-label={t("demoKeyOnceTitle")} autoComplete="off" spellCheck={false} />
      <button className="btn btn-primary" type="button" onClick={() => { void navigator.clipboard.writeText(issued.key).then(() => setCopied(true)).catch(() => setError(t("error"))); }}>{t(copied ? "copied" : "copy")}</button>
    </Dialog>}
  </>;
}

function DemoForm({ form, close, token, saved }: {
  form: Form; close: () => void; token: string; saved: (key?: { key: string; prefix: string }) => void;
}) {
  const t = useControlText();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(null);
    const values = Object.fromEntries(new FormData(event.currentTarget).entries()) as Record<string, string>;
    let path = "demo-invites"; let body: Record<string, unknown>;
    if (form.kind === "revoke") {
      const reason = (values.reason ?? "").trim();
      if (reason.length < MIN_REASON) { setError(t("reasonRequired")); return; }
      path = `demo-invites/${form.row.id}/revoke`; body = { reason };
    } else {
      body = { name: values.name, organization: values.organization ?? "", email: values.email ?? "",
        ...(values.days ? { days: Number(values.days) } : {}) };
    }
    setBusy(true);
    try {
      const result = await json<Record<string, unknown>>(`/v1/control/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, token);
      saved(typeof result.key === "string" ? { key: result.key, prefix: String(result.prefix) } : undefined);
    } catch { setError(t("error")); } finally { setBusy(false); }
  }

  return <Dialog title={t(form.kind === "issue" ? "issueDemoKey" : "revokeKey")} close={close}>
    <form className="ctl-entry" noValidate={form.kind === "revoke"} onSubmit={(e) => void submit(e)}>
      {form.kind === "issue" && <>
        <label>{t("prospect")}<input name="name" required maxLength={100} dir="auto" autoComplete="off" /></label>
        <label>{t("organization")} <small>({t("optional")})</small><input name="organization" maxLength={150} dir="auto" autoComplete="off" /></label>
        <label>{t("email")} <small>({t("optional")})</small><input name="email" type="email" maxLength={200} dir="ltr" autoComplete="off" /></label>
        <label>{t("demoDays")}<input name="days" type="number" min={1} max={60} dir="ltr" inputMode="numeric" autoComplete="off" /></label>
      </>}
      {form.kind === "revoke" && <label>{t("revokeReason")}<input name="reason" maxLength={300} autoComplete="off" dir="auto" /></label>}
      {error && <p role="alert" className="ctl-error">{error}</p>}
      <footer><button type="button" className="btn" onClick={close}>{t("cancel")}</button><button className="btn btn-primary" disabled={busy}>{busy ? t("loading") : t("save")}</button></footer>
    </form>
  </Dialog>;
}
