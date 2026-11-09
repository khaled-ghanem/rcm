import { useEffect, useRef, type KeyboardEvent, type ReactNode } from "react";

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';

interface Props {
  onClose: () => void;
  /** id of the element that names the dialog (the title inside `children`). */
  labelledBy: string;
  testId: string;
  /** What the header shows besides the close button (status, row number...). */
  head: ReactNode;
  /** Extra header buttons shown before the close button (previous / next). */
  nav?: ReactNode;
  closeLabel: string;
  /** Where focus goes when the drawer closes; the element that had focus before is the fallback. */
  restoreTo?: () => HTMLElement | null;
  /** When this changes the body scrolls back to the top (another line is shown). */
  scrollKey?: unknown;
  /** Twice as wide: the claims physician's split screen (the paper beside the checklist). */
  wide?: boolean;
  /** The decisions (approve, send, ask...): a footer that stays in view while the body scrolls. */
  footer?: ReactNode;
  children: ReactNode;
}

/** The side drawer every detail view uses: Esc closes it, Tab stays inside it, and focus goes back where it came from.
 * Header (status, close), body (scrolls), footer (the decisions, always in view), as side panels are built. */
export function DrawerShell({ onClose, labelledBy, testId, head, nav, closeLabel, restoreTo, scrollKey, wide = false, footer, children }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  const restoreRef = useRef(restoreTo);
  restoreRef.current = restoreTo;

  useEffect(() => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const priorOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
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
      document.body.style.overflow = priorOverflow;
      const target = restoreRef.current?.() ?? opener.current;
      if (target && target.isConnected) target.focus();
    };
  }, []);

  useEffect(() => {
    root.current?.querySelector(".drawer-body")?.scrollTo?.({ top: 0 });
  }, [scrollKey]);

  function trap(e: KeyboardEvent) {
    if (e.key !== "Tab" || !root.current) return;
    // Closed native disclosures retain their children in the DOM. Only their summary can receive focus.
    const closed = [...root.current.querySelectorAll<HTMLDetailsElement>("details:not([open])")];
    const items = [...root.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((element) =>
      !element.matches(":disabled") && !element.closest("[hidden], [inert]") && closed.every((detail) => !detail.contains(element) || detail.querySelector(":scope > summary")?.contains(element)));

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

  return (
    <div className="drawer-layer">
      <div className="drawer-backdrop" onClick={onClose} aria-hidden="true" />
      <div ref={root} className={`drawer${wide ? " drawer-wide" : ""}`} role="dialog" aria-modal="true" aria-labelledby={labelledBy} tabIndex={-1} onKeyDown={trap} data-testid={testId}>
        <header className="drawer-head">
          <div className="drawer-status">{head}</div>
          <div className="drawer-nav">
            {nav}
            <button type="button" className="btn btn-quiet" onClick={onClose} aria-label={closeLabel}>
              <span aria-hidden="true">{"✕"}</span>
            </button>
          </div>
        </header>
        <div className="drawer-body">{children}</div>
        {footer && <footer className="drawer-foot">{footer}</footer>}
      </div>
    </div>
  );
}
