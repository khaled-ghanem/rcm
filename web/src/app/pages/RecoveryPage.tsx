import { useCallback, useEffect, useState } from "react";
import { canChange } from "../../shared/roles";
import { errorMessage } from "../../shared/api/client";
import {
  getRecoveryCases, getRecoverySummary, type CaseStatus, type RecoveryCase, type RecoveryCases, type RecoveryQuery, type RecoverySummary,
} from "../../shared/api/outcomes";
import { useAuth } from "../auth";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { AnswersUpload } from "../components/outcomes/AnswersUpload";
import { CaseDrawer } from "../components/outcomes/CaseDrawer";
import { enumLabel, useLang, useT } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";

const PAGE_SIZE = 25;
const STATUS_FILTERS: (CaseStatus | "active" | "all")[] = ["active", "open", "in_progress", "appealed", "recovered", "lost", "closed", "all"];

function Summary({ s }: { s: Extract<RecoverySummary, { empty: false }> }) {
  const t = useT();
  const fmt = useFmt();
  const working = s.cases - s.counts.recovered - s.counts.lost - s.counts.closed;
  return (
    <ul className="kpis" data-testid="rec-kpis">
      <li className="kpi kpi-accent"><span className="kpi-label">{t("rec.kpi.working")}</span><span className="kpi-value"><Ltr>{fmt.num(working)}</Ltr></span><span className="kpi-sub">{t("rec.kpi.workingSub", { total: fmt.num(s.cases) })}</span></li>
      <li className="kpi kpi-red"><span className="kpi-label">{t("rec.kpi.stake")}</span><span className="kpi-value"><Ltr>{fmt.amount(s.amount_working)}</Ltr> <small>{t("kpi.sar")}</small></span></li>
      <li className="kpi kpi-green"><span className="kpi-label">{t("rec.kpi.recovered")}</span><span className="kpi-value"><Ltr>{fmt.amount(s.recovered_amount)}</Ltr> <small>{t("kpi.sar")}</small></span>
        {s.recovery_rate != null && <span className="kpi-sub">{t("rec.kpi.rate", { rate: fmt.pct(s.recovery_rate) })}</span>}</li>
      {s.oldest_days != null && (
        <li className="kpi kpi-yellow"><span className="kpi-label">{t("rec.kpi.oldest")}</span><span className="kpi-value"><Ltr>{fmt.num(s.oldest_days)}</Ltr> <small>{t("rec.days")}</small></span></li>
      )}
    </ul>
  );
}

