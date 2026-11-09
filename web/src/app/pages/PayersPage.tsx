import { useCallback, useEffect, useState, type FormEvent } from "react";
import { errorMessage } from "../../shared/api/client";
import { listPayerSettings, savePayerSettings, type PayerSetting } from "../../shared/api/kb";
import { useAuth } from "../auth";
import { ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { NameCombobox } from "../components/NameCombobox";
import { useT } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";

/** The settings this page edits; the knowledge base keeps others (notes, PA validity...) as they are. */
const FIELDS = ["pa_threshold_sar", "filing_window_days", "resubmission_window_days"] as const;
type FieldName = (typeof FIELDS)[number];

function PayerForm({ payer, initial, isNew, onSaved }: {
  payer: string;
  initial: Record<string, number | string | null>;
  isNew: boolean;
  onSaved: () => void;
}) {
  const { token } = useAuth();
  const t = useT();
  const [name, setName] = useState(payer);
  const [windowSource, setWindowSource] = useState(String(initial.resubmission_window_source ?? ""));
  const [values, setValues] = useState<Record<FieldName, string>>(
    Object.fromEntries(FIELDS.map((f) => [f, initial[f] == null ? "" : String(initial[f])])) as Record<FieldName, string>);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!token || !name.trim()) return;
    const settings: Record<string, number | string> = {};
    for (const [k, v] of Object.entries(initial)) if (v != null && k !== "resubmission_window_source" && !(FIELDS as readonly string[]).includes(k)) settings[k] = v;
    for (const f of FIELDS) if (values[f].trim() !== "") settings[f] = Number(values[f]);
    if (windowSource.trim()) settings.resubmission_window_source = windowSource.trim();
    setBusy(true);
    try {
      await savePayerSettings(token, name.trim(), settings);
      setError(null);
      onSaved();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  const id = isNew ? "new" : payer.replace(/\W+/g, "-");
  return (
    <form className="payer-form" onSubmit={(e) => void submit(e)}>
      {isNew && (
        <div className="field">
          <label htmlFor={`p-name-${id}`}>{t("payers.payer")}</label>
          <NameCombobox id={`p-name-${id}`} field="payer" value={name} onChange={setName} required showHint={false} />
        </div>
      )}
      {FIELDS.map((f) => (
        <div className="field" key={f}>
          <label htmlFor={`p-${f}-${id}`}>{t(`payers.${f}`)}</label>
          <input id={`p-${f}-${id}`} type="number" min={0} step={f === "pa_threshold_sar" ? "any" : 1} dir="ltr"
            value={values[f]} onChange={(e) => setValues((v) => ({ ...v, [f]: e.target.value }))} />
        </div>
      ))}
      <label className="field"><span>{t("payers.windowSource")}</span>
        <input value={windowSource} maxLength={2000} onChange={(e) => setWindowSource(e.target.value)} dir="auto" />
        <small>{t("payers.windowSourceHint")}</small>
      </label>
      <div className="form-actions">
        <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()}>{t("payers.save")}</button>
      </div>
      <ErrorBanner message={error ? errorMessage(error, t) : null} />
    </form>
  );
}

/** Admin: each payer's prior-authorization threshold (used by "does not need prior authorization") and its windows. */
export function PayersPage() {
  const { token, me } = useAuth();
  const t = useT();
  const fmt = useFmt();
  const [rows, setRows] = useState<PayerSetting[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const isAdmin = me?.role === "admin";
  const load = useCallback(() => {
    if (token) listPayerSettings(token).then((r) => setRows(r.payers)).catch(setError);
  }, [token]);
  useEffect(load, [load]);
  const saved = () => { setEditing(null); load(); };
  const show = (v: number | string | null | undefined) => (v == null || v === "" ? "-" : fmt.num(Number(v)));

  return (
    <section aria-labelledby="payers-h" className="page-narrow payers">
      <h1 id="payers-h">{t("nav.payers")}</h1>
      <p className="lede">{t("payers.lede")}</p>
      <ErrorBanner message={error ? errorMessage(error, t) : null} />
      {!rows && !error && <Spinner label={t("common.loading")} />}
      {rows && rows.length === 0 && <p className="empty-note">{t("payers.none")}</p>}
      {rows && rows.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">{t("payers.payer")}</th>
                {FIELDS.map((f) => <th key={f} scope="col" className="num">{t(`payers.${f}`)}</th>)}
                <th scope="col">{t("payers.updated")}</th>
                {isAdmin && <th scope="col"><span className="sr-only">{t("payers.edit")}</span></th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                editing === r.payer ? (
                  <tr key={r.payer}><td colSpan={FIELDS.length + 3}><p className="small"><bdi>{r.payer}</bdi></p>
                    <PayerForm payer={r.payer} initial={r.settings} isNew={false} onSaved={saved} /></td></tr>
                ) : (
                  <tr key={r.payer}>
                    <th scope="row"><bdi>{r.payer}</bdi>{r.origin === "synthetic" ? <span className="badge badge-sm">{t("payers.synthetic")}</span> : null}</th>
                    <td className="num"><Ltr>{show(r.settings.pa_threshold_sar)}</Ltr></td>
                    <td className="num"><Ltr>{show(r.settings.filing_window_days)}</Ltr></td>
                    <td className="num"><Ltr>{show(r.settings.resubmission_window_days)}</Ltr><small className="cell-sub" dir="auto">{r.settings.resubmission_window_source || t("deadline.estimated")}</small></td>
                    <td className="small muted">{r.updated_by ? <><bdi>{r.updated_by}</bdi> · </> : null}<Ltr>{fmt.date(r.updated_at)}</Ltr></td>
                    {isAdmin && <td><button type="button" className="link-btn" onClick={() => setEditing(r.payer)}>{t("payers.edit")}</button></td>}
                  </tr>
                )
              ))}
            </tbody>
          </table>
        </div>
      )}
      {isAdmin && (
        <section className="card add-payer" aria-labelledby="add-payer-h">
          <h2 id="add-payer-h" className="card-title">{t("payers.add")}</h2>
          <p className="muted small">{t("payers.add.lede")}</p>
          <PayerForm key={rows?.length ?? 0} payer="" initial={{}} isNew onSaved={saved} />
        </section>
      )}
    </section>
  );
}
