import { useRef, type ReactNode } from "react";
import type { BatchLine } from "../../../shared/api/client";
import { useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ChanceMeter } from "../ChanceMeter";
import { DrawerShell } from "../DrawerShell";
import { Ltr } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";
import { SourceTag } from "./ProblemMap";
import { useLineAdvice } from "./useLineAdvice";
import { ReasonBadge } from "../ReasonBadge";
import { TrafficLight } from "../TrafficLight";

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function List({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <>
      <h4>{title}</h4>
      <ul>{items.map((b, i) => <li key={i} dir="auto">{b}</li>)}</ul>
    </>
  );
}

interface Props {
  batchId: string;
  line: BatchLine;
  hasPrev: boolean;
  hasNext: boolean;
  onPrev: () => void;
  onNext: () => void;
  onClose: () => void;
}

/** Side drawer with the full explanation of one line. Esc closes it and focus returns to the row. */
export function LineDrawer({ batchId, line, hasPrev, hasNext, onPrev, onNext, onClose }: Props) {
  const t = useT();
  const fmt = useFmt();
  const rowRef = useRef(line.row);
  rowRef.current = line.row;

  const ex = line.explanation;
  const { status: adviceStatus, advice } = useLineAdvice(batchId, line);
  const raising = (line.factors ?? []).filter((f) => f.direction === "up");
  const changeable = raising.filter((f) => f.kind === "actionable");
  const background = raising.filter((f) => f.kind !== "actionable");
  const assessed = line.assessment !== "not_assessed";
  const steps = ex && ex.next_steps.length > 0 ? ex.next_steps : line.advice;
  const title = ex?.headline || line.service_label || line.service_name || t("drawer.label");

  return (
    <DrawerShell
      onClose={onClose}
      labelledBy="drawer-title"
      testId="line-drawer"
      closeLabel={t("drawer.close")}
      scrollKey={line.row}
      restoreTo={() => document.querySelector<HTMLElement>(`tr[data-row="${rowRef.current}"]`)}
      head={
        <>
          <TrafficLight light={line.light} />
          {assessed && line.borderline && <span className="badge badge-neutral">{t("result.borderline")}</span>}
          <span className="muted small">{t("drawer.row", { row: fmt.num(line.row) })}</span>
        </>
      }
      nav={
        <>
          <button type="button" className="btn btn-quiet" disabled={!hasPrev} onClick={onPrev} aria-label={t("drawer.prev")}>
            <span aria-hidden="true">{"‹"}</span>
          </button>
          <button type="button" className="btn btn-quiet" disabled={!hasNext} onClick={onNext} aria-label={t("drawer.next")}>
            <span aria-hidden="true">{"›"}</span>
          </button>
        </>
      }
    >
          <h3 id="drawer-title" className="drawer-title" dir="auto">{title}</h3>

          <section className="drawer-section" aria-labelledby="ds-claim">
            <h4 id="ds-claim"><Icon name="claim" />{t("drawer.sec.claim")}</h4>
            <dl className="facts facts-grid" data-testid="drawer-facts">
              <Fact label={t("col.service")}>
                <span dir="auto">{line.service_label ?? line.service_name ?? "-"}</span>
                {line.service_code && <> <span className="muted small"><Ltr>{line.service_code}</Ltr></span></>}
              </Fact>
              <Fact label={t("col.payer")}><span dir="auto">{line.payer_label ?? line.payer}</span></Fact>
              <Fact label={t("col.department")}><span dir="auto">{line.department_label ?? line.department ?? "-"}</span></Fact>
              <Fact label={t("detail.category")}><span dir="auto">{line.category_label ?? line.service_category ?? "-"}</span></Fact>
              <Fact label={t("detail.amount")}><Ltr>{fmt.amount(line.amount)}</Ltr> {t("kpi.sar")}</Fact>
              <Fact label={t("detail.quantity")}>{line.quantity == null ? "-" : <Ltr>{fmt.num(line.quantity)}</Ltr>}</Fact>
              <Fact label={t("detail.date")}>{line.service_date ? <Ltr>{fmt.date(line.service_date)}</Ltr> : "-"}</Fact>
              <Fact label={t("detail.request")}><Ltr>{line.request_id || "-"}</Ltr></Fact>
            </dl>
          </section>

          <section className="drawer-section" aria-labelledby="ds-risk">
            <h4 id="ds-risk"><Icon name="risk" />{t("drawer.sec.risk")}<SourceTag kind="model" /></h4>
            {assessed ? (
              <>
                <div className="drawer-risk">
                  <div>
                    <span className="muted small">{t("result.pCut")}</span>
                    <div className="drawer-meter"><ChanceMeter p={line.p_cut} /></div>
                  </div>
                  {line.reason_family && <ReasonBadge family={line.reason_family} code={line.reason_code} />}
                </div>
                <p className="muted small">{t("drawer.riskNote")}</p>
              </>
            ) : (
              <p className="muted">{t("drawer.notAssessed")}</p>
            )}
          </section>

          {line.payer_memory && (
            <section className="drawer-section" aria-labelledby="ds-memory" data-testid="drawer-memory">
              <h4 id="ds-memory"><Icon name="payer" />{t("drawer.sec.memory")}<SourceTag kind="data" /></h4>
              <p>{t("memory.body", { payer: line.payer_label ?? line.payer, rate: fmt.pct(line.payer_memory.rate),
                lines: fmt.num(line.payer_memory.lines), from: line.payer_memory.from_month ?? "-", to: line.payer_memory.to_month ?? "-" })}</p>
              {line.payer_memory.codes.length > 0 && (
                <p className="small">{t("memory.codes", { codes: line.payer_memory.codes.map((c) => `${c.code} (${fmt.pct(c.share)})`).join(t.lang === "ar" ? "، " : ", ") })}</p>
              )}
              <p className="muted small">{t("memory.note")}</p>
            </section>
          )}

          <section className="drawer-section" aria-labelledby="ds-why">
            <h4 id="ds-why"><Icon name="info" />{t("drawer.sec.why")}</h4>
            {ex && ex.bullets.length > 0 && (
              <>
                <h5><Icon name="model" size={14} />{t("source.model")}</h5>
                <ul>{ex.bullets.map((b, i) => <li key={i} dir="auto">{b}</li>)}</ul>
              </>
            )}
            {changeable.length > 0 && (
              <>
                <h5 data-testid="why-changeable"><Icon name="model" size={14} />{t("drawer.changeable")}</h5>
                <ul>{changeable.map((f, i) => <li key={i} dir="auto">{f.label}{f.detail ? <> (<Ltr>{f.detail}</Ltr>)</> : null}</li>)}</ul>
              </>
            )}
            {background.length > 0 && (
              <>
                <h5 data-testid="why-context"><Icon name="info" size={14} />{t("drawer.context")}</h5>
                <ul>{background.map((f, i) => <li key={i} dir="auto">{f.label}{f.detail ? <> (<Ltr>{f.detail}</Ltr>)</> : null}</li>)}</ul>
              </>
            )}
            {line.rules.length > 0 && (
              <>
                <h5><Icon name="rule" size={14} />{t("source.rule")}: {t("result.rulesFired")}</h5>
                <ul className="rules-fired">
                  {line.rules.map((r) => (
                    <li key={r.id}>
                      <strong><Ltr>{r.id}</Ltr></strong>: <span dir="auto">{r.message}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
            {line.notes.length > 0 && (
              <>
                <h5><Icon name="data" size={14} />{t("source.data")}: {t("drawer.notes")}</h5>
                <ul>{line.notes.map((b, i) => <li key={i} dir="auto">{b}</li>)}</ul>
              </>
            )}
            {!(ex && ex.bullets.length > 0) && line.rules.length === 0 && line.notes.length === 0 && (
              <p className="muted">{ex ? t("drawer.whyNone") : t("drawer.noExplanation")}</p>
            )}
            {ex && <List title={t("result.caveats")} items={ex.caveats} />}
          </section>

          <section className="drawer-section" aria-labelledby="ds-action">
            <h4 id="ds-action"><Icon name="arrow" flip />{t("drawer.sec.action")}</h4>
            {adviceStatus === "loading" && <p className="muted small" role="status" data-testid="advice-loading">{t("advice.loading")}</p>}
            {advice?.source === "llm" && (
              <div className="advice-llm" data-testid="advice-llm">
                <p className="advice-headline" dir="auto">{advice.headline}</p>
                <ul>{advice.steps.map((b, i) => <li key={i} dir="auto">{b}</li>)}</ul>
                {advice.why.length > 0 && (
                  <>
                    <h5>{t("advice.why")}</h5>
                    <ul>{advice.why.map((b, i) => <li key={i} dir="auto">{b}</li>)}</ul>
                  </>
                )}
                <p className="muted small"><Icon name="model" size={13} /> {t("advice.ai")}</p>
              </div>
            )}
            {advice?.source === "llm" && steps.length > 0 && <h5>{t("advice.standard")}</h5>}
            {steps.length > 0 ? (
              <ul>{steps.map((b, i) => <li key={i} dir="auto">{b}</li>)}</ul>
            ) : (
              <p className="muted">{t("drawer.noAction")}</p>
            )}
          </section>

          <section className="drawer-section" aria-labelledby="ds-outcome">
            <h4 id="ds-outcome"><Icon name="outcome" />{t("drawer.sec.outcome")}</h4>
            <p className="unavailable" data-testid="outcome-unavailable">{t("drawer.outcomeUnavailable")}</p>
          </section>
          {ex?.footer && <p className="muted small" dir="auto">{ex.footer}</p>}
    </DrawerShell>
  );
}