/** Cases from the payers' answer files. `embedded`: a view of the Denial Recovery service (the service header names it). */
export function RecoveryPage({ embedded = false }: { embedded?: boolean }) {
  const { token, me } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const fmt = useFmt();
  const [cases, setCases] = useState<RecoveryCases | null>(null);
  const [summary, setSummary] = useState<RecoverySummary | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [query, setQuery] = useState<RecoveryQuery>({ status: "active", sort: "amount", order: "desc", page: 1 });
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!token) return;
    getRecoveryCases(token, lang, { ...query, q: search.trim() || undefined })
      .then((c) => { setCases(c); setError(null); })
      .catch((e) => setError(e));
    getRecoverySummary(token).then(setSummary).catch(() => setSummary(null));
  }, [token, lang, query, search]);
  useEffect(load, [load]);

  const set = (patch: Partial<RecoveryQuery>) => setQuery((q) => ({ ...q, page: 1, ...patch }));
  const ready = cases && !cases.empty ? cases : null;
  const rows: RecoveryCase[] = ready?.cases ?? [];
  const selected = rows.find((r) => r.case_id === open) ?? null;
  const pages = ready ? Math.max(1, Math.ceil(ready.total / PAGE_SIZE)) : 1;
  const canEdit = canChange(me, "recovery");

  return (
    <section aria-labelledby="rec-h" className="page-wide">
      {embedded ? <h2 id="rec-h" className="sr-only">{t("svc.recovery.view.cases")}</h2> : <h1 id="rec-h">{t("rec.title")}</h1>}
      <p className="lede">{t(embedded ? "rec.casesLede" : "rec.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {cases === null && error == null && <Spinner label={t("common.loading")} />}
      {cases?.empty && (
        <section className="panel" data-testid="rec-empty">
          <h2>{t("rec.empty.title")}</h2>
          <p>{t("rec.empty.body")}</p>
          <AnswersUpload onLoaded={load} />
        </section>
      )}
      {ready && (
        <>
          {summary && !summary.empty && <Summary s={summary} />}
          <div className="filter-row" data-testid="rec-filters">
            <label className="field">
              <span>{t("rec.filter.status")}</span>
              <select value={query.status} onChange={(e) => set({ status: e.target.value as RecoveryQuery["status"] })}>
                {STATUS_FILTERS.map((s) => <option key={s} value={s}>{s === "active" || s === "all" ? t(`rec.status.${s}`) : enumLabel(t, "case", s)}</option>)}
              </select>
            </label>
            <label className="field">
              <span>{t("intel.filter.payer")}</span>
              <select value={query.payer ?? ""} onChange={(e) => set({ payer: e.target.value })}>
                <option value="">{t("intel.filter.all")}</option>
                {ready.payers.map((p) => <option key={p.value} value={p.value} dir="auto">{p.label}</option>)}
              </select>
            </label>
            <label className="field">
              <span>{t("rec.filter.reason")}</span>
              <select value={query.reason_group ?? ""} onChange={(e) => set({ reason_group: e.target.value })}>
                <option value="">{t("intel.filter.all")}</option>
                {ready.reason_groups.map((g) => <option key={g.value} value={g.value}>{g.label}</option>)}
              </select>
            </label>
            <label className="field">
              <span>{t("rec.filter.sort")}</span>
              <select value={query.sort} onChange={(e) => set({ sort: e.target.value as RecoveryQuery["sort"], order: e.target.value === "payer" ? "asc" : "desc" })}>
                <option value="amount">{t("rec.sort.amount")}</option>
                <option value="age">{t("rec.sort.age")}</option>
                <option value="payer">{t("rec.sort.payer")}</option>
              </select>
            </label>
            <label className="field grow">
              <span>{t("rec.filter.search")}</span>
              <input type="search" value={search} onChange={(e) => { setSearch(e.target.value); setQuery((q) => ({ ...q, page: 1 })); }} placeholder={t("rec.filter.searchHint")} dir="auto" />
            </label>
          </div>
          <p className="muted small" data-testid="rec-count">{t("rec.count", { n: fmt.num(ready.total) })}</p>
          {rows.length === 0 ? (
            <p className="unavailable" data-testid="rec-none">{t("rec.none")}</p>
          ) : (
            <div className="table-wrap">
              <table data-testid="rec-table">
                <thead>
                  <tr>
                    <th>{t("rec.col.request")}</th><th>{t("rec.col.payer")}</th><th>{t("rec.col.reason")}</th><th>{t("rec.col.services")}</th>
                    <th className="num">{t("rec.col.amount")}</th><th className="num">{t("rec.col.age")}</th><th>{t("rec.col.status")}</th><th><span className="sr-only">{t("rec.col.open")}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((c) => (
                    <tr key={c.case_id} data-case={c.case_id} data-testid="rec-row">
                      <td><Ltr>{c.request_id || "-"}</Ltr></td>
                      <td dir="auto">{c.payer_label}</td>
                      <td dir="auto">{c.reason_group_label}{c.reason_code && <> <span className="muted">· <Ltr>{c.reason_code}</Ltr></span></>}</td>
                      <td dir="auto" className="clip">{c.services.slice(0, 2).join("، ")}{c.services.length > 2 && <span className="muted"> +<Ltr>{fmt.num(c.services.length - 2)}</Ltr></span>}</td>
                      <td className="num"><Ltr>{fmt.amount(c.amount_denied)}</Ltr></td>
                      <td className="num">{c.age_days == null ? "-" : <Ltr>{fmt.num(c.age_days)}</Ltr>}</td>
                      <td><span className={`status-chip case-${c.status}`}>{enumLabel(t, "case", c.status)}</span></td>
                      <td><button type="button" className="btn" onClick={() => setOpen(c.case_id)} aria-label={t("rec.openCase", { request: c.request_id || c.reason_group_label })}>{t("rec.open")}</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {pages > 1 && (
            <nav className="pager" aria-label={t("rec.pager")}>
              <button type="button" className="btn" disabled={(query.page ?? 1) <= 1} onClick={() => setQuery((q) => ({ ...q, page: (q.page ?? 1) - 1 }))}>{t("rec.prev")}</button>
              <span className="muted"><Ltr>{query.page ?? 1} / {pages}</Ltr></span>
              <button type="button" className="btn" disabled={(query.page ?? 1) >= pages} onClick={() => setQuery((q) => ({ ...q, page: (q.page ?? 1) + 1 }))}>{t("rec.next")}</button>
            </nav>
          )}
          <Disclosure title={t("intel.addFiles")} icon="data" testId="rec-add">
            <AnswersUpload onLoaded={load} />
          </Disclosure>
        </>
      )}
      {selected && <CaseDrawer item={selected} canEdit={canEdit} onSaved={load} onClose={() => setOpen(null)} />}
    </section>
  );
}
