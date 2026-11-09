import { useEffect, useState, type FormEvent } from "react";
import { checkClaim, checkStoredClaim, listClaims, type CheckReport, type ClaimInput, type ClaimRow } from "../../../shared/api/claims";
import { errorMessage } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { enumLabel, useNameIn, useT } from "../../../shared/i18n";
import { useFmt } from "../../../shared/i18n/format";
import { ErrorBanner, Spinner } from "../../../shared/components/Common";
import { CheckReportView } from "./CheckReportView";
import { ClaimsFileDrop } from "./ClaimsFileDrop";
import { IntakeCard } from "../Intake";

interface ItemDraft {
  service_code: string;
  service_name: string;
  quantity: string;
  unit_price: string;
}

const ENCOUNTERS: ClaimInput["encounter_type"][] = ["outpatient", "emergency", "inpatient"];
const today = () => new Date().toISOString().slice(0, 10);
const blankItem = (): ItemDraft => ({ service_code: "", service_name: "", quantity: "1", unit_price: "" });

/** Claim Check's workspace: its own intake (the unbilled claims, before they go to the payer), then a claim checked
 * by reference or typed here (never stored). */
export function CheckPanel() {
  const { token, me } = useAuth();
  const t = useT();
  const nameIn = useNameIn();
  const fmt = useFmt();
  const [drafts, setDrafts] = useState<ClaimRow[] | null>(null);
  const [draftTotal, setDraftTotal] = useState(0);
  const [loads, setLoads] = useState(0);
  const [picked, setPicked] = useState("");
  const [report, setReport] = useState<CheckReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [payer, setPayer] = useState("");
  const [member, setMember] = useState("");
  const [encounter, setEncounter] = useState<ClaimInput["encounter_type"]>("outpatient");
  const [serviceDate, setServiceDate] = useState(today());
  const [submitOn, setSubmitOn] = useState(today());
  const [paRefs, setPaRefs] = useState("");
  const [items, setItems] = useState<ItemDraft[]>([blankItem()]);
  const [note, setNote] = useState("");

  useEffect(() => {
    if (!token) return;
    listClaims(token, { state: "draft", limit: 200 })
      .then((r) => { setDrafts(r.claims); setDraftTotal(r.total); })
      .catch(() => setDrafts([]));
  }, [token, loads]);

  async function run(call: () => Promise<CheckReport>) {
    setBusy(true);
    setError(null);
    try {
      setReport(await call());
    } catch (e) {
      setReport(null);
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    const claim: ClaimInput = {
      payer: payer.trim(), member_id: member.trim() || undefined, encounter_type: encounter, service_date: serviceDate,
      submitted_on: submitOn || undefined, pa_refs: paRefs.split(/[,،\s]+/).map((s) => s.trim()).filter(Boolean), diagnoses: [],
      items: items.map((i) => ({ service_code: i.service_code.trim(), service_name: i.service_name.trim() || undefined,
        quantity: Number(i.quantity), unit_price: Number(i.unit_price) })),
      documents: note.trim() ? [{ doc_type: "clinical_note", text: note, attached: true }] : [],
    };
    void run(() => checkClaim(token, claim));
  }

  const setItem = (n: number, patch: Partial<ItemDraft>) => setItems((xs) => xs.map((x, i) => (i === n ? { ...x, ...patch } : x)));
  const itemsValid = items.every((i) => i.service_code.trim() && Number(i.quantity) > 0 && i.unit_price !== "" && Number(i.unit_price) >= 0);

  return (
    <div className="check-panel">
      {drafts !== null && (
        <IntakeCard step="1" title={t("intake.claims.title")} lede={t("intake.claims.lede")} hasData={draftTotal > 0} template="claims"
          summary={t("intake.claims.loaded", { n: fmt.num(draftTotal) })} testId="check-intake">
          {me?.role === "viewer" ? <p className="muted">{t("up.viewer")}</p>
            : <ClaimsFileDrop table="claims" replaceable={draftTotal > 0} hint={t("intake.claims.formats")} onLoaded={() => setLoads((n) => n + 1)} />}
        </IntakeCard>
      )}
      <section className="panel" aria-labelledby="check-pick-h">
        <h2 id="check-pick-h">{t("check.pick")}</h2>
        <p className="muted small">{t("check.pickLede")}</p>
        {drafts === null ? <Spinner label={t("common.loading")} /> : drafts.length === 0 ? (
          <p className="muted" data-testid="check-no-drafts">{t("check.noDrafts")}</p>
        ) : (
          <div className="filter-row">
            <label className="field grow">
              <span>{t("check.claim")}</span>
              <select value={picked} onChange={(e) => setPicked(e.target.value)}>
                <option value="">{t("check.choose")}</option>
                {drafts.map((c) => (
                  <option key={c.claim_ref} value={c.claim_ref}>{`${c.claim_ref} · ${nameIn(c.payer, c.payer_ar)} · ${fmt.date(c.service_date)} · ${fmt.amount(c.billed)}`}</option>
                ))}
              </select>
            </label>
            <button type="button" className="btn btn-primary" disabled={!picked || busy || !token}
              onClick={() => token && void run(() => checkStoredClaim(token, picked))}>{t("check.run")}</button>
          </div>
        )}
      </section>

      <form className="panel check-form" onSubmit={submit} aria-labelledby="check-enter-h" data-testid="check-form">
        <h2 id="check-enter-h">{t("check.enter")}</h2>
        <p className="muted small">{t("check.enterLede")}</p>
        <div className="form-grid">
          <label className="field"><span>{t("check.payer")}</span><input value={payer} onChange={(e) => setPayer(e.target.value)} required dir="auto" /></label>
          <label className="field"><span>{t("check.member")}</span><input value={member} onChange={(e) => setMember(e.target.value)} dir="ltr" autoComplete="off" /></label>
          <label className="field"><span>{t("check.encounter")}</span>
            <select value={encounter} onChange={(e) => setEncounter(e.target.value as ClaimInput["encounter_type"])}>
              {ENCOUNTERS.map((x) => <option key={x} value={x}>{enumLabel(t, "encounter", x)}</option>)}
            </select>
          </label>
          <label className="field"><span>{t("check.serviceDate")}</span><input type="date" value={serviceDate} onChange={(e) => setServiceDate(e.target.value)} required /></label>
          <label className="field"><span>{t("check.submitOn")}</span><input type="date" value={submitOn} min={serviceDate} onChange={(e) => setSubmitOn(e.target.value)} /></label>
          <label className="field"><span>{t("check.paRefs")}</span><input value={paRefs} onChange={(e) => setPaRefs(e.target.value)} dir="ltr" /></label>
        </div>
        <fieldset className="items-fieldset">
          <legend>{t("check.items")}</legend>
          {items.map((item, n) => (
            <div className="item-row" key={n} data-testid="check-item-row">
              <label className="field"><span>{t("check.code")}</span><input value={item.service_code} onChange={(e) => setItem(n, { service_code: e.target.value })} required dir="ltr" /></label>
              <label className="field grow"><span>{t("check.name")}</span><input value={item.service_name} onChange={(e) => setItem(n, { service_name: e.target.value })} dir="auto" /></label>
              <label className="field narrow"><span>{t("check.qty")}</span><input type="number" min="0.01" step="any" value={item.quantity} onChange={(e) => setItem(n, { quantity: e.target.value })} required /></label>
              <label className="field narrow"><span>{t("check.price")}</span><input type="number" min="0" step="any" value={item.unit_price} onChange={(e) => setItem(n, { unit_price: e.target.value })} required /></label>
              {items.length > 1 && (
                <button type="button" className="btn btn-quiet" aria-label={t("check.removeItem", { n: n + 1 })} onClick={() => setItems((xs) => xs.filter((_x, i) => i !== n))}>×</button>
              )}
            </div>
          ))}
          <button type="button" className="btn" onClick={() => setItems((xs) => [...xs, blankItem()])}>{t("check.addItem")}</button>
        </fieldset>
        <label className="field">
          <span>{t("check.note")}</span>
          <textarea rows={4} value={note} onChange={(e) => setNote(e.target.value)} dir="auto" />
          <small className="muted">{t("check.noteHint")}</small>
        </label>
        <div className="row-actions">
          <button type="submit" className="btn btn-primary" disabled={busy || !token || !payer.trim() || !itemsValid}>{t("check.submit")}</button>
        </div>
      </form>

      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {busy && <Spinner label={t("check.checking")} />}
      {report && !busy && <CheckReportView report={report} />}
    </div>
  );
}
