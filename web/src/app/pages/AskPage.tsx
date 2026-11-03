import { useEffect, useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";
import { ApiError, codeMessage, errorMessage } from "../../shared/api/client";
import { askAnswer, askOpen, askPeek, type Choice, type DoctorCard } from "../../shared/api/desk";
import { Logo } from "../../shared/brand/Logo";
import { ErrorBanner, Ltr, Spinner } from "../../shared/components/Common";
import { Icon } from "../../shared/components/Icon";
import { LanguageToggle } from "../../shared/components/LanguageToggle";
import { enumLabel, useLang, useT, useTitle, type MsgKey } from "../../shared/i18n";
import { useFmt } from "../../shared/i18n/format";

type Entry = { choice: Choice | ""; words: string; value: string };

/**
 * The treating doctor's question (docs/recovery_change_plan.md C9, C35, C43): opened from a link with the PIN, no
 * sign-in, on a phone. The minimum of the visit, the doctor's own short note, and one question with balanced choices
 * (present, absent, not assessed at the visit, other): never findings to agree to. The answer is written into a late
 * entry the claims physician reviews and copies into the medical record before anything reaches the payer.
 */
export function AskPage() {
  const t = useT();
  const fmt = useFmt();
  const { lang } = useLang();
  const ar = lang === "ar";
  useTitle(t("ask.title"));
  const { token = "" } = useParams();
  const [state, setState] = useState<string | null>(null);
  const [pin, setPin] = useState("");
  const [card, setCard] = useState<DoctorCard | null>(null);
  const [entries, setEntries] = useState<Record<string, Entry>>({});
  const [words, setWords] = useState("");
  const [none, setNone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [sent, setSent] = useState(false);

  useEffect(() => {
    askPeek(token).then((p) => setState(p.state)).catch((e) => { setState("invalid"); setError(e); });
  }, [token]);

  async function open(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const c = await askOpen(token, pin.trim());
      setCard(c);
      setEntries(Object.fromEntries(c.questions.map((q) => [q.key, { choice: "", words: "", value: "" }])));
    } catch (err) {
      setError(err);
      if (err instanceof ApiError && err.code.startsWith("link_")) setState(err.code.slice(5));
    } finally {
      setBusy(false);
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!card) return;
    setBusy(true);
    setError(null);
    try {
      const answers = none ? [] : card.questions.filter((q) => entries[q.key]?.choice).map((q) => ({
        key: q.key, choice: entries[q.key].choice as Choice, words: entries[q.key].words.trim() || undefined,
        value: entries[q.key].value.trim() || undefined }));
      await askAnswer(token, { pin: pin.trim(), answers, words: words.trim() || undefined, none_assessed: none });
      setSent(true);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const tries = error instanceof ApiError && error.code === "wrong_pin" ? /(\d+) tries left/.exec(error.message)?.[1] : null;
  const message = error == null ? null : tries ? t("ask.wrongPin", { n: tries }) : codeMessage(error, t) ?? errorMessage(error, t);
  const set = (key: string, patch: Partial<Entry>) => setEntries((x) => ({ ...x, [key]: { ...x[key], ...patch } }));
  const complete = none || (card?.questions ?? []).every((q) => {
    const e = entries[q.key];
    return e && e.choice && (!["present", "other"].includes(e.choice) || e.words.trim().length > 1);
  });

  return (
    <div className="auth auth-single ask-page">
      <main id="main" className="auth-main">
        <div className="auth-top"><Logo to={null} /><LanguageToggle /></div>
        <div className="auth-center">
          <section className="auth-card ask-card" aria-labelledby="ask-h" data-testid="ask-page">
            <h1 id="ask-h"><Icon name="user" />{t("ask.title")}</h1>
            {state === null && <Spinner label={t("common.loading")} />}
            {sent && (
              <div className="ok-note" role="status" data-testid="ask-done">
                <p><strong>{t("ask.done")}</strong></p>
                <p className="small">{t("ask.doneLede")}</p>
              </div>
            )}
            {!sent && state !== null && state !== "open" && (
              <p className="banner banner-error" role="alert" data-testid="ask-closed">{t(`ask.state.${state}` as MsgKey)}</p>
            )}
            {!sent && state === "open" && !card && (
              <form onSubmit={(e) => void open(e)} data-testid="ask-pin">
                <p className="muted small">{t("ask.pinLede")}</p>
                <ErrorBanner message={message} />
                <label className="field">
                  <span>{t("ask.pin")}</span>
                  <input value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 8))} inputMode="numeric"
                    autoComplete="one-time-code" dir="ltr" required minLength={4} data-testid="ask-pin-input" />
                </label>
                <button type="submit" className="btn btn-primary btn-block" disabled={busy || pin.length < 4}>{t("ask.open")}</button>
              </form>
            )}
            {!sent && card && (
              <form onSubmit={(e) => void submit(e)} data-testid="ask-card">
                <dl className="facts facts-grid ask-visit">
                  <div><dt>{t("ask.visit.date")}</dt><dd>{fmt.date(card.visit.date)}</dd></div>
                  {card.visit.mrn && <div><dt>{t("ask.visit.mrn")}</dt><dd><Ltr>{card.visit.mrn}</Ltr></dd></div>}
                  {(card.visit.sex || card.visit.age) && (
                    <div><dt>{t("ask.visit.patient")}</dt><dd>{[card.visit.sex ? enumLabel(t, "ask.sex", card.visit.sex.toUpperCase().slice(0, 1)) : null,
                      card.visit.age ? t("ask.visit.age", { n: card.visit.age }) : null].filter(Boolean).join(" · ")}</dd></div>
                  )}
                  {card.visit.department && <div><dt>{t("ask.visit.department")}</dt><dd dir="auto">{card.visit.department}</dd></div>}
                  <div><dt>{t("ask.visit.payer")}</dt><dd dir="auto">{(ar && card.visit.payer_ar) || card.visit.payer}</dd></div>
                  <div><dt>{t("ask.visit.service")}</dt><dd><Ltr>{card.visit.service_code}</Ltr> <span dir="auto">{card.visit.service}</span></dd></div>
                  <div><dt>{t("ask.visit.amount")}</dt><dd><Ltr>{fmt.amount(card.visit.amount)}</Ltr></dd></div>
                  {card.visit.code && <div><dt>{t("ask.visit.code")}</dt><dd><Ltr>{card.visit.code}</Ltr> <span className="muted small" dir="auto">{(ar ? card.visit.meaning_ar : card.visit.meaning_en) ?? ""}</span></dd></div>}
                </dl>
                {card.note && (
                  <details className="ask-note">
                    <summary>{t("ask.note")}</summary>
                    <p dir="auto" className="small">{card.note}</p>
                  </details>
                )}
                <p className="small"><strong>{t("ask.question")}</strong></p>
                <p className="muted small">{t("ask.questionLede")}</p>
                <ErrorBanner message={message} />
                {card.questions.map((q) => {
                  const e = entries[q.key] ?? { choice: "", words: "", value: "" };
                  return (
                    <fieldset key={q.key} className="ask-q" disabled={none} data-testid="ask-question">
                      <legend dir="auto">{ar ? q.ar : q.en}</legend>
                      <div className="ask-choices">
                        {q.choices.map((c) => (
                          <label key={c} className="check">
                            <input type="radio" name={`q-${q.key}`} value={c} checked={e.choice === c} onChange={() => set(q.key, { choice: c })} />
                            {enumLabel(t, "ask.choice", c)}
                          </label>
                        ))}
                      </div>
                      {(e.choice === "present" || e.choice === "other") && (
                        <label className="field">
                          <span>{t(e.choice === "present" ? "ask.found" : "ask.other")}</span>
                          <textarea rows={2} dir="auto" value={e.words} onChange={(ev) => set(q.key, { words: ev.target.value })} />
                        </label>
                      )}
                      {e.choice === "present" && q.numeric && (
                        <label className="field"><span>{t("ask.value")}</span>
                          <input dir="ltr" value={e.value} onChange={(ev) => set(q.key, { value: ev.target.value })} /></label>
                      )}
                    </fieldset>
                  );
                })}
                <label className="check ask-none"><input type="checkbox" checked={none} onChange={(e) => setNone(e.target.checked)} data-testid="ask-none" />{t("ask.none")}</label>
                <label className="field">
                  <span>{t("ask.words")}</span>
                  <textarea rows={2} dir="auto" value={words} onChange={(e) => setWords(e.target.value)} />
                </label>
                <p className="muted small">{t("ask.voice")}</p>
                <button type="submit" className="btn btn-primary btn-block" disabled={busy || !complete} data-testid="ask-send">{t("ask.send")}</button>
                <p className="muted small">{t("ask.until", { when: fmt.dateTime(card.expires_at) })}</p>
              </form>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
