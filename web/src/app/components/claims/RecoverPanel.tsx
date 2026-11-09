import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { FOLLOWUP_STAGES, getFollowup, type FollowupPage, type FollowupRow, type FollowupStage } from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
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
  const [loading, setLoading] = useState(false);
  const requestId = useRef(0);
  const load = useCallback(() => {
    if (!token) return;
    const id = ++requestId.current;
    setLoading(true);
    getFollowup(token, { stage: stage || undefined, payer: payer || undefined, offset: (page - 1) * PAGE_SIZE, limit: PAGE_SIZE })
      .then((r) => {
        if (id !== requestId.current) return;
        setData(r);
        setError(null);
        setOpen((x) => x ? r.claims.find((y) => y.claim_ref === x.claim_ref) ?? x : null);
      })
      .catch((e) => { if (id === requestId.current) setError(e); })
      .finally(() => { if (id === requestId.current) setLoading(false); });
  }, [token, stage, payer, page]);
  useEffect(() => { load(); return () => { requestId.current += 1; }; }, [load, reloadKey]);
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));
  const filtered = Boolean(stage || payer);
  return <section className="followup recovery-workspace" aria-labelledby="followup-h">
    <header className="recovery-intro">
      <div><p className="workspace-eyebrow">{t("ux.followup.eyebrow")}</p><h2 id="followup-h" className="view-title">{t("svc.recovery.view.queue")}</h2><p className="lede">{t("followup.lede")}</p></div>
      <Link className="workspace-next" to="/recovery">{t("ux.followup.back")}</Link>
    </header>
    <ErrorBanner message={error ? errorMessage(error, t) : null} />
    {data && <>
      <p className="followup-summary" data-testid="followup-summary">{t("followup.summary", { approve: data.stages.to_approve, send: data.stages.to_send, wait: data.stages.waiting, late: data.overdue, answered: data.stages.answered })}</p>
      <div className="followup-stages" role="group" aria-label={t("agent.filter.status")}>
        {(["", ...FOLLOWUP_STAGES] as const).map((s, index) => <button type="button" className={`followup-stage${stage === s ? " is-active" : ""}`} aria-pressed={stage === s} key={s} onClick={() => { setStage(s); setPage(1); }}>
          {s && index < 5 && <span className="stage-index" aria-hidden="true">{fmt.num(index)}</span>}
          <span>{s ? t(`followup.stage.${s}`) : t("agent.filter.allClaims")}</span>
          {s && <span className="wl-count">{fmt.num(data.stages[s])}</span>}
        </button>)}
      </div>
      <div className="followup-tools">
        <label className="field"><span>{t("agent.filter.payer")}</span><select value={payer} onChange={(e) => { setPayer(e.target.value); setPage(1); }}><option value="">{t("tri.filter.allPayers")}</option>{data.payers.map((p) => <option key={p}>{p}</option>)}</select></label>
        {filtered && <button type="button" className="link-btn" onClick={() => { setStage(""); setPayer(""); setPage(1); }}>{t("ux.filters.reset")}</button>}
        {canEdit && <button className="btn followup-import" type="button" onClick={() => setUpload((x) => !x)} aria-expanded={upload} aria-controls="followup-import"><Icon name="upload" size={16} />{t("followup.upload")}</button>}
      </div>
    </>}
    {upload && <section id="followup-import" className="panel"><ClaimsFileDrop table="responses" compact onLoaded={() => { setUpload(false); load(); }} /></section>}
    {loading && <div className="workspace-loading"><Spinner label={t("common.loading")} /></div>}
    {error != null && !loading && <button type="button" className="btn" onClick={load}>{t("lines.retry")}</button>}
    {data && !loading && error == null && <>
      {!data.total ? <div className="workspace-empty" role="status"><Icon name="review" size={28} /><h3>{t(filtered ? "ux.followup.filtered" : "ux.followup.empty")}</h3><p>{t(filtered ? "ux.empty.filtered" : "ux.followup.emptyHint")}</p>{filtered ? <button type="button" className="btn" onClick={() => { setStage(""); setPayer(""); setPage(1); }}>{t("ux.filters.reset")}</button> : <Link className="btn btn-primary" to="/recovery">{t("ux.followup.back")}</Link>}</div> : <div className="table-wrap recovery-table-wrap"><table className="wl-table pkg-table followup-table" data-testid="followup-table">
        <thead><tr><th>{t("agent.col.claim")}</th><th>{t("agent.col.payer")}</th><th>{t("followup.stage")}</th><th>{t("followup.waits")}</th><th>{t("tri.col.deadline")}</th><th><span className="sr-only">{t("tri.col.action")}</span></th></tr></thead>
        <tbody>{data.claims.map((r) => <tr key={r.claim_ref} data-testid="agent-row" data-claim={r.claim_ref}>
          <td data-label={t("agent.col.claim")}><button type="button" className="link-btn" aria-label={t("agent.openClaim", { claim: r.claim_ref })} onClick={() => setOpen(r)}><Ltr>{r.claim_ref}</Ltr></button><small className="cell-sub">{t("pkg.round", { round: r.package.round })} · {fmt.amount(r.at_stake)} {t("kpi.sar")}</small></td>
          <td data-label={t("agent.col.payer")}><bdi>{nameIn(r.payer, r.payer_ar)}</bdi></td>
          <td data-label={t("followup.stage")}><span className={`status-chip followup-${r.stage}`}>{t(`followup.stage.${r.stage}`)}</span>{r.answered_items.length > 0 && r.pending_items.length > 0 && <small className="cell-sub followup-partial">{t("followup.partial", { n: r.pending_items.length })}</small>}</td>
          <td data-label={t("followup.waits")}>{t(`followup.next.${r.next_action}`)}</td>
          <td data-label={t("tri.col.deadline")}>{r.stage === "answered" ? <span className="muted">{t("followup.responseRecorded")}</span> : r.stage === "closed" ? <span className="muted">{t("ux.followup.closed")}</span> : <RowDeadline row={r} />}</td>
          <td className="followup-action"><button type="button" className="btn btn-sm" onClick={() => setOpen(r)}>{t(canEdit || canApprove ? `ux.followup.action.${r.next_action}` : "agent.open")}</button></td>
        </tr>)}</tbody>
      </table></div>}
      <p className="followup-money-note"><Icon name="info" size={16} />{t("followup.moneyNote")}</p>
      {pages > 1 && <nav className="pager" aria-label={t("rec.pager")}><button type="button" className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t("rec.prev")}</button><span>{page} / {pages}</span><button type="button" className="btn" disabled={page >= pages} onClick={() => setPage(page + 1)}>{t("rec.next")}</button></nav>}
    </>}
    {open && <PackageDrawer row={open} canEdit={canEdit} canApprove={canApprove} fourEyes={data?.four_eyes} onChanged={load} onClose={() => setOpen(null)} timeline={open.timeline} />}
  </section>;
}
