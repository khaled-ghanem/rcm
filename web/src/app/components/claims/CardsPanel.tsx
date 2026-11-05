import { useCallback, useEffect, useState } from "react";
import { cardAction, getCard, listCards, removePayerCondition, type CardRow, type PayerCondition } from "../../../shared/api/desk";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Ltr, Spinner } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";

/**
 * The criteria cards (docs/recovery_change_plan.md C31, C36): for each service family, what shows a service of it was
 * needed, criterion by criterion. The shared library's cards are drafts until Teriaq's clinician approves them with
 * their sources; an organization's own card is approved and activated by its claims physician. Only an active card is
 * the standard a paper is read against; until then the generic triangle is. A payer's own conditions ride on a card.
 */
export function CardsPanel({ decides }: { decides: boolean }) {
  const { token } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const fmt = useFmt();
  const ar = lang === "ar";
  const [cards, setCards] = useState<CardRow[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [detail, setDetail] = useState<(CardRow & { payer_criteria: PayerCondition[] }) | null>(null);
  const [reviewer, setReviewer] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    if (!token) return;
    listCards(token).then((r) => setCards(r.cards)).catch(setError);
  }, [token]);
  useEffect(load, [load]);
  useEffect(() => {
    if (!token || !open) { setDetail(null); return; }
    getCard(token, open).then(setDetail).catch(setError);
  }, [token, open]);

  async function act(number: number, action: "approve" | "activate") {
    if (!token || !open) return;
    setBusy(true);
    setError(null);
    try {
      await cardAction(token, open, number, action, reviewer.trim() || undefined);
      setDetail(await getCard(token, open));
      load();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function drop(id: number) {
    if (!token || !open) return;
    try {
      await removePayerCondition(token, id);
      setDetail(await getCard(token, open));
    } catch (e) {
      setError(e);
    }
  }

  if (cards === null && error == null) return <Spinner label={t("common.loading")} />;
  const latest = (c: CardRow) => c.versions[c.versions.length - 1];
  const active = (c: CardRow) => c.versions.find((v) => v.status === "active");
  return (
    <section aria-labelledby="cards-h" data-testid="cards">
      <h2 id="cards-h" className="sr-only">{t("svc.recovery.view.cards")}</h2>
      <p className="muted">{t("cards.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      <div className="table-wrap">
        <table className="wl-table" data-testid="cards-table">
          <thead><tr><th>{t("cards.col.card")}</th><th>{t("cards.col.scope")}</th><th>{t("cards.col.status")}</th><th>{t("cards.col.criteria")}</th></tr></thead>
          <tbody>
            {(cards ?? []).map((c) => {
              const v = active(c) ?? latest(c);
              return (
                <tr key={`${c.shared}-${c.key}`} className={open === c.key ? "is-current" : undefined}>
                  <td><button type="button" className="link-btn" onClick={() => setOpen(open === c.key ? null : c.key)} dir="auto">{ar ? c.title_ar : c.title_en}</button></td>
                  <td>{t(c.shared ? "cards.shared" : "cards.own")}</td>
                  <td><span className={`status-chip card-${v?.status ?? "draft"}`}>{enumLabel(t, "desk.cardStatus", v?.status ?? "draft")}</span></td>
                  <td><Ltr>{fmt.num(v?.body.criteria.length ?? 0)}</Ltr></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {detail && (
        <section className="card-detail" aria-labelledby="card-h" data-testid="card-detail">
          <h3 id="card-h" dir="auto">{ar ? detail.title_ar : detail.title_en}</h3>
          {detail.versions.slice().reverse().map((v) => (
            <article key={v.number} className="card-version">
              <p className="small"><strong>{t("cards.version", { n: v.number })}</strong>{" "}
                <span className={`status-chip card-${v.status}`}>{enumLabel(t, "desk.cardStatus", v.status)}</span>{" "}
                {v.clinical_reviewer && <span className="muted">{t("cards.reviewedBy", { who: v.clinical_reviewer })}</span>}</p>
              {(ar ? v.body.note_ar : v.body.note_en) && <p className="muted small" dir="auto">{ar ? v.body.note_ar : v.body.note_en}</p>}
              <ul className="plain small">
                {v.body.criteria.map((c) => (
                  <li key={c.key}><strong dir="auto">{ar ? c.ar : c.en}</strong>
                    {(ar ? c.evidence_ar : c.evidence_en) && <span className="muted" dir="auto"> · {ar ? c.evidence_ar : c.evidence_en}</span>}
                    {c.codes?.length ? <span className="muted"> (<Ltr>{c.codes.join(", ")}</Ltr>)</span> : null}</li>
                ))}
              </ul>
              <p className="muted small">{t("cards.groups")}: {v.body.groups.map((g) => g.map((k) => {
                const c = v.body.criteria.find((x) => x.key === k);
                return c ? (ar ? c.ar : c.en) : k;
              }).join(t("cards.or"))).join(t("cards.and"))}</p>
              <p className="muted small">{v.body.sources.length ? `${t("cards.sources")}: ${v.body.sources.map((s) => s.title).join("؛ ")}` : t("cards.noSources")}</p>
              {decides && !detail.shared && v.status === "draft" && (
                <div className="row-actions">
                  <label className="field"><span>{t("cards.reviewer")}</span><input value={reviewer} dir="auto" onChange={(e) => setReviewer(e.target.value)} /></label>
                  <button type="button" className="btn" disabled={busy || reviewer.trim().length < 2} onClick={() => void act(v.number, "approve")}>{t("cards.approve")}</button>
                </div>
              )}
              {decides && !detail.shared && v.status === "approved" && (
                <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void act(v.number, "activate")}>{t("cards.activate")}</button>
              )}
            </article>
          ))}
          {detail.shared && <p className="muted small"><Icon name="info" size={14} /> {t("cards.sharedHint")}</p>}
          <h4>{t("cards.payer")}</h4>
          {detail.payer_criteria.length === 0 ? <p className="muted small">{t("cards.payerNone")}</p> : (
            <ul className="plain small" data-testid="card-payer">
              {detail.payer_criteria.map((p) => (
                <li key={p.id}><strong dir="auto">{p.payer}</strong>: <span dir="auto">{p.text}</span>
                  {p.codes.length > 0 && <> (<Ltr>{p.codes.join(", ")}</Ltr>)</>}
                  <span className="muted"> · {t("cards.source")}: <bdi dir="auto">{p.source}</bdi></span>
                  {decides && <button type="button" className="link-btn" onClick={() => void drop(p.id)}>{t("cards.remove")}</button>}</li>
              ))}
            </ul>
          )}
        </section>
      )}
    </section>
  );
}
