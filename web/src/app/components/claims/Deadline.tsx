import type { DeadlineInfo } from "../../../shared/api/claims";
import { useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";

export const saudiToday = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Riyadh", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());

export function Deadline({ date, payer = false }: { date: string; payer?: boolean }) {
  const t = useT();
  const fmt = useFmt();
  const passed = date < saudiToday();
  return <span className={passed ? "late" : undefined}>{fmt.date(date)}{passed && <> · {t(payer ? "agent.payerLate" : "deadline.overdue")}</>}</span>;
}

/** Show the source and start event without filling every table cell with explanations. */
export function RowDeadline({ row }: { row: { deadline: string | null; payer_due: string | null; deadline_info?: DeadlineInfo } }) {
  const t = useT();
  const fmt = useFmt();
  const info = row.deadline_info;
  if (row.payer_due) return <div className="deadline-cell"><Deadline date={row.payer_due} payer /><small>{t("deadline.payerTarget")}</small></div>;
  if (!row.deadline) return <span className="muted">{t("deadline.unknown")}</span>;
  return <div className="deadline-cell">
    <Deadline date={row.deadline} />
    <details className="deadline-source">
      <summary>{t(info?.estimated === false ? "deadline.documented" : "deadline.estimated")}</summary>
      <div>
        {info && <><p>{t(info.start_event === "received" ? "deadline.received" : "deadline.proxy", { date: fmt.date(info.start), days: info.days })}</p><p dir="auto">{info.reference}</p></>}
        <p>{t("deadline.note")}</p>
      </div>
    </details>
  </div>;
}
