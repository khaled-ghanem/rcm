import type { ReactNode } from "react";
import type { BatchSummary, Light } from "../../../shared/api/client";
import { useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Ltr } from "../../../shared/components/Common";
import { Icon, type IconName } from "../../../shared/components/Icon";
import { MeasuredCard } from "../MeasuredCard";

interface KpiProps {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  tone?: "neutral" | "red" | "yellow" | "green" | "grey" | "accent";
  testId: string;
  icon?: IconName;
}

function Kpi({ label, value, sub, tone = "neutral", testId, icon }: KpiProps) {
  return (
    <li className={`kpi kpi-${tone}`} data-testid={testId}>
      <span className="kpi-label">{icon && <span className="kpi-icon"><Icon name={icon} /></span>}{label}</span>
      <span className="kpi-value">{value}</span>
      {sub && <span className="kpi-sub">{sub}</span>}
    </li>
  );
}

const LIGHT_ORDER: { light: Light; pick: (s: BatchSummary) => number }[] = [
  { light: "red", pick: (s) => s.totals.red },
  { light: "yellow", pick: (s) => s.totals.yellow },
  { light: "green", pick: (s) => s.totals.green },
  { light: "grey", pick: (s) => s.totals.not_assessed },
];

/** One stacked bar for the whole file: how bad is it at a glance. Every segment is also listed as text. */
export function Distribution({ summary }: { summary: BatchSummary }) {
  const t = useT();
  const fmt = useFmt();
  const total = Math.max(1, summary.totals.lines);
  const aria = t("dist.aria", {
    red: fmt.num(summary.totals.red),
    yellow: fmt.num(summary.totals.yellow),
    green: fmt.num(summary.totals.green),
    grey: fmt.num(summary.totals.not_assessed),
  });
  return (
    <div className="dist" data-testid="distribution">
      <h3 className="sr-only">{t("dist.title")}</h3>
      <div className="stack" role="img" aria-label={aria}>
        {LIGHT_ORDER.map(({ light, pick }) => {
          const n = pick(summary);
          return n > 0 ? <span key={light} className={`stack-seg seg-${light}`} style={{ flexGrow: n }} /> : null;
        })}
      </div>
      <ul className="legend">
        {LIGHT_ORDER.map(({ light, pick }) => {
          const n = pick(summary);
          return (
            <li key={light}>
              <span className={`swatch seg-${light}`} aria-hidden="true" />
              {t(`light.${light}`)} <Ltr>{fmt.num(n)}</Ltr>{" "}
              <span className="muted">(<Ltr>{fmt.pct(n / total)}</Ltr>)</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ActualPanel({ summary }: { summary: BatchSummary }) {
  const t = useT();
  const fmt = useFmt();
  const a = summary.actual;
  if (!a) return null;
  const missed = a.rejected + a.partial;
  const known = Math.max(1, a.rejected + a.partial + a.approved);
  const seg = (n: number, cls: string, label: string) =>
    n > 0 ? <span className={`stack-seg ${cls}`} style={{ flexGrow: n }} title={`${label}: ${fmt.num(n)}`} /> : null;
  const predTotal = Math.max(1, summary.totals.red + summary.totals.yellow + summary.totals.green);
  return (
    <section className="panel actual" aria-labelledby="actual-h" data-testid="actual-panel">
      <h3 id="actual-h">{t("actual.title")}</h3>
      <p className="muted small">{t("actual.lede")}</p>
      <p className="actual-caught" data-testid="actual-caught">
        {t("actual.caught", {
          caught: fmt.num(a.caught_rejected),
          total: fmt.num(missed),
          share: fmt.pct(a.caught_share),
        })}
      </p>
      <div className="actual-row">
        <span className="actual-label">{t("actual.predicted")}</span>
        <div className="stack stack-thin" aria-hidden="true">
          {seg(summary.totals.red, "seg-red", t("light.red"))}
          {seg(summary.totals.yellow, "seg-yellow", t("light.yellow"))}
          {seg(summary.totals.green, "seg-green", t("light.green"))}
        </div>
        <span className="actual-num small muted">
          <Ltr>{fmt.pct((summary.totals.red + summary.totals.yellow) / predTotal)}</Ltr> {t("actual.flagged")}
        </span>
      </div>
      <div className="actual-row">
        <span className="actual-label">{t("actual.inFile")}</span>
        <div className="stack stack-thin" aria-hidden="true">
          {seg(a.rejected, "seg-red", t("actual.rejected"))}
          {seg(a.partial, "seg-yellow", t("actual.partial"))}
          {seg(a.approved, "seg-green", t("actual.approved"))}
        </div>
        <span className="actual-num small muted">
          <Ltr>{fmt.pct(missed / known)}</Ltr> {t("actual.cut")}
        </span>
      </div>
      <ul className="legend small">
        <li><span className="swatch seg-red" aria-hidden="true" />{t("actual.rejected")} <Ltr>{fmt.num(a.rejected)}</Ltr></li>
        <li><span className="swatch seg-yellow" aria-hidden="true" />{t("actual.partial")} <Ltr>{fmt.num(a.partial)}</Ltr></li>
        <li><span className="swatch seg-green" aria-hidden="true" />{t("actual.approved")} <Ltr>{fmt.num(a.approved)}</Ltr></li>
      </ul>
    </section>
  );
}

/** The answer first: what the file needs, in one sentence and three figures. Everything else is a click away. */
export function Headline({ summary, onShowNotAssessed, onReview, onDownload, downloading }: {
  summary: BatchSummary;
  onShowNotAssessed: () => void;
  onReview: (light: "red" | "yellow") => void;
  onDownload: () => void;
  downloading: boolean;
}) {
  const t = useT();
  const fmt = useFmt();
  const { totals, amounts } = summary;
  const total = Math.max(1, totals.lines);
  const sar = (n: number) => <><Ltr>{fmt.amount(n)}</Ltr> <span className="unit">{t("kpi.sar")}</span></>;
  const needs = totals.flagged > 0;
  const priority: "red" | "yellow" | null = totals.red > 0 ? "red" : totals.yellow > 0 ? "yellow" : null;
  return (
    <section aria-labelledby="kpi-h" className={`headline ${needs ? "needs-action" : "all-clear"}`}>
      <div className="headline-top">
        <div>
          <h2 id="kpi-h" className="verdict" data-testid="verdict">
            {needs
              ? t("verdict.review", { lines: fmt.num(totals.flagged), amount: fmt.amount(amounts.flagged) })
              : t("verdict.clear")}
          </h2>
          {totals.not_assessed > 0 && (
            <p className="verdict-note">
              {t("verdict.notAssessed", { n: fmt.num(totals.not_assessed) })}{" "}
              <button type="button" className="link-btn" onClick={onShowNotAssessed}>{t("verdict.showNotAssessed")}</button>
            </p>
          )}
        </div>
        <div className="headline-actions">
          {priority && (
            <button type="button" className="btn btn-primary" data-testid="review-priority" onClick={() => onReview(priority)}>
              <Icon name="review" />{t(priority === "red" ? "batch.reviewRed" : "batch.reviewYellow", { n: fmt.num(priority === "red" ? totals.red : totals.yellow) })}
            </button>
          )}
          <button type="button" className="btn" onClick={onDownload} disabled={downloading}>
            <Icon name="download" />{downloading ? t("batch.downloading") : t("batch.download")}
          </button>
          <p className="muted small export-note">{t("batch.exportNote", { n: fmt.num(totals.lines) })}</p>
        </div>
      </div>
      <ul className="figures">
        <Kpi icon="wallet" testId="kpi-total" label={t("kpi.total")} value={sar(amounts.requested)}
          sub={t("kpi.totalSub", { lines: fmt.num(totals.lines), requests: fmt.num(totals.requests) })} />
        <Kpi icon="alert" testId="kpi-risk" tone="red" label={t("kpi.amountRisk")} value={sar(amounts.flagged)}
          sub={t("kpi.amountRiskSub", { share: fmt.pct(amounts.requested > 0 ? amounts.flagged / amounts.requested : 0) })} />
        <Kpi icon="review" testId="kpi-action" tone="yellow" label={t("kpi.action")} value={<Ltr>{fmt.num(totals.flagged)}</Ltr>}
          sub={t("kpi.actionSub", { share: fmt.pct(totals.flagged / total), red: fmt.num(totals.red), yellow: fmt.num(totals.yellow) })} />
        <Kpi icon="ready" testId="kpi-ready" tone="green" label={t("kpi.ready")} value={<Ltr>{fmt.pct(totals.green / total)}</Ltr>}
          sub={t("kpi.readySub", { n: fmt.num(totals.green) })} />
      </ul>
      <Distribution summary={summary} />
    </section>
  );
}

/** The remaining file-level numbers, for the person who wants all of them. */
export function FileNumbers({ summary }: { summary: BatchSummary }) {
  const t = useT();
  const fmt = useFmt();
  const { totals, amounts, actual } = summary;
  const sar = (n: number) => <><Ltr>{fmt.amount(n)}</Ltr> <span className="unit">{t("kpi.sar")}</span></>;
  return (
    <>
      <ul className="kpis">
        <Kpi testId="kpi-lines" label={t("kpi.lines")} value={<Ltr>{fmt.num(totals.lines)}</Ltr>}
          sub={t("kpi.linesSub", { requests: fmt.num(totals.requests) })} />
        <Kpi testId="kpi-cut" tone="yellow" label={t("kpi.expectedCut")} value={sar(amounts.expected_cut)} sub={t("kpi.expectedCutSub")} />
        <Kpi testId="kpi-na" tone="grey" label={t("kpi.notAssessed")} value={<Ltr>{fmt.num(totals.not_assessed)}</Ltr>} sub={t("kpi.notAssessedSub")} />
        <Kpi testId="kpi-borderline" tone="accent" label={t("kpi.borderline")} value={<Ltr>{fmt.num(totals.borderline)}</Ltr>} sub={t("kpi.borderlineSub")} />
        {actual && (
          <Kpi testId="kpi-actual" tone="neutral" label={t("kpi.rejected")} value={<Ltr>{fmt.num(actual.rejected)}</Ltr>}
            sub={t("kpi.rejectedSub", { partial: fmt.num(actual.partial) })} />
        )}
      </ul>
      {actual && <ActualPanel summary={summary} />}
      {!actual && summary.measured && <MeasuredCard m={summary.measured} />}
    </>
  );
}
