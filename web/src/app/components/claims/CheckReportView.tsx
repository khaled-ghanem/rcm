import type { CheckReport } from "../../../shared/api/claims";
import { enumLabel, useLang, useNameIn, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Ltr } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";

const VERDICT_CLASS = { fix: "light-red", review: "light-yellow", ready: "light-green" } as const;

/**
 * The check of one claim: verdict, what to fix first, every item with its problems (and its risk once the model has
 * learned from the organization's own answers; until then no number is shown), and what was not checked.
 */
export function CheckReportView({ report }: { report: CheckReport }) {
  const t = useT();
  const nameIn = useNameIn();
  const { lang } = useLang();
  const fmt = useFmt();
  const text = (x: { text_en: string; text_ar: string }) => (lang === "ar" ? x.text_ar : x.text_en);
  const s = report.summary;
  const verdict = report.verdict === "fix"
    ? t("check.verdict.fix", { n: fmt.num(s.problems.high) })
    : report.verdict === "review" ? t("check.verdict.review", { n: fmt.num(s.problems.medium) }) : t("check.verdict.ready");
  const showRisk = report.items.some((i) => i.risk);
  const headLabel = (head: string | null) => {
    const h = head ? report.model?.heads[head] : undefined;
    return h ? (lang === "ar" ? h.label_ar : h.label_en) : null;
  };
  return (
    <section className="check-report" aria-labelledby="check-verdict" data-testid="check-report">
      <p id="check-verdict" className={`light ${VERDICT_CLASS[report.verdict]} check-verdict`} data-testid="check-verdict">
        <span className="light-dot" aria-hidden="true"><Icon name={report.verdict === "ready" ? "ok" : "alert"} size={14} /></span>
        {verdict}
      </p>
      <p className="muted small">
        <Ltr>{report.claim_ref}</Ltr> · <span dir="auto">{nameIn(report.payer, report.payer_ar)}</span> · {t("check.asOf", { date: fmt.date(report.as_of) })}{" "}
        {report.contract ? t("check.contract", { ref: report.contract }) : t("check.noContract")}
      </p>
      <ul className="kpis" data-testid="check-kpis">
        <li className="kpi kpi-accent"><span className="kpi-label">{t("check.kpi.billed")}</span><span className="kpi-value"><Ltr>{fmt.amount(s.billed)}</Ltr> <small>{t("kpi.sar")}</small></span></li>
        <li className="kpi kpi-red"><span className="kpi-label">{t("check.kpi.blocked")}</span><span className="kpi-value"><Ltr>{fmt.amount(s.amount_blocked)}</Ltr> <small>{t("kpi.sar")}</small></span></li>
        {s.expected_cut != null && (
          <li className="kpi kpi-yellow"><span className="kpi-label">{t("check.kpi.expected")}</span><span className="kpi-value"><Ltr>{fmt.amount(s.expected_cut)}</Ltr> <small>{t("kpi.sar")}</small></span><span className="kpi-sub">{t("check.kpi.expectedSub")}</span></li>
        )}
      </ul>

      {report.fix_first.length > 0 && (
        <>
          <h3>{t("check.fixFirst")}</h3>
          <ol className="fix-list" data-testid="check-fix-first">
            {report.fix_first.map((p, i) => (
              <li key={`${p.seq}-${p.code}-${i}`}>
                <span className={`status-chip sev-${p.severity}`}>{enumLabel(t, "severity", p.severity)}</span>{" "}
                <span className="muted">{t("pkg.item", { seq: p.seq })} · <Ltr>{p.code}</Ltr> · <Ltr>{fmt.amount(p.amount)}</Ltr> {t("kpi.sar")}</span>
                <div dir="auto">{text(p)}</div>
              </li>
            ))}
          </ol>
        </>
      )}

      <h3>{t("check.itemsTitle")}</h3>
      <div className="table-wrap">
        <table data-testid="check-items">
          <thead>
            <tr>
              <th>{t("check.col.item")}</th><th>{t("check.col.service")}</th><th className="num">{t("check.col.amount")}</th>
              {showRisk && <th>{t("check.col.risk")}</th>}<th>{t("check.col.problems")}</th>
              {report.stored && report.items.some((i) => i.outcome) && <th>{t("check.col.outcome")}</th>}
            </tr>
          </thead>
          <tbody>
            {report.items.map((item) => (
              <tr key={item.seq} data-testid="check-item">
                <td><Ltr>{item.seq}</Ltr></td>
                <td><Ltr>{item.service_code}</Ltr> <span className="muted" dir="auto">{item.service_name}</span></td>
                <td className="num"><Ltr>{fmt.amount(item.amount)}</Ltr></td>
                {showRisk && (
                  <td>
                    {item.risk ? (
                      <>
                        <Ltr>{fmt.pct(item.risk.p_cut)}</Ltr>
                        {headLabel(item.risk.reason) && <span className="muted small"> · {t("check.riskReason", { head: headLabel(item.risk.reason) ?? "" })}</span>}
                      </>
                    ) : "-"}
                  </td>
                )}
                <td>
                  {item.problems.length === 0 ? <span className="muted">{t("check.noProblems")}</span> : (
                    <ul className="plain">
                      {item.problems.map((p, i) => (
                        <li key={`${p.code}-${i}`}><span className={`status-chip sev-${p.severity}`}><Ltr>{p.code}</Ltr></span> <span dir="auto">{text(p)}</span></li>
                      ))}
                    </ul>
                  )}
                </td>
                {report.stored && report.items.some((i) => i.outcome) && (
                  <td>{item.outcome ? <>{enumLabel(t, "outcome", item.outcome.outcome)}{item.outcome.reason_codes.length > 0 && <> · <Ltr>{item.outcome.reason_codes.join(", ")}</Ltr></>}</> : "-"}</td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {report.notes.length > 0 && (
        <>
          <h3>{t("check.notes")}</h3>
          <ul className="notes" data-testid="check-notes">
            {report.notes.map((n) => <li key={n.key} dir="auto"><Icon name="info" size={16} /> {text(n)}</li>)}
          </ul>
        </>
      )}
    </section>
  );
}
