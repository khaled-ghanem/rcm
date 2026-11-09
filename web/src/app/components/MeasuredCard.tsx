import type { Measured } from "../../shared/api/client";
import { Icon } from "../../shared/components/Icon";
import { useT } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";

const HOLDOUT_MONTHS = 3; // the model's hold-out is the last three healthy months of its history (docs/services/prior_auth.md)

/**
 * The model's real hold-out, shown in a synthetic tenant where comparing the model with drawn-at-random payer answers
 * would say nothing (docs/DECISIONS.md: real numbers only, with their source).
 */
export function MeasuredCard({ m, testId = "measured" }: { m: Measured; testId?: string }) {
  const t = useT();
  const fmt = useFmt();
  return (
    <section className="panel measured" aria-labelledby={`${testId}-h`} data-testid={testId}>
      <h3 id={`${testId}-h`}><Icon name="quality" size={18} /> {t("measured.title")}</h3>
      <p>{t("measured.body", { months: HOLDOUT_MONTHS, lines: fmt.num(m.lines), precision: fmt.pct(m.precision),
        recall: fmt.pct(m.recall), alerts: fmt.pct(m.alert_share) })}</p>
      <p className="muted small">{t("measured.note")}</p>
    </section>
  );
}
