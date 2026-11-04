import { useEffect, useState } from "react";
import { confirmSheet, getRoundDoctors, getRoundSheet, readRoundSheet, type Choice, type RoundDoctor, type SheetReading } from "../../../shared/api/desk";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Ltr } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";

const CHOICES: Choice[] = ["present", "absent", "not_assessed", "other"];

/**
 * The printed round sheet (docs/recovery_change_plan.md C42): a sheet per treating doctor with their open questions,
 * printed from the browser; a photo of the signed sheet read for its ticks; the claims physician corrects what was read,
 * types the words the doctor wrote, and confirms question by question. Nothing counts until confirmed.
 */
export function RoundSheet({ onDone }: { onDone: () => void }) {
  const { token } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const fmt = useFmt();
  const [doctors, setDoctors] = useState<RoundDoctor[] | null>(null);
  const [reading, setReading] = useState<SheetReading | null>(null);
  const [picked, setPicked] = useState<Record<string, Choice | "">>({});
  const [words, setWords] = useState<Record<string, string>>({});
  const [done, setDone] = useState<Record<number, boolean>>({});
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!token) return;
    getRoundDoctors(token).then((r) => setDoctors(r.doctors)).catch(setError);
  }, [token]);

  async function print(d: RoundDoctor) {
    if (!token) return;
    try {
      const r = await getRoundSheet(token, d.clinician_id, lang);
      const url = URL.createObjectURL(new Blob([r.html], { type: "text/html" }));
      const win = window.open(url, "_blank");
      if (win) win.addEventListener("load", () => win.print(), { once: true });
    } catch (e) {
      setError(e);
    }
  }

  async function read(file: File | undefined) {
    if (!token || !file) return;
    setBusy(true);
    setError(null);
    try {
      const r = await readRoundSheet(token, file);
      setReading(r);
      setPicked(Object.fromEntries(r.answers.map((a) => [`${a.link_id}:${a.key}`, a.choice ?? ""])));
      setWords({});
      setDone({});
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function confirm(linkId: number) {
    if (!token || !reading) return;
    const rows = reading.answers.filter((a) => a.link_id === linkId);
    const answers = rows.flatMap((a) => {
      const choice = picked[`${linkId}:${a.key}`];
      return choice ? [{ key: a.key, choice, words: words[`${linkId}:${a.key}`] ?? "" }] : [];
    });
    try {
      await confirmSheet(token, linkId, { answers, words: "", signed: Boolean(reading.signed) });
      setDone((d) => ({ ...d, [linkId]: true }));
      onDone();
    } catch (e) {
      setError(e);
    }
  }

  const links = reading ? Array.from(new Set(reading.answers.map((a) => a.link_id))) : [];
  return (
    <section className="round-sheet" aria-labelledby="round-h" data-testid="round-sheet">
      <h3 id="round-h"><Icon name="letter" size={16} /> {t("round.title")}</h3>
      <p className="muted small">{t("round.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {doctors && doctors.length === 0 && <p className="muted small">{t("round.none")}</p>}
      {doctors && doctors.length > 0 && (
        <ul className="plain round-doctors" data-testid="round-doctors">
          {doctors.map((d) => (
            <li key={d.clinician_id}>
              <span dir="auto">{d.name}</span>{d.department && <span className="muted small" dir="auto"> · {d.department}</span>}
              <span className="muted small"> · {t("round.questions", { n: fmt.num(d.questions) })}</span>{" "}
              <button type="button" className="btn btn-sm" onClick={() => void print(d)}><Icon name="download" size={14} />{t("round.print")}</button>
            </li>
          ))}
        </ul>
      )}
      <label className="field round-photo"><span>{t("round.photo")}</span>
        <input type="file" accept="image/*" capture="environment" disabled={busy} data-testid="round-photo"
          onChange={(e) => { void read(e.target.files?.[0]); e.target.value = ""; }} /></label>
      {reading && (
        <div data-testid="round-reading">
          <p className={`evidence small${reading.signed ? "" : " warn"}`}>{t(reading.signed ? "round.signed" : "round.unsigned")}</p>
          {links.map((linkId) => (
            <article key={linkId} className="round-link">
              {reading.answers.filter((a) => a.link_id === linkId).map((a, i) => (
                <div key={a.key} className="round-q">
                  {i === 0 && <p className="small"><strong>{t("round.claim", { claim: a.claim_ref, item: a.item_seq })}</strong></p>}
                  <p className="small" dir="auto">{lang === "ar" ? a.ar : a.en}</p>
                  <div className="row-actions">
                    <select value={picked[`${linkId}:${a.key}`] ?? ""} aria-label={t("round.choice")} disabled={done[linkId]}
                      onChange={(e) => setPicked((p) => ({ ...p, [`${linkId}:${a.key}`]: e.target.value as Choice | "" }))}>
                      <option value="">{t("round.unclear")}</option>
                      {CHOICES.map((c) => <option key={c} value={c}>{enumLabel(t, "desk.choice", c)}</option>)}
                    </select>
                    {(picked[`${linkId}:${a.key}`] === "present" || picked[`${linkId}:${a.key}`] === "other") && (
                      <input className="round-words" placeholder={t("round.words")} dir="auto" disabled={done[linkId]}
                        value={words[`${linkId}:${a.key}`] ?? ""} onChange={(e) => setWords((w) => ({ ...w, [`${linkId}:${a.key}`]: e.target.value }))} />
                    )}
                    {a.choice === null && <span className="muted small">{t("round.readUnclear")}</span>}
                  </div>
                </div>
              ))}
              {done[linkId] ? <p className="small"><Icon name="check" size={14} /> {t("round.confirmed")}</p> : (
                <button type="button" className="btn btn-primary btn-sm" disabled={!reading.signed}
                  onClick={() => void confirm(linkId)}>{t("round.confirm")}</button>
              )}
            </article>
          ))}
          {reading.foreign_codes > 0 && <p className="muted small"><Ltr>{fmt.num(reading.foreign_codes)}</Ltr> {t("round.foreign")}</p>}
        </div>
      )}
    </section>
  );
}
