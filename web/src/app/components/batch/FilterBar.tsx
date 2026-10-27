import type { ReactNode } from "react";
import type { LinesView } from "../../../shared/api/client";
import { enumLabel, useT } from "../../../shared/i18n";
import { FAMILIES, useFamilyName } from "../ReasonBadge";
import { useNameLabel } from "./names";
import type { FilterKey, Filters } from "./ProblemMap";

export const EMPTY_FILTERS: Filters = { family: "", code: "", payer: "", service: "", department: "", light: "", q: "" };

const CHIP_ORDER: FilterKey[] = ["payer", "service", "department", "family", "code", "light", "q"];

interface SelectProps {
  id: string;
  label: string;
  value: string;
  options: string[];
  display?: (v: string) => string;
  onChange: (v: string) => void;
}

function FilterSelect({ id, label, value, options, display, onChange }: SelectProps) {
  const t = useT();
  const list = value && !options.includes(value) ? [value, ...options] : options;
  return (
    <div className="field filter">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{t("filter.any")}</option>
        {list.map((o) => <option key={o} value={o}>{display ? display(o) : o}</option>)}
      </select>
    </div>
  );
}

interface Props {
  view: LinesView;
  filters: Filters;
  qInput: string;
  onQInput: (v: string) => void;
  options: { payer: string[]; service: string[]; department: string[] };
  onChange: (key: FilterKey, value: string) => void;
  onClear: () => void;
}

export function FilterBar({ view, filters, qInput, onQInput, options, onChange, onClear }: Props) {
  const t = useT();
  const familyName = useFamilyName();
  const nameLabel = useNameLabel();
  const lights = view === "needs_action" ? ["red", "yellow"] : ["red", "yellow", "green", "grey"];

  const label: Record<FilterKey, string> = {
    family: t("filter.family"), code: t("filter.code"), payer: t("col.payer"), service: t("col.service"),
    department: t("col.department"), light: t("filter.light"), q: t("filter.search"),
  };
  const shown = (k: FilterKey, v: string): string =>
    k === "family" ? familyName(v) : k === "light" ? enumLabel(t, "light", v) : k === "payer" || k === "service" || k === "department" ? nameLabel(v) : v;
  const active = CHIP_ORDER.filter((k) => filters[k] !== "");

  const chips: ReactNode = active.length > 0 && (
    <div className="chip-row" role="group" aria-label={t("filter.active")}>
      <ul className="chips filter-chips">
        {active.map((k) => (
          <li key={k} className="chip chip-removable" data-testid="filter-chip">
            <span className="chip-text">
              <span className="muted">{label[k]}:</span> <span dir="auto">{shown(k, filters[k])}</span>
            </span>
            <button
              type="button"
              className="chip-x"
              aria-label={t("filter.remove", { filter: `${label[k]}: ${shown(k, filters[k])}` })}
              onClick={() => onChange(k, "")}
            >
              <span aria-hidden="true">✕</span>
            </button>
          </li>
        ))}
      </ul>
      <button type="button" className="btn btn-quiet" onClick={onClear}>{t("filter.clear")}</button>
    </div>
  );

  return (
    <div className="filters" role="search">
      <div className="filter-grid">
        <div className="field filter filter-search">
          <label htmlFor="line-search">{t("search.label")}</label>
          <input
            id="line-search"
            type="search"
            value={qInput}
            placeholder={t("search.placeholder")}
            onChange={(e) => onQInput(e.target.value)}
            autoComplete="off"
          />
        </div>
        <FilterSelect id="f-payer" label={t("col.payer")} value={filters.payer} options={options.payer} display={nameLabel} onChange={(v) => onChange("payer", v)} />
        <FilterSelect id="f-service" label={t("col.service")} value={filters.service} options={options.service} display={nameLabel} onChange={(v) => onChange("service", v)} />
        <FilterSelect id="f-department" label={t("col.department")} value={filters.department} options={options.department} display={nameLabel} onChange={(v) => onChange("department", v)} />
        <FilterSelect id="f-family" label={t("filter.family")} value={filters.family} options={[...FAMILIES]} display={familyName} onChange={(v) => onChange("family", v)} />
        {view !== "not_assessed" && (
          <FilterSelect id="f-light" label={t("filter.light")} value={filters.light} options={lights} display={(v) => enumLabel(t, "light", v)} onChange={(v) => onChange("light", v)} />
        )}
      </div>
      {chips}
    </div>
  );
}
