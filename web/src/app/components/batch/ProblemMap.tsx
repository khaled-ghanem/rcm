import { useMemo, useState } from "react";
import type { BatchSummary, GroupStat } from "../../../shared/api/client";
import { useLang, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { Ltr } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { useNameLabel } from "./names";
import { FAMILIES, ReasonTag, useFamilyName } from "../ReasonBadge";

export type FilterKey = "family" | "code" | "payer" | "service" | "department" | "light" | "q";
export type Filters = Record<FilterKey, string>;

interface RankProps {
  heading: string;
  items: GroupStat[];
  active: string;
  onSelect: (name: string) => void;
  testId: string;
}

/** Ranked horizontal bars of flagged amount; each bar is a toggle that filters the table. */
function RankBars({ heading, items, active, onSelect, testId }: RankProps) {
  const t = useT();
  const nameLabel = useNameLabel();
  const fmt = useFmt();
  const max = Math.max(1, ...items.map((i) => i.flagged_amount));
  return (
    <section className="panel rank" aria-label={heading} data-testid={testId}>
      <h3>{heading}</h3>
      {items.length === 0 ? (
        <p className="muted small">{t("where.empty")}</p>
      ) : (
        <ul className="rank-list">
          {items.map((i) => (
            <li key={i.name}>
              <button
                type="button"
                className={`rank-row${active === i.name ? " is-active" : ""}`}
                aria-pressed={active === i.name}
                aria-label={t("where.bar", { name: i.name, amount: fmt.amount(i.flagged_amount), share: fmt.pct(i.flagged_share) })}
                onClick={() => onSelect(i.name)}
              >
                <span className="rank-name" dir="auto" title={nameLabel(i.name)}>{nameLabel(i.name)}</span>
                <span className="rank-track" aria-hidden="true">
                  <span className="rank-fill" style={{ width: `${Math.max(2, (i.flagged_amount / max) * 100)}%` }} />
                </span>
                <span className="rank-label" aria-hidden="true">
                  <Ltr>{fmt.amount(i.flagged_amount)}</Ltr>
                  <span className="rank-share">{t("where.of", { flagged: fmt.num(i.flagged), lines: fmt.num(i.lines) })} (<Ltr>{fmt.pct(i.flagged_share)}</Ltr>)</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function ProblemMap({ summary, filters, onToggle, bare = false }: {
  summary: BatchSummary;
  filters: Filters;
  onToggle: (key: FilterKey, value: string) => void;
  /** Inside a disclosure that already shows the title: keep the heading for screen readers only. */
  bare?: boolean;
}) {
  const t = useT();
  return (
    <section aria-labelledby="where-h" className="block">
      <h2 id="where-h" className={bare ? "sr-only" : undefined}>{t("where.title")}</h2>
      <p className="muted small lede-tight">{t("where.lede")}</p>
      <div className="where-grid">
        <RankBars testId="rank-payer" heading={t("where.payer")} items={summary.by_payer} active={filters.payer} onSelect={(v) => onToggle("payer", v)} />
        <RankBars testId="rank-service" heading={t("where.service")} items={summary.by_service} active={filters.service} onSelect={(v) => onToggle("service", v)} />
        <RankBars testId="rank-department" heading={t("where.department")} items={summary.by_department} active={filters.department} onSelect={(v) => onToggle("department", v)} />
      </div>
    </section>
  );
}

const FIX_FIRST = 5;

export function SourceTag({ kind }: { kind: "model" | "rule" | "data" }) {
  const t = useT();
  return <span className="source-tag"><Icon name={kind} size={13} />{t(`source.${kind}`)}</span>;
}

/** The shortest path to action: the payers and the reasons that hold the most flagged money. Each row filters the table. */
export function FixFirst({ summary, filters, onToggle }: {
  summary: BatchSummary;
  filters: Filters;
  onToggle: (key: FilterKey, value: string) => void;
}) {
  const t = useT();
  const fmt = useFmt();
  const nameLabel = useNameLabel();
  const payers = summary.by_payer.filter((p) => p.flagged_amount > 0).slice(0, FIX_FIRST);
  const reasons = [...summary.reasons].sort((a, b) => b.amount - a.amount || b.lines - a.lines).slice(0, FIX_FIRST);
  const maxPayer = Math.max(1, ...payers.map((p) => p.flagged_amount));
  const maxReason = Math.max(1, ...reasons.map((r) => r.amount));
  if (payers.length === 0 && reasons.length === 0) return null;
  return (
    <section aria-labelledby="fix-h" className="block fix-first" data-testid="fix-first">
      <h2 id="fix-h">{t("fix.title")}</h2>
      <p className="muted small lede-tight">{t("fix.lede")}</p>
      <div className="fix-grid">
        <div data-testid="fix-payers">
          <h3><Icon name="payer" />{t("fix.payers")}</h3>
          <ul className="rank-list">
            {payers.map((p) => (
              <li key={p.name}>
                <button type="button" className={`rank-row${filters.payer === p.name ? " is-active" : ""}`} aria-pressed={filters.payer === p.name}
                  onClick={() => onToggle("payer", p.name)}>
                  <span className="rank-name" dir="auto" title={nameLabel(p.name)}>{nameLabel(p.name)}</span>
                  <span className="rank-track" aria-hidden="true"><span className="rank-fill" style={{ width: `${Math.max(2, (p.flagged_amount / maxPayer) * 100)}%` }} /></span>
                  <span className="rank-label">
                    <Ltr>{fmt.amount(p.flagged_amount)}</Ltr>
                    <span className="rank-share">{t("where.of", { flagged: fmt.num(p.flagged), lines: fmt.num(p.lines) })} (<Ltr>{fmt.pct(p.flagged_share)}</Ltr>)</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
        <div data-testid="fix-reasons">
          <h3><Icon name="tag" />{t("fix.reasons")}</h3>
          <ul className="rank-list">
            {reasons.map((r) => {
              const noSub = r.code === r.family;
              const key: FilterKey = noSub ? "family" : "code";
              const value = noSub ? r.family : r.code;
              const on = filters[key] === value;
              return (
                <li key={r.code}>
                  <button type="button" className={`rank-row${on ? " is-active" : ""}`} aria-pressed={on} onClick={() => onToggle(key, value)}>
                    <span className="rank-name"><ReasonTag family={r.family} code={r.code} showName={noSub} /></span>
                    <span className="rank-track" aria-hidden="true"><span className={`rank-fill fam-bg-${r.family}`} style={{ width: `${Math.max(2, (r.amount / maxReason) * 100)}%` }} /></span>
                    <span className="rank-label">
                      <Ltr>{fmt.amount(r.amount)}</Ltr>
                      <span className="rank-share">{t("fix.lines", { n: fmt.num(r.lines) })}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      </div>
    </section>
  );
}

const RULES_SHOWN = 6;

export function WhySection({ summary, filters, onToggle, bare = false }: {
  summary: BatchSummary;
  filters: Filters;
  onToggle: (key: FilterKey, value: string) => void;
  bare?: boolean;
}) {
  const t = useT();
  const { lang } = useLang();
  const fmt = useFmt();
  const familyName = useFamilyName();
  const [allRules, setAllRules] = useState(false);

  const { families, codes, byAmount } = useMemo(() => {
    const fam = new Map<string, { lines: number; amount: number }>();
    for (const r of summary.reasons) {
      const cur = fam.get(r.family) ?? { lines: 0, amount: 0 };
      cur.lines += r.lines;
      cur.amount += r.amount;
      fam.set(r.family, cur);
    }
    const order = (f: string) => {
      const i = (FAMILIES as readonly string[]).indexOf(f);
      return i < 0 ? 99 : i;
    };
    const families = [...fam.entries()]
      .map(([family, v]) => ({ family, ...v }))
      .sort((a, b) => order(a.family) - order(b.family));
    const byAmount = families.some((f) => f.amount > 0);
    const codes = [...summary.reasons].sort((a, b) => b.amount - a.amount || b.lines - a.lines);
    return { families, codes, byAmount };
  }, [summary.reasons]);

  const maxCode = Math.max(1, ...codes.map((c) => (byAmount ? c.amount : c.lines)));
  const rules = [...summary.rules].sort((a, b) => b.lines - a.lines);
  const maxRule = Math.max(1, ...rules.map((r) => r.lines));
  const shownRules = allRules ? rules : rules.slice(0, RULES_SHOWN);

  return (
    <section aria-labelledby="why-h" className="block">
      <h2 id="why-h" className={bare ? "sr-only" : undefined}>{t("why.title")}</h2>
      {summary.reasons.length === 0 && summary.rules.length === 0 ? (
        <p className="muted">{t("why.empty")}</p>
      ) : (
        <div className="why-grid">
          <section className="panel" aria-label={t("why.byFamily")} data-testid="why-families">
            <h3>{t("why.byFamily")}<SourceTag kind="model" /></h3>
            <div className="stack" aria-hidden="true">
              {families.map((f) => (
                <span key={f.family} className={`stack-seg fam-bg-${f.family}`} style={{ flexGrow: byAmount ? f.amount : f.lines }} />
              ))}
            </div>
            <ul className="legend legend-buttons">
              {families.map((f) => (
                <li key={f.family}>
                  <button
                    type="button"
                    className={`legend-btn${filters.family === f.family ? " is-active" : ""}`}
                    aria-pressed={filters.family === f.family}
                    onClick={() => onToggle("family", f.family)}
                  >
                    <span className={`swatch fam-bg-${f.family}`} aria-hidden="true" />
                    <span className="legend-name">{familyName(f.family)}</span>
                    <span className="muted small">
                      {t("why.lines", { n: fmt.num(f.lines) })} · <Ltr>{fmt.amount(f.amount)}</Ltr> {t("kpi.sar")}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            <h4>{t("why.byCode")}</h4>
            <ul className="rank-list rank-compact">
              {codes.map((c) => {
                const noSub = c.code === c.family;
                const key: FilterKey = noSub ? "family" : "code";
                const value = noSub ? c.family : c.code;
                const on = filters[key] === value;
                const v = byAmount ? c.amount : c.lines;
                return (
                  <li key={c.code}>
                    <button type="button" className={`rank-row${on ? " is-active" : ""}`} aria-pressed={on} onClick={() => onToggle(key, value)}>
                      <span className="rank-name"><ReasonTag family={c.family} code={c.code} showName={noSub} /></span>
                      <span className="rank-track" aria-hidden="true">
                        <span className={`rank-fill fam-bg-${c.family}`} style={{ width: `${Math.max(2, (v / maxCode) * 100)}%` }} />
                      </span>
                      <span className="rank-label">
                        <span className="rank-share">{t("why.lines", { n: fmt.num(c.lines) })}</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>

          <section className="panel" aria-label={t("why.rules")} data-testid="why-rules">
            <h3>{t("why.rules")}<SourceTag kind="rule" /></h3>
            {rules.length === 0 ? (
              <p className="muted small">{t("why.rulesEmpty")}</p>
            ) : (
              <>
                <ul className="rule-list">
                  {shownRules.map((r) => (
                    <li key={r.id}>
                      <span className="rule-head">
                        <span className={`fam-dot fam-${r.family}`} aria-hidden="true" />
                        <strong className="rule-id"><Ltr>{r.id}</Ltr></strong>
                        <span className="rule-title" dir="auto">{lang === "ar" && r.title_ar ? r.title_ar : r.title}</span>
                        <span className="rule-count small muted">{t("why.lines", { n: fmt.num(r.lines) })}</span>
                      </span>
                      <span className="rank-track" aria-hidden="true">
                        <span className={`rank-fill fam-bg-${r.family}`} style={{ width: `${Math.max(2, (r.lines / maxRule) * 100)}%` }} />
                      </span>
                    </li>
                  ))}
                </ul>
                {rules.length > RULES_SHOWN && (
                  <button type="button" className="btn btn-quiet" aria-expanded={allRules} onClick={() => setAllRules((v) => !v)}>
                    {allRules ? t("why.rulesLess") : t("why.rulesMore", { n: rules.length })}
                  </button>
                )}
              </>
            )}
          </section>
        </div>
      )}
    </section>
  );
}

export function qualityIssues(q: BatchSummary["quality"]): number {
  return [q.no_clinical_share > 0.3, q.unmapped_lines > 0, q.suspect_checks.length > 0, q.repeat_key_coverage < 0.8].filter(Boolean).length;
}

export function QualityStrip({ summary, onFixNames, bare = false }: { summary: BatchSummary; onFixNames: () => void; bare?: boolean }) {
  const t = useT();
  const fmt = useFmt();
  const q = summary.quality;
  // Which of the two columns that decide the model are missing or mostly empty in this file.
  const clinicalColumnNotes = (["ICDCODE", "ChiefComplains"] as const).flatMap((column) => {
    const info = summary.file?.clinical_columns?.[column];
    if (!info) return [];
    if (!info.present) return [t("quality.colMissing", { name: column })];
    return info.filled_share < 0.5 ? [t("quality.colSparse", { name: column, pct: fmt.pct(info.filled_share) })] : [];
  });
  const items = [
    {
      id: "noClinical", source: "data" as const, ok: q.no_clinical_share <= 0.3,
      label: t("quality.noClinical"), value: <Ltr>{fmt.pct(q.no_clinical_share)}</Ltr>, hint: <>{t("quality.noClinicalHint")}{clinicalColumnNotes.map((n, i) => <span key={i} className="clinical-note"> {n}</span>)}</>,
    },
    {
      id: "unmapped", source: "data" as const, ok: q.unmapped_lines === 0,
      label: t("quality.unmapped"),
      value: <>{t("quality.unmappedValue", { names: fmt.num(q.unmapped_names), lines: fmt.num(q.unmapped_lines) })}</>,
      hint: t("quality.unmappedHint"),
    },
    {
      id: "suspect", source: "rule" as const, ok: q.suspect_checks.length === 0,
      label: t("quality.suspect"),
      value: (
        <Ltr>
          {q.suspect_checks.length === 0
            ? "-"
            : q.suspect_checks.map((c) => t("quality.suspectItem", { id: c.id, pct: fmt.pct(c.share) })).join(", ")}
        </Ltr>
      ),
      hint: t("quality.suspectHint"),
    },
    {
      id: "repeat", source: "data" as const, ok: q.repeat_key_coverage >= 0.8,
      label: t("quality.repeat"), value: <Ltr>{fmt.pct(q.repeat_key_coverage)}</Ltr>, hint: t("quality.repeatHint"),
    },
  ];
  return (
    <section aria-labelledby="quality-h" className="block">
      <h2 id="quality-h" className={bare ? "sr-only" : undefined}>{t("quality.title")}</h2>
      <ul className="quality" data-testid="quality-strip">
        {items.map((i) => (
          <li key={i.id} className={`quality-item ${i.ok ? "is-ok" : "is-warn"}`} data-testid={`quality-${i.id}`}>
            <span className="quality-top">
              <span className="quality-mark" aria-hidden="true"><Icon name={i.ok ? "ok" : "warn"} size={16} /></span>
              <span className="quality-label">{i.label}</span>
              <SourceTag kind={i.source} />
            </span>
            <span className="quality-value">{i.value}</span>
            <span className="quality-state small">{i.ok ? t("quality.ok") : t("quality.check")}</span>
            <span className="quality-hint small muted">{i.hint}</span>
            {i.id === "unmapped" && !i.ok && summary.unmapped.length > 0 && (
              <button type="button" className="btn btn-quiet quality-action" onClick={onFixNames}>{t("na.fixShort")}</button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
