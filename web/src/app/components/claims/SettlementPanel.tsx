import { useCallback, useEffect, useState } from "react";
import { approveSettlement, downloadSheet, getDossier, getSettlement, recordCommittee, type CommitteeOutcome, type SettlementLine, type SettlementPayer } from "../../../shared/api/claims";
import { errorMessage, saveBlob } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useLang, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Ltr } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";

const OUTCOMES: CommitteeOutcome[] = ["agreed_paid", "agreed_closed", "to_chi"];

/**
 * What is still denied after the appeals (docs/recovery_change_plan.md C24): per payer the lines, what the joint
 * committee agreed for each, the dossier for the CHI Conciliation and Settlement Center (printed to PDF from the
 * browser), and the finance approval it needs before it goes out.
 */
export function SettlementPanel({ canEdit, canApprove }: { canEdit: boolean; canApprove: boolean }) {
  const { token } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const fmt = useFmt();
  const [lines, setLines] = useState<SettlementLine[]>([]);
  const [payers, setPayers] = useState<SettlementPayer[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(() => {
    if (!token) return;
    getSettlement(token).then((r) => { setLines(r.lines); setPayers(r.payers); }).catch(setError);
  }, [token]);
  useEffect(load, [load]);

  async function run(call: () => Promise<unknown>) {
    setError(null);
    try {
      await call();
      load();
    } catch (e) {
      setError(e);
    }
  }

  async function print(payer: string) {
    if (!token) return;
    try {
      const r = await getDossier(token, payer, lang);
      const url = URL.createObjectURL(new Blob([r.html], { type: "text/html" }));
      const win = window.open(url, "_blank");
      if (win) win.addEventListener("load", () => win.print(), { once: true });
    } catch (e) {
      setError(e);
    }
  }

  async function book() {
    if (!token) return;
    try {
      const r = await downloadSheet(token, "/v1/recovery/settlement.xlsx", lang, "settlement_file.xlsx");
      saveBlob(r.blob, r.filename);
    } catch (e) {
      setError(e);
    }
  }

  if (payers === null) return null;
  const today = new Date().toISOString().slice(0, 10);
  return (
    <section aria-labelledby="settle-h" data-testid="settlement">
      <h3 id="settle-h">{t("settle.title")}</h3>
      <p className="muted small">{t("settle.lede")}</p>
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {payers.length === 0 ? <p className="muted small">{t("settle.none")}</p> : (
        <>
          <button type="button" className="btn btn-sm" onClick={() => void book()}><Icon name="download" size={14} />{t("settle.xlsx")}</button>
          {payers.map((p) => (
            <article key={p.payer} className="settle-payer" data-testid={`settle-${p.payer}`}>
              <p><strong><bdi>{p.payer}</bdi></strong> · <Ltr>{fmt.amount(p.amount)}</Ltr> · {t("settle.lines", { n: fmt.num(p.lines) })}{" "}
                <span className={`status-chip ${p.approved ? "pkg-sent" : "pkg-draft"}`}>{t(p.approved ? "settle.approved" : "settle.draft")}</span>
                {p.approved && p.approval && <span className="muted small"> {t("settle.by", { by: p.approval.by, at: p.approval.at })}</span>}</p>
              <div className="row-actions">
                <button type="button" className="btn btn-sm" onClick={() => void print(p.payer)}>{t("settle.print")}</button>
                {canApprove && !p.approved && p.lines > 0 && (
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => void run(() => approveSettlement(token!, p.payer))} data-testid="settle-approve">{t("settle.approve")}</button>
                )}
              </div>
              <div className="table-wrap">
                <table className="wl-table">
                  <thead><tr><th>{t("tri.col.line")}</th><th>{t("settle.service")}</th><th className="num">{t("tri.col.amount")}</th><th>{t("settle.committee")}</th></tr></thead>
                  <tbody>
                    {lines.filter((l) => l.payer === p.payer).map((l) => (
                      <tr key={`${l.claim}-${l.item}`}>
                        <td><Ltr>{l.claim}/{l.item}</Ltr></td><td dir="auto">{l.service}</td><td className="num"><Ltr>{fmt.amount(l.amount)}</Ltr></td>
                        <td>{canEdit ? (
                          <select value={l.committee} aria-label={t("settle.committee")} onChange={(e) => e.target.value && void run(() =>
                            recordCommittee(token!, { claim_ref: l.claim, item_seq: l.item, outcome: e.target.value as CommitteeOutcome, met_on: today }))}>
                            <option value="">{t("settle.notMet")}</option>
                            {OUTCOMES.map((o) => <option key={o} value={o}>{enumLabel(t, "settle.outcome", o)}</option>)}
                          </select>
                        ) : (l.committee ? enumLabel(t, "settle.outcome", l.committee) : t("settle.notMet"))}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>
          ))}
        </>
      )}
    </section>
  );
}
