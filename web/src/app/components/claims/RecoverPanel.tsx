import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { FOLLOWUP_STAGES, getFollowup, type FollowupPage, type FollowupRow, type FollowupStage } from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { useNameIn, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { useAuth } from "../../auth";
import { ClaimsFileDrop } from "./ClaimsFileDrop";
import { PackageDrawer } from "./PackageDrawer";
import { RowDeadline } from "./Deadline";

const PAGE_SIZE = 25;

export function RecoverPanel({ canEdit, canApprove = canEdit, reloadKey }: { canEdit: boolean; canApprove?: boolean; reloadKey: number }) {
  const { token } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const nameIn = useNameIn();
  const [data, setData] = useState<FollowupPage | null>(null);
  const [stage, setStage] = useState<FollowupStage | "">("");
  const [payer, setPayer] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<FollowupRow | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [upload, setUpload] = useState(false);
  const load = useCallback(() => {
    if (!token) return;
    let live = true;
    getFollowup(token, { stage: stage || undefined, payer: payer || undefined, offset: (page - 1) * PAGE_SIZE, limit: PAGE_SIZE })
      .then((r) => { if (live) { setData(r); setError(null); setOpen((x) => x ? r.claims.find((y) => y.claim_ref === x.claim_ref) ?? x : null); } })
      .catch((e) => { if (live) setError(e); });
    return () => { live = false; };
  }, [token, stage, payer, page]);
  useEffect(load, [load, reloadKey]);
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));
  return <section className="followup" aria-labelledby="followup-h">
    <header className="worklist-head">
      <div><h2 id="followup-h" className="view-title">{t("svc.recovery.view.queue")}</h2><p className="lede">{t("followup.lede")}</p></div>
      {canEdit && <button className="btn" type="button" onClick={() => setUpload((x) => !x)} aria-expanded={upload}>{t("followup.upload")}</button>}
    </header>
    <ErrorBanner message={error ? errorMessage(error, t) : null} />
    {upload && <section className="panel"><ClaimsFileDrop table="responses" compact onLoaded={() => { setUpload(false); load(); }} /></section>}
    {!data && !error && <Spinner label={t("common.loading")} />}
    {data && <>
      <p className="followup-summary" data-testid="followup-summary">{t("followup.summary", { approve: data.stages.to_approve, send: data.stages.to_send, wait: data.stages.waiting, late: data.overdue, answered: data.stages.answered })}</p>
      <div className="tri-toolbar">
        <div className="wl-tabs" role="group" aria-label={t("agent.filter.status")}>
          {(["", ...FOLLOWUP_STAGES] as const).map((s) => <button type="button" className={`wl-tab${stage === s ? " is-active" : ""}`} aria-pressed={stage === s} key={s} onClick={() => { setStage(s); setPage(1); }}>
            {s ? t(`followup.stage.${s}`) : t("agent.filter.allClaims")}{s && <span className="wl-count">{fmt.num(data.stages[s])}</span>}
          </button>)}
        </div>
        <label className="field"><span className="sr-only">{t("agent.filter.payer")}</span><select value={payer} onChange={(e) => { setPayer(e.target.value); setPage(1); }} aria-label={t("agent.filter.payer")}><option value="">{t("tri.filter.allPayers")}</option>{data.payers.map((p) => <option key={p}>{p}</option>)}</select></label>
      </div>
      {!data.total ? <div className="empty-plain"><p>{t("followup.empty")}</p><Link to="/recovery">{t("svc.recovery.view.triage")}</Link></div> : <div className="table-wrap"><table className="wl-table pkg-table" data-testid="followup-table">
        <thead><tr><th>{t("agent.col.claim")}</th><th>{t("agent.col.payer")}</th><th>{t("followup.stage")}</th><th>{t("followup.waits")}</th><th>{t("tri.col.deadline")}</th><th>{t("tri.col.action")}</th></tr></thead>
        <tbody>{data.claims.map((r) => <tr key={r.claim_ref} data-testid="agent-row" data-claim={r.claim_ref}>
          <td><button type="button" className="link-btn" aria-label={t("agent.openClaim", { claim: r.claim_ref })} onClick={() => setOpen(r)}><Ltr>{r.claim_ref}</Ltr></button><small className="cell-sub">{t("pkg.round", { round: r.package.round })} · {fmt.amount(r.at_stake)} {t("kpi.sar")}</small></td>
          <td dir="auto">{nameIn(r.payer, r.payer_ar)}</td>
          <td><span className={`status-chip followup-${r.stage}`}>{t(`followup.stage.${r.stage}`)}</span>{r.answered_items.length > 0 && r.pending_items.length > 0 && <small className="cell-sub">{t("followup.partial", { n: r.pending_items.length })}</small>}</td>
          <td>{t(`followup.next.${r.next_action}`)}</td>
          <td>{r.stage === "answered" || r.stage === "closed" ? <span className="muted">{t("followup.responseRecorded")}</span> : <RowDeadline row={r} />}</td>
          <td><button type="button" className="btn btn-sm" onClick={() => setOpen(r)}>{t("agent.open")}</button></td>
        </tr>)}</tbody>
      </table></div>}
      <p className="muted small">{t("followup.moneyNote")}</p>
      {pages > 1 && <nav className="pager" aria-label={t("rec.pager")}><button type="button" className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t("rec.prev")}</button><span>{page} / {pages}</span><button type="button" className="btn" disabled={page >= pages} onClick={() => setPage(page + 1)}>{t("rec.next")}</button></nav>}
    </>}
    {open && <PackageDrawer row={open} canEdit={canEdit} canApprove={canApprove} fourEyes={data?.four_eyes} onChanged={load} onClose={() => setOpen(null)} timeline={open.timeline} />}
  </section>;
}
