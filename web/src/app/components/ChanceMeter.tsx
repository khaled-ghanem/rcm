import { useT } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";
import { Ltr } from "../../shared/components/Common";

/** Chance of a cut as a number and a bar, so 34% and 37% visibly read as nearly the same. */
export function ChanceMeter({ p, compact = false }: { p: number | null | undefined; compact?: boolean }) {
  const t = useT();
  const fmt = useFmt();
  if (p == null) return <span className="muted">-</span>;
  const clamped = Math.min(1, Math.max(0, p));
  const level = clamped >= 0.6 ? "high" : clamped >= 0.35 ? "mid" : "low";
  return (
    <span className={`chance${compact ? " chance-compact" : ""}`}>
      <Ltr>{Math.round(clamped * 100)}%</Ltr>
      <span
        className={`meter meter-${level}`}
        role="meter"
        aria-label={t("result.pCut")}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(clamped * 100)}
        aria-valuetext={fmt.pct(clamped)}
      >
        <span className="meter-fill" style={{ width: `${clamped * 100}%` }} />
      </span>
    </span>
  );
}
