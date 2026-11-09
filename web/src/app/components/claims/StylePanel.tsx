import { useCallback, useEffect, useState } from "react";
import { activateStyle, getStyle, saveStyle, type StyleBody, type StyleVersion } from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useT } from "../../../shared/i18n";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";

const EMPTY: StyleBody = { salutation_en: "", salutation_ar: "", closing_en: "", closing_ar: "", drop: [], payers: {} };

/**
 * The organization's way of writing to payers (backlog 16): a salutation and a closing per language and lines to leave
 * out (for every payer or one), kept as versions the administrator activates; what people keep removing from the
 * agent's letters is proposed here, never applied by itself.
 */
export function StylePanel({ canEdit }: { canEdit: boolean }) {
  const { token } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const [versions, setVersions] = useState<StyleVersion[] | null>(null);
  const [suggestions, setSuggestions] = useState<{ payer: string; drop: string; letters: number }[]>([]);
  const [form, setForm] = useState<StyleBody>(EMPTY);
  const [dropText, setDropText] = useState("");
  const [payerText, setPayerText] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    if (!token) return;
    getStyle(token).then((r) => {
      setVersions(r.versions);
      setSuggestions(r.suggestions);
      const base = r.versions.find((v) => v.status === "draft") ?? r.versions.find((v) => v.status === "active");
      const body = base?.body ?? EMPTY;
      setForm(body);
      setDropText(body.drop.join("\n"));
      setPayerText(Object.entries(body.payers).flatMap(([p, v]) => v.drop.map((d) => `${p}: ${d}`)).join("\n"));
    }).catch(setError);
  }, [token]);
  useEffect(load, [load]);

  function payersOf(text: string): StyleBody["payers"] {
    const out: StyleBody["payers"] = {};
    for (const line of text.split("\n")) {
      const at = line.indexOf(":");
      if (at < 1) continue;
      const payer = line.slice(0, at).trim().toUpperCase();
      const phrase = line.slice(at + 1).trim();
      if (payer && phrase) (out[payer] ??= { drop: [] }).drop.push(phrase);
    }
    return out;
  }

  async function save() {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      await saveStyle(token, { ...form, drop: dropText.split("\n").map((x) => x.trim()).filter(Boolean), payers: payersOf(payerText) });
      load();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function activate(n: number) {
    if (!token) return;
    try {
      await activateStyle(token, n);
      load();
    } catch (e) {
      setError(e);
    }
  }

  if (versions === null && error == null) return <Spinner label={t("common.loading")} />;
  const draft = versions?.find((v) => v.status === "draft");
  const text = (key: keyof StyleBody, label: string) => (
    <label className="field"><span>{t(label as never)}</span>
      <textarea rows={2} dir="auto" disabled={!canEdit} value={form[key] as string}
        onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))} /></label>
  );
  return (
    <section aria-labelledby="style-h" data-testid="style">
      <h2 id="style-h" className="sr-only">{t("svc.recovery.view.style")}</h2>
      <p className="muted">{t("style.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      <ul className="plain small" data-testid="style-versions">
        {(versions ?? []).map((v) => (
          <li key={v.number}>{t("style.version", { n: v.number })} <span className={`status-chip card-${v.status}`}>{enumLabel(t, "style.status", v.status)}</span></li>
        ))}
      </ul>
      <div className="style-form">
        {text("salutation_ar", "style.salutationAr")}
        {text("salutation_en", "style.salutationEn")}
        {text("closing_ar", "style.closingAr")}
        {text("closing_en", "style.closingEn")}
        <label className="field style-wide"><span>{t("style.drop")}</span>
          <textarea rows={3} dir="auto" disabled={!canEdit} value={dropText} onChange={(e) => setDropText(e.target.value)} /></label>
        <label className="field style-wide"><span>{t("style.payers")}</span>
          <textarea rows={3} dir="auto" disabled={!canEdit} value={payerText} onChange={(e) => setPayerText(e.target.value)} placeholder="BUPA: Conciliation and Settlement Center" /></label>
      </div>
      <section className="style-preview" aria-labelledby="style-preview-h">
        <h3 id="style-preview-h">{t("style.preview")}</h3><p className="muted small">{t("style.previewNote")}</p>
        <div className="letter-sheet" dir={lang === "ar" ? "rtl" : "ltr"}>
          <p>{form[`salutation_${lang}`]}</p>
          {!dropText.split("\n").filter((x) => x.trim()).some((x) => t("style.sample").toLowerCase().includes(x.trim().toLowerCase())) && <p>{t("style.sample")}</p>}
          <p>{form[`closing_${lang}`]}</p>
        </div>
      </section>
      {canEdit && (
        <div className="row-actions form-actions">
          <button type="button" className="btn" disabled={busy} onClick={() => void save()} data-testid="style-save">{t("style.save")}</button>
          {draft && <button type="button" className="btn btn-primary" onClick={() => void activate(draft.number)} data-testid="style-activate">{t("style.activate", { n: draft.number })}</button>}
        </div>
      )}
      <h3 className="style-sub">{t("style.suggested")}</h3>
      {suggestions.length === 0 ? <p className="muted small">{t("style.noSuggestions")}</p> : (
        <ul className="plain small" data-testid="style-suggestions">
          {suggestions.map((s) => (
            <li key={`${s.payer}-${s.drop}`}><strong><bdi>{s.payer}</bdi></strong>: <span dir="auto">{s.drop}</span>
              <span className="muted"> ; {t("style.removedIn", { n: s.letters })}</span>{" "}
              {canEdit && <button type="button" className="link-btn" onClick={() => setPayerText((x) => `${x}${x ? "\n" : ""}${s.payer}: ${s.drop}`)}>{t("style.add")}</button>}</li>
          ))}
        </ul>
      )}
      <p className="muted small"><Ltr>{t("style.noDigits")}</Ltr></p>
    </section>
  );
}
