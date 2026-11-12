import { useCallback, useEffect, useState, type FormEvent } from "react";
import { createDemoInvite, downloadDemoDictations, downloadTrialFile, errorMessage, listDemoInvites, listTrialFiles, revokeDemoInvite, saveBlob, type DemoInvite, type TrialFile } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";

const STATE_CHIP: Record<DemoInvite["state"], string> = { active: "pkg-sent", expired: "", revoked: "pkg-rejected" };

/** The key just made: shown once, with a copy button, then gone. */
function NewKey({ made }: { made: { key: string; name: string } }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  return (
    <div className="evidence demo-new-key" role="status" data-testid="demo-new-key">
      <div>
        <strong>{t("demos.once", { name: made.name })}</strong>
        <div><Ltr><code>{made.key}</code></Ltr></div>
      </div>
      <button type="button" className="btn" onClick={() => void navigator.clipboard?.writeText(made.key).then(() => setCopied(true))}>
        <Icon name={copied ? "check" : "key"} size={16} />{t(copied ? "demos.copied" : "demos.copy")}
      </button>
    </div>
  );
}

const isoDay = (d: Date) => d.toISOString().slice(0, 10);

/** The files a key's own trial space uploaded: one download each, or all of them as a zip. */
function TrialFiles({ invite, token, onError }: { invite: DemoInvite; token: string; onError: (e: unknown) => void }) {
  const t = useT();
  const fmt = useFmt();
  const [files, setFiles] = useState<TrialFile[] | null>(null);
  useEffect(() => {
    let live = true;
    listTrialFiles(token, invite.id).then((r) => { if (live) setFiles(r.files); }).catch(onError);
    return () => { live = false; };
  }, [token, invite.id, onError]);
  const save = (id: number | "all") => downloadTrialFile(token, invite.id, id).then((r) => saveBlob(r.blob, r.filename)).catch(onError);
  return (
    <div className="trial-files" data-testid="trial-files">
      <strong>{t("demos.files.title", { name: invite.name })}</strong>
      {files === null ? <Spinner label={t("common.loading")} /> : files.length === 0 ? <p className="muted">{t("demos.files.none")}</p> : (
        <>
          <ul>
            {files.map((f) => (
              <li key={f.id}>
                <span dir="auto">{f.filename}</span> <small className="muted">{f.service} · {Math.max(1, Math.round(f.size / 1024))} KB · {fmt.dateTime(f.created_at)}</small>{" "}
                <button type="button" className="btn btn-sm btn-quiet" onClick={() => void save(f.id)}>{t("demos.files.download")}</button>
              </li>
            ))}
          </ul>
          <button type="button" className="btn btn-sm" onClick={() => void save("all")}>{t("demos.files.all")}</button>
        </>
      )}
    </div>
  );
}

