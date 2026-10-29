import type { Issue, Risk } from "../../../shared/api/worklist";
import { enumLabel, useT, type Translator } from "../../../shared/i18n";
import { makeFmt } from "../../../shared/i18n/format";

/** The request's risk: red-toned "expected rejection", amber "needs attention", blue "does not need PA". */
export function RiskDot({ risk }: { risk: Risk }) {
  return <span className={`risk-dot risk-${risk}`} aria-hidden="true" />;
}

export function RiskPill({ risk }: { risk: Risk }) {
  const t = useT();
  return <span className={`pill risk-pill-${risk}`}>{enumLabel(t, "risk", risk)}</span>;
}

/** Where an issue comes from and how far to trust it: the measured precision behind it, never a bare claim. */
export function sourceLabel(t: Translator, issue: Issue): string {
  const pct = (p: number | null | undefined) => (p == null ? null : makeFmt(t.lang).pct(p));
  if (issue.source === "model") {
    const p = pct(issue.precision);
    return p ? t("worklist.source.model", { precision: p }) : t("worklist.source.modelPlain");
  }
  if (issue.source === "check") return t("worklist.source.check");
  if (issue.pack === "national") return t("worklist.source.national");
  const pack = enumLabel(t, "pack", issue.pack);
  const p = pct(issue.precision);
  return p ? t("worklist.source.rule", { pack, precision: p }) : t("worklist.source.ruleUnmeasured", { pack });
}

/** The pill style of an issue's source: deep blue for official rules, teal for what the hospital's history taught. */
export function SourcePill({ issue }: { issue: Issue }) {
  const t = useT();
  const kind = issue.source === "rule" && issue.pack === "national" ? "national" : "learned";
  return <span className={`pill source-${kind}`}>{sourceLabel(t, issue)}</span>;
}
