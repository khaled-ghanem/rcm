import { useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { Icon } from "../../shared/components/Icon";
import { useT } from "../../shared/i18n";
import { downloadTemplate, TEMPLATES, type FileType } from "../../shared/templates";

/**
 * Where a service takes its own file (each service has its own intake; nothing is uploaded "for the platform"). Open
 * and large while the service has nothing to work on; once it has, a one-line bar that says what is loaded and opens
 * again for another file. The service header's main button links to `#<id>`, which opens and shows it.
 */
export function IntakeCard({ id = "intake", step, title, lede, summary, hasData, template, children, testId }: {
  id?: string;
  /** "1": the first of the service's steps (the worklist below is the second). */
  step?: string;
  title: string;
  lede?: ReactNode;
  /** What is loaded now, for the closed bar. */
  summary?: ReactNode;
  /** Something is loaded: start closed. */
  hasData: boolean;
  template?: FileType;
  children: ReactNode;
  testId?: string;
}) {
  const t = useT();
  const { hash } = useLocation();
  const [open, setOpen] = useState(!hasData);
  const box = useRef<HTMLElement>(null);

  useEffect(() => { setOpen(!hasData); }, [hasData]);
  useEffect(() => {
    if (hash !== `#${id}`) return;
    setOpen(true);
    box.current?.scrollIntoView?.({ block: "start" });
  }, [hash, id]);

  return (
    <section ref={box} id={id} className={`intake${open ? " is-open" : ""}`} aria-labelledby={`${id}-h`} data-testid={testId ?? id}>
      <div className="intake-bar">
        {step && <span className="intake-step" aria-hidden="true">{step}</span>}
        <div className="intake-text">
          <h2 id={`${id}-h`}>{title}</h2>
          {!open && summary && <p className="intake-summary">{summary}</p>}
        </div>
        <div className="intake-actions">
          {open && template && (
            <button type="button" className="btn btn-sm btn-quiet" onClick={() => downloadTemplate(template)}>
              <Icon name="download" size={16} />{t("up.template")}
            </button>
          )}
          {hasData && (
            <button type="button" className="btn btn-sm" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
              {open ? <><Icon name="close" size={16} />{t("intake.close")}</> : <><Icon name="upload" size={16} />{t("intake.another")}</>}
            </button>
          )}
        </div>
      </div>
      {open && (
        <div className="intake-body">
          {lede && <p className="intake-lede">{lede}</p>}
          {template && (
            <p className="muted small intake-columns">
              {t("up.required")}: {TEMPLATES[template].columns.slice(0, TEMPLATES[template].required).map((c, i) => (
                <span key={c}>{i > 0 && ", "}<code dir="ltr">{c}</code></span>
              ))}
            </p>
          )}
          {children}
        </div>
      )}
    </section>
  );
}
