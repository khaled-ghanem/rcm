import { LogoMark } from "../brand/Logo";
import { useT, type MsgKey } from "../i18n";
import { useFmt } from "../i18n/format";
import { Icon } from "./Icon";
import { useTicker } from "../hooks";

/*
 * Small, true-to-life pictures of each service's screen. They are decoration (aria-hidden): the text beside them
 * says the same thing. Figures in them are illustrative, never results.
 */

const AGENT_STEPS: MsgKey[] = ["vig.rec.step1", "vig.rec.step2", "vig.rec.step3", "vig.rec.step4"];

/** The recovery agent at work on one denied claim: reads, matches, cites, writes; the package waits for approval. */
export function RecoveryVignette() {
  const t = useT();
  const fmt = useFmt();
  const tick = useTicker(7, 1000, 2800);
  const state = (i: number) => (tick > i ? " is-done" : tick === i ? " is-doing" : "");
  return (
    <div className="vig hero-vig" aria-hidden="true">
      <div className="vig-card">
        <div className="vig-between">
          <span className="vig-row"><span className="vig-title">{t("vig.rec.claim")}</span><span className="vig-muted ltr">CLM-20418</span></span>
          <span className="vig-chip is-red">{t("vig.rec.denied")}</span>
        </div>
        <div className="vig-between" style={{ marginTop: ".4rem" }}>
          <span className="vig-muted">{t("vig.rec.reason")}</span>
          <span className="vig-amount">{t("vig.sar", { amount: fmt.amount(4250) })}</span>
        </div>
        <div className="vig-sep" />
        <div className="vig-agent-head">
          <LogoMark size={22} />{t("vig.rec.agent")}
          <span className="vig-chip is-green" style={{ marginInlineStart: "auto" }}><span className="live-dot" />{t("vig.rec.working")}</span>
        </div>
        <ol className="vig-steps">
          {AGENT_STEPS.map((k, i) => (
            <li key={k} className={`vig-step${state(i)}`}>
              <span className="vig-step-mark"><Icon name="check" size={12} /></span>
              {t(k)}
              {i === 2 && <span className="vig-step-extra vig-chip">{t("vig.rec.evidence", { n: 3 })}</span>}
            </li>
          ))}
        </ol>
        <div className="vig-letter">
          {([["vig.rec.line1", 3, null, "92%"], ["vig.rec.line2", 4, 1, "84%"], ["vig.rec.line3", 5, 2, "76%"]] as const).map(([k, at, ref, w]) => (
            <span key={k} className="vig-lline">
              <span className={`vig-letter-line${tick >= at ? " is-shown" : ""}`}>{t(k)}{ref && <span className="ref">{ref}</span>}</span>
              <span className="vig-skel" style={{ width: w }} />
            </span>
          ))}
        </div>
        <div className={`vig-ready${tick >= 6 ? " is-shown" : ""}`}>
          <span className="vig-row"><Icon name="ready" size={18} />{t("vig.rec.ready")}</span>
          <span className="vig-amount">+{t("vig.sar", { amount: fmt.amount(4250) })}</span>
        </div>
      </div>
      <div className="vig-float f1"><Icon name="clock" size={16} />{t("vig.rec.deadline")}</div>
      <div className="vig-float f3"><Icon name="user" size={16} />{t("vig.rec.approval")}</div>
    </div>
  );
}

/** The appeal letter the agent drafts: every sentence carries the number of its evidence. */
export function LetterVignette() {
  const t = useT();
  return (
    <div className="vig" aria-hidden="true">
      <div className="vig-card">
        <div className="vig-between">
          <span className="vig-row"><Icon name="letter" size={18} /><span className="vig-title">{t("vig.letter.title")}</span></span>
          <span className="vig-chip is-gold">{t("vig.letter.round")}</span>
        </div>
        <div className="vig-letter" style={{ whiteSpace: "normal" }}>
          {t("vig.rec.line1")} {t("vig.rec.line2")}<span className="ref">1</span> {t("vig.rec.line3")}<span className="ref">2</span> {t("vig.letter.line4")}<span className="ref">3</span>
        </div>
        <ul className="vig-steps" style={{ marginTop: ".85rem" }}>
          {(["vig.letter.ev1", "vig.letter.ev2", "vig.letter.ev3"] as MsgKey[]).map((k, i) => (
            <li key={k} className="vig-step is-done"><span className="ref">{i + 1}</span>{t(k)}</li>
          ))}
        </ul>
        <div className="vig-sep" />
        <div className="vig-between">
          <span className="vig-chip"><Icon name="clock" size={14} />{t("vig.letter.deadline")}</span>
          <span className="vig-chip is-green"><Icon name="check" size={14} />{t("vig.letter.verified")}</span>
        </div>
      </div>
    </div>
  );
}

