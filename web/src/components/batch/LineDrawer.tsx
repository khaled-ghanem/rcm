import { useEffect, useRef, type KeyboardEvent, type ReactNode } from "react";
import type { BatchLine } from "../../api/client";
import { useT } from "../../i18n";
import { useFmt } from "../../i18n/format";
import { ChanceMeter } from "../ChanceMeter";
import { Ltr } from "../Common";
import { Icon } from "../Icon";
import { SourceTag } from "./ProblemMap";
import { ReasonBadge } from "../ReasonBadge";
import { TrafficLight } from "../TrafficLight";

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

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
  line: BatchLine;
  hasPrev: boolean;
  hasNext: boolean;
  onPrev: () => void;
  onNext: () => void;
  onClose: () => void;
}

/** Side drawer with the full explanation of one line. Esc closes it and focus returns to the row. */
export function LineDrawer({ line, hasPrev, hasNext, onPrev, onNext, onClose }: Props) {
  const t = useT();
  const fmt = useFmt();
  const root = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const rowRef = useRef(line.row);
  rowRef.current = line.row;
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  // Remember what had focus, move focus into the drawer, and give it back on close.
  useEffect(() => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    root.current?.focus();
    const onDoc = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        closeRef.current();
      }
    };
    document.addEventListener("keydown", onDoc);
    return () => {
      document.removeEventListener("keydown", onDoc);
      const row = document.querySelector<HTMLElement>(`tr[data-row="${rowRef.current}"]`);
      const target = row ?? opener.current;
      if (target && target.isConnected) target.focus();
    };
  }, []);

  // Moving to another line keeps focus inside the drawer and scrolls to the top.
  useEffect(() => {
    root.current?.querySelector(".drawer-body")?.scrollTo?.({ top: 0 });
  }, [line.row]);

  function trap(e: KeyboardEvent) {
    if (e.key !== "Tab" || !root.current) return;
    const items = [...root.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
    if (items.length === 0) return;
    const first = items[0];
    const last = items[items.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || active === root.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && active === last) {
      e.preventDefault();
      first.focus();
    }
  }

  const ex = line.explanation;
  const assessed = line.assessment !== "not_assessed";
  const steps = ex && ex.next_steps.length > 0 ? ex.next_steps : line.advice;
  const title = ex?.headline || line.service_name || t("drawer.label");

  return (
    <div className="drawer-layer">
      <div className="drawer-backdrop" onClick={onClose} aria-hidden="true" />
      <div
        ref={root}
        className="drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="drawer-title"
        tabIndex={-1}
        onKeyDown={trap}
        data-testid="line-drawer"
      >
        <header className="drawer-head">
          <div className="drawer-status">
            <TrafficLight light={line.light} />
            {assessed && line.borderline && <span className="badge badge-neutral">{t("result.borderline")}</span>}
            <span className="muted small">{t("drawer.row", { row: fmt.num(line.row) })}</span>
          </div>
          <div className="drawer-nav">
            <button type="button" className="btn btn-quiet" disabled={!hasPrev} onClick={onPrev} aria-label={t("drawer.prev")}>
              <span aria-hidden="true">{"‹"}</span>
            </button>
            <button type="button" className="btn btn-quiet" disabled={!hasNext} onClick={onNext} aria-label={t("drawer.next")}>
              <span aria-hidden="true">{"›"}</span>
            </button>
            <button type="button" className="btn btn-quiet" onClick={onClose} aria-label={t("drawer.close")}>
              <span aria-hidden="true">{"✕"}</span>
            </button>
          </div>
        </header>
        <div className="drawer-body">
          <h3 id="drawer-title" className="drawer-title" dir="auto">{title}</h3>

          <section className="drawer-section" aria-labelledby="ds-claim">
            <h4 id="ds-claim"><Icon name="claim" />{t("drawer.sec.claim")}</h4>
            <dl className="facts facts-grid" data-testid="drawer-facts">
              <Fact label={t("col.service")}>
                <span dir="auto">{line.service_name ?? "-"}</span>
                {line.service_code && <> <span className="muted small"><Ltr>{line.service_code}</Ltr></span></>}
              </Fact>
              <Fact label={t("col.payer")}><span dir="auto">{line.payer}</span></Fact>
              <Fact label={t("col.department")}><span dir="auto">{line.department ?? "-"}</span></Fact>
              <Fact label={t("detail.category")}><span dir="auto">{line.service_category ?? "-"}</span></Fact>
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

          <section className="drawer-section" aria-labelledby="ds-why">
            <h4 id="ds-why"><Icon name="info" />{t("drawer.sec.why")}</h4>
            {ex && ex.bullets.length > 0 && (
              <>
                <h5><Icon name="model" size={14} />{t("source.model")}</h5>
                <ul>{ex.bullets.map((b, i) => <li key={i} dir="auto">{b}</li>)}</ul>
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
        </div>
      </div>
    </div>
  );
}
