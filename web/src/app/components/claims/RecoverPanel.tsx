import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  PACKAGE_STATUSES, actOnPattern, getAgentSummary, getPatterns, getQueue, type AgentSummary, type Pattern, type QueuePage, type QueueRow,
} from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useNameIn, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { RowDeadline } from "./Deadline";
import { PackageDrawer } from "./PackageDrawer";

const PATTERN_FLOOR = 1000; // SAR: smaller groups are not worth a dispute of their own
const PAGE_SIZE = 25;

/** The work queue of denied claims, most urgent first, and the agent's package for each. */
export function RecoverPanel({ canEdit, canApprove = canEdit, reloadKey }: { canEdit: boolean; canApprove?: boolean; reloadKey: number }) {
  const { token } = useAuth();
  const t = useT();
  const nameIn = useNameIn();
  const fmt = useFmt();
  const [queue, setQueue] = useState<QueuePage | null>(null);
  const [payers, setPayers] = useState<string[]>([]);
  const [summary, setSummary] = useState<AgentSummary | null>(null);
  const [patterns, setPatterns] = useState<Pattern[]>([]);
  const [acted, setActed] = useState<Record<string, string>>({});
  async function act(payer: string, code: string) {  // C54: the pattern's ready lines prepared at once
    if (!token) return;
    try {
      const r = await actOnPattern(token, payer, code);
      setActed((x) => ({ ...x, [`${payer}|${code}`]: t("agent.patterns.done", { claims: fmt.num(r.claims) }) }));
    } catch (e) {
      setActed((x) => ({ ...x, [`${payer}|${code}`]: errorMessage(e, t) }));
    }
  }
  const [error, setError] = useState<unknown>(null);
  const [status, setStatus] = useState("");
  const [payer, setPayer] = useState("");
  const [open, setOpen] = useState<QueueRow | null>(null); // kept when a change moves the claim to another page
  const [page, setPage] = useState(1);

  const load = useCallback(() => {
    if (!token) return;
    getQueue(token, { payer: payer || undefined, status: status || undefined, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE })
      .then((r) => {
        setQueue(r);
        setOpen((o) => (o ? r.claims.find((x) => x.claim_ref === o.claim_ref) ?? o : o));
        if (!payer) setPayers(r.payers); // the full list, kept while one payer is picked
        setError(null);
      })
      .catch((e) => setError(e));
    getAgentSummary(token).then(setSummary).catch(() => setSummary(null));
    getPatterns(token, PATTERN_FLOOR).then((r) => setPatterns(r.patterns.slice(0, 8))).catch(() => setPatterns([]));
  }, [token, payer, status, page]);
  useEffect(load, [load, reloadKey]);

  const rows = queue?.claims ?? [];
  const pages = Math.max(1, Math.ceil((queue?.total ?? 0) / PAGE_SIZE));
  const current = Math.min(page, pages);
  const filtered = Boolean(payer || status);

  if (queue === null && error == null) return <Spinner label={t("common.loading")} />;
  return (
    <section aria-labelledby="recover-h">
      <h2 id="recover-h" className="sr-only">{t("claims.tab.recover")}</h2>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {queue && queue.total === 0 && !filtered && (
        <section className="empty-plain" data-testid="agent-empty" aria-labelledby="agent-empty-h">
          <h3 id="agent-empty-h">{t("agent.empty.title")}</h3>
          <p>{t("agent.empty.body")}</p>
          <Link to="/recovery" className="btn">{t("agent.empty.go")}</Link>
        </section>
      )}
      {queue && (queue.total > 0 || filtered) && (
        <>
          <ul className="kpis" data-testid="agent-kpis">
            <li className="kpi kpi-accent"><span className="kpi-label">{t("agent.kpi.queue")}</span><span className="kpi-value"><Ltr>{fmt.num(queue.total)}</Ltr></span>
              {summary?.packages.draft ? <span className="kpi-sub">{t("agent.kpi.toReview", { n: fmt.num(summary.packages.draft) })}</span> : null}</li>
            <li className="kpi kpi-red"><span className="kpi-label">{t("agent.kpi.stake")}</span><span className="kpi-value"><Ltr>{fmt.amount(queue.at_stake)}</Ltr> <small>{t("kpi.sar")}</small></span></li>
            {summary && <li className="kpi kpi-yellow"><span className="kpi-label">{t("agent.kpi.expected")}</span><span className="kpi-value"><Ltr>{fmt.amount(summary.expected_recovery)}</Ltr> <small>{t("kpi.sar")}</small></span></li>}
            {summary && <li className="kpi kpi-green"><span className="kpi-label">{t("agent.kpi.recovered")}</span><span className="kpi-value"><Ltr>{fmt.amount(summary.recovered)}</Ltr> <small>{t("kpi.sar")}</small></span></li>}
          </ul>

          {patterns.length > 0 && (
            <Disclosure title={t("agent.patterns.title")} icon="payer" testId="agent-patterns">
              <p className="muted small">{t("agent.patterns.lede")}</p>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>{t("agent.col.payer")}</th><th>{t("agent.patterns.reason")}</th><th className="num">{t("agent.col.stake")}</th>{canEdit && <th>{t("tri.col.action")}</th>}</tr></thead>
                  <tbody>
                    {patterns.map((p) => (
                      <tr key={`${p.payer}|${p.reason_code}`}><td dir="auto">{nameIn(p.payer, p.payer_ar)}</td><td><Ltr>{p.reason_code}</Ltr></td><td className="num"><Ltr>{fmt.amount(p.at_stake)}</Ltr></td>
                        {canEdit && <td>{acted[`${p.payer}|${p.reason_code}`] ?? (
                          <button type="button" className="btn btn-sm" onClick={() => void act(p.payer, p.reason_code)}>{t("agent.patterns.act")}</button>)}</td>}</tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Disclosure>
          )}

          <div className="filter-row" data-testid="agent-filters">
            <label className="field">
              <span>{t("agent.filter.status")}</span>
              <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
                <option value="">{t("agent.filter.all")}</option>
                <option value="new">{t("agent.status.new")}</option>
                {PACKAGE_STATUSES.map((s) => <option key={s} value={s}>{enumLabel(t, "pkgStatus", s)}</option>)}
              </select>
            </label>
            <label className="field">
              <span>{t("agent.filter.payer")}</span>
              <select value={payer} onChange={(e) => { setPayer(e.target.value); setPage(1); }}>
                <option value="">{t("agent.filter.all")}</option>
                {payers.map((p) => <option key={p} value={p} dir="auto">{p}</option>)}
              </select>
            </label>
          </div>
          <p className="muted small" data-testid="agent-count">{t("agent.count", { n: fmt.num(queue.total) })}</p>
          {rows.length === 0 ? <p className="unavailable">{t("agent.none")}</p> : (
            <div className="table-wrap">
              <table data-testid="agent-table">
                <thead>
                  <tr>
                    <th>{t("agent.col.claim")}</th><th>{t("agent.col.payer")}</th><th className="num">{t("agent.col.items")}</th>
                    <th className="num">{t("agent.col.stake")}</th><th className="num">{t("agent.col.expected")}</th><th>{t("agent.col.deadline")}</th>
                    <th>{t("agent.col.package")}</th><th><span className="sr-only">{t("agent.open")}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.claim_ref} data-claim={r.claim_ref} data-testid="agent-row">
                      <td><Ltr>{r.claim_ref}</Ltr></td>
                      <td dir="auto">{nameIn(r.payer, r.payer_ar)}</td>
                      <td className="num"><Ltr>{fmt.num(r.denied_items)}</Ltr></td>
                      <td className="num"><Ltr>{fmt.amount(r.at_stake)}</Ltr></td>
                      <td className="num">{r.package ? <Ltr>{fmt.amount(r.package.priority)}</Ltr> : "-"}</td>
                      <td><RowDeadline row={r} /></td>
                      <td>{r.package ? <span className={`status-chip pkg-${r.package.status}`}>{enumLabel(t, "pkgStatus", r.package.status)}</span>
                        : <span className="status-chip">{t("agent.status.new")}</span>}</td>
                      <td><button type="button" className="btn" onClick={() => setOpen(r)} aria-label={t("agent.openClaim", { claim: r.claim_ref })}>{t("agent.open")}</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {pages > 1 && (
            <nav className="pager" aria-label={t("rec.pager")}>
              <button type="button" className="btn" disabled={current <= 1} onClick={() => setPage(current - 1)}>{t("rec.prev")}</button>
              <span className="muted"><Ltr>{current} / {pages}</Ltr></span>
              <button type="button" className="btn" disabled={current >= pages} onClick={() => setPage(current + 1)}>{t("rec.next")}</button>
            </nav>
          )}
        </>
      )}
      {open && <PackageDrawer row={open} canEdit={canEdit} canApprove={canApprove} onChanged={load} onClose={() => setOpen(null)} />}
    </section>
  );
}
