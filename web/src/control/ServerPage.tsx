import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../app/auth";
import { ApiError, json } from "../shared/api/client";
import { useT } from "../shared/i18n";
import { Dialog, Section, Table } from "./Entitlements";
import type { DeploymentData, Organization, PurgeReceipt, ServerAction, ServerActionName, ServerStatus, ServiceStatus } from "./types";
import { useControlText, type Word } from "./words";

/* The main server from Control (src/rcm/control/server.py): its state with Start and Stop, five allow-listed actions per
   deployment through AWS Systems Manager, live progress, and the last 20 actions. Stop and Deploy ask first; the
   owner's sign-in is the only other check (decision 2026-11-11). Every action is in Control's activity log. */

const TAG = /^v[0-9]+\.[0-9]+\.[0-9]+$/;
const POLL_MS = 3000;
const ACTION_WORDS: Record<ServerActionName, Word> = {
  status: "checkAction", restart: "restartAction", backup: "backupAction", "demo-reset": "resetAction", deploy: "deployAction",
  provision: "provisionAction", retire: "retireAction", backups: "backupsAction", "restore-drill": "drillAction", "purge-org": "purgeAction",
};
const STATUS_WORDS: Record<string, Word> = {
  sending: "actionSending", pending: "actionPending", in_progress: "running", success: "completed", failed: "failed",
  timed_out: "actionTimedOut", cancelled: "cancelled", error: "actionNotSent", unknown: "actionUnknown",
};
const STATE_WORDS: Record<string, Word> = {
  running: "stateRunning", stopped: "stateStopped", pending: "stateStarting", stopping: "stateStopping",
  "shutting-down": "stateStopping", terminated: "stateStopped",
};
const ERROR_WORDS: Record<string, Word> = {
  action_running: "actionBusy", aws_error: "awsError", server_not_configured: "serverOff", unknown_deployment: "error",
  no_subscription: "noSubscription", service_busy: "serviceBusy", service_not_running: "serviceNotRunning",
  name_mismatch: "nameMismatch", subscription_active: "subscriptionActive", not_found: "error",
};

const SERVICE_WORDS: Record<ServiceStatus["state"], Word> = {
  not_deployed: "svcNotDeployed", deploying: "svcDeploying", running: "svcRunning", retiring: "svcRetiring",
  retired: "svcRetired", failed: "svcFailed",
};
const STEP_WORDS: Record<string, Word> = { provision: "stepProvision", routes: "stepRoutes", deploy: "stepDeploy", retire: "stepRetire" };

type Confirm = { kind: "stop" } | { kind: "deploy"; deployment: string; tag: string }
  | { kind: "service"; service: ServiceStatus; tag: string } | { kind: "retire"; service: ServiceStatus }
  | { kind: "purge"; deployment: string; organization: Organization; typed: string; reason: string };

