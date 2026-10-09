import { useState, type FormEvent } from "react";
import { errorMessage, score, type CanonicalLine, type LineResult, type ScoreResponse } from "../api/client";
import { useAuth } from "../auth";
import { ErrorBanner, Spinner, Warning } from "../components/Common";
import { TrafficLight } from "../components/TrafficLight";

interface LineForm {
  request_id: string;
  request_datetime: string;
  payer: string;
  grade: string;
  department: string;
  service_category: string;
  service_code: string;
  service_name: string;
  quantity: string;
  amount: string;
  age_years: string;
  icd_codes: string;
  chief_complaint: string;
}

const EMPTY: LineForm = {
  request_id: "", request_datetime: "", payer: "", grade: "", department: "", service_category: "",
  service_code: "", service_name: "", quantity: "1", amount: "", age_years: "", icd_codes: "", chief_complaint: "",
};

const EXAMPLE: LineForm = {
  request_id: "REQ-1001",
  request_datetime: "2026-03-15T09:30",
  payer: "Example Insurance Co",
  grade: "A",
  department: "Internal Medicine",
  service_category: "Laboratory",
  service_code: "LAB-1234",
  service_name: "Complete blood count",
  quantity: "1",
  amount: "120",
  age_years: "45",
  icd_codes: "R10.4, K29.7",
  chief_complaint: "Abdominal pain for three days",
};

const MAX_LINES = 10;

const FIELDS: { key: keyof LineForm; label: string; type?: string; required?: boolean; wide?: boolean }[] = [
  { key: "request_id", label: "Request ID", required: true },
  { key: "request_datetime", label: "Request date and time", type: "datetime-local", required: true },
  { key: "payer", label: "Payer", required: true },
  { key: "grade", label: "Grade" },
  { key: "department", label: "Department" },
  { key: "service_category", label: "Service category", required: true },
  { key: "service_code", label: "Service code", required: true },
  { key: "service_name", label: "Service name" },
  { key: "quantity", label: "Quantity", type: "number", required: true },
  { key: "amount", label: "Amount", type: "number", required: true },
  { key: "age_years", label: "Age (years)", type: "number" },
  { key: "icd_codes", label: "ICD codes (comma separated)" },
  { key: "chief_complaint", label: "Chief complaint", wide: true },
];

function toLine(f: LineForm, i: number): CanonicalLine {
  const opt = (s: string) => (s.trim() === "" ? null : s.trim());
  return {
    line_id: `L${i + 1}`,
    request_id: f.request_id.trim(),
    request_datetime: new Date(f.request_datetime).toISOString(),
    payer: f.payer.trim(),
    grade: opt(f.grade),
    department: opt(f.department),
    service_category: f.service_category.trim(),
    service_code: f.service_code.trim(),
    service_name: opt(f.service_name),
    quantity: Number(f.quantity),
    amount: Number(f.amount),
    age_years: f.age_years.trim() === "" ? null : Number(f.age_years),
    icd_codes: f.icd_codes.split(",").map((c) => c.trim()).filter(Boolean),
    chief_complaint: opt(f.chief_complaint),
  };
}

const pct = (v?: number | null) => (v == null ? "-" : `${(v * 100).toFixed(1)}%`);

const QUALITY: Record<string, string> = {
  missing_fields: "Some clinical fields are missing, so the clinical model was not used in full.",
  defect_month: "This request falls in a month with unreliable clinical data.",
};

