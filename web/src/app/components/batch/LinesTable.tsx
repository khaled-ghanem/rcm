import type { KeyboardEvent } from "react";
import type { BatchLine, LinesSort } from "../../../shared/api/client";
import { useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ChanceMeter } from "../ChanceMeter";
import { Ltr } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { ReasonTag } from "../ReasonBadge";
import { TrafficLight } from "../TrafficLight";

export interface SortState {
  sort: LinesSort;
  order: "asc" | "desc";
}

interface Props {
  lines: BatchLine[];
  sort: SortState;
  onSort: (key: LinesSort) => void;
  onOpen: (index: number) => void;
  loading: boolean;
}

export function LinesTable({ lines, sort, onSort, onOpen, loading }: Props) {
  const t = useT();
  const fmt = useFmt();

  const header = (key: LinesSort, label: string, cls?: string) => {
    const on = sort.sort === key;
    return (
      <th scope="col" className={cls} aria-sort={on ? (sort.order === "asc" ? "ascending" : "descending") : "none"}>
        <button type="button" className="sort-btn" onClick={() => onSort(key)} aria-label={t("sort.by", { column: label })}>
          {label}
          <span className="sort-ind" aria-hidden="true">{on ? (sort.order === "asc" ? "▲" : "▼") : "↕"}</span>
        </button>
      </th>
    );
  };

  function onKey(e: KeyboardEvent<HTMLTableRowElement>, i: number) {
    if (e.target !== e.currentTarget) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onOpen(i);
    }
  }

  return (
    <div className={`table-wrap lines-wrap${loading ? " is-loading" : ""}`} aria-busy={loading}>
      <table className="lines-table" data-testid="lines-table">
        <caption className="sr-only">{t("table.caption")}</caption>
        <thead>
          <tr>
            <th scope="col" className="c-light">{t("col.light")}</th>
            {header("service", t("col.service"), "c-service")}
            {header("payer", t("col.payer"), "c-payer")}
            {header("department", t("col.department"), "c-dept")}
            {header("amount", t("col.amount"), "num c-amount")}
            {header("p_cut", t("col.chance"), "c-chance")}
            <th scope="col" className="c-reason">{t("col.reason")}</th>
            <th scope="col" className="c-open"><span className="sr-only">{t("col.details")}</span></th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l, i) => (
            <tr
              key={l.row}
              className="line-row"
              data-row={l.row}
              data-testid="line-row"
              tabIndex={0}
              onClick={() => onOpen(i)}
              onKeyDown={(e) => onKey(e, i)}
            >
              <td className="cell-light c-light">
                <TrafficLight light={l.light} />
                {l.assessment !== "not_assessed" && l.borderline && <span className="badge badge-neutral badge-sm">{t("result.borderline")}</span>}
              </td>
              <td className="cell-service c-service">
                <span className="cell-main" dir="auto">{l.service_label ?? l.service_name ?? "-"}</span>
                <span className="muted small cell-ids">
                  {l.service_code && <Ltr>{l.service_code}</Ltr>}
                  {l.request_id && <Ltr>{l.request_id}</Ltr>}
                </span>
              </td>
              <td className="c-payer" dir="auto">{l.payer_label ?? l.payer}</td>
              <td className="c-dept" dir="auto">{l.department_label ?? l.department ?? "-"}</td>
              <td className="num c-amount"><Ltr>{fmt.amount(l.amount)}</Ltr></td>
              <td className="cell-chance c-chance">{l.assessment === "not_assessed" ? <span className="muted">-</span> : <ChanceMeter p={l.p_cut} compact />}</td>
              <td className="c-reason">{l.assessment === "not_assessed" ? <span className="muted">-</span> : <ReasonTag family={l.reason_family} code={l.reason_code} />}</td>
              <td className="c-open">
                <button type="button" className="btn btn-quiet open-btn" aria-label={t("table.open", { row: fmt.num(l.row) })}
                  onClick={(e) => { e.stopPropagation(); onOpen(i); }}>
                  {t("table.openLabel")}<Icon name="chevron" size={16} flip />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
