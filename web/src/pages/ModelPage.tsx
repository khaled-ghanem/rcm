import { useEffect, useState } from "react";
import { errorMessage, getModels, type ModelsResponse } from "../api/client";
import { useAuth } from "../auth";
import { ErrorBanner, Spinner, Warning } from "../components/Common";

const METRICS = ["pr_auc", "roc_auc", "ece", "recall_at_p70", "lift_top_decile"] as const;

function fmt(v: unknown): string {
  if (typeof v === "number" && Number.isFinite(v)) return Number.isInteger(v) ? String(v) : v.toFixed(3);
  if (typeof v === "string" && v !== "") return v;
  return "-";
}

function get(obj: unknown, ...path: string[]): unknown {
  let cur = obj;
  for (const k of path) {
    if (cur && typeof cur === "object") cur = (cur as Record<string, unknown>)[k];
    else return undefined;
  }
  return cur;
}

export function ModelPage() {
  const { token } = useAuth();
  const [data, setData] = useState<ModelsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    getModels(token).then(setData).catch((e) => setError(errorMessage(e)));
  }, [token]);

  if (error) return <ErrorBanner message={error} />;
  if (!data) return <Spinner label="Loading model details" />;

  return (
    <section aria-labelledby="model-h">
      <h1 id="model-h">Model</h1>
      {data.defect_months.length > 0 && (
        <Warning>
          Clinical data is unreliable for these months: {data.defect_months.join(", ")}. Lines from them are scored without
          clinical fields.
        </Warning>
      )}
      <dl className="facts">
        <div><dt>Model</dt><dd>{data.model.name} {data.model.version}</dd></div>
        <div><dt>Rules version</dt><dd>{data.model.rules_version}</dd></div>
        <div><dt>Normalizer</dt><dd>{data.model.normalizer_version}</dd></div>
      </dl>

      <h2>Validation metrics</h2>
      <div className="table-wrap">
        <table>
          <caption className="sr-only">Validation metrics for the cut prediction</caption>
          <thead>
            <tr><th scope="col">Metric</th><th scope="col" className="num">Value</th></tr>
          </thead>
          <tbody>
            {METRICS.map((m) => (
              <tr key={m}>
                <th scope="row">{m}</th>
                <td className="num">{fmt(get(data.metrics, "valid", "cut", m))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2>Policy</h2>
      {Object.keys(data.thresholds).length === 0 ? (
        <p className="muted">No policy numbers published.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th scope="col">Setting</th><th scope="col" className="num">Value</th></tr>
            </thead>
            <tbody>
              {Object.entries(data.thresholds).map(([k, v]) => (
                <tr key={k}><th scope="row">{k}</th><td className="num">{fmt(v)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h2>Rules ({data.rules.length})</h2>
      {data.rules.length === 0 ? (
        <p className="muted">No rules loaded.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th scope="col">Id</th><th scope="col">Title</th><th scope="col">Action</th><th scope="col">Family</th></tr>
            </thead>
            <tbody>
              {data.rules.map((r) => (
                <tr key={r.id}><td>{r.id}</td><td>{r.title}</td><td>{r.action}</td><td>{r.family}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
