import { useEffect, useState } from "react";
import { downloadSheet, getExecutive, getTriage, type TriagePage } from "../../../shared/api/claims";
import { getPrevention, getScorecard, type Category, type PreventionGroup, type Scorecard } from "../../../shared/api/desk";
import { errorMessage, saveBlob } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useT, type MsgKey } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { SettlementPanel } from "./SettlementPanel";

const CATEGORIES: Category[] = ["fast_cash", "clinical", "contract"];

/**
 * What Denial Recovery did and where denials start (docs/recovery_change_plan.md C47, C50, C12, C45): only what Teriaq
 * prepared and the hospital sent counts; only a payer's later answer makes money recovered. The prevention report by
 * team and department (by treating doctor for the claims physicians and the administrator).
 */
export function ReportPanel({ doctors, canEdit = false, canApprove = false }: { doctors: boolean; canEdit?: boolean; canApprove?: boolean }) {
  const { token } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const fmt = useFmt();
  const [score, setScore] = useState<Scorecard | null>(null);
  const [by, setBy] = useState<"team" | "department" | "doctor">("team");
  const [groups, setGroups] = useState<PreventionGroup[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!token) return;
    getScorecard(token).then(setScore).catch(setError);
  }, [token]);
  useEffect(() => {
    if (!token) return;
    setGroups(null);
    getPrevention(token, by).then((r) => setGroups(r.groups)).catch(setError);
  }, [token, by]);

  async function executive() {  // C52: the finance director's page, printed from the browser
    if (!token) return;
    try {
      const r = await getExecutive(token, lang);
      const url = URL.createObjectURL(new Blob([r.html], { type: "text/html" }));
      const win = window.open(url, "_blank");
      if (win) win.addEventListener("load", () => win.print(), { once: true });
    } catch (e) {
      setError(e);
    }
  }

  async function book() {
    if (!token) return;
    try {
      const r = await downloadSheet(token, "/v1/recovery/prevention.xlsx", lang, "prevention_report.xlsx");
      saveBlob(r.blob, r.filename);
    } catch (e) {
      setError(e);
    }
  }

  if (score === null && error == null) return <Spinner label={t("common.loading")} />;
  const pct = (r: number | null) => (r == null ? "-" : `${fmt.num(Math.round(r * 100))}%`);
  const hours = (h: number | null) => (h == null ? "-" : t("report.hours", { h: fmt.num(Math.round(h)) }));
  return (
    <section aria-labelledby="report-h" data-testid="report">
      <h2 id="report-h" className="sr-only">{t("svc.recovery.view.report")}</h2>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      <WorkFigures />
      {score && (
        <section className="report-sec" aria-labelledby="report-score-h">
          <div className="rep-head">
            <div>
              <h3 id="report-score-h">{t("report.score.title")}</h3>
              <p className="muted small">{t("report.score.lede")}</p>
            </div>
            <button type="button" className="btn btn-sm" onClick={() => void executive()} data-testid="report-executive"><Icon name="download" size={14} />{t("report.executive")}</button>
          </div>
          {score.pilot && (
            <p className="evidence" data-testid="report-pilot"><Icon name="calendar" /> {t("report.pilot", {
              payers: score.pilot.payers.join("، "), from: fmt.date(score.pilot.starts_on), to: fmt.date(score.pilot.ends_on) })}
              {score.pilot.baseline && <> {t("report.baseline", { denied: fmt.amount(score.pilot.baseline.denied), back: fmt.amount(score.pilot.baseline.team_recovered) })}</>}</p>
          )}
          <div className="table-wrap">
            <table data-testid="report-score">
              <thead><tr><th>{t("report.col.category")}</th><th className="num">{t("report.col.prepared")}</th><th className="num">{t("report.col.sent")}</th>
                <th className="num">{t("report.col.answered")}</th><th className="num">{t("report.col.won")}</th><th className="num">{t("report.col.inside")}</th></tr></thead>
              <tbody>
                {CATEGORIES.map((c) => {
                  const x = score.categories[c];
                  const cell = (v: { lines: number; amount: number }) => <><Ltr>{fmt.amount(v.amount)}</Ltr> <span className="muted small">({fmt.num(v.lines)})</span></>;
                  return (
                    <tr key={c}><td>{enumLabel(t, "report.cat", c)}</td><td className="num">{cell(x.prepared)}</td><td className="num">{cell(x.sent)}</td>
                      <td className="num">{cell(x.answered)}</td><td className="num">{cell(x.won)}</td><td className="num"><Ltr>{pct(x.inside_deadline.rate)}</Ltr></td></tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <ul className="report-kpis small" data-testid="report-kpis">
            <li>{t("report.k.approve")}: {hours(score.approve_hours_median)}</li>
            <li>{t("report.k.physician")}: {hours(score.physician_review_hours_median)}</li>
            <li>{t("report.k.doctors", { asked: fmt.num(score.doctors.asked), answered: fmt.num(score.doctors.answered), fast: fmt.num(score.doctors.within_48h) })}</li>
            <li>{t("report.k.turnaround")}: {hours(score.doctors.turnaround_hours_median)}</li>
            <li>{t("report.k.small")}: <Ltr>{fmt.amount(score.small_lines_recovered)}</Ltr></li>
            <li>{t("report.k.reviewer", { n: fmt.num(score.reviewer.labels), rate: pct(score.reviewer.rate) })}</li>
            {score.staff && score.staff.claims > 0 && (
              <li data-testid="report-staff">{t("report.k.staff", { hours: fmt.num(score.staff.hours), claims: fmt.num(score.staff.claims),
                per: score.staff.hours_per_1000_sar == null ? "-" : fmt.num(score.staff.hours_per_1000_sar) })}
                <span className="muted"> ({lang === "ar" ? score.staff.method_ar : score.staff.method_en})</span></li>
            )}
          </ul>
        </section>
      )}
      <section className="report-sec" aria-labelledby="report-prev-h">
      <div className="rep-head">
        <div>
          <h3 id="report-prev-h">{t("report.prev.title")}</h3>
          <p className="muted small">{t("report.prev.lede")}</p>
        </div>
      <div className="row-actions">
        <div className="segmented" role="group" aria-label={t("report.prev.title")}>
          {(["team", "department", ...(doctors ? ["doctor"] as const : [])] as const).map((b) => (
            <button key={b} type="button" className={by === b ? "on" : ""} aria-pressed={by === b} onClick={() => setBy(b)} data-testid={`report-by-${b}`}>{t(`report.by.${b}`)}</button>
          ))}
        </div>
        <button type="button" className="btn btn-sm" onClick={() => void book()} data-testid="report-xlsx"><Icon name="download" size={14} />{t("report.prev.xlsx")}</button>
      </div>
      </div>
      {groups === null ? <Spinner label={t("common.loading")} /> : (
        <div className="table-wrap">
          <table data-testid="report-prevention">
            <thead><tr><th>{t(`report.by.${by}`)}</th><th className="num">{t("tri.col.lines")}</th><th className="num">{t("tri.col.amount")}</th><th>{t("report.col.codes")}</th></tr></thead>
            <tbody>
              {groups.map((g) => (
                <tr key={g.key}><td dir="auto">{by === "team" ? enumLabel(t, "tri.owner", g.key) : g.key}</td><td className="num"><Ltr>{fmt.num(g.lines)}</Ltr></td>
                  <td className="num"><Ltr>{fmt.amount(g.at_stake)}</Ltr></td><td><Ltr>{g.codes.map((c) => `${c.code} (${c.lines})`).join(", ")}</Ltr></td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      </section>
      <section className="report-sec"><SettlementPanel canEdit={canEdit} canApprove={canApprove} /></section>
    </section>
  );
}

/** Where the denied money stands today (moved here from the work list: figures are read here, lines are worked there). */
function WorkFigures() {
  const { token } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const [summary, setSummary] = useState<TriagePage["summary"] | null>(null);
  useEffect(() => {
    if (token) getTriage(token, { limit: 1 }).then((r) => setSummary(r.summary)).catch(() => setSummary(null));
  }, [token]);
  if (!summary || !summary.items) return null;
  const money = summary.money;
  return (
    <section className="report-sec report-figures" aria-labelledby="report-fig-h">
      <h3 id="report-fig-h" className="sr-only">{t("tri.menu.summary")}</h3>
      <ul className="kpis" data-testid="tri-kpis">
        <li className="kpi"><span className="kpi-label">{t("tri.menu.denied")}</span><span className="kpi-value"><Ltr>{fmt.amount(summary.at_stake)}</Ltr></span>
          <span className="kpi-sub">{t("tri.menu.lines", { lines: fmt.num(summary.items), claims: fmt.num(summary.claims) })}</span></li>
        <li className="kpi" title={t("tri.menu.recoverableHint")}><span className="kpi-label">{t("tri.menu.recoverable")}</span>
          <span className="kpi-value"><Ltr>{fmt.amount(Math.max(0, summary.at_stake - summary.buckets.close.at_stake))}</Ltr></span>
          <span className="kpi-sub">{t("tri.menu.recoverableHint")}</span></li>
        <li className="kpi"><span className="kpi-label">{t("tri.menu.expected")}</span><span className="kpi-value"><Ltr>{fmt.amount(summary.expected ?? 0)}</Ltr></span></li>
        {(["prepared", "submitted", "recovered", "written_off", "patient_collection", "lapsed"] as const)
          .filter((k) => (money?.[k].lines ?? 0) > 0).map((k) => (
            <li key={k} className="kpi" data-testid={`tri-money-${k}`}>
              <span className="kpi-label">{t(`tri.menu.money.${k}` as MsgKey)}</span>
              <span className="kpi-value"><Ltr>{fmt.amount(money![k].amount)}</Ltr></span>
              <span className="kpi-sub">{t("tri.menu.n", { n: fmt.num(money![k].lines) })}</span>
            </li>
          ))}
      </ul>
    </section>
  );
}
