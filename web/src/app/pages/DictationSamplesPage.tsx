import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../../shared/api/client";
import { getSamples, uploadSamples, type SampleSummary } from "../../shared/api/dictation";
import { useAuth } from "../auth";
import { ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { enumLabel, useT } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";

const COLUMNS = "ref, transcript, chief_complaint, history_of_present_illness, physical_examination, investigations_and_labs, treatment_plan, icd_codes, procedures";

/** The measuring set of dictation: real dictations with the form and codes a coder wrote (admins upload them). */
export function DictationSamplesPage() {
  const { token, me } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const [summary, setSummary] = useState<SampleSummary | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [replace, setReplace] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    if (token) getSamples(token).then(setSummary).catch(setError);
  }, [token]);
  useEffect(load, [load]);
  const send = async () => {
    if (!token || !file) return;
    setBusy(true);
    try {
      const r = await uploadSamples(token, file, replace);
      setResult(t("dict.samples.loaded", { n: r.loaded }));
      setError(null);
      load();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section aria-labelledby="samples-h" className="page-narrow">
      <h1 id="samples-h">{t("nav.dictationSamples")}</h1>
      <p className="lede">{t("dict.samples.lede")}</p>
      <ErrorBanner message={error ? errorMessage(error, t) : null} />
      {!summary && !error && <Spinner label={t("common.loading")} />}
      {summary && (
        <p data-testid="samples-total">
          {t("dict.samples.total", { n: fmt.num(summary.total) })}
          {Object.entries(summary.by_origin).map(([origin, n]) => <span key={origin}> · {enumLabel(t, "dict.origin", origin)} <Ltr>{fmt.num(n)}</Ltr></span>)}
        </p>
      )}
      {me?.role === "admin" ? (
        <section className="card">
          <h2 className="card-title">{t("dict.samples.upload")}</h2>
          <p className="muted small">{t("dict.samples.columns")} <code dir="ltr">{COLUMNS}</code></p>
          <input type="file" accept=".csv,.xlsx" aria-label={t("dict.samples.upload")} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <label className="check"><input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} /> {t("dict.samples.replace")}</label>
          <div className="form-actions">
            <button type="button" className="btn btn-primary" disabled={!file || busy} onClick={() => void send()}>{t("dict.samples.send")}</button>
          </div>
          {result && <p className="ok-note">{result}</p>}
        </section>
      ) : <p className="muted">{t("dict.samples.adminOnly")}</p>}
    </section>
  );
}
