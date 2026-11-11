import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../app/auth";
import { ApiError, json } from "../shared/api/client";
import { useT } from "../shared/i18n";
import { Dialog, Section, Table } from "./Entitlements";
import type { ServerAction, ServerActionName, ServerStatus } from "./types";
import { useControlText, type Word } from "./words";

/* The main server from Control (src/rcm/control/server.py): its state with Start and Stop, five allow-listed actions per
   deployment through AWS Systems Manager, live progress, and the last 20 actions. Stop and Deploy ask first; the
   owner's sign-in is the only other check (decision 2026-11-11). Every action is in Control's activity log. */

const TAG = /^v[0-9]+\.[0-9]+\.[0-9]+$/;
const POLL_MS = 3000;
const ACTION_WORDS: Record<ServerActionName, Word> = {
  status: "checkAction", restart: "restartAction", backup: "backupAction", "demo-reset": "resetAction", deploy: "deployAction",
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
};

type Confirm = { kind: "stop" } | { kind: "deploy"; deployment: string; tag: string };

export default function ServerPage() {
  const t = useControlText();
  const lang = useT().lang;
  const { token } = useAuth();
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const [actions, setActions] = useState<ServerAction[]>([]);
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
      const [s, a] = await Promise.all([
        json<ServerStatus>("/v1/control/server/status", undefined, token),
        json<{ actions?: ServerAction[] }>("/v1/control/server/actions", undefined, token),
      ]);
      setStatus(s);
      setActions(a.actions ?? []);
    } catch {
      setError(t("loadError"));
    }
  }, [token]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { void load(); }, [load]);
  // live progress: ask again every few seconds while an action runs or the server is changing state
  const moving = actions.some((a) => a.running) || ["pending", "stopping", "shutting-down"].includes(status?.instance?.state ?? "");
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

  function confirmed() {
    const what = confirm;
    setConfirm(null);
    if (what?.kind === "stop") void post("stop");
    else if (what?.kind === "deploy") void act(what.deployment, "deploy", what.tag);
  }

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
    {confirm && <Dialog title={t(confirm.kind === "stop" ? "stopServer" : "deployAction")} close={() => setConfirm(null)}>
      <p className="ctl-notice">{confirm.kind === "stop" ? t("confirmStop")
        : t("confirmDeploy").replace("{tag}", confirm.tag).replace("{deployment}", confirm.deployment)}</p>
      <footer className="ctl-actions"><button type="button" className="btn" onClick={() => setConfirm(null)}>{t("cancel")}</button>
        <button type="button" className="btn btn-primary" onClick={confirmed}>{t("confirm")}</button></footer>
    </Dialog>}
  </>;
}
