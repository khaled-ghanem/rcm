import { useCallback, useEffect, useState } from "react";
import { getBenefits, getEligibilityCard, uploadBenefits } from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { useLang, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Ltr } from "../../../shared/components/Common";
import { Icon } from "../../../shared/components/Icon";

/**
 * Coverage denials (C20, C6): the payers whose limit denials are worth their table of benefits (uploaded here, per
 * policy class), and the front desk's registration card for the eligibility denials, printed from the browser.
 */
export function CoverageStrip({ canEdit, onChanged }: { canEdit: boolean; onChanged: () => void }) {
  const { token } = useAuth();
  const t = useT();
  const { lang } = useLang();
  const fmt = useFmt();
  const [needed, setNeeded] = useState<{ payer: string; lines: number; at_stake: number }[]>([]);
  const [classes, setClasses] = useState<Record<string, string>>({});
  const [done, setDone] = useState<Record<string, number>>({});
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(() => {
    if (!token) return;
    getBenefits(token).then((r) => setNeeded(r.needed)).catch(setError);
  }, [token]);
  useEffect(load, [load]);

  async function upload(payer: string, file: File | undefined) {
    if (!token || !file) return;
    try {
      const r = await uploadBenefits(token, payer, classes[payer] ?? "", file);
      setDone((d) => ({ ...d, [payer]: r.rows }));
      onChanged();
    } catch (e) {
      setError(e);
    }
  }

  async function card() {
    if (!token) return;
    try {
      const r = await getEligibilityCard(token, lang);
      const url = URL.createObjectURL(new Blob([r.html], { type: "text/html" }));
      const win = window.open(url, "_blank");
      if (win) win.addEventListener("load", () => win.print(), { once: true });
    } catch (e) {
      setError(e);
    }
  }

  return (
    <div className="coverage-strip" data-testid="coverage-strip">
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {canEdit && needed.map((n) => (
        <p key={n.payer} className="evidence small" data-testid={`benefits-${n.payer}`}>
          <Icon name="folder" size={14} /> {t("cov.ask", { payer: n.payer, lines: fmt.num(n.lines), amount: fmt.amount(n.at_stake) })}{" "}
          {done[n.payer] != null ? <span>{t("cov.saved", { n: fmt.num(done[n.payer]) })}</span> : (
            <>
              <input className="cov-class" placeholder={t("cov.class")} aria-label={t("cov.class")} value={classes[n.payer] ?? ""}
                onChange={(e) => setClasses((c) => ({ ...c, [n.payer]: e.target.value }))} />
              <input type="file" accept=".xlsx,.csv" aria-label={t("cov.upload", { payer: n.payer })} onChange={(e) => void upload(n.payer, e.target.files?.[0])} />
            </>
          )}
        </p>
      ))}
      <button type="button" className="btn btn-sm btn-quiet" onClick={() => void card()} data-testid="eligibility-card">
        <Icon name="download" size={14} /><Ltr>{t("cov.card")}</Ltr></button>
    </div>
  );
}
