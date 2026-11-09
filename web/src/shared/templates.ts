/**
 * The files each service reads, with the header a person can download and fill. Each service offers only its own
 * (docs/ARCHITECTURE.md: every service has its own intake; nothing is uploaded "for the platform").
 */
export type FileType = "claims" | "approvals" | "coverage" | "requests" | "answers";

export interface FileTemplate {
  id: FileType;
  /** The header of the template; the first `required` columns must be there. */
  columns: string[];
  required: number;
}

const PA_COLUMNS = ["VisitDateTime", "CategoryName", "ServiceCategory", "SubRequest", "ServiceCode", "ServiceDate",
  "RequestQuantity", "RequestAmount"];

export const TEMPLATES: Record<FileType, FileTemplate> = {
  claims: {
    id: "claims", required: 5,
    columns: ["claim_ref", "payer", "service_date", "service_code", "quantity", "unit_price", "amount", "service_name",
      "member_id", "encounter_type", "submitted_on", "pa_refs", "diagnoses", "outcome", "approved_amount", "reason_codes",
      "remark", "decided_on"],
  },
  approvals: { id: "approvals", required: 7, columns: ["pa_ref", "member_id", "payer", "service_code", "approved_qty", "decided_on", "valid_until"] },
  coverage: { id: "coverage", required: 4, columns: ["member_id", "payer", "policy_start", "policy_end", "policy_class"] },
  requests: {
    id: "requests", required: 8,
    columns: [...PA_COLUMNS, "ServiceName", "DoctorDepartmentName", "Grade", "CompanyName", "ICDCODE", "ChiefComplains", "Age", "PatientID"],
  },
  answers: {
    id: "answers", required: 8,
    columns: [...PA_COLUMNS, "ServiceName", "DoctorDepartmentName", "LastStatus", "ApprovedQuantity", "ApprovedAmount",
      "rejection_reason", "LastApprovalStaffRemarks", "LastApprovalDateTime"],
  },
};

/** A CSV with the header only, UTF-8 with a BOM so Excel opens Arabic text correctly. */
export function downloadTemplate(id: FileType): void {
  const blob = new Blob(["﻿" + TEMPLATES[id].columns.join(",") + "\n"], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `teriaq-template-${id}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Where a file of this kind is uploaded now: the service that reads it (old /upload?type= links land there). */
export const INTAKE: Record<FileType | "nphies", string> = {
  claims: "/recovery#intake",
  approvals: "/recovery#intake",
  coverage: "/recovery#intake",
  nphies: "/recovery#intake",
  requests: "/prior-auth#intake",
  answers: "/insights#upload",
};
