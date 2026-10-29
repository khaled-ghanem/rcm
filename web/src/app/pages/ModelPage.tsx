import { useCallback, useEffect, useState } from "react";
import { getHospitalModel, type HospitalModel } from "../../shared/api/admin";
import { HistoryPanel } from "../components/admin/AdminPanels";
import { errorMessage, getModels, type ModelsResponse } from "../../shared/api/client";
import { useAuth } from "../auth";
import { ErrorBanner, Ltr, Spinner, Warning } from "../../shared/components/Common";
import { useT } from "../../shared/i18n";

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
  const t = useT();
  const [data, setData] = useState<ModelsResponse | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!token) return;
    getModels(token).then(setData).catch((e) => setError(e));
  }, [token]);

  if (error) return <ErrorBanner message={errorMessage(error, t)} />;
  if (!data) return <Spinner label={t("model.loading")} />;

  return (
    <section aria-labelledby="model-h">
      <h1 id="model-h">{t("model.title")}</h1>
      {data.defect_months.length > 0 && (
        <Warning>
          {t("model.defectMonths", { months: data.defect_months.join(", ") })}
        </Warning>
      )}
      <dl className="facts">
        <div><dt>{t("model.title")}</dt><dd><Ltr>{data.model.name} {data.model.version}</Ltr></dd></div>
        <div><dt>{t("model.version")}</dt><dd><Ltr>{data.model.rules_version}</Ltr></dd></div>
        <div><dt>{t("model.normalizer")}</dt><dd><Ltr>{data.model.normalizer_version}</Ltr></dd></div>
      </dl>

      <h2>{t("model.metrics")}</h2>
      <div className="table-wrap">
        <table>
          <caption className="sr-only">{t("model.metricsCaption")}</caption>
          <thead>
            <tr><th scope="col">{t("model.metric")}</th><th scope="col" className="num">{t("model.value")}</th></tr>
          </thead>
          <tbody>
            {METRICS.map((m) => (
              <tr key={m}>
                <th scope="row" dir="ltr">{m}</th>
                <td className="num" dir="ltr">{fmt(get(data.metrics, "valid", "cut", m))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2>{t("model.policy")}</h2>
      {Object.keys(data.thresholds).length === 0 ? (
        <p className="muted">{t("model.noPolicy")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th scope="col">{t("model.setting")}</th><th scope="col" className="num">{t("model.value")}</th></tr>
            </thead>
            <tbody>
              {Object.entries(data.thresholds).map(([k, v]) => (
                <tr key={k}><th scope="row" dir="ltr">{k}</th><td className="num" dir="ltr">{fmt(v)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h2>{t("model.rules", { count: data.rules.length })}</h2>
      {data.rules.length === 0 ? (
        <p className="muted">{t("model.noRules")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th scope="col">{t("model.colId")}</th><th scope="col">{t("model.colTitle")}</th><th scope="col">{t("model.colAction")}</th><th scope="col">{t("model.colFamily")}</th></tr>
            </thead>
            <tbody>
              {data.rules.map((r) => (
                <tr key={r.id}><td dir="ltr">{r.id}</td><td>{r.title}</td><td dir="ltr">{r.action}</td><td dir="ltr">{r.family}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <HospitalModelSection />
    </section>
  );
}

/** The hospital's own model: which one serves it, the last comparison, and its history uploads (the owner trains). */
function HospitalModelSection() {
  const { token } = useAuth();
  const t = useT();
  const [model, setModel] = useState<HospitalModel | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => {
    if (token) getHospitalModel(token).then(setModel).catch(setError);
  }, [token]);
  useEffect(load, [load]);
  if (error) return <ErrorBanner message={errorMessage(error, t)} />;
  if (!model) return null;
  return <div style={{ marginTop: "var(--s-7)" }}><HistoryPanel scope={{ kind: "admin" }} model={model} onChanged={load} /></div>;
}