const PA_LINES: { name: MsgKey; light: "g" | "y" | "r"; pct: number }[] = [
  { name: "vig.pa.ecg", light: "g", pct: 7 },
  { name: "vig.pa.ct", light: "y", pct: 46 },
  { name: "vig.pa.mri", light: "r", pct: 81 },
];

/** A request's services, each with its light and the chance the payer cuts it. */
export function PriorAuthVignette() {
  const t = useT();
  return (
    <div className="vig is-light vig-frame" aria-hidden="true">
      <div className="vig-between">
        <span className="vig-title">{t("vig.pa.title")}</span>
        <span className="vig-muted">{t("vig.pa.chance")}</span>
      </div>
      <div className="vig-lines" style={{ marginTop: ".75rem" }}>
        {PA_LINES.map((l, i) => (
          <div key={l.name} className="vig-line">
            <span className={`vig-dot ${l.light}`} />
            <span style={{ minWidth: 0 }}>
              <span style={{ display: "block", fontWeight: 600 }}>{t(l.name)}</span>
              <span className="vig-bar"><i style={{ width: `${l.pct}%`, animationDelay: `${i * 0.15}s`, background: l.light === "g" ? "var(--green)" : l.light === "y" ? "#d68a00" : "var(--red)" }} /></span>
            </span>
            <span className="vig-pct">{l.pct}%</span>
          </div>
        ))}
      </div>
    </div>
  );
}

/** A claim's checks before it is sent: what passed and what to fix. */
export function ClaimsVignette() {
  const t = useT();
  return (
    <div className="vig is-light vig-frame" aria-hidden="true">
      <div className="vig-between" style={{ marginBottom: ".75rem" }}>
        <span className="vig-title">{t("vig.cl.title")}</span>
        <span className="vig-chip is-amber">{t("vig.cl.one")}</span>
      </div>
      <ul className="vig-checks">
        <li><span className="vig-ok"><Icon name="ready" size={18} /></span>{t("vig.cl.sbs")}</li>
        <li><span className="vig-ok"><Icon name="ready" size={18} /></span>{t("vig.cl.pa")}</li>
        <li><span className="vig-warn"><Icon name="alert" size={18} /></span>{t("vig.cl.dup")}<span className="vig-chip is-amber" style={{ marginInlineStart: "auto" }}>{t("vig.cl.fix")}</span></li>
      </ul>
    </div>
  );
}

/** The doctor's voice becoming an English form and codes the doctor ticks. */
export function DocumentationVignette() {
  const t = useT();
  return (
    <div className="vig is-light vig-frame" aria-hidden="true">
      <div className="vig-between">
        <span className="vig-row"><span className="vig-rec" />{t("vig.doc.rec")}<span className="vig-muted ltr">00:42</span></span>
        <span className="vig-wave">
          {[0.1, 0.5, 0.25, 0.8, 0.35, 0.65, 0.15, 0.9, 0.45, 0.3, 0.7, 0.2].map((d, i) => (
            <i key={i} style={{ animationDelay: `${-d}s` }} />
          ))}
        </span>
      </div>
      <div className="vig-form">
        <b>{t("vig.doc.cc")}</b>
        <span lang="en" dir="ltr" style={{ textAlign: "start" }}>Chest pain for 2 hours. BP 160/95.</span>
      </div>
      <div className="vig-codes">
        <span className="vig-code">ICD-10-AM I20.0</span>
        <span className="vig-code">SBS 11700-00-00</span>
        <span className="vig-chip is-green"><Icon name="check" size={13} />{t("vig.doc.approved")}</span>
      </div>
    </div>
  );
}

const MONTHS = [44, 58, 49, 66, 52, 74, 60];
const REASONS: { name: MsgKey; pct: number }[] = [
  { name: "vig.in.mn", pct: 38 },
  { name: "vig.in.se", pct: 24 },
  { name: "vig.in.cv", pct: 17 },
];

/** Denials by month and by reason, the biggest first. */
export function InsightsVignette() {
  const t = useT();
  return (
    <div className="vig is-light vig-frame" aria-hidden="true">
      <div className="vig-between">
        <span className="vig-title">{t("vig.in.title")}</span>
        <span className="vig-muted">{t("vig.in.months")}</span>
      </div>
      <div className="vig-chart">
        {MONTHS.map((h, i) => <i key={i} className={i === 5 ? "is-hot" : undefined} style={{ height: `${h}%`, animationDelay: `${i * 0.07}s` }} />)}
      </div>
      <div className="vig-rank">
        {REASONS.map((r, i) => (
          <div key={r.name}>
            <span>{t(r.name)}</span><span className="vig-pct">{r.pct}%</span>
            <span className="vig-bar"><i style={{ width: `${r.pct * 2.2}%`, animationDelay: `${0.3 + i * 0.12}s` }} /></span>
          </div>
        ))}
      </div>
    </div>
  );
}