/** The dictations prospects made in the demo, as a CSV file the owner follows a trial with (one key or all). */
function ExportDictations({ invites, token, onError }: { invites: DemoInvite[]; token: string; onError: (e: unknown) => void }) {
  const t = useT();
  const [start, setStart] = useState(() => isoDay(new Date(Date.now() - 7 * 86400000)));
  const [end, setEnd] = useState(() => isoDay(new Date()));
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  async function download(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    onError(null);
    try {
      const { blob, filename } = await downloadDemoDictations(token, start, end, key || undefined);
      saveBlob(blob, filename);
    } catch (err) {
      onError(err);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card" aria-labelledby="demo-export-h" data-testid="demo-export">
      <h2 id="demo-export-h" className="card-title">{t("demos.export.title")}</h2>
      <p className="muted">{t("demos.export.lede")}</p>
      <form className="auth-form" style={{ marginTop: "var(--s-3)" }} onSubmit={(e) => void download(e)}>
        <div className="field">
          <label htmlFor="dx-from">{t("demos.export.from")}</label>
          <input id="dx-from" type="date" dir="ltr" value={start} max={end} onChange={(e) => setStart(e.target.value)} required />
        </div>
        <div className="field">
          <label htmlFor="dx-to">{t("demos.export.to")}</label>
          <input id="dx-to" type="date" dir="ltr" value={end} min={start} onChange={(e) => setEnd(e.target.value)} required />
        </div>
        <div className="field">
          <label htmlFor="dx-key">{t("demos.export.key")}</label>
          <select id="dx-key" value={key} onChange={(e) => setKey(e.target.value)}>
            <option value="">{t("demos.export.allKeys")}</option>
            {invites.map((d) => <option key={d.id} value={d.prefix}>{[d.name, d.organization].filter(Boolean).join(" · ")}</option>)}
          </select>
        </div>
        <button type="submit" className="btn" disabled={busy || !start || !end}>{t("demos.export.download")}</button>
      </form>
    </section>
  );
}

/**
 * Demo keys for the people who had the diagnosis session: one per person, valid for some days, opening the synthetic demo tenant.
 * Nobody gets into the demo without one; the booking page is where the meetings come from.
 */
export function AdminDemosPage() {
  const t = useT();
  const fmt = useFmt();
  const { token } = useAuth();
  const [invites, setInvites] = useState<DemoInvite[] | null>(null);
  const [tenant, setTenant] = useState<string | null>(null);
  // the demo takes its keys from Teriaq Control: they are issued and revoked there, not here
  const [managed, setManaged] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [name, setName] = useState("");
  const [org, setOrg] = useState("");
  const [email, setEmail] = useState("");
  const [days, setDays] = useState(7);
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState<{ key: string; name: string } | null>(null);
  const [openFiles, setOpenFiles] = useState<number | null>(null);

  const load = useCallback(() => {
    if (token) listDemoInvites(token).then((r) => { setInvites(r.invites); setTenant(r.demo_tenant); setManaged(r.managed_by_control === true); }).catch(setError);
  }, [token]);
  useEffect(load, [load]);

  async function create(e: FormEvent) {
    e.preventDefault();
    if (!token || !name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const r = await createDemoInvite(token, { name: name.trim(), organization: org.trim(), email: email.trim(), days });
      setMade({ key: r.key, name: r.name });
      setName("");
      setOrg("");
      setEmail("");
      load();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="demos-h">
      <header className="admin-home-head">
        <h1 id="demos-h">{t("demos.title")}</h1>
        <p className="lede">{tenant ? t("demos.lede", { tenant }) : t("demos.noTenant")}</p>
      </header>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {made && <NewKey made={made} />}
      {managed && <p className="note-box" role="note" data-testid="demo-managed">{t("demos.managed")}</p>}
      <div className="demos-layout">
        {!managed && <section className="card" aria-labelledby="demo-add-h">
          <h2 id="demo-add-h" className="card-title" style={{ display: "flex", alignItems: "center", gap: "var(--s-2)" }}>
            <Icon name="key" />{t("demos.add")}
          </h2>
          <form className="auth-form" style={{ marginTop: "var(--s-4)" }} onSubmit={(e) => void create(e)}>
            <div className="field">
              <label htmlFor="d-name">{t("demos.name")}</label>
              <input id="d-name" dir="auto" value={name} onChange={(e) => setName(e.target.value)} required maxLength={100} />
            </div>
            <div className="field">
              <label htmlFor="d-org">{t("demos.org")}</label>
              <input id="d-org" dir="auto" value={org} onChange={(e) => setOrg(e.target.value)} maxLength={150} />
            </div>
            <div className="field">
              <label htmlFor="d-email">{t("demos.email")}</label>
              <input id="d-email" dir="ltr" type="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={200} />
            </div>
            <div className="field">
              <label htmlFor="d-days">{t("demos.days")}</label>
              <input id="d-days" type="number" min={1} max={60} value={days} onChange={(e) => setDays(Math.max(1, Math.min(60, Number(e.target.value) || 1)))} />
            </div>
            <button type="submit" className="btn btn-gold" disabled={busy || !name.trim() || !tenant}>{t("demos.create")}</button>
          </form>
        </section>}
        <section className="card" aria-labelledby="demo-list-h" style={{ minWidth: 0 }}>
          <h2 id="demo-list-h" className="card-title">{t("demos.list")}</h2>
          {invites === null ? <Spinner label={t("common.loading")} /> : invites.length === 0 ? <p className="muted">{t("demos.none")}</p> : (
            <div className="table-wrap" data-testid="demo-invites">
              <table>
                <thead>
                  <tr>
                    <th>{t("demos.col.person")}</th><th>{t("demos.col.expires")}</th><th>{t("demos.col.used")}</th>
                    <th>{t("demos.col.state")}</th><th><span className="sr-only">{t("demos.revoke")}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {invites.map((d) => (
                    <tr key={d.id} className={d.state === "active" ? undefined : "is-off"}>
                      <td>
                        <span dir="auto">{d.name}</span>
                        {(d.organization || d.email) && <small className="muted" style={{ display: "block" }} dir="auto">{[d.organization, d.email].filter(Boolean).join(" · ")}</small>}
                        <small className="muted" style={{ display: "block" }}><Ltr><code>{d.prefix}…</code></Ltr></small>
                      </td>
                      <td>{fmt.dateTime(d.expires_at)}</td>
                      <td>{d.last_used_at ? <>{fmt.dateTime(d.last_used_at)}<small className="muted" style={{ display: "block" }}>{t("demos.uses", { n: d.uses })}</small></> : <span className="muted">{t("demos.never")}</span>}</td>
                      <td><span className={`status-chip ${STATE_CHIP[d.state]}`}>{t(`demos.state.${d.state}`)}</span></td>
                      <td>
                        <button type="button" className="btn btn-sm btn-quiet" aria-expanded={openFiles === d.id}
                          onClick={() => setOpenFiles(openFiles === d.id ? null : d.id)}>{t("demos.files.show")}</button>
                        {d.state === "active" && !managed && (
                          <button type="button" className="btn btn-sm btn-quiet" onClick={() => token && revokeDemoInvite(token, d.id).then(load).catch(setError)}>{t("demos.revoke")}</button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
        {token && invites && openFiles !== null && (() => {
          const invite = invites.find((d) => d.id === openFiles);
          return invite ? <section className="card"><TrialFiles invite={invite} token={token} onError={setError} /></section> : null;
        })()}
        {token && invites && invites.length > 0 && <ExportDictations invites={invites} token={token} onError={setError} />}
      </div>
    </section>
  );
}