function ResultCard({ r, index }: { r: LineResult; index: number }) {
  const ex = r.explanation;
  return (
    <article className={`result result-${r.light}`} aria-label={`Line ${index + 1} result`}>
      <header className="result-head">
        <TrafficLight light={r.light} />
        <span className="muted">Line {r.line_id}</span>
      </header>
      {r.error && <ErrorBanner message={r.error} />}
      <dl className="facts">
        <div><dt>Chance of a cut</dt><dd>{pct(r.p_cut)}</dd></div>
        <div><dt>Confidence</dt><dd>{r.confidence ?? "-"}</dd></div>
        <div><dt>Model used</dt><dd>{r.model_used ?? "-"}</dd></div>
        {r.reason_family && <div><dt>Likely reason</dt><dd>{r.reason_family} ({pct(r.reason_p)})</dd></div>}
      </dl>
      {r.clinical_quality && r.clinical_quality !== "ok" && (
        <Warning>{QUALITY[r.clinical_quality] ?? r.clinical_quality}</Warning>
      )}
      {ex && (
        <div className="explain">
          <h3>{ex.headline}</h3>
          {ex.bullets.length > 0 && <ul>{ex.bullets.map((b, i) => <li key={i}>{b}</li>)}</ul>}
          {ex.next_steps.length > 0 && (
            <>
              <h4>Next steps</h4>
              <ul>{ex.next_steps.map((b, i) => <li key={i}>{b}</li>)}</ul>
            </>
          )}
          {ex.caveats.length > 0 && (
            <>
              <h4>Caveats</h4>
              <ul>{ex.caveats.map((b, i) => <li key={i}>{b}</li>)}</ul>
            </>
          )}
          {ex.footer && <p className="muted small">{ex.footer}</p>}
        </div>
      )}
      {r.rules_fired.length > 0 && (
        <>
          <h4>Rules fired</h4>
          <ul>
            {r.rules_fired.map((x) => (
              <li key={x.id}><strong>{x.id}</strong> ({x.action}, {x.family}): {x.message}</li>
            ))}
          </ul>
        </>
      )}
      {r.top_factors.length > 0 && (
        <>
          <h4>Top factors</h4>
          <ul className="factors">
            {r.top_factors.map((f, i) => (
              <li key={i}>
                <span aria-hidden="true">{f.direction === "up" ? "▲" : "▼"}</span>{" "}
                {f.label} <span className="muted">({f.direction === "up" ? "raises risk" : "lowers risk"})</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </article>
  );
}

export function ScorePage() {
  const { token, me } = useAuth();
  const [lines, setLines] = useState<LineForm[]>([{ ...EMPTY }]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ScoreResponse | null>(null);

  const update = (i: number, key: keyof LineForm, v: string) =>
    setLines((ls) => ls.map((l, j) => (j === i ? { ...l, [key]: v } : l)));

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!token || !me) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await score(token, { tenant_id: me.tenant_id, lines: lines.map(toLine) }));
    } catch (err) {
      setResult(null);
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="score-h">
      <h1 id="score-h">Check a single claim</h1>
      <p className="lede">Enter one request with up to {MAX_LINES} service lines{me ? ` for ${me.tenant_id}` : ""}.</p>
      <form onSubmit={submit} className="claim-form">
        <div className="form-actions">
          <button type="button" className="btn" onClick={() => setLines([{ ...EXAMPLE }])}>Fill example</button>
        </div>
        {lines.map((l, i) => (
          <fieldset key={i} className="line">
            <legend>Line {i + 1}</legend>
            <div className="grid">
              {FIELDS.map((f) => {
                const id = `l${i}-${f.key}`;
                return (
                  <div key={f.key} className={`field${f.wide ? " wide" : ""}`}>
                    <label htmlFor={id}>{f.label}{f.required ? " *" : ""}</label>
                    {f.key === "chief_complaint" ? (
                      <textarea id={id} rows={2} maxLength={5000} value={l[f.key]} onChange={(e) => update(i, f.key, e.target.value)} />
                    ) : (
                      <input
                        id={id}
                        type={f.type ?? "text"}
                        required={f.required}
                        value={l[f.key]}
                        step={f.type === "number" ? "any" : undefined}
                        min={f.key === "quantity" ? "0.0001" : f.type === "number" ? "0" : undefined}
                        onChange={(e) => update(i, f.key, e.target.value)}
                      />
                    )}
                  </div>
                );
              })}
            </div>
            {lines.length > 1 && (
              <button type="button" className="btn btn-quiet" onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}>
                Remove line {i + 1}
              </button>
            )}
          </fieldset>
        ))}
        <div className="form-actions">
          <button
            type="button"
            className="btn"
            disabled={lines.length >= MAX_LINES}
            onClick={() => setLines((ls) => [...ls, { ...EMPTY, request_id: ls[0].request_id, request_datetime: ls[0].request_datetime, payer: ls[0].payer }])}
          >
            Add line
          </button>
          <button type="submit" className="btn btn-primary" disabled={busy || !me}>
            {busy ? "Scoring" : "Score claim"}
          </button>
        </div>
      </form>

      <ErrorBanner message={error} />
      {busy && <Spinner label="Scoring" />}
      {result && (
        <div className="results" aria-live="polite">
          <h2>Results</h2>
          {result.batch_warning && <Warning>{result.batch_warning}</Warning>}
          {result.lines.map((r, i) => <ResultCard key={r.line_id} r={r} index={i} />)}
          <p className="muted small">
            Model {result.model.version}, rules {result.model.rules_version}, {result.latency_ms.toFixed(0)} ms
          </p>
        </div>
      )}
    </section>
  );
}
