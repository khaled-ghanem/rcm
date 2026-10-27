import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { uploadClaimsFile, type UploadKind } from "../../shared/api/claims";
import { errorMessage, LocalError } from "../../shared/api/client";
import { canMapNames, inAdminConsole, useAuth } from "../auth";
import { ErrorBanner, Spinner } from "../../shared/components/Common";
import { BranchNote } from "../components/Branch";
import { Dropzone } from "../components/Dropzone";
import { Icon, type IconName } from "../../shared/components/Icon";
import { AnswersUpload } from "../components/outcomes/AnswersUpload";
import { useT, useTitle, type MsgKey } from "../../shared/i18n";
import { productsOf, SERVICES, type Product } from "../../shared/products";
import { RecentFiles, UploadPage } from "./UploadPage";

type FileType = "claims" | "approvals" | "coverage" | "nphies" | "requests" | "answers";

interface TypeInfo {
  id: FileType;
  service: Product;
  icon: IconName;
  /** The header of the template a person can download and fill. */
  columns: string[];
  required: number; // the first `required` columns must be there
  /** FHIR JSON, not a table: no template, the resources it reads instead of columns */
  json?: boolean;
}

// the files that belong to a branch (approvals and coverage are the member's, hospital-wide)
const BRANCH_KINDS = new Set(["claims", "requests", "answers"]);
const TYPES: TypeInfo[] = [
  { id: "claims", service: "recovery", icon: "claim", required: 5,
    columns: ["claim_ref", "payer", "service_date", "service_code", "quantity", "unit_price", "amount", "service_name", "member_id",
      "encounter_type", "submitted_on", "pa_refs", "diagnoses", "outcome", "approved_amount", "reason_codes", "remark", "decided_on"] },
  { id: "approvals", service: "recovery", icon: "ready", required: 7,
    columns: ["pa_ref", "member_id", "payer", "service_code", "approved_qty", "decided_on", "valid_until"] },
  { id: "coverage", service: "recovery", icon: "users", required: 4, columns: ["member_id", "payer", "policy_start", "policy_end", "policy_class"] },
  { id: "nphies", service: "recovery", icon: "link", required: 2, columns: ["ClaimResponse", "CommunicationRequest"], json: true },
  { id: "requests", service: "prior_auth", icon: "review", required: 8,
    columns: ["VisitDateTime", "CategoryName", "ServiceCategory", "SubRequest", "ServiceCode", "ServiceDate", "RequestQuantity",
      "RequestAmount", "ServiceName", "DoctorDepartmentName", "Grade", "CompanyName", "ICDCODE", "ChiefComplains", "Age", "PatientID"] },
  { id: "answers", service: "insights", icon: "chart", required: 8,
    columns: ["VisitDateTime", "CategoryName", "ServiceCategory", "SubRequest", "ServiceCode", "ServiceDate", "RequestQuantity",
      "RequestAmount", "ServiceName", "DoctorDepartmentName", "LastStatus", "ApprovedQuantity", "ApprovedAmount",
      "rejection_reason", "LastApprovalStaffRemarks", "LastApprovalDateTime"] },
];

