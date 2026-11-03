import { useState } from "react";
import { runBacktest } from "../../../shared/api/claims";
import { errorMessage, saveBlob } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { useLang, useT } from "../../../shared/i18n";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";

/** A month the team already closed, run through the triage blind beside what the team got back (C46): the workbook of
 * what was actionable. Nothing is stored. */
export function BacktestBox() {
  const { token } = useAuth();
  const { lang } = useLang();
  const t = useT();
  const [claims, setClaims] = useState<File | null>(null);
  const [settlement, setSettlement] = useState<File | null>(null);
  const [approvals, setApprovals] = useState<File | null>(null);
  const [order, setOrder] = useState<"" | "DMY" | "MDY">("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function run() {
    if (!token || !claims || !settlement) return;
    setBusy(true);
    setError(null);
    try {
      const r = await runBacktest(token, { claims, settlement, approvals: approvals ?? undefined }, lang, order || undefined);
      saveBlob(r.blob, r.filename);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  const pick = (set: (f: File | null) => void) => (e: React.ChangeEvent<HTMLInputElement>) => set(e.target.files?.[0] ?? null);
  return (
    <div className="backtest" data-testid="backtest">
      <p className="muted small">{t("backtest.lede")}</p>
      <div className="filter-row">
        <label className="field"><span>{t("backtest.claims")}</span><input type="file" accept=".xlsx,.csv" onChange={pick(setClaims)} data-testid="backtest-claims" /></label>
        <label className="field"><span>{t("backtest.settlement")}</span><input type="file" accept=".xlsx,.csv" onChange={pick(setSettlement)} data-testid="backtest-settlement" /></label>
        <label className="field"><span>{t("backtest.approvals")}</span><input type="file" accept=".xlsx,.csv" onChange={pick(setApprovals)} /></label>
        <label className="field narrow"><span>{t("map.order")}</span>
          <select value={order} onChange={(e) => setOrder(e.target.value as "" | "DMY" | "MDY")}>
            <option value="">{t("backtest.orderAuto")}</option><option value="DMY">{t("map.dmy")}</option><option value="MDY">{t("map.mdy")}</option>
          </select>
        </label>
      </div>
      <button type="button" className="btn btn-primary" disabled={busy || !claims || !settlement} onClick={() => void run()} data-testid="backtest-run">{t("backtest.run")}</button>
      {busy && <Spinner label={t("backtest.running")} />}
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
    </div>
  );
}
