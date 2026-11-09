import { useEffect, useRef, useState, type CSSProperties, type FC, type ReactNode } from "react";
import { Icon } from "../../shared/components/Icon";
import { ServiceGlyph } from "../../shared/components/ServiceGlyph";
import { useT, type MsgKey } from "../../shared/i18n";
import type { Product } from "../../shared/products";

/*
 * The hero's moving screenshot: each service's screen in a few seconds, drawn in HTML (sharp at any size, in both
 * languages and both schemes, a few kilobytes; a GIF or a video would be none of these). Denial Recovery comes first and
 * stays longest, the core of the platform; the tabs show the others and let a visitor jump to one. It pauses under the
 * pointer, off screen and in a hidden tab, and with reduced motion it stands still on each scene's finished state.
 * Every line is an illustration with synthetic data, and says so.
 */

const SCENES: { id: Product; ms: number }[] = [
  { id: "recovery", ms: 9500 },
  { id: "documentation", ms: 6000 },
  { id: "prior_auth", ms: 5500 },
  { id: "claims", ms: 5500 },
  { id: "insights", ms: 5500 },
];

/** An element that arrives `at` seconds into its scene. */
function In({ at, className = "", children }: { at: number; className?: string; children: ReactNode }) {
  return <div className={`tour-in ${className}`} style={{ "--d": `${at}s` } as CSSProperties}>{children}</div>;
}

function Chip({ at, tone, children }: { at: number; tone: "green" | "yellow" | "red" | "grey" | "accent"; children: ReactNode }) {
  return <span className={`tour-chip tour-pop is-${tone}`} style={{ "--d": `${at}s` } as CSSProperties}>{children}</span>;
}

function Recovery() {
  const t = useT();
  const lines = [
    { name: "tour.rec.l1", code: "BE-1-4", sar: "300", chip: "tour.rec.b1", tone: "green" },
    { name: "tour.rec.l2", code: "MN-1-1", sar: "1,450", chip: "tour.rec.b2", tone: "yellow" },
    { name: "tour.rec.l3", code: "CV-1-8", sar: "220", chip: "tour.rec.b3", tone: "grey" },
  ] as const;
  return (
    <>
      <In at={0.1} className="tour-head"><strong>{t("tour.rec.head")}</strong><span className="tour-clock"><Icon name="clock" size={14} />{t("tour.rec.left")}</span></In>
      <ul className="tour-lines">
        {lines.map((l, i) => (
          <li key={l.code}>
            <In at={0.5 + i * 0.35} className="tour-line is-two">
              <span className="tour-line-name">{t(l.name)}</span>
              <span className="tour-code" dir="ltr">{l.code}</span>
              <span className="tour-sar"><bdi>{l.sar}</bdi> {t("tour.sar")}</span>
              <Chip at={2.2 + i * 0.6} tone={l.tone}>{t(l.chip)}</Chip>
            </In>
          </li>
        ))}
      </ul>
      <In at={4.6} className="tour-card">
        <p className="tour-card-head"><Icon name="letter" size={16} />{t("tour.rec.reply")}</p>
        <In at={5.3} className="tour-ev"><Icon name="check" size={14} />{t("tour.rec.e1")}</In>
        <In at={5.8} className="tour-ev"><Icon name="check" size={14} />{t("tour.rec.e2")}</In>
        <In at={6.6} className="tour-wait"><span className="tour-pulse" aria-hidden="true" />{t("tour.rec.wait")}</In>
      </In>
    </>
  );
}

function Documentation() {
  const t = useT();
  return (
    <>
      <In at={0.1} className="tour-head"><strong>{t("tour.doc.rec")}</strong><span className="tour-wave" aria-hidden="true">{Array.from({ length: 14 }, (_, i) => <i key={i} />)}</span></In>
      <div className="tour-form">
        {(["tour.doc.f1", "tour.doc.f2", "tour.doc.f3"] as const).map((k, i) => <In key={k} at={1.1 + i * 0.5} className="tour-form-row">{t(k)}</In>)}
      </div>
      <In at={2.9} className="tour-card">
        <p className="tour-card-head"><Icon name="tag" size={16} />{t("tour.doc.codes")}</p>
        {([["ICD-10-AM", "M17.1", "tour.doc.c1"], ["SBS", "90901-07-10", "tour.doc.c2"]] as const).map(([sys, code, k], i) => (
          <In key={code} at={3.4 + i * 0.5} className="tour-code-row">
            <span className="tour-box"><span className="tour-pop" style={{ "--d": `${4.4 + i * 0.4}s` } as CSSProperties}><Icon name="check" size={12} /></span></span>
            <span className="tour-sys" dir="ltr">{sys}</span><span className="tour-code" dir="ltr">{code}</span>
            <span className="tour-desc" dir="ltr">{t(k)}</span>
          </In>
        ))}
      </In>
    </>
  );
}

function PriorAuth() {
  const t = useT();
  const lines = [
    { name: "tour.pa.l1", tone: "green", label: "tour.pa.low" },
    { name: "tour.pa.l2", tone: "yellow", label: "tour.pa.mid" },
    { name: "tour.pa.l3", tone: "green", label: "tour.pa.low" },
  ] as const;
  return (
    <>
      <In at={0.1} className="tour-head"><strong>{t("tour.pa.head")}</strong></In>
      <ul className="tour-lines">
        {lines.map((l, i) => (
          <li key={l.name}>
            <In at={0.5 + i * 0.3} className="tour-line">
              <span className={`tour-light tour-pop is-${l.tone}`} style={{ "--d": `${1.6 + i * 0.4}s` } as CSSProperties} aria-hidden="true" />
              <span className="tour-line-name">{t(l.name)}</span>
              <Chip at={1.6 + i * 0.4} tone={l.tone}>{t(l.label)}</Chip>
            </In>
          </li>
        ))}
      </ul>
      <In at={3.2} className="tour-card is-yellow"><p className="tour-why">{t("tour.pa.why")}</p></In>
    </>
  );
}