/** A CSV with the header only, UTF-8 with a BOM so Excel opens Arabic text correctly. */
function downloadTemplate(info: TypeInfo) {
  const blob = new Blob(["﻿" + info.columns.join(",") + "\n"], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `teriaq-template-${info.id}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Claims, approvals or coverage for the recovery agent and the claim check: uploaded whole or not at all. */
function ClaimsDataUpload({ kind }: { kind: UploadKind }) {
  const { token } = useAuth();
  const t = useT();
  const [replace, setReplace] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function load(file: File | undefined) {
    if (!token || !file) return;
    if (kind === "nphies" ? !/\.(json|ndjson)$/i.test(file.name) : !/\.(xlsx|csv)$/i.test(file.name)) {
      setError(new LocalError(kind === "nphies" ? "upload.badJson" : "upload.badType"));
      return;
    }
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const r = await uploadClaimsFile(token, kind, file, replace);
      setDone(t(`data.done.${kind}` as MsgKey, r as Record<string, number>));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="answers-upload" data-testid={`data-${kind}`}>
      <Dropzone onFile={(f) => void load(f)} disabled={busy || !token} hint={t(kind === "nphies" ? "up.nphiesFormat" : "up.dates")} title={t("up.drop")}
        accept={kind === "nphies" ? ".json,.ndjson,application/json,application/fhir+json" : undefined} />
      {kind === "claims" && (
        <label className="check-inline"><input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} /> {t("data.replace")}</label>
      )}
      {busy && <Spinner label={t("data.loading")} />}
      <ErrorBanner message={error == null ? null : errorMessage(error, t)} />
      {done && (
        <div className="banner banner-info" role="status">
          <strong>{done}</strong>{" "}
          <Link to="/recovery">{t("up.toRecovery")}</Link>
        </div>
      )}
    </div>
  );
}

/**
 * One place for every file the services read. Pick what the file is; the page says what it must hold (with a
 * template), uploads it to the right service and links to the result.
 */
export function UploadCenterPage() {
  const t = useT();
  const { me } = useAuth();
  const [params, setParams] = useSearchParams();
  const products = productsOf(me?.products);
  const offered = TYPES.filter((x) => products.includes(x.service));
  const picked = offered.find((x) => x.id === params.get("type")) ?? null;
  const [answersDone, setAnswersDone] = useState(false);
  const canUpload = canMapNames(me?.role);
  useTitle(t("up.title"));

  return (
    <>
      <div className="svc-head">
        <div className="svc-head-inner no-tabs">
          <nav className="crumbs" aria-label={t("site.breadcrumbs")}>
            <Link to="/">{t("site.home")}</Link><Icon name="chevron" size={14} flip /><span aria-current="page">{t("up.title")}</span>
          </nav>
          <div className="svc-head-main">
            <span className="svc-glyph is-lg" aria-hidden="true"><Icon name="upload" size={24} /></span>
            <div className="svc-head-text">
              <h1>{t("up.title")}</h1>
              <p>{t("up.lede")}</p>
            </div>
          </div>
        </div>
      </div>
      <div className="page">
        {!canUpload && <div className="banner banner-warn" role="status">{t("up.viewer")}</div>}
        {canUpload && picked && BRANCH_KINDS.has(picked.id) && <BranchNote />}
        <div className="upc">
          <section aria-labelledby="upc-step1">
            <h2 id="upc-step1" className="upc-step-title"><span className="upc-step-no">1</span>{t("up.step1")}</h2>
            <div className="upc-types" role="radiogroup" aria-labelledby="upc-step1">
              {offered.map((x) => (
                <button key={x.id} type="button" role="radio" aria-checked={picked?.id === x.id} className="upc-type"
                  disabled={!canUpload} onClick={() => { setAnswersDone(false); setParams({ type: x.id }, { replace: true }); }}>
                  <span className={`svc-glyph${x.service === "recovery" ? " is-gold" : ""}`} aria-hidden="true"><Icon name={x.icon} size={20} /></span>
                  <span className="upc-type-text">
                    <span className="upc-type-name">{t(`up.type.${x.id}` as MsgKey)}</span>
                    <span className="upc-type-desc">{t(`up.type.${x.id}.desc` as MsgKey)}</span>
                    <span className="used-by"><Icon name={SERVICES[x.service].icon} size={13} />{t(`svc.${x.service}.name` as MsgKey)}</span>
                  </span>
                  <span className="upc-check" aria-hidden="true"><Icon name="check" size={12} /></span>
                </button>
              ))}
            </div>
          </section>

          <section aria-labelledby="upc-step2">
            <h2 id="upc-step2" className="upc-step-title"><span className="upc-step-no">2</span>{t("up.step2")}</h2>
            {!picked ? <p className="unavailable">{t("up.pickFirst")}</p> : (
              <div className="upc-panel" data-testid="upc-panel">
                <div className="upc-panel-head">
                  <div style={{ flex: "1 1 20rem" }}>
                    <h3>{t(`up.type.${picked.id}` as MsgKey)}</h3>
                    <p>{t(`up.type.${picked.id}.desc` as MsgKey)}</p>
                    <p className="muted small" style={{ margin: "var(--s-3) 0 0" }}>{t("up.required")}</p>
                    <ul className="col-chips" aria-label={t("up.required")}>
                      {picked.columns.slice(0, picked.required).map((c) => <li key={c}>{c}</li>)}
                    </ul>
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", gap: "var(--s-2)", alignItems: "flex-start" }}>
                    <span className="used-by"><Icon name={SERVICES[picked.service].icon} size={14} />{t("up.usedBy", { service: t(`svc.${picked.service}.name` as MsgKey) })}</span>
                    {!picked.json && (
                      <button type="button" className="btn btn-sm" onClick={() => downloadTemplate(picked)}>
                        <Icon name="download" size={16} />{t("up.template")}
                      </button>
                    )}
                  </div>
                </div>
                {picked.id === "requests" && <UploadPage embedded />}
                {picked.id === "answers" && <AnswersUpload onLoaded={() => setAnswersDone(true)} />}
                {picked.id === "answers" && answersDone && (
                  <div className="banner banner-info" role="status">
                    {t("up.answersDone")} <Link to="/insights">{t("up.toInsights")}</Link> · <Link to="/recovery/cases">{t("up.toCases")}</Link>
                  </div>
                )}
                {(picked.id === "claims" || picked.id === "approvals" || picked.id === "coverage" || picked.id === "nphies") && <ClaimsDataUpload kind={picked.id} />}
              </div>
            )}
          </section>

          {inAdminConsole(me) ? (
            <div className="upc-admin-note">
              <span>{t("up.adminNote")}</span>
              <Link to="/admin" className="btn btn-sm"><Icon name="shield" size={16} />{t("site.adminConsole")}</Link>
            </div>
          ) : <p className="muted small">{t("up.adminNote")}</p>}

          <RecentFiles />
        </div>
      </div>
    </>
  );
}
