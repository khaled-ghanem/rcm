import { useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";

/** The hospital's deadline to answer a denial (marked once it has passed: the window may be gone), or, with `payer`,
 * the date the payer must answer by (marked once late: the hospital can escalate). */
export function Deadline({ date, payer = false }: { date: string; payer?: boolean }) {
  const t = useT();
  const fmt = useFmt();
  const passed = date < new Date().toISOString().slice(0, 10);
  const text = payer ? t("agent.payerDue", { date: fmt.date(date) }) : fmt.date(date);
  return <span className={passed ? "late" : undefined}>{text}{passed && <> · {t(payer ? "agent.payerLate" : "agent.deadlinePassed")}</>}</span>;
}

/** The date that matters for a queue row: the payer's answer when a package was sent, else the hospital's deadline. */
export function RowDeadline({ row }: { row: { deadline: string | null; payer_due: string | null } }) {
  if (row.payer_due) return <Deadline date={row.payer_due} payer />;
  return row.deadline ? <Deadline date={row.deadline} /> : <>-</>;
}
