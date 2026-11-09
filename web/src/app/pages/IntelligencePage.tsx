import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { errorMessage } from "../../shared/api/client";
import {
  DIMS, getIntelligence, getOutcomeLines,
  type BreakdownRow, type Dim, type IntelKpis, type IntelQuery, type Intelligence, type Opportunity, type OutcomeLinesPage,
  type ReasonRow, type TrendPoint,
} from "../../shared/api/outcomes";
import { useAuth } from "../auth";
import { Disclosure, ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { Icon } from "../../shared/components/Icon";
import { AnswersUpload } from "../components/outcomes/AnswersUpload";
import { IntakeCard } from "../components/Intake";
import { MeasuredCard } from "../components/MeasuredCard";
import { useLang, useT } from "../../shared/i18n";
import { useFmt, type Fmt } from "../../shared/i18n/format";
import type { MsgKey } from "../../shared/i18n";

type Ready = Extract<Intelligence, { empty: false }>;
const DIM_KEYS: Record<Dim, MsgKey> = {
  payer: "intel.dim.payer", service_name: "intel.dim.service", department: "intel.dim.department", service_category: "intel.dim.category",
};
// the URL parameter of each drill-down filter (the API's names); payer and months have their own selects
const DIM_PARAM: Record<Dim, keyof IntelQuery> = { payer: "payer", department: "department", service_name: "service", service_category: "category" };
const PARAM_DIM: Partial<Record<keyof IntelQuery, Dim>> = { department: "department", service: "service_name", category: "service_category" };
const FILTER_PARAMS = ["payer", "from_month", "to_month", "reason", "department", "service", "category"] as const;
const LINES_PAGE = 25;
const WHERE_SHOWN = 8;

function Kpi({ label, value, sub, tone = "neutral", testId }: { label: string; value: string; sub?: string; tone?: string; testId: string }) {
  return (
    <li className={`kpi kpi-${tone}`} data-testid={testId}>
      <span className="kpi-label">{label}</span>
      <span className="kpi-value"><Ltr>{value}</Ltr></span>
      {sub && <span className="kpi-sub">{sub}</span>}
    </li>
  );
}

function Kpis({ k, back }: { k: IntelKpis; back: Ready["backtest"] }) {
  const t = useT();
  const fmt = useFmt();
  return (
    <ul className="kpis" data-testid="intel-kpis">
      <Kpi testId="kpi-rate" tone="red" label={t("intel.kpi.rate")} value={fmt.pct(k.denial_rate)}
        sub={t("intel.kpi.rateSub", { low: fmt.pct(k.denial_rate_low), high: fmt.pct(k.denial_rate_high), lines: fmt.num(k.lines) })} />
      <Kpi testId="kpi-lost" tone="red" label={t("intel.kpi.lost")} value={`${fmt.amount(k.amount_denied)} ${t("kpi.sar")}`}
        sub={t("intel.kpi.lostSub", { share: fmt.pct(k.amount_rate) })} />
      <Kpi testId="kpi-preventable" tone="accent" label={t("intel.kpi.preventable")} value={`${fmt.amount(k.addressable_amount)} ${t("kpi.sar")}`}
        sub={t("intel.kpi.preventableSub", { share: fmt.pct(k.addressable_share) })} />
      <Kpi testId="kpi-late" tone="green" label={t("intel.kpi.late")} value={fmt.num(k.late_approved_lines)} sub={t("intel.kpi.lateSub")} />
      {back && back.denied_lines > 0 && (
        <Kpi testId="kpi-caught" tone="yellow" label={t("intel.kpi.caught")} value={fmt.pct(back.caught_amount_share)}
          sub={t("intel.kpi.caughtSub", { lines: fmt.num(back.caught_lines), total: fmt.num(back.denied_lines) })} />
      )}
    </ul>
  );
}

/** One bar per month (the denied amount, the rate above it). A bar is a button: it narrows the view to that month. */
function Trend({ points, month, onMonth }: { points: TrendPoint[]; month: string | null; onMonth: (m: string | null) => void }) {
  const t = useT();
  const fmt = useFmt();
  if (points.length === 0) return null;
  const max = Math.max(1, ...points.map((p) => p.amount_denied));
  return (
    <section aria-labelledby="trend-h" className="card" data-testid="intel-trend">
      <h2 id="trend-h" className="card-title"><Icon name="chart" /> {t("intel.trend.title")}</h2>
      <p className="muted small">{t("intel.trend.pick")}</p>
      <div className="bars" role="group" aria-label={t("intel.trend.aria", { first: points[0].month, last: points[points.length - 1].month })}>
        {points.map((p) => (
          <button key={p.month} type="button" aria-pressed={month === p.month}
            className={`bar-col${p.partial_month ? " is-partial" : ""}${month === p.month ? " is-on" : ""}${month && month !== p.month ? " is-dim" : ""}`}
            title={`${p.month}: ${fmt.amount(p.amount_denied)} ${t("kpi.sar")} · ${fmt.pct(p.rate)}`}
            onClick={() => onMonth(month === p.month ? null : p.month)}>
            <span className="bar-val"><Ltr>{fmt.pct(p.rate)}</Ltr></span>
            <span className="bar" style={{ height: `${Math.max(3, (p.amount_denied / max) * 100)}%` }} />
            <span className="bar-label"><Ltr>{p.month}</Ltr></span>
          </button>
        ))}
      </div>
      {points.some((p) => p.partial_month) && <p className="muted small">{t("intel.trend.partial")}</p>}
      <Disclosure title={t("intel.trend.table")}>
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>{t("intel.col.month")}</th><th>{t("intel.col.lines")}</th><th>{t("intel.col.denied")}</th><th>{t("intel.col.rate")}</th><th>{t("intel.col.amountDenied")}</th></tr>
            </thead>
            <tbody>
              {points.map((p) => (
                <tr key={p.month}>
                  <td><Ltr>{p.month}</Ltr></td><td><Ltr>{fmt.num(p.lines)}</Ltr></td><td><Ltr>{fmt.num(p.denied_lines)}</Ltr></td>
                  <td><Ltr>{fmt.pct(p.rate)}</Ltr></td><td><Ltr>{fmt.amount(p.amount_denied)}</Ltr></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Disclosure>
    </section>
  );
}

/** Why the money is lost: one bar per reason, its share of the loss, who fixes it. A bar narrows the view to that reason. */
function Reasons({ rows, reason, onReason }: { rows: ReasonRow[]; reason: string | null; onReason: (r: string | null) => void }) {
  const t = useT();
  const fmt = useFmt();
  if (rows.length === 0) return null;
  return (
    <section aria-labelledby="reasons-h" className="card" data-testid="intel-reasons">
      <h2 id="reasons-h" className="card-title"><Icon name="why" /> {t("intel.reasons.title")}</h2>
      <p className="muted small">{t("intel.reasons.pick")}</p>
      <ul className="hbars">
        {rows.map((r) => (
          <li key={r.reason_group}>
            <button type="button" aria-pressed={reason === r.reason_group} className={reason === r.reason_group ? "hbar is-on" : "hbar"}
              onClick={() => onReason(reason === r.reason_group ? null : r.reason_group)}>
              <span className="hbar-top">
                <span className="hbar-name" dir="auto">{r.reason_group_label}</span>
                <span className="hbar-value"><Ltr>{fmt.amount(r.amount_denied)}</Ltr> {t("kpi.sar")} · <Ltr>{fmt.pct(r.share)}</Ltr></span>
              </span>
              <span className="hbar-track" aria-hidden="true"><span className="hbar-fill" style={{ width: `${Math.max(2, r.share * 100)}%` }} /></span>
              <span className="hbar-sub" dir="auto">
                <span className={`badge fix-${r.fixability}`}>{r.fixability_label}</span> {r.owner_label} · {r.action_label}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Where the money is lost, along one dimension at a time (groups of at least 20 lines). A row narrows the view to it. */
function Where({ data, dim, onDim, selected, onPick }: {
  data: Ready["breakdowns"];
  dim: Dim;
  onDim: (d: Dim) => void;
  selected: string | null;
  onPick: (row: BreakdownRow | null) => void;
}) {
  const t = useT();
  const fmt = useFmt();
  const [all, setAll] = useState(false);
  if (!data) return null;
  const part = data[dim] ?? { rows: [], hidden: 0 };
  const rows = all ? part.rows : part.rows.slice(0, WHERE_SHOWN);
  return (
    <section aria-labelledby="where-h" className="card" data-testid="intel-where">
      <h2 id="where-h" className="card-title"><Icon name="where" /> {t("intel.where.title")}</h2>
      <div className="tabs" role="tablist" aria-label={t("intel.where.by")}>
        {DIMS.map((d) => (
          <button key={d} type="button" role="tab" aria-selected={dim === d} className={dim === d ? "tab is-active" : "tab"} onClick={() => onDim(d)}>
            {t(DIM_KEYS[d])}
          </button>
        ))}
      </div>
      {part.rows.length === 0 && <p className="muted">{t("intel.where.none")}</p>}
      <ul className="hbars">
        {rows.map((r) => (
          <li key={r.value}>
            <button type="button" aria-pressed={selected === r.value} className={selected === r.value ? "hbar is-on" : "hbar"}
              onClick={() => onPick(selected === r.value ? null : r)}>
              <span className="hbar-top">
                <span className="hbar-name" dir="auto">{r.label}</span>
                <span className="hbar-value"><Ltr>{fmt.amount(r.amount_denied)}</Ltr> {t("kpi.sar")}</span>
              </span>
              <span className="hbar-track" aria-hidden="true"><span className="hbar-fill is-red" style={{ width: `${Math.max(2, r.share * 100)}%` }} /></span>
              <span className="hbar-sub">
                {t("intel.where.row", { rate: fmt.pct(r.rate), lines: fmt.num(r.lines) })}
                {r.top_reason_label ? <> · <span dir="auto">{r.top_reason_label}</span></> : null}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {part.rows.length > WHERE_SHOWN && (
        <button type="button" className="link-btn small" onClick={() => setAll((x) => !x)}>
          {all ? t("intel.where.less") : t("intel.where.all", { n: fmt.num(part.rows.length) })}
        </button>
      )}
      {part.hidden > 0 && <p className="muted small">{t("intel.where.hidden", { n: fmt.num(part.hidden) })}</p>}
    </section>
  );
}

function rateLine(o: Opportunity, fmt: Fmt, t: ReturnType<typeof useT>): string {
  return t("intel.opp.rate", { rate: fmt.pct(o.rate), baseline: fmt.pct(o.baseline_rate), lines: fmt.num(o.lines), denied: fmt.num(o.denied_lines) });
}

function Opportunities({ rows, hidden, minLines, onOpen }: { rows: Opportunity[]; hidden: number; minLines: number; onOpen: (o: Opportunity) => void }) {
  const t = useT();
  const fmt = useFmt();
  return (
    <section aria-labelledby="opp-h" className="card" data-testid="intel-opps">
      <h2 id="opp-h" className="card-title"><Icon name="tag" /> {t("intel.opp.title")}</h2>
      <p className="muted small">{t("intel.opp.lede")}</p>
      {rows.length === 0 && <p className="unavailable" data-testid="opps-none">{t("intel.opp.none", { min: fmt.num(minLines) })}</p>}
      <ol className="opps">
        {rows.map((o, i) => (
          <li key={`${o.dim}|${o.value}|${o.reason_group}`} className="opp" data-testid="opp">
            <div className="opp-rank"><Ltr>{i + 1}</Ltr></div>
            <div className="opp-main">
              <h3 dir="auto">{o.label} <span className="muted small">· {t(DIM_KEYS[o.dim])}</span></h3>
              <p dir="auto">
                <span className="badge badge-neutral">{o.reason_group_label}</span> {rateLine(o, fmt, t)}
              </p>
              <p className="opp-action" dir="auto"><Icon name="arrow" flip />{o.action_label} <span className="muted">· {o.owner_label}</span></p>
              <button type="button" className="link-btn small" onClick={() => onOpen(o)}>{t("intel.opp.open")}</button>
            </div>
            <div className="opp-money">
              <span className="kpi-label">{t("intel.opp.whatIf")}</span>
              <span className="kpi-value"><Ltr>{fmt.amount(o.what_if)}</Ltr> <small>{t("kpi.sar")}</small></span>
              <span className={`badge fix-${o.fixability}`}>{o.fixability_label}</span>
            </div>
          </li>
        ))}
      </ol>
      {hidden > 0 && <p className="muted small" data-testid="opps-hidden">{t("intel.opp.hidden", { n: fmt.num(hidden), min: fmt.num(minLines) })}</p>}
    </section>
  );
}

function Hotspots({ rows }: { rows: Opportunity[] }) {
  const t = useT();
  const fmt = useFmt();
  if (rows.length === 0) return null;
  return (
    <Disclosure title={t("intel.hot.title")} icon="where" badge={fmt.num(rows.length)} testId="intel-hot">
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>{t("intel.col.name")}</th><th>{t("intel.col.kind")}</th><th>{t("intel.col.lines")}</th><th>{t("intel.col.rate")}</th><th>{t("intel.col.amountDenied")}</th><th>{t("intel.col.topReason")}</th><th>{t("intel.opp.whatIf")}</th></tr>
          </thead>
          <tbody>
            {rows.map((o) => (
              <tr key={`${o.dim}|${o.value}`}>
                <td dir="auto">{o.label}</td><td>{t(DIM_KEYS[o.dim])}</td><td><Ltr>{fmt.num(o.lines)}</Ltr></td>
                <td><Ltr>{fmt.pct(o.rate)}</Ltr></td><td><Ltr>{fmt.amount(o.amount_denied)}</Ltr></td>
                <td dir="auto">{o.top_reason_label} <span className="muted">(<Ltr>{fmt.pct(o.top_reason_share ?? 0)}</Ltr>)</span></td>
                <td><Ltr>{fmt.amount(o.what_if)}</Ltr></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Disclosure>
  );
}

function Backtest({ b, measured }: { b: Ready["backtest"]; measured?: Ready["measured"] }) {
  const t = useT();
  const fmt = useFmt();
  if (!b) return measured ? <MeasuredCard m={measured} testId="intel-measured" /> : null;
  if (b.denied_lines === 0) return null;
  return (
    <section aria-labelledby="back-h" className="card" data-testid="intel-backtest">
      <h2 id="back-h" className="card-title"><Icon name="quality" /> {t("intel.back.title")}</h2>
      <p>{t("intel.back.body", { caught: fmt.num(b.caught_lines), total: fmt.num(b.denied_lines), share: fmt.pct(b.caught_share), amount: fmt.amount(b.caught_amount), amountShare: fmt.pct(b.caught_amount_share) })}</p>
      <p className="muted small">{t("intel.back.falseAlarm", { share: fmt.pct(b.false_alarm_share) })}</p>
    </section>
  );
}

/** The denied lines behind the current view, most money first: what a person opens to act on. */
function Lines({ query }: { query: IntelQuery }) {
  const { token } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const fmt = useFmt();
  const [page, setPage] = useState(1);
  const [data, setData] = useState<OutcomeLinesPage | null>(null);
  const key = JSON.stringify(query);
  useEffect(() => setPage(1), [key]);
  useEffect(() => {
    if (token) getOutcomeLines(token, lang, JSON.parse(key) as IntelQuery, page, LINES_PAGE).then(setData).catch(() => setData(null));
  }, [token, lang, key, page]);
  const lines = Array.isArray(data?.lines) ? data!.lines : [];
  const total = typeof data?.total === "number" ? data.total : 0;
  return (
    <section aria-labelledby="lines-h" className="card" data-testid="intel-lines">
      <h2 id="lines-h" className="card-title"><Icon name="review" /> {t("intel.lines.title")}</h2>
      <p className="muted small">{t("intel.lines.lede", { n: fmt.num(total) })}</p>
      {lines.length === 0 ? <p className="muted">{t("intel.lines.none")}</p> : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">{t("intel.lines.request")}</th><th scope="col">{t("intel.col.name")}</th>
                <th scope="col">{t("intel.col.reason")}</th><th scope="col" className="num">{t("intel.col.amountDenied")}</th>
                <th scope="col">{t("intel.lines.auditor")}</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => (
                <tr key={`${l.row}|${l.request_id}`}>
                  <td className="nowrap"><Ltr>{l.request_id ?? "-"}</Ltr><div className="muted small"><Ltr>{l.service_date ?? ""}</Ltr></div></td>
                  <td><bdi>{l.service_label ?? "-"}</bdi><div className="muted small"><bdi>{l.payer_label}</bdi>{l.department_label ? <> · <bdi>{l.department_label}</bdi></> : null}</div></td>
                  <td dir="auto">{l.reason_group_label}{l.chi_codes ? <> · <span className="nowrap"><Ltr>{l.chi_codes}</Ltr></span></> : null}
                    <div className="muted small">{l.outcome_label}{l.stale_denial ? ` · ${t("intel.lines.late")}` : ""}</div></td>
                  <td className="num"><Ltr>{fmt.amount(l.amount_denied)}</Ltr></td>
                  <td>{l.auditor_light === "red" || l.auditor_light === "yellow" ? t("intel.lines.flagged") : t("intel.lines.missed")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {total > LINES_PAGE && (
        <div className="pager">
          <button type="button" className="btn" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>{t("worklist.prev")}</button>
          <span className="small"><Ltr>{page} / {Math.ceil(total / LINES_PAGE)}</Ltr></span>
          <button type="button" className="btn" disabled={page * LINES_PAGE >= total} onClick={() => setPage((p) => p + 1)}>{t("worklist.nextPage")}</button>
        </div>
      )}
    </section>
  );
}

/** Insights: where money is lost, why and who fixes it; every chart narrows the whole view, and the filters live in the URL. */
export function IntelligencePage() {
  const { token, me } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const fmt = useFmt();
  const [params, setParams] = useSearchParams();
  const [data, setData] = useState<Intelligence | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [dim, setDim] = useState<Dim>("payer");
  const key = FILTER_PARAMS.map((k) => `${k}=${params.get(k) ?? ""}`).join("&");
  const query: IntelQuery = useMemo(
    () => Object.fromEntries(FILTER_PARAMS.map((k) => [k, params.get(k) ?? ""]).filter(([, v]) => v)) as IntelQuery,
    [key]);  // `key` is the filters as text: the object changes only when a filter does
  const set = (patch: Partial<IntelQuery>) => setParams((p) => {
    const next = new URLSearchParams(p);
    for (const [k, v] of Object.entries(patch)) if (v) next.set(k, v); else next.delete(k);
    return next;
  });

  const load = useCallback(() => {
    if (!token) return;
    getIntelligence(token, lang, query).then((d) => { setData(d); setError(null); }).catch((e) => setError(e));
  }, [token, lang, query]);
  useEffect(load, [load]);

  const ready = data && !data.empty ? data : null;
  const month = query.from_month && query.from_month === query.to_month ? query.from_month : null;
  const reasonLabel = ready?.reasons.find((r) => r.reason_group === query.reason)?.reason_group_label ?? query.reason;
  const chips: { param: keyof IntelQuery; label: string }[] = [
    ...(query.reason ? [{ param: "reason" as const, label: `${t("intel.col.reason")}: ${reasonLabel}` }] : []),
    ...(["department", "service", "category"] as const).filter((k) => query[k])
      .map((k) => ({ param: k, label: `${t(DIM_KEYS[PARAM_DIM[k]!])}: ${query[k]}` })),
  ];
  const openOpportunity = (o: Opportunity) => {
    set({ [DIM_PARAM[o.dim]]: o.value, reason: o.reason_group });
    document.getElementById("lines-h")?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  };
  return (
    <section aria-labelledby="intel-h" className="insights">
      <h2 id="intel-h" className="sr-only">{t("intel.title")}</h2>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {data === null && error == null && <Spinner label={t("common.loading")} />}
      {data && (
        <IntakeCard id="upload" title={t(data.empty ? "intel.empty.title" : "intake.ins.title")} lede={t("intel.empty.body")}
          hasData={!data.empty} template="answers" summary={t("intake.ins.loaded")} testId={data.empty ? "intel-empty" : "intel-add"}>
          {me?.role === "viewer" ? <p className="muted">{t("up.viewer")}</p> : <AnswersUpload onLoaded={load} />}
        </IntakeCard>
      )}
      {ready && (
        <>
          <div className="filter-row" data-testid="intel-filters">
            <label className="field">
              <span>{t("intel.filter.payer")}</span>
              <select value={query.payer ?? ""} onChange={(e) => set({ payer: e.target.value })}>
                <option value="">{t("intel.filter.all")}</option>
                {ready.scope.payers.map((p) => <option key={p.value} value={p.value} dir="auto">{p.label}</option>)}
              </select>
            </label>
            <label className="field">
              <span>{t("intel.filter.from")}</span>
              <select value={query.from_month ?? ""} onChange={(e) => set({ from_month: e.target.value })}>
                <option value="">{t("intel.filter.any")}</option>
                {ready.scope.months.map((m) => <option key={m} value={m}>{m}</option>)}
              </select>
            </label>
            <label className="field">
              <span>{t("intel.filter.to")}</span>
              <select value={query.to_month ?? ""} onChange={(e) => set({ to_month: e.target.value })}>
                <option value="">{t("intel.filter.any")}</option>
                {ready.scope.months.map((m) => <option key={m} value={m}>{m}</option>)}
              </select>
            </label>
          </div>
          {chips.length > 0 && (
            <div className="filter-chips" data-testid="intel-chips">
              {chips.map((c) => (
                <button key={c.param} type="button" className="filter-chip" aria-label={t("intel.chip.remove", { what: c.label })}
                  onClick={() => set({ [c.param]: undefined })}>
                  <bdi>{c.label}</bdi> <span aria-hidden="true">✕</span>
                </button>
              ))}
              <button type="button" className="link-btn small" onClick={() => setParams({})}>{t("intel.chip.clear")}</button>
            </div>
          )}
          <p className="muted small" data-testid="intel-scope">
            {t("intel.scope", { files: fmt.num(ready.scope.files), lines: fmt.num(ready.scope.lines), first: ready.scope.first_month ?? "-", last: ready.scope.last_month ?? "-" })}
            {ready.scope.unknown_lines > 0 && <> · {t("intel.scopeUnknown", { n: fmt.num(ready.scope.unknown_lines) })}</>}
          </p>
          {ready.kpis === null ? (
            <p className="unavailable">{t("intel.noLines")}</p>
          ) : (
            <>
              <p className="verdict" data-testid="intel-verdict">
                {t("intel.verdict", { lost: fmt.amount(ready.kpis.amount_denied), rate: fmt.pct(ready.kpis.denial_rate), preventable: fmt.pct(ready.kpis.addressable_share) })}
              </p>
              <Kpis k={ready.kpis} back={ready.backtest} />
              <Trend points={ready.trend} month={month} onMonth={(m) => set({ from_month: m ?? undefined, to_month: m ?? undefined })} />
              <div className="insights-grid">
                <Reasons rows={ready.reasons} reason={query.reason ?? null} onReason={(r) => set({ reason: r ?? undefined })} />
                <Where data={ready.breakdowns} dim={dim} onDim={setDim} selected={query[DIM_PARAM[dim]] ?? null}
                  onPick={(row) => set({ [DIM_PARAM[dim]]: row?.value })} />
              </div>
              <Opportunities rows={ready.by_reason} hidden={ready.hidden_segments} minLines={ready.min_lines} onOpen={openOpportunity} />
              <Lines query={query} />
              <Backtest b={ready.backtest} measured={ready.measured} />
              <Hotspots rows={ready.hotspots} />
            </>
          )}
        </>
      )}
    </section>
  );
}