export default function ServerPage() {
  const t = useControlText();
  const lang = useT().lang;
  const { token } = useAuth();
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const [actions, setActions] = useState<ServerAction[]>([]);
  const [data, setData] = useState<DeploymentData[]>([]);
  const [receipts, setReceipts] = useState<PurgeReceipt[]>([]);
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [purge, setPurge] = useState({ deployment: "", tenant: "", typed: "", reason: "" });
  const [tags, setTags] = useState<Record<string, string>>({});
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const locale = lang === "ar" ? "ar-SA-u-ca-gregory-nu-latn" : "en-GB";
  const moment = (value?: string | null) => value ? new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : t("never");
  const message = (e: unknown) => t(e instanceof ApiError && ERROR_WORDS[e.code] ? ERROR_WORDS[e.code] : "error");

  const load = useCallback(async () => {
    if (!token) return;
    try {
      const [s, a, d] = await Promise.all([
        json<ServerStatus>("/v1/control/server/status", undefined, token),
        json<{ actions?: ServerAction[] }>("/v1/control/server/actions", undefined, token),
        json<{ deployments?: DeploymentData[] }>("/v1/control/server/data", undefined, token).catch(() => ({ deployments: [] })),
      ]);
      const [r, o] = await Promise.all([
        json<{ receipts?: PurgeReceipt[] }>("/v1/control/server/purges", undefined, token).catch(() => ({ receipts: [] })),
        json<{ organizations?: Organization[] }>("/v1/control/organizations", undefined, token).catch(() => ({ organizations: [] })),
      ]);
      setReceipts(r.receipts ?? []);
      setOrganizations(o.organizations ?? []);
      setStatus(s);
      setActions(a.actions ?? []);
      setData(d.deployments ?? []);
    } catch {
      setError(t("loadError"));
    }
  }, [token]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { void load(); }, [load]);
  // live progress: ask again every few seconds while an action runs or the server is changing state
  const moving = actions.some((a) => a.running) || receipts.some((r) => r.status === "running") || ["pending", "stopping", "shutting-down"].includes(status?.instance?.state ?? "")
    || (status?.services ?? []).some((s) => s.state === "deploying" || s.state === "retiring");
  useEffect(() => {
    if (!moving) return;
    const timer = window.setInterval(() => { void load(); }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [moving, load]);

  async function post(path: string, body?: Record<string, string>) {
    setBusy(true); setError(null);
    try {
      await json(`/v1/control/server/${path}`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: body ? JSON.stringify(body) : undefined }, token!);
      await load();
    } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  const act = (deployment: string, action: ServerActionName, tag = "") => post("actions", { deployment, action, tag });

  function askDeploy(event: FormEvent<HTMLFormElement>, deployment: string) {
    event.preventDefault();
    const tag = (tags[deployment] ?? "").trim();
    if (!TAG.test(tag)) { setError(t("badTag")); return; }
    setError(null);
    setConfirm({ kind: "deploy", deployment, tag });
  }

  function askService(event: FormEvent<HTMLFormElement>, service: ServiceStatus) {
    event.preventDefault();
    const tag = (tags[`service:${service.service}`] ?? "").trim();
    if (!TAG.test(tag)) { setError(t("badTag")); return; }
    setError(null);
    setConfirm({ kind: "service", service, tag });
  }

  function confirmed() {
    const what = confirm;
    setConfirm(null);
    if (what?.kind === "stop") void post("stop");
    else if (what?.kind === "deploy") void act(what.deployment, "deploy", what.tag);
    else if (what?.kind === "service") void post(`services/${what.service.service}/deploy`, { tag: what.tag });
    else if (what?.kind === "retire") void post(`services/${what.service.service}/retire`);
    else if (what?.kind === "purge") {
      void post("purges", { deployment: what.deployment, tenant_id: what.organization.tenant_id,
        organization_name: what.typed, reason: what.reason }).then(() => setPurge({ deployment: "", tenant: "", typed: "", reason: "" }));
    }
  }

  function askPurge(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const organization = organizations.find((o) => o.tenant_id === purge.tenant);
    if (!organization || !purge.deployment) { setError(t("purgeChoose")); return; }
    if (purge.typed.trim().toLowerCase() !== organization.name.trim().toLowerCase()) { setError(t("nameMismatch")); return; }
    if (purge.reason.trim().length < 8) { setError(t("reasonRequired")); return; }
    setError(null);
    setConfirm({ kind: "purge", deployment: purge.deployment, organization, typed: purge.typed, reason: purge.reason.trim() });
  }

  const size = (bytes: number) => bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
  const address = (s: ServiceStatus) => s.hostname + (s.prefix ?? "");
  const fill = (text: string, values: Record<string, string>) => Object.entries(values).reduce((out, [k, v]) => out.replace(`{${k}}`, v), text);
  const question = (what: Confirm) => what.kind === "stop" ? t("confirmStop")
    : what.kind === "deploy" ? fill(t("confirmDeploy"), { tag: what.tag, deployment: what.deployment })
    : what.kind === "service" ? fill(t("confirmService"), { service: t(what.service.service), tag: what.tag, hostname: address(what.service) })
    : what.kind === "retire" ? fill(t("confirmRetire"), { service: t(what.service.service) })
    : fill(t("confirmPurge"), { organization: what.organization.name, deployment: what.deployment });

  if (status && !status.configured) return <><p className="ctl-hint">{t("serverHint")}</p><p className="ctl-notice">{t("serverOff")}</p></>;
  const instance = status?.instance;
  const up = instance?.state === "running";
  return <>
    <p className="ctl-hint">{t("serverHint")}</p>
    {error && <p className="ctl-error" role="alert">{error}</p>}
    {status?.error && <p className="ctl-notice">{t("awsUnreadable")} ({status.error})</p>}
    <Section title={t("server")} action={instance && <div className="ctl-actions">
      {instance.state === "stopped" && <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => void post("start")}>{t("startServer")}</button>}
      {up && <button className="btn btn-sm" disabled={busy} onClick={() => setConfirm({ kind: "stop" })}>{t("stopServer")}</button>}
    </div>}>
      <Table headers={[t("state"), t("instanceType"), t("launched")]}>
        {instance && <tr data-testid="server-instance">
          <td><span className={`ctl-state ${up ? "ok" : "warning"}`}>{t(STATE_WORDS[instance.state] ?? "actionUnknown")}</span></td>
          <td dir="ltr">{instance.type ?? ""}</td><td>{moment(instance.launched_at)}</td></tr>}
      </Table>
      {!instance && <p className="ctl-empty">{status ? t("awsUnreadable") : t("loading")}</p>}
    </Section>
    <Section title={t("deployments")}>
      <Table headers={[t("name"), t("lastReport"), t("release"), t("status"), ""]}>
        {(status?.deployments ?? []).map((d) => {
          const running = d.running;
          const off = busy || !up || Boolean(running);
          return <tr key={d.name} data-testid={`deployment-${d.name}`}>
            <td><strong dir="ltr">{d.name}</strong></td>
            <td>{d.report ? <>{moment(d.report.last_seen)} <small>{d.report.api_ready ? t("ready") : t("notReady")}</small></> : t("notReported")}</td>
            <td dir="ltr">{d.report?.release ?? ""}</td>
            <td>{running ? <span className="ctl-state warning" role="status">{t(ACTION_WORDS[running.action])}: {t(STATUS_WORDS[running.status] ?? "running")}</span> : t("idle")}</td>
            <td><div className="ctl-actions">
              <button className="btn btn-sm" disabled={off} onClick={() => void act(d.name, "status")}>{t("checkAction")}</button>
              <button className="btn btn-sm" disabled={off} onClick={() => void act(d.name, "restart")}>{t("restartAction")}</button>
              <button className="btn btn-sm" disabled={off} onClick={() => void act(d.name, "backup")}>{t("backupAction")}</button>
              {d.demo && <button className="btn btn-sm" disabled={off} onClick={() => void act(d.name, "demo-reset")}>{t("resetAction")}</button>}
              <button className="btn btn-sm" disabled={off} onClick={() => void act(d.name, "backups")}>{t("backupsAction")}</button>
              <button className="btn btn-sm" disabled={off} onClick={() => void act(d.name, "restore-drill")}>{t("drillAction")}</button>
              <form className="ctl-filter" onSubmit={(e) => askDeploy(e, d.name)}>
                <input aria-label={`${t("tagLabel")} ${d.name}`} placeholder="v1.2.3" dir="ltr" autoComplete="off" value={tags[d.name] ?? ""}
                  onChange={(e) => setTags({ ...tags, [d.name]: e.target.value })} disabled={off} />
                <button className="btn btn-sm btn-primary" disabled={off}>{t("deployAction")}</button>
              </form>
            </div></td>
          </tr>;
        })}
      </Table>
    </Section>
    <Section title={t("dataTitle")}>
      <p className="ctl-hint">{t("dataHint")}</p>
      <Table headers={[t("name"), t("backupCopies"), t("lastDrill"), t("lastGoodDrill")]}>
        {data.map((d) => {
          const drill = d.last_drill;
          return <tr key={d.name} data-testid={`data-${d.name}`}>
            <td><strong dir="ltr">{d.name}</strong></td>
            <td>{d.backups === null ? t("notListed") : d.backups.length === 0 ? t("noCopies")
              : <details><summary>{fill(t("copiesCount"), { n: String(d.backups.length) })}</summary>
                <ul className="ctl-list">{d.backups.map((f) => <li key={f.name} dir="ltr">{f.name} · {size(f.bytes)} · {moment(new Date(f.time * 1000).toISOString())}</li>)}</ul></details>}</td>
            <td>{drill ? <><span className={`ctl-state ${drill.ok ? "ok" : "critical"}`}>{t(drill.ok ? "drillOk" : "drillFailed")}</span>{" "}
              <small>{moment(drill.at)} · <span dir="ltr">{drill.backup}</span> · {fill(t("drillCounts"), { tables: String(drill.tables), rows: String(drill.rows), live: String(drill.live_rows), seconds: String(drill.seconds) })}</small></>
              : t("noDrill")}</td>
            <td>{d.last_ok_drill ? moment(d.last_ok_drill.at) : t("noDrill")}</td>
          </tr>;
        })}
      </Table>
      {!data.length && <p className="ctl-empty">{t("empty")}</p>}
    </Section>
    <Section title={t("purgeTitle")}>
      <p className="ctl-hint">{t("purgeHint")}</p>
      <form className="ctl-entry ctl-purge" onSubmit={askPurge}>
        <label>{t("deployment")}<select value={purge.deployment} onChange={(e) => setPurge({ ...purge, deployment: e.target.value })}>
          <option value="">{t("choose")}</option>{(status?.deployments ?? []).map((d) => <option key={d.name} value={d.name}>{d.name}</option>)}</select></label>
        <label>{t("organization")}<select value={purge.tenant} onChange={(e) => setPurge({ ...purge, tenant: e.target.value })}>
          <option value="">{t("choose")}</option>{organizations.map((o) => <option key={o.id} value={o.tenant_id}>{o.name}</option>)}</select></label>
        <label>{t("typeName")}<input value={purge.typed} onChange={(e) => setPurge({ ...purge, typed: e.target.value })} dir="auto" autoComplete="off" /></label>
        <label>{t("purgeReason")}<input value={purge.reason} onChange={(e) => setPurge({ ...purge, reason: e.target.value })} maxLength={300} dir="auto" autoComplete="off" /></label>
        <footer><button className="btn btn-primary" disabled={busy || !up}>{t("purgeAction")}</button></footer>
      </form>
      <Table headers={[t("when"), t("actor"), t("deployment"), t("organization"), t("status"), t("removed"), t("stillInBackups")]}>
        {receipts.map((r) => {
          const last = [...r.backups.map((b) => b.ages_out)].sort().pop();
          return <tr key={r.id} data-testid={`receipt-${r.tenant_id}`}>
            <td>{moment(r.requested_at)}</td><td dir="auto">{r.requested_by}</td><td dir="ltr">{r.deployment}</td>
            <td><bdi>{r.organization_name}</bdi> <small dir="ltr">{r.tenant_id}</small><br /><small>{r.reason}</small></td>
            <td><span className={`ctl-state ${r.status === "done" ? "ok" : r.status === "failed" ? "critical" : "warning"}`}>{t(r.status === "done" ? "purgeDone" : r.status === "failed" ? "purgeFailed" : "running")}</span></td>
            <td>{r.status === "done" ? <details><summary>{fill(t("purgeCounts"), { rows: String(r.rows), tables: String(Object.keys(r.tables).length), files: String(r.files.removed ?? 0), failed: String(r.files.failed ?? 0) })}</summary>
              <ul className="ctl-list">{Object.entries(r.tables).map(([name, n]) => <li key={name} dir="ltr">{name}: {n}</li>)}</ul></details> : ""}</td>
            <td>{r.status === "done" ? fill(t("purgeBackups"), { encrypted: String(r.backups.length), copies: String(r.host_backups.length),
              until: last ? moment(last + "T12:00:00Z") : t("never") }) : ""}</td>
          </tr>;
        })}
      </Table>
      {!receipts.length && <p className="ctl-empty">{t("empty")}</p>}
    </Section>
    <Section title={t("services")}>
      <Table headers={[t("name"), t("address"), t("status"), t("release"), ""]}>
        {(status?.services ?? []).map((s) => {
          const off = busy || !up || Boolean(s.running);
          const canDeploy = ["not_deployed", "retired", "failed"].includes(s.state);
          return <tr key={s.service} data-testid={`service-${s.service}`}>
            <td><strong>{t(s.service)}</strong></td>
            <td dir="ltr">{address(s)}</td>
            <td><span className={`ctl-state ${s.state === "running" ? "ok" : s.state === "failed" ? "critical" : "warning"}`} role="status">
              {t(SERVICE_WORDS[s.state])}{STEP_WORDS[s.step] && (s.state === "deploying" || s.state === "retiring") ? `: ${t(STEP_WORDS[s.step])}` : ""}</span>
              {s.error && <small dir="ltr"> {s.error}</small>}
              {s.manual && <p className="ctl-notice" data-testid={`manual-${s.service}`}>
                {fill(t(s.manual.action === "add" ? "manualAdd" : "manualRemove"), { tunnel: s.manual.tunnel, hostname: s.manual.hostname, origin: s.manual.origin })}</p>}
            </td>
            <td dir="ltr">{s.tag}</td>
            <td><div className="ctl-actions">
              {canDeploy && (s.subscribed ? <form className="ctl-filter" onSubmit={(e) => askService(e, s)}>
                <input aria-label={`${t("tagLabel")} ${t(s.service)}`} placeholder="v1.2.3" dir="ltr" autoComplete="off" value={tags[`service:${s.service}`] ?? ""}
                  onChange={(e) => setTags({ ...tags, [`service:${s.service}`]: e.target.value })} disabled={off} />
                <button className="btn btn-sm btn-primary" disabled={off}>{t("deployService")}</button>
              </form> : <small>{t("noSubscription")}</small>)}
              {(s.state === "running" || s.state === "failed") && <button className="btn btn-sm" disabled={off}
                onClick={() => setConfirm({ kind: "retire", service: s })}>{t("retireService")}</button>}
            </div></td>
          </tr>;
        })}
      </Table>
    </Section>
    <Section title={t("recentActions")}>
      <Table headers={[t("when"), t("actor"), t("name"), t("action"), t("status"), t("output")]}>
        {actions.map((a) => <tr key={a.id}>
          <td>{moment(a.requested_at)}</td><td dir="auto">{a.requested_by}</td><td dir="ltr">{a.deployment}</td>
          <td>{t(ACTION_WORDS[a.action])}{a.tag && <> <code dir="ltr">{a.tag}</code></>}</td>
          <td><span className={`ctl-state ${a.status === "success" ? "ok" : a.running ? "warning" : a.status === "failed" || a.status === "error" || a.status === "timed_out" ? "critical" : "warning"}`}>{t(STATUS_WORDS[a.status] ?? "actionUnknown")}</span></td>
          <td>{a.output ? <details><summary>{t("output")}</summary><pre dir="ltr" className="ctl-output">{a.output}</pre></details> : ""}</td>
        </tr>)}
      </Table>
      {!actions.length && <p className="ctl-empty">{t("empty")}</p>}
    </Section>
    {confirm && <Dialog title={t(confirm.kind === "stop" ? "stopServer" : confirm.kind === "deploy" ? "deployAction"
      : confirm.kind === "service" ? "deployService" : confirm.kind === "retire" ? "retireService" : "purgeAction")} close={() => setConfirm(null)}>
      <p className="ctl-notice">{question(confirm)}</p>
      <footer className="ctl-actions"><button type="button" className="btn" onClick={() => setConfirm(null)}>{t("cancel")}</button>
        <button type="button" className="btn btn-primary" onClick={confirmed}>{t("confirm")}</button></footer>
    </Dialog>}
  </>;
}
