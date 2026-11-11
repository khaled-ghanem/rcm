import { useState } from "react";
import { errorMessage } from "../../shared/api/client";
import { SCENARIOS, sendScore, type ConsoleResult, type Scenario } from "../../shared/api/live";
import { useAuth } from "../auth";
import { ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { useLang, useT } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";

const ORIGIN = typeof window !== "undefined" ? window.location.origin : "";

interface ConsoleLine {
  line_id: string;
  light: string;
  p_cut?: number | null;
  reason_code?: string | null;
  reason_family?: string | null;
  explanation?: { headline?: string; bullets?: string[]; next_steps?: string[] } | null;
}

const TONE: Record<string, string> = { red: "risk", yellow: "risk", green: "ok", grey: "skip" };

/** Teriaq Live: how a hospital system calls the scoring API, with a console to try it and (for admins) its keys. */
export function LivePage() {
  const { token, me } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const fmt = useFmt();
  const sample = (s: Scenario) => JSON.stringify({ ...SCENARIOS[s], tenant_id: me?.tenant_id ?? "demo" }, null, 2);
  const [scenario, setScenario] = useState<Scenario>("documented");
  const [body, setBody] = useState(() => sample("documented"));
  const [apiKey, setApiKey] = useState("");
  const [result, setResult] = useState<ConsoleResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  let parsed: { lines?: Record<string, unknown>[] } | null = null;
  try {
    parsed = JSON.parse(body);
  } catch {
    parsed = null;
  }
  const valid = parsed !== null;

  async function send() {
    setBusy(true);
    setError(null);
    try {
      setResult(await sendScore(body, lang, apiKey.trim() ? { apiKey: apiKey.trim() } : { token: token ?? undefined }));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  const pick = (s: Scenario) => { setScenario(s); setBody(sample(s)); setResult(null); };

  const lines = ((result?.body as { lines?: ConsoleLine[] } | null)?.lines) ?? [];
  const first = parsed?.lines?.[0] ?? null;
  const facts: [string, unknown][] = first ? [
    [t("live.field.payer"), first.payer], [t("live.field.department"), first.department], [t("live.field.service"), first.service_name],
    [t("live.field.code"), first.service_code], [t("live.field.icd"), Array.isArray(first.icd_codes) && first.icd_codes.length ? first.icd_codes.join(", ") : t("live.field.none")],
    [t("live.field.complaint"), first.chief_complaint ? first.chief_complaint : t("live.field.none")],
    [t("live.field.amount"), first.amount != null ? `${fmt.amount(Number(first.amount))} ${t("kpi.sar")}` : "-"],
  ] : [];
  const curl = `curl -X POST '${ORIGIN}/v1/score?lang=${lang}' \\\n  -H 'X-API-Key: tq_live_...' \\\n  -H 'Content-Type: application/json' \\\n  -d @request.json`;
  return (
    <section aria-labelledby="live-h" className="live">
      <p className="pa-scope">{t("pa.desk.scope")}</p>
      <div className="worklist-head">
        <div>
          <h2 id="live-h" className="view-title">{t("live.title")}</h2>
          <p className="lede">{t("live.lede", { endpoint: "POST /v1/score" })}</p>{/* the path stays out of the shared dictionary: the site bundle carries no API path */}
        </div>
        <code className="endpoint" dir="ltr">POST /v1/score?lang={lang}</code>
      </div>
      <section className="console" aria-labelledby="console-h" data-testid="live-console">
        <h2 id="console-h" className="sr-only">{t("live.console.title")}</h2>
        <div className="kind-chips" role="radiogroup" aria-label={t("live.scenarios")}>
          <span className="muted small">{t("live.scenarios")}</span>
          {(Object.keys(SCENARIOS) as Scenario[]).map((s) => (
            <button key={s} type="button" role="radio" aria-checked={scenario === s} className={scenario === s ? "kind-chip is-on" : "kind-chip"} onClick={() => pick(s)}>
              {t(`live.scenario.${s}`)}
            </button>
          ))}
        </div>
        <div className="console-grid">
          <section className="card" aria-labelledby="req-card-h">
            <h3 id="req-card-h" className="card-title">{t("live.console.yours")}</h3>
            {facts.length > 0 && (
              <dl className="facts-grid">
                {facts.map(([label, value]) => <div key={label}><dt>{label}</dt><dd dir="auto">{String(value ?? "-")}</dd></div>)}
              </dl>
            )}
            <details className="disclosure">
              <summary><span className="disclosure-title">{t("live.console.request")}</span></summary>
              <div className="disclosure-body">
                <textarea className="code-area" rows={12} dir="ltr" spellCheck={false} value={body} onChange={(e) => setBody(e.target.value)}
                  aria-label={t("live.console.request")} aria-invalid={!valid} />
                {!valid && <p className="late">{t("live.console.invalid")}</p>}
              </div>
            </details>
            <div className="filter-row">
              <label className="field grow"><span>{t("live.console.key")}</span><input type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} dir="ltr" autoComplete="off" placeholder="tq_live_..." /></label>
              <button type="button" className="btn btn-primary btn-lg" disabled={!valid || busy} onClick={() => void send()} data-testid="live-send">{t("live.console.send")}</button>
            </div>
          </section>
          <section className="card answer-card" aria-labelledby="ans-h" aria-live="polite">
            <h3 id="ans-h" className="card-title">{t("live.console.answer")}</h3>
            <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
            {busy && <Spinner label={t("live.console.sending")} />}
            {!result && !busy && <p className="muted">{t("live.console.waiting")}</p>}
            {result && (
              <div data-testid="live-result">
                <p className={result.status < 300 ? "ok-note small" : "late"}>
                  {t("live.console.status", { status: result.status, server: result.serverMs == null ? "-" : fmt.num(Math.round(result.serverMs)), total: fmt.num(Math.round(result.roundTripMs)) })}
                </p>
                {lines.map((l) => (
                  <div key={l.line_id} className={`answer tone-${TONE[l.light] ?? "skip"}`}>
                    <div className="answer-top">
                      {l.p_cut != null && <span className="answer-p"><Ltr>{fmt.pct(l.p_cut)}</Ltr></span>}
                      <div>
                        <p className="answer-headline" dir="auto">{l.explanation?.headline ?? l.light}</p>
                        <p className="small">
                          {t("live.console.line", { id: l.line_id })}
                          {l.reason_code ? <> · <Ltr>{l.reason_code}</Ltr></> : null}
                        </p>
                      </div>
                    </div>
                    {(l.explanation?.next_steps?.length ?? 0) > 0 && (
                      <ol className="answer-steps">{l.explanation!.next_steps!.map((step, i) => <li key={i} dir="auto">{step}</li>)}</ol>
                    )}
                  </div>
                ))}
                <details className="disclosure"><summary><span className="disclosure-title">{t("live.console.raw")}</span></summary>
                  <pre className="code-area" dir="ltr">{JSON.stringify(result.body, null, 2)}</pre></details>
              </div>
            )}
          </section>
        </div>
        <h3 className="section-label">{t("live.console.curl")}</h3>
        <pre className="code-area" dir="ltr" data-testid="live-curl">{curl}</pre>
      </section>
    </section>
  );
}