function ClaimCheck() {
  const t = useT();
  return (
    <>
      <In at={0.1} className="tour-head"><strong>{t("tour.cl.head")}</strong></In>
      <ul className="tour-lines">
        <li><In at={0.7} className="tour-line"><Chip at={0.9} tone="red">{t("tour.cl.high")}</Chip><span className="tour-line-name">{t("tour.cl.p1")}</span></In></li>
        <li><In at={1.3} className="tour-line"><Chip at={1.5} tone="yellow">{t("tour.cl.mid")}</Chip><span className="tour-line-name">{t("tour.cl.p2")}</span></In></li>
      </ul>
      <In at={3.0} className="tour-card is-green"><p className="tour-card-head"><Icon name="check" size={16} />{t("tour.cl.ok")}</p></In>
    </>
  );
}

function Insights() {
  const t = useT();
  const bars = [["tour.in.r1", 92], ["tour.in.r2", 61], ["tour.in.r3", 38], ["tour.in.r4", 22]] as const;
  return (
    <>
      <In at={0.1} className="tour-head"><strong>{t("tour.in.head")}</strong></In>
      <ul className="tour-bars">
        {bars.map(([k, w], i) => (
          <li key={k}>
            <span className="tour-bar-label">{t(k)}</span>
            <span className="tour-bar-track"><span className={`tour-bar-fill${i === 0 ? " is-top" : ""}`} style={{ "--w": `${w}%`, "--d": `${0.5 + i * 0.25}s` } as CSSProperties} /></span>
          </li>
        ))}
      </ul>
      <In at={2.6} className="tour-card"><p className="tour-card-head"><Icon name="where" size={16} />{t("tour.in.note")}</p></In>
    </>
  );
}

const VIEWS: Record<Product, FC> = {
  recovery: Recovery, documentation: Documentation, prior_auth: PriorAuth, claims: ClaimCheck, insights: Insights,
};

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
  useEffect(() => {
    const q = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    if (!q) return;
    const on = () => setReduced(q.matches);
    q.addEventListener?.("change", on);
    return () => q.removeEventListener?.("change", on);
  }, []);
  return reduced;
}

export function HeroTour() {
  const t = useT();
  const reduced = useReducedMotion();
  const root = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState(0);
  const [round, setRound] = useState(0);  // a new round remounts the scene, so its arrivals play again
  const [held, setHeld] = useState(false);  // under the pointer or the keyboard
  const [seen, setSeen] = useState(true);  // on screen and in a visible tab
  const left = useRef(SCENES[0].ms);
  const running = !reduced && !held && seen;

  useEffect(() => {
    const el = root.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    let onScreen = true;
    const update = () => setSeen(onScreen && !document.hidden);
    const io = new IntersectionObserver(([e]) => { onScreen = e.isIntersecting; update(); });
    io.observe(el);
    document.addEventListener("visibilitychange", update);
    return () => { io.disconnect(); document.removeEventListener("visibilitychange", update); };
  }, []);

  useEffect(() => {
    if (!running) return;
    const started = performance.now();
    let fired = false;
    const id = window.setTimeout(() => {
      fired = true;
      const next = (active + 1) % SCENES.length;
      left.current = SCENES[next].ms;
      setActive(next);
      setRound((r) => r + 1);
    }, Math.max(left.current, 0));
    return () => {
      window.clearTimeout(id);
      if (!fired) left.current -= performance.now() - started;
    };
  }, [running, active, round]);

  const go = (i: number) => {
    left.current = SCENES[i].ms;
    setActive(i);
    setRound((r) => r + 1);
  };
  const scene = SCENES[active];
  const View = VIEWS[scene.id];

  return (
    <div ref={root} className={`tour${reduced ? " is-static" : ""}${running ? "" : " is-paused"}`} role="region" aria-label={t("tour.label")}
      onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setHeld(false); }}>
      <div className="tour-tabs" role="tablist" aria-label={t("tour.label")}>
        {SCENES.map((s, i) => (
          <button key={s.id} type="button" role="tab" id={`tour-tab-${s.id}`} aria-selected={i === active} aria-controls="tour-panel"
            className={`tour-tab${i === active ? " is-active" : ""}${s.id === "recovery" ? " is-core" : ""}`} onClick={() => go(i)}
            data-testid={`tour-tab-${s.id}`}>
            <ServiceGlyph id={s.id} />
            <span className="tour-tab-name">{t(`svc.${s.id}.short` as MsgKey)}</span>
            {s.id === "recovery" && <span className="tour-core">{t("tour.core")}</span>}
            {i === active && !reduced && (
              <span key={round} className="tour-progress" style={{ "--ms": `${scene.ms}ms` } as CSSProperties} aria-hidden="true" />
            )}
          </button>
        ))}
      </div>
      <div className="tour-window" role="tabpanel" id="tour-panel" aria-labelledby={`tour-tab-${scene.id}`}>
        <div className="tour-bar" aria-hidden="true"><i /><i /><i /><span>{t(`svc.${scene.id}.name` as MsgKey)}</span></div>
        <div key={round} className="tour-scene" data-testid={`tour-scene-${scene.id}`}><View /></div>
      </div>
      <p className="tour-note">{t("tour.note")}</p>
    </div>
  );
}
