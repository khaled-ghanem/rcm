/** Claims: the hospital's stored claims, the check before sending, and the recovery agent's work (rcm/api/claims_routes.py,
 * rcm/api/recovery_routes.py). Nothing here sends anything to a payer: people do, after approving a package. */
import { withBranch } from "./branchState";
import { json } from "./client";

export type ClaimState = "draft" | "answered" | "cut";
export type Severity = "high" | "medium" | "info";
export type Verdict = "fix" | "review" | "ready";
export type PackageStatus = "draft" | "approved" | "sent" | "rejected" | "superseded";
export type AgentAction =
  | "appeal" | "not_recoverable" | "clinician_task" | "obtain_knowledge" | "request_reason" | "accept" | "human_review";
export type Outcome = "approved" | "partial" | "denied";
/** nphies: the payers' answers and information requests as NPHIES FHIR JSON (ClaimResponse, CommunicationRequest) */
export type UploadKind = "claims" | "approvals" | "coverage" | "nphies";
export const PACKAGE_STATUSES: PackageStatus[] = ["draft", "approved", "sent", "rejected"];
export const OUTCOMES: Outcome[] = ["approved", "partial", "denied"];

export interface ClaimRow {
  claim_ref: string;
  payer: string;
  /** the payer's hand-checked Arabic name, when the glossary has one */
  payer_ar?: string | null;
  encounter_type: string;
  service_date: string;
  submitted_on: string | null;
  items: number;
  billed: number;
  state: ClaimState;
  paid: number | null;
  origin: string;
}

export interface Decision {
  round: number;
  outcome: Outcome;
  approved_qty: number | null;
  approved_amount: number;
  reason_codes: string[];
  remark: string | null;
  info_request: string | null;
  decided_on: string;
}

export interface ClaimItem {
  seq: number;
  service_code: string;
  service_name: string;
  service_category: string;
  quantity: number;
  unit_price: number;
  amount: number;
  decisions: Decision[];
}

export interface ClaimDetail {
  claim_ref: string;
  payer: string;
  /** the payer's hand-checked Arabic name, when the glossary has one */
  payer_ar?: string | null;
  encounter_type: string;
  department: string;
  service_date: string;
  submitted_on: string;
  diagnoses: string[];
  pa_refs: string[];
  items: ClaimItem[];
  documents: { doc_ref: string; doc_type: string; title: string; attached: boolean; sections: { ref: string; heading: string; text: string }[] }[];
}

export interface Problem {
  code: string;
  severity: Severity;
  text_en: string;
  text_ar: string;
}

export interface CheckItem {
  seq: number;
  service_code: string;
  service_name: string;
  quantity: number;
  unit_price: number;
  amount: number;
  blocking: boolean;
  problems: Problem[];
  risk: { p_cut: number; reason: string | null; heads: Record<string, number> } | null;
  facts: Record<string, unknown>;
  outcome: { round: number; outcome: Outcome; approved_amount: number; reason_codes: string[] } | null;
}

export interface CheckReport {
  claim_ref: string;
  stored: boolean;
  payer: string;
  /** the payer's hand-checked Arabic name, when the glossary has one */
  payer_ar?: string | null;
  service_date: string;
  encounter_type: string;
  as_of: string;
  contract: string | null;
  verdict: Verdict;
  summary: {
    items: number;
    billed: number;
    problems: Record<Severity, number>;
    amount_blocked: number;
    expected_cut: number | null;
  };
  fix_first: (Problem & { seq: number; amount: number })[];
  items: CheckItem[];
  notes: { key: string; text_en: string; text_ar: string }[];
  /** numbers_shown false: the heads learned from synthetic claims, so no item carries a risk number (a note says why). */
  model: { version: string; numbers_shown?: boolean; heads: Record<string, { label_en: string; label_ar: string; provenance: string }> } | null;
}

export interface ClaimInput {
  claim_ref?: string;
  payer: string;
  member_id?: string;
  encounter_type: "outpatient" | "emergency" | "inpatient";
  department?: string;
  service_date: string;
  submitted_on?: string;
  pa_refs: string[];
  diagnoses: string[];
  items: { service_code: string; service_name?: string; quantity: number; unit_price: number }[];
  documents: { doc_type: string; text: string; attached: boolean }[];
}

export interface PackageAction {
  item_seq: number;
  action: AgentAction;
  route: string | null;
  reason_code: string | null;
  note: string;
  note_ar: string;
  confidence: number;
  at_stake: number;
}

export interface AgentTask {
  kind: string;
  owner: string;
  text: string;
  text_ar?: string;
  item_seq: number | null;
}

export interface PackageRow {
  id: number;
  claim_ref: string;
  round: number;
  status: PackageStatus;
  agent: string;
  payer: string;
  payer_ar?: string | null;
  at_stake: number;
  priority: number;
  deadline: string | null;
  sending: boolean;
  created_at: string;
  reviewed_by: string | null;
  sent_on: string | null;
  actions: PackageAction[];
  tasks: AgentTask[];
  /** Only on the answer to prepare: a language model is refining the rules' package in the background. */
  refining?: boolean;
}

