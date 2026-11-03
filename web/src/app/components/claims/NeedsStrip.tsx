import { useCallback, useEffect, useState } from "react";
import { downloadSheet, enterPrices, getNeeds, uploadFilledApprovals, type NeedsPacket } from "../../../shared/api/claims";
import { errorMessage, saveBlob } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { useLang, useNameIn, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Ltr } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";

/**
 * What the rejections team needs from other departments (docs/recovery_change_plan.md C39): at most three cards, largest
 * money first. The approvals desk gets a sheet to fill, the prices are typed for the denied services only, the medical
 * records office gets a pull list; the specialist sends them and loads the answers here.
 */
export function NeedsStrip({ canEdit, revision, onChanged }: { canEdit: boolean; revision: unknown; onChanged: () => void }) {
  const { token } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const fmt = useFmt();
  const nameIn = useNameIn();
  const [packets, setPackets] = useState<NeedsPacket[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [prices, setPrices] = useState<Record<string, string>>({});

  const load = useCallback(() => {
    if (token) getNeeds(token).then((r) => setPackets(r.packets)).catch(setError);
  }, [token]);
  useEffect(load, [load, revision]);

  async function sheet(path: string, fallback: string) {
    if (!token) return;
    try {
      const r = await downloadSheet(token, path, lang, fallback);
      saveBlob(r.blob, r.filename);
    } catch (e) {
      setError(e);
    }
  }
  async function filled(file: File | undefined) {
    if (!token || !file) return;
    try {
      const r = await uploadFilledApprovals(token, file);
      setNotice(t("needs.filledDone", { n: fmt.num(r.approvals), skipped: fmt.num(r.skipped) }));
      onChanged();
      load();
    } catch (e) {
      setError(e);
    }
  }
  async function savePrices(payer: string, codes: string[]) {
    if (!token) return;
    const list = codes.map((c) => ({ service_code: c, price: Number(prices[`${payer}|${c}`]) })).filter((p) => p.price > 0);
    if (!list.length) return;
    try {
      await enterPrices(token, payer, list);
      setNotice(t("needs.pricesDone", { n: fmt.num(list.length) }));
      onChanged();
      load();
    } catch (e) {
      setError(e);
    }
  }

  if (!packets.length) return null;
  return (
    <section className="needs" aria-labelledby="needs-h" data-testid="needs">
      <h3 id="needs-h"><Icon name="folder" />{t("needs.title")}</h3>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {notice && <p className="ok-note" role="status">{notice}</p>}
      <div className="needs-cards">
        {packets.map((p) => (
          <article key={p.kind} className="needs-card" data-testid={`needs-${p.kind}`} aria-labelledby={`needs-${p.kind}-h`}>
            <h4 id={`needs-${p.kind}-h`}>{t(`needs.${p.kind}.title`)}</h4>
            <p className="small">{t("needs.unlocks", { n: fmt.num(p.lines), amount: fmt.amount(p.at_stake) })}</p>
            {p.kind === "approvals" && (
              <>
                <ul className="plain small">
                  {(p.payers ?? []).map((x) => (
                    <li key={x.payer}><bdi dir="auto">{nameIn(x.payer, x.payer_ar)}</bdi>: {t("needs.window", { from: fmt.date(x.from ?? ""), to: fmt.date(x.to ?? "") })} · {t("needs.lines", { n: fmt.num(x.lines) })}</li>
                  ))}
                </ul>
                <p className="muted small">{t("needs.approvals.how")}</p>
                <div className="row-actions">
                  <button type="button" className="btn btn-sm" onClick={() => void sheet("/v1/recovery/needs/approvals.xlsx", "approvals_to_fill.xlsx")} data-testid="needs-approvals-sheet">
                    <Icon name="download" size={15} />{t("needs.approvals.sheet")}</button>
                  {canEdit && (
                    <label className="btn btn-sm btn-primary">
                      <Icon name="upload" size={15} />{t("needs.approvals.upload")}
                      <input type="file" accept=".xlsx,.csv" hidden onChange={(e) => void filled(e.target.files?.[0])} data-testid="needs-approvals-file" />
                    </label>
                  )}
                </div>
              </>
            )}
            {p.kind === "prices" && (p.payers ?? []).map((x) => (
              <div key={x.payer} className="needs-prices">
                <p className="small"><bdi dir="auto">{nameIn(x.payer, x.payer_ar)}</bdi></p>
                <table className="needs-price-table">
                  <tbody>
                    {(x.services ?? []).map((s) => (
                      <tr key={s.service_code}>
                        <th scope="row"><Ltr>{s.service_code}</Ltr> <span className="muted small" dir="auto">{s.service_name}</span>
                          <span className="muted small"> · {t("needs.claims", { n: fmt.num(s.claims) })}</span></th>
                        <td><input type="number" min={0} step="0.01" inputMode="decimal" aria-label={t("needs.prices.price", { code: s.service_code })}
                          value={prices[`${x.payer}|${s.service_code}`] ?? ""} disabled={!canEdit}
                          onChange={(e) => setPrices((v) => ({ ...v, [`${x.payer}|${s.service_code}`]: e.target.value }))} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {canEdit && <button type="button" className="btn btn-sm btn-primary" data-testid="needs-prices-save"
                  onClick={() => void savePrices(x.payer, (x.services ?? []).map((s) => s.service_code))}>{t("needs.prices.save")}</button>}
              </div>
            ))}
            {p.kind === "prices" && <p className="muted small">{t("needs.prices.how")}</p>}
            {p.kind === "records" && (
              <>
                <p className="muted small">{t("needs.records.how")}</p>
                <button type="button" className="btn btn-sm" onClick={() => void sheet("/v1/recovery/needs/records.xlsx", "records_pull_list.xlsx")} data-testid="needs-records-sheet">
                  <Icon name="download" size={15} />{t("needs.records.sheet")}</button>
              </>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}
