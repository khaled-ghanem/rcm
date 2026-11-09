import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { errorMessage, getBatches, type BatchListItem } from "../../shared/api/client";
import { getIntelligence, type TrendPoint } from "../../shared/api/outcomes";
import { getWorklist, type WorklistPage } from "../../shared/api/worklist";
import { useAuth } from "../auth";
import { ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { Icon } from "../../shared/components/Icon";
import { RiskDot } from "../components/worklist/RiskPill";
import { IntakeCard } from "../components/Intake";
import { BranchNote } from "../components/Branch";
import { RecentFiles, UploadPage } from "./UploadPage";
import { enumLabel, useLang, useT } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";
import { productsOf } from "../../shared/products";

import { canChange } from "../../shared/roles";

const TOP = 5;
const TREND_MONTHS = 3;

/** The prior-authorization workspace: its own intake (the draft requests file, checked before it goes to the payer),
 * then what to correct from the newest checked file, and the recent denial trend. */
export function TodayPage() {
  const { token, me } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const { lang } = useLang();
  const [batches, setBatches] = useState<BatchListItem[] | null>(null);
  const [work, setWork] = useState<WorklistPage | null>(null);
  const [trend, setTrend] = useState<TrendPoint[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const insights = productsOf(me?.products).includes("insights");
  const latest = batches?.find((b) => b.status === "done") ?? null;
  const running = (batches ?? []).filter((b) => b.status === "queued" || b.status === "running");

  useEffect(() => {
    if (!token) return;
    getBatches(token, "audit").then((r) => setBatches(r.batches)).catch(setError);
    if (insights) {
      getIntelligence(token, lang).then((r) => setTrend(r.empty ? [] : r.trend.filter((p) => !p.partial_month).slice(-TREND_MONTHS)))
        .catch(() => setTrend([]));
    }
  }, [token, lang, insights]);

  const latestId = latest?.batch_id ?? null;
  useEffect(() => {
    if (!token || !latestId) return;
    getWorklist(token, latestId, { lang, page_size: TOP, open_only: true }).then(setWork).catch(setError);
  }, [token, latestId, lang]);

  const open = work ? work.summary.requests - work.summary.corrected : 0;
  return (
    <section aria-labelledby="today-h" className="today">
      <header className="pa-desk-head"><h2 id="today-h" className="view-title">{t("pa.desk.title")}</h2><p className="lede">{t("pa.desk.lede")}</p></header>
      <p className="pa-scope">{t("pa.desk.scope")}</p>
      <div className="today-head">
        <div className="today-intro">
          {work && open > 0 && (
            <p className="today-lede">
              {t("today.summary", { n: fmt.num(open), amount: fmt.amount(work.summary.at_risk) })}
              {work.summary.top_kind ? ` ${t("today.mostly", { kind: enumLabel(t, "kind", work.summary.top_kind) })}` : ""}
            </p>
          )}
          {work && open === 0 && <p className="today-lede">{t("today.clear", { file: latest?.filename ?? "" })}</p>}
          {batches && !latest && <p className="today-lede">{t("today.empty")}</p>}
        </div>
        <div className="today-actions">
          {latest && open > 0 && (
            <Link className="btn btn-primary btn-lg" to={`/prior-auth/worklist/${encodeURIComponent(latest.batch_id)}`}>
              {t("today.start")}<Icon name="arrow" flip />
            </Link>
          )}
        </div>
      </div>
      {batches && (
        <IntakeCard step="1" title={t("intake.pa.title")} lede={t("intake.pa.lede")} hasData={latest != null} template="requests"
          summary={latest ? t("intake.pa.loaded", { file: latest.filename }) : undefined}>
          {!canChange(me, "prior_auth") ? <p className="muted">{t("up.viewer")}</p> : <><BranchNote /><UploadPage embedded /></>}
          <RecentFiles />
        </IntakeCard>
      )}
      <ErrorBanner message={error ? errorMessage(error, t) : null} />
      {!batches && !error && <Spinner label={t("common.loading")} />}

      <div className="today-grid">
        {latest && work && work.requests.length > 0 && (
          <section className="card today-first" aria-labelledby="first-h">
            <div className="card-head">
              <div>
                <h2 id="first-h">{t("today.first")}</h2>
                <p className="muted small">{t("today.first.lede")}</p>
              </div>
              <Link to={`/prior-auth/worklist/${encodeURIComponent(latest.batch_id)}`}>{t("today.all", { n: fmt.num(open) })}</Link>
            </div>
            <ul className="prio-list">
              {work.requests.map((r) => (
                <li key={r.request_id}>
                  <Link to={`/prior-auth/worklist/${encodeURIComponent(latest.batch_id)}?request=${encodeURIComponent(r.request_id)}`}>
                    <RiskDot risk={r.risk} />
                    <span className="prio-main">
                      <span className="prio-title">{r.issues[0]?.title}</span>
                      <span className="prio-meta">
                        {enumLabel(t, "risk", r.risk)} · {t("worklist.request")} <Ltr>{r.request_id}</Ltr>
                        {r.payer ? <> · <bdi>{r.payer}</bdi></> : null}
                        {r.department ? <> · <bdi>{r.department}</bdi></> : null}
                      </span>
                    </span>
                    <span className="prio-amount"><Ltr>{fmt.amount(r.risk === "skip" ? r.amount : r.at_risk)}</Ltr> {t("kpi.sar")}</span>
                    <Icon name="chevron" flip />
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        )}

        <div className="today-side">
          {insights && trend && trend.length > 0 && (
            <section className="card" aria-labelledby="trend-h">
              <h2 id="trend-h" className="card-title">{t("today.trend", { n: trend.length })}</h2>
              <p className="muted small">{t("today.trend.lede")}</p>
              <ul className="trend-bars">
                {trend.map((p, i) => (
                  <li key={p.month}>
                    <span className="trend-month"><Ltr>{p.month}</Ltr></span>
                    <span className="trend-track" aria-hidden="true">
                      <span className={i === trend.length - 1 ? "trend-fill is-last" : "trend-fill"}
                        style={{ width: `${Math.min(100, (p.rate / Math.max(...trend.map((x) => x.rate), 0.01)) * 100)}%` }} />
                    </span>
                    <span className="trend-value"><Ltr>{fmt.pct(p.rate)}</Ltr></span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {insights && trend && trend.length === 0 && (
            <section className="card">
              <h2 className="card-title">{t("today.trend.none")}</h2>
              <p className="muted small">{t("today.trend.noneLede")}</p>
              <Link to="/insights">{t("today.trend.go")}</Link>
            </section>
          )}
          {running.length > 0 && (
            <section className="card" aria-labelledby="running-h">
              <h2 id="running-h" className="card-title">{t("today.running")}</h2>
              <ul className="running-list">
                {running.map((b) => (
                  <li key={b.batch_id}>
                    <Ltr>{b.filename}</Ltr>
                    <span className={`status-chip status-${b.status}`}>{enumLabel(t, "status", b.status)}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>
    </section>
  );
}