export interface PackageEvidence {
  id: string;
  kind: string;
  summary: string;
}

/** One step of the action sheet: what to key in NPHIES (or send outside it) for some of the package's items. */
export interface SheetStep {
  kind: "resubmission" | "communication" | "dispute" | "settlement" | "ask_reason";
  title_en: string;
  title_ar: string;
  items: number[];
  lines: { en: string; ar: string }[];
}

export interface PackageDetail extends PackageRow {
  body: {
    /** absent on packages made before the sheet existed */
    sheet?: SheetStep[];
    letter_en: string;
    letter_ar: string;
    citations: string[];
    evidence: PackageEvidence[];
    attachments: string[];
    corrections: { pa_refs?: string[] };
    usage: Record<string, number | boolean>;
  };
}

export interface QueueRow {
  claim_ref: string;
  payer: string;
  /** the payer's hand-checked Arabic name, when the glossary has one */
  payer_ar?: string | null;
  service_date: string;
  denied_items: number;
  at_stake: number;
  decided_on: string;
  /** The hospital's deadline to answer the latest denial (null while a sent package awaits the payer). */
  deadline: string | null;
  /** When the payer must answer a sent package (CHI Executive Regulation art. 90-14). */
  payer_due: string | null;
  package: PackageRow | null;
}

export interface AgentSummary {
  packages: Partial<Record<PackageStatus, number>>;
  expected_recovery: number;
  recovered: number;
}

export interface Pattern {
  payer: string;
  /** the payer's hand-checked Arabic name, when the glossary has one */
  payer_ar?: string | null;
  reason_code: string;
  at_stake: number;
}

export interface AnswerItem {
  item_seq: number;
  outcome: Outcome;
  approved_amount: number;
  reason_codes: string[];
  remark?: string;
}

const auth = (token: string, init: RequestInit = {}): [RequestInit, string] => [init, token];
const post = (body?: unknown): RequestInit =>
  body === undefined ? { method: "POST" } : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
const qs = (params: Record<string, string | number | undefined | null>) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
};
const ref = (claimRef: string) => encodeURIComponent(claimRef);

// ---- stored claims and the check -------------------------------------------------------------------------------------
export const listClaims = (token: string, p: { state?: ClaimState; payer?: string; q?: string; limit?: number; offset?: number } = {}) =>
  json<{ total: number; claims: ClaimRow[] }>(withBranch(`/v1/claims${qs(p)}`), ...auth(token));
export const getClaim = (token: string, claimRef: string) => json<ClaimDetail>(`/v1/claims/${ref(claimRef)}`, ...auth(token));
export const checkStoredClaim = (token: string, claimRef: string) =>
  json<CheckReport>(`/v1/claims/${ref(claimRef)}/check`, ...auth(token, post()));
export const checkClaim = (token: string, claim: ClaimInput) => json<CheckReport>("/v1/claims/check", ...auth(token, post(claim)));

export function uploadClaimsFile(token: string, kind: UploadKind, file: File, replace = false): Promise<Record<string, number | string>> {
  const form = new FormData();
  form.append("file", file);
  const path = `/v1/claims/upload${qs({ kind, replace: replace ? "true" : undefined })}`;
  return json(kind === "claims" ? withBranch(path, "site_id") : path, { method: "POST", body: form }, token);  // claims are a branch's
}

// ---- the recovery agent ----------------------------------------------------------------------------------------------
export interface QueuePage {
  claims: QueueRow[];
  /** Over every claim that matches the filters, not only this page. */
  total: number;
  at_stake: number;
  payers: string[];
}
export const getQueue = (token: string, p: { payer?: string; status?: string; limit?: number; offset?: number } = {}) =>
  json<QueuePage>(withBranch(`/v1/recovery/queue${qs(p)}`), ...auth(token));
export const getAgentSummary = (token: string) => json<AgentSummary>(withBranch("/v1/recovery/summary"), ...auth(token));
export const getPatterns = (token: string, minTotal = 0) =>
  json<{ patterns: Pattern[] }>(withBranch(`/v1/recovery/patterns${qs({ min_total: minTotal })}`), ...auth(token));
export const preparePackage = (token: string, claimRef: string) =>
  json<PackageRow>(`/v1/recovery/claims/${ref(claimRef)}/prepare`, ...auth(token, post()));
export const getPackage = (token: string, id: number) => json<PackageDetail>(`/v1/recovery/packages/${id}`, ...auth(token));
export const reviewPackage = (
  token: string, id: number, action: "approve" | "reject" | "sent",
  body: { note?: string; letter_en?: string; letter_ar?: string; sent_on?: string } = {},
) => json<PackageRow>(`/v1/recovery/packages/${id}/${action}`, ...auth(token, post(body)));
export const recordAnswer = (token: string, claimRef: string, decidedOn: string, items: AnswerItem[]) =>
  json<{ claim_ref: string; round: number; items: number }>(
    `/v1/recovery/claims/${ref(claimRef)}/responses`, ...auth(token, post({ decided_on: decidedOn, items })),
  );
