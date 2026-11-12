/** Claims: the hospital's stored claims, the check before sending, and the recovery agent's work (rcm/products/claims/api.py,
 * rcm/products/recovery/api.py). Nothing here sends anything to a payer: people do, after approving a package. */
import { withBranch } from "./branchState";
import { json, request } from "./client";

export type ClaimState = "draft" | "answered" | "cut";
export type Severity = "high" | "medium" | "info";
export type Verdict = "fix" | "review" | "ready";
export type PackageStatus = "draft" | "approved" | "sent" | "rejected" | "superseded";
export type AgentAction =
  | "appeal" | "not_recoverable" | "clinician_task" | "obtain_knowledge" | "request_reason" | "accept" | "human_review"
  | "correct";
export type Outcome = "approved" | "partial" | "denied";
/** nphies: the payers' answers and information requests as NPHIES FHIR JSON (ClaimResponse, CommunicationRequest) */
export type UploadKind = "claims" | "approvals" | "coverage" | "nphies" | "responses";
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
  received_on?: string | null;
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
  /** tooth (FDI number) and surface are for dental lines: the check reads them before the claim goes */
  items: { service_code: string; service_name?: string; quantity: number; unit_price: number; tooth?: string; surface?: string }[];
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
  readiness?: ReplyReadiness;
  version?: number;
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
  created_by?: string;
  desk?: Queue;
  reviewed_at?: string | null;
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

export interface ReplyReadiness {
  state: string;
  blockers: string[];
  sending_items: number[];
  correction_items: number[];
  can_approve: boolean;
  can_mark_sent: boolean;
}

export interface CorrectionReview {
  item_seq: number;
  source_reference: string;
  change: string;
  confirmed: boolean;
}

/** One step of the action sheet: what to key in NPHIES (or send outside it) for some of the package's items. */
export interface SheetStep {
  kind: "resubmission" | "re_adjudication" | "communication" | "dispute" | "settlement" | "ask_reason";
  title_en: string;
  title_ar: string;
  items: number[];
  lines: { en: string; ar: string }[];
}

export interface PackageDetail extends PackageRow {
  body: {
    correction_reviews?: (CorrectionReview & { reviewed_by: string; reviewed_at: string })[];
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

/** What the package drawer needs of a row: a claim of the queue or of the triage. */
export interface DeadlineInfo {
  date: string; start: string; start_event: "received" | "decision_proxy"; days: number;
  source: string; reference: string; estimated: boolean; synthetic: boolean; overdue: boolean; age_days: number;
}
export interface DrawerRow {
  focus_item?: number;
  denial_meaning?: { en: string | null; ar: string | null };
  deadline_info?: DeadlineInfo;

  claim_ref: string;
  payer: string;
  payer_ar?: string | null;
  denied_items: number;
  at_stake: number;
  deadline: string | null;
  payer_due: string | null;
  package: { id: number } | null;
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

/** How the person confirmed the sheet's columns (the column mapper, rcm/claims/mapping.py). */
export interface ColumnChoice { fields: Record<string, string>; dateOrder?: "ISO" | "DMY" | "MDY"; profileName?: string }

export function uploadClaimsFile(token: string, kind: UploadKind, file: File, replace = false,
  choice?: ColumnChoice): Promise<Record<string, number | string>> {
  const form = new FormData();
  form.append("file", file);
  if (choice) {
    form.append("fields", JSON.stringify(choice.fields));
    if (choice.dateOrder) form.append("date_order", choice.dateOrder);
    if (choice.profileName) form.append("profile_name", choice.profileName);
  }
  const path = `/v1/claims/upload${qs({ kind, replace: replace ? "true" : undefined })}`;
  return json(kind === "claims" ? withBranch(path, "site_id") : path, { method: "POST", body: form }, token);  // claims are a branch's
}

/** What a claims upload left out of the sheet, and how many lines took their claim from the row above (merged cells). */
export interface LeftOut { blank?: number; totals?: number; claim_headers?: number; credits?: number; inherited?: number }

/** The words to show after an upload: what was loaded, what was already on file, what was left out of the sheet. */
export function uploadDoneKeys(kind: UploadKind, result: Record<string, unknown>):
  { key: string; values: Record<string, number> }[] {
  const n = (v: unknown) => (typeof v === "number" ? v : 0);
  const values = Object.fromEntries(Object.entries(result).filter(([, v]) => typeof v === "number")) as Record<string, number>;
  const merged = kind === "claims" && (n(result.updated) > 0 || n(result.unchanged) > 0);
  const out: { key: string; values: Record<string, number> }[] = [{
    key: merged ? "data.done.claimsMerged" : `data.done.${kind}`,
    values: { ...values, updated: n(result.updated), unchanged: n(result.unchanged) } }];
  const left = (result.left_out ?? null) as LeftOut | null;
  if (left) {
    out.push({ key: "data.leftOut", values: { blank: n(left.blank), totals: n(left.totals) + n(left.claim_headers),
      credits: n(left.credits), inherited: n(left.inherited) } });
  }
  return out;
}

/** What the column mapper proposes for a sheet; nothing is stored. */
export interface MappingPreview {
  kind: Exclude<UploadKind, "nphies">;
  mapping: Record<string, string>;
  guessed: string[];
  unmapped: string[];
  dropped: string[];
  missing: string[];
  date_order: "ISO" | "DMY" | "MDY" | "ambiguous";
  signature: string;
  /** the saved layout this sheet matches */
  profile: string | null;
  /** loads with no question */
  ready: boolean;
  fields: string[];
  required: string[];
  columns: string[];
  rows: number;
  sample: Record<string, string>[];
}

export function previewClaimsFile(token: string, kind: Exclude<UploadKind, "nphies">, file: File): Promise<MappingPreview> {
  const form = new FormData();
  form.append("file", file);
  return json(`/v1/claims/upload/preview${qs({ kind })}`, { method: "POST", body: form }, token);
}

// ---- the recovery agent ----------------------------------------------------------------------------------------------
export interface QueuePage {
  claims: QueueRow[];
  /** Over every claim that matches the filters, not only this page. */
  total: number;
  at_stake: number;
  payers: string[];
}
export const FOLLOWUP_STAGES = ["to_approve", "to_send", "waiting", "answered", "closed"] as const;
export type FollowupStage = typeof FOLLOWUP_STAGES[number];
export interface FollowupRow extends DrawerRow {
  package: PackageRow;
  stage: FollowupStage; pending_items: number[]; answered_items: number[]; remaining_denied: number;
  next_action: "review" | "record_sending" | "follow_up" | "view_record" | "next_round" | "reconcile" | "revise";
  overdue: boolean; timeline: { event: "prepared" | "reviewed" | "sent" | "answered"; at: string }[];
}
export interface FollowupPage {
  four_eyes?: boolean;
  claims: FollowupRow[]; total: number; at_stake: number; payers: string[];
  stages: Record<FollowupStage, number>; overdue: number;
}
export const getFollowup = (token: string, p: { stage?: FollowupStage; payer?: string; limit?: number; offset?: number } = {}) =>
  json<FollowupPage>(withBranch(`/v1/recovery/followup${qs(p)}`), ...auth(token));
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
  body: { version?: number; note?: string; letter_en?: string; letter_ar?: string; sent_on?: string;
    correction_reviews?: CorrectionReview[] } = {},
) => json<PackageRow>(`/v1/recovery/packages/${id}/${action}`, ...auth(token, post(body)));
export const recordAnswer = (token: string, claimRef: string, decidedOn: string, items: AnswerItem[], receivedOn?: string) =>
  json<{ claim_ref: string; round: number; items: number }>(
    `/v1/recovery/claims/${ref(claimRef)}/responses`, ...auth(token, post({ decided_on: decidedOn, received_on: receivedOn || null, items })),
  );

// ---- the two-stage intake (docs/services/recovery.md) ------------------------------------------------------------------
export const BUCKETS = ["ready", "document", "close", "review"] as const;
export type Bucket = (typeof BUCKETS)[number];
export type Pathway =
  | "re_adjudication" | "cancel_reissue" | "information_submission" | "dispute" | "settlement" | "ask_reason" | "fix_resend"
  | "none" | "patient_collection";
/** the two queues (docs/services/recovery.md, C22): the rejections & coding specialist, and the claims physician */
export const QUEUES = ["specialist", "physician"] as const;
export type Queue = (typeof QUEUES)[number];
/** where a line sits in its queue: open lines by what they need, the write-off basket, patient accounts, decided */
export const VIEWS = ["ready", "document", "writeoff", "patient", "review", "done", "escalation"] as const;
export type View = (typeof VIEWS)[number];
export const SORTS = ["priority", "expected", "amount", "deadline", "payer", "code", "claim"] as const;
export type Sort = (typeof SORTS)[number];
export type Owner =
  | "registration" | "approvals" | "coding" | "documentation" | "billing" | "coverage" | "integration" | "payer" | "other";

export interface Bilingual { en: string; ar: string }

/** One element the agent looks for in the paper; `required` ones decide whether the paper is enough. */
export interface LookFor extends Bilingual { key: string; required: boolean }

/** The one paper a denied line needs (rcm/recovery_agent/router.py). */
export interface PaperRequest {
  doc_type: string;
  alternatives: string[];
  /** the payer's own words asked for it */
  named_by_payer: boolean;
  label_en: string;
  label_ar: string;
  why_en: string;
  why_ar: string;
  look_for: LookFor[];
  groups: string[][];
  extras: string[];
  /** a stay's denied days (C27): only their notes are asked for, argued day by day */
  days?: { day: number; date: string }[];
}

export interface FoundQuote extends Bilingual { key: string; quote: string; section: string }

/** Stage 2: what the agent made of a paper (rcm/recovery_agent/sufficiency.py). */
export interface PaperReading {
  claim_ref: string;
  item_seq: number;
  doc_type: string;
  title: string;
  sufficient: boolean;
  read_by: string;
  found: FoundQuote[];
  missing: (Bilingual & { key: string })[];
  justification: Bilingual | null;
  cdi_query: Bilingual | null;
  communication: Record<string, unknown> | null;
  communication_notes: Bilingual[];
  /** an approval notice with its number: cancel (WI) and send again with it */
  correction: (Bilingual & { pa_ref: string }) | null;
  /** numbers or codes of the justification found in neither the claim nor the paper (empty when fine) */
  unsupported: string[];
  /** a scanned paper read by OCR (rcm/recovery_agent/ocr.py): the quotes are what the machine read */
  scan?: { engine: string; languages: string; confidence: number; pages_read: number; pages_total: number } | null;
  /** a prescription read for a medicine line (C25): what it covers against the quantity claimed */
  quantity_check?: { status: "covered" | "more_than_prescribed" | "not_readable"; quantity: number; covers: number | null;
    quote: string | null; section: string | null } | null;
  /** false in a demonstration organization: read, not kept */
  stored: boolean;
  doc_ref?: string | null;
  id?: number;
  created_at?: string;
  /** a stay's denied days, each with the sentence of that day that shows acute care (C27) */
  days?: DayReading[] | null;
  /** the clinical reviewer's reading of a clinical line against its criteria card (C33) */
  review?: Review | null;
  /** the paper's own text, for the split screen (C34) */
  paper?: { ref: string; text: string }[];
  /** read with a treating doctor's late entry (C9) */
  addendum_link?: number;
}

export interface DayReading { day: number; date: string; status: "met" | "not_found"; quote: string | null; section: string | null }
export type ReviewVerdict = "appeal_ready" | "ask_doctor" | "valid_denial";
export interface CardRef {
  key: string; version: number | null; status: "active" | "approved" | "draft" | "generic";
  title_en: string; title_ar: string; sources: { title: string; edition?: string | null; section?: string | null; read_on?: string | null }[];
  note_en?: string; note_ar?: string;
  payer: { id: number; kind: "diagnosis" | "note"; text: string; codes: string[]; source: string }[];
}
export interface Finding {
  key: string; type: string; en: string; ar: string; evidence_en: string; evidence_ar: string;
  status: "met" | "not_met" | "not_found" | "check"; quote: string | null; section: string | null; by: "rules" | "model" | "claim" | "payer";
}
export interface Review {
  card: CardRef; findings: Finding[]; verdict: ReviewVerdict; ask: string[]; read_by: string;
  mode?: "shadow" | "supervised";
  /** the model's reading, in shadow until the release gate (C38) */
  model: { findings: Finding[]; verdict: ReviewVerdict; read_by: string; dropped: number; card?: CardRef } | null;
}
/** The latest question to the treating doctor about a line (C9), as it stands this hour. */
export interface DoctorQuery {
  id: number; status: string; state: "open" | "answered" | "used" | "closed" | "revoked" | "locked" | "expired";
  created_at: string; expires_at: string; answered_at: string | null; clinician: string | null; hours_open: number; overdue: boolean;
}

export interface TriageLine {
  claim_ref: string;
  payer: string;
  payer_ar?: string | null;
  encounter_class: "AMB" | "EMER" | "IMP";
  service_date: string;
  item_seq: number;
  service_code: string;
  sbs_code: string | null;
  service_name: string;
  service_kind: string;
  code: string | null;
  /** payer: the payer's own code; remark: read from its words (an official wording or a phrase); none */
  code_source?: "payer" | "remark" | "none" | "confirmed";
  meaning_en: string | null;
  meaning_ar: string | null;
  payer_note: string | null;
  info_request: string | null;
  at_stake: number;
  bucket: Bucket;
  pathway: Pathway;
  summary_en: string;
  summary_ar: string;
  fix_en: string | null;
  fix_ar: string | null;
  action: AgentAction;
  route: string | null;
  confidence: number;
  owner: Owner;
  deadline: string | null;
  deadline_info?: DeadlineInfo;
  in_followup?: boolean;
  ready_reason_en?: string;
  ready_reason_ar?: string;
  claim_overview?: { item_seq: number; service_name: string; bucket: Bucket; in_followup: boolean; state: unknown; queue: Queue }[];
  /** a package was sent and the payer has not answered yet */
  waiting: boolean;
  payer_due: string | null;
  package: { id: number; status: PackageStatus; round: number; sent_on: string | null } | null;
  request: PaperRequest | null;
  on_file: { doc_ref: string; doc_type: string; title: string }[];
  resolution: PaperReading | null;
  claim_lines: number;
  claim_at_stake: number;
  queue: Queue;
  /** under the organization's small-line threshold: worked in batch */
  small: boolean;
  /** the payer paid part of the claim: never cancelled */
  partly_paid: boolean;
  encounter_type: string;
  /** what people decided about the line outside a package */
  state: { state: "written_off" | "patient_collection"; by: string; at: string; reason: string } | null;
  /** the chance the answer is accepted, and its basis: measured (the organization's own answers), agent, prior, closed */
  chance: number;
  basis: "measured" | "agent" | "prior" | "closed";
  /** at_stake x chance */
  expected: number;
  /** expected x urgency (the 15 days running out): the default order */
  score: number;
  /** an approval issued shortly after the service: a person confirms it is this visit's (C7) */
  candidate?: { pa_ref: string; decided_on: string; valid_until: string; approved_qty: number } | null;
  department?: string;
  /** the treating doctor (staff, not the patient) and the latest question to them */
  doctor?: string | null;
  query?: DoctorQuery | null;
  /** the escalation bar: hours to the end of the day the answer is due */
  hours_left?: number | null;
  /** a medicine line (C25): units a day from the sheet's days' supply */
  supply?: { quantity: number; days_supply: number; per_day: number };
  /** a "not approved by the Saudi FDA" denial: what the SFDA source says (today: not checked) */
  sfda?: { status: string; en: string; ar: string };
  /** a limit denial (C20): the rows of the payer's table of benefits that name the service */
  benefits?: BenefitRow[];
}

export interface ViewCell { items: number; at_stake: number; expected: number }

export interface TriageSummary {
  followup_items?: number;
  papers?: Record<Queue, { items: number; claims: number }>;
  buckets: Record<Bucket, { items: number; claims: number; at_stake: number }>;
  items: number;
  claims: number;
  at_stake: number;
  expected: number;
  queues: Record<Queue, Partial<Record<View, ViewCell>>>;
  decided: Record<"written_off" | "patient_collection", { items: number; at_stake: number }>;
  close_owners: Partial<Record<Owner, { items: number; at_stake: number }>>;
  money?: Record<MoneyState, { lines: number; amount: number }>;
  /** the claims physician's escalation bar (C41): due within three days, or a doctor unanswered for 48 hours */
  escalation?: ViewCell & { overdue: number };
}

export interface RecoverySettings {
  small_sar: number; output: "portal" | "fhir"; four_eyes: boolean; attachment_mb?: number; mn_floor?: number;
  /** the clinical reviewer: shadow (kept, not shown) or supervised (shown to the physician as a trial) */
  reviewer?: "shadow" | "supervised";
  /** a validation month (C49) */
  pilot?: { payers: string[]; starts_on: string; ends_on: string; baseline?: Record<string, unknown> | null } | null;
}
/** The money states (C53), never mixed: only a payer's answer makes money recovered. */
export type MoneyState = "prepared" | "submitted" | "recovered" | "written_off" | "patient_collection" | "lapsed";

export interface TriagePage {
  /** every line in reach, whatever the filters */
  summary: TriageSummary;
  lines: TriageLine[];
  total: number;
  payers: string[];
  /** a demonstration organization: papers are read, never kept */
  synthetic: boolean;
  /** the payers this person works (a payer desk); null = all */
  my_payers: string[] | null;
  settings: RecoverySettings;
  departments?: string[];
  /** the departments a claims physician works; null = all */
  my_departments?: string[] | null;
  /** the desks whose lines and packages this person decides (C8) */
  desks?: Queue[];
}

export type TriageQuery = {
  bucket?: Bucket; payer?: string; owner?: string; q?: string; limit?: number; offset?: number;
  queue?: Queue; view?: View; small?: boolean; mine?: boolean; sort?: Sort; order?: "asc" | "desc";
};
export interface LineFilters { queue?: Queue; view?: View; payer?: string; q?: string; small?: boolean; mine?: boolean }
type LinesBody = { reason?: string; lines?: { claim_ref: string; item_seq: number }[]; filters?: LineFilters };

/** The manager's decisions: the write-off basket, patient accounts, or undo (only lines in that view act). */
export const decideLines = (token: string, action: "writeoff" | "patient" | "reopen" | "valid", body: LinesBody) =>
  json<{ done: number; skipped: number }>(withBranch(`/v1/recovery/lines/${action}`), ...auth(token, post(body)));
/** Many ready lines at once: a draft package for each claim, then approve them (four eyes respected). */
export const batchLines = (token: string, action: "prepare" | "approve", body: LinesBody) =>
  json<{ prepared?: number; approved?: number; skipped: number }>(withBranch(`/v1/recovery/batch/${action}`), ...auth(token, post(body)));
/** What the team needs from other departments (C39): at most three packets, largest money first. */
export interface NeedsPacket {
  kind: "approvals" | "prices" | "records";
  lines: number;
  at_stake: number;
  expected: number;
  payers?: { payer: string; payer_ar?: string | null; lines: number; at_stake: number; from?: string; to?: string;
    services?: { service_code: string; service_name: string; lines: number; at_stake: number; claims: number }[] }[];
}
export const getNeeds = (token: string) => json<{ packets: NeedsPacket[] }>(withBranch("/v1/recovery/needs"), ...auth(token));
export async function downloadSheet(token: string, path: string, lang: "en" | "ar", fallback: string): Promise<{ blob: Blob; filename: string }> {
  const res = await request(withBranch(`${path}${qs({ lang })}`), undefined, token);
  const cd = res.headers.get("Content-Disposition") ?? "";
  const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  return { blob: await res.blob(), filename: m ? decodeURIComponent(m[1]) : fallback };
}
export function uploadFilledApprovals(token: string, file: File): Promise<{ approvals: number; skipped: number }> {
  const form = new FormData();
  form.append("file", file);
  return json(withBranch("/v1/recovery/needs/approvals"), { method: "POST", body: form }, token);
}
export const enterPrices = (token: string, payer: string, prices: { service_code: string; price: number }[]) =>
  json<{ contract: string; prices: number }>(withBranch("/v1/recovery/needs/prices"), ...auth(token, post({ payer, prices })));
/** A closed month run through the triage, beside what the team got back; nothing is stored (C46). */
export async function runBacktest(token: string, files: { claims: File; settlement: File; approvals?: File },
  lang: "en" | "ar", dateOrder?: "DMY" | "MDY"): Promise<{ blob: Blob; filename: string }> {
  const form = new FormData();
  form.append("claims", files.claims);
  form.append("settlement", files.settlement);
  if (files.approvals) form.append("approvals", files.approvals);
  if (dateOrder) form.append("date_order", dateOrder);
  const res = await request(`/v1/recovery/backtest${qs({ lang })}`, { method: "POST", body: form }, token);
  return { blob: await res.blob(), filename: lang === "ar" ? "اختبار_الشهر_المغلق.xlsx" : "closed_month_backtest.xlsx" };
}

export const getMyPayers = (token: string) => json<{ payers: string[] | null }>("/v1/me/payers", ...auth(token));
export const putMyPayers = (token: string, payers: string[] | null) =>
  json<{ payers: string[] | null }>("/v1/me/payers", ...auth(token, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ payers }),
  }));

/** booleans as the API reads them (true / false), left out when not set */
const flat = (p: TriageQuery) => ({ ...p, small: p.small === undefined ? undefined : String(p.small), mine: p.mine ? "true" : undefined });
export const getTriage = (token: string, p: TriageQuery = {}) =>
  json<TriagePage>(withBranch(`/v1/recovery/triage${qs(flat(p))}`), ...auth(token));

export async function downloadTriage(token: string, lang: "en" | "ar", p: TriageQuery = {}): Promise<{ blob: Blob; filename: string }> {
  const res = await request(withBranch(`/v1/recovery/triage.xlsx${qs({ ...flat(p), limit: undefined, offset: undefined, lang })}`), undefined, token);
  const cd = res.headers.get("Content-Disposition") ?? "";
  const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  return { blob: await res.blob(), filename: m ? decodeURIComponent(m[1]) : "denial_triage.xlsx" };
}

/** The one PDF for the payer's portal (portal mode): the cover with the justification, then the paper's own pages.
 * `notes`: arabic_original (attach the Arabic file itself too), trimmed (only the quoted pages, for the size limit). */
export async function downloadPortalPdf(token: string, claimRef: string, seq: number): Promise<{ blob: Blob; filename: string; notes: string[] }> {
  const res = await request(withBranch(`/v1/recovery/claims/${ref(claimRef)}/items/${seq}/paper.pdf`), undefined, token);
  const notes = (res.headers.get("X-Teriaq-Notes") ?? "").split(",").filter(Boolean);
  return { blob: await res.blob(), filename: `${claimRef}-item${seq}.pdf`, notes };
}

/** A person confirms the approval the agent found near the service date; the line comes back answered with it. */
export const confirmApproval = (token: string, claimRef: string, seq: number, paRef: string) =>
  json<TriageLine>(withBranch(`/v1/recovery/claims/${ref(claimRef)}/items/${seq}/approval`), ...auth(token, post({ pa_ref: paRef })));

/** Stage 2 for one denied line: an uploaded file, pasted text, or a paper already on file. */
export function readPaper(token: string, claimRef: string, seq: number,
  paper: { file?: File; text?: string; docRef?: string }): Promise<PaperReading> {
  const form = new FormData();
  if (paper.file) form.append("file", paper.file);
  if (paper.text) form.append("text", paper.text);
  if (paper.docRef) form.append("doc_ref", paper.docRef);
  return json<PaperReading>(`/v1/recovery/claims/${ref(claimRef)}/items/${seq}/evaluate`, { method: "POST", body: form }, token);
}

// ---- a folder of papers dropped at once (C10, rcm/recovery_agent/bulk.py) -------------------------------------------------
export type DropStatus = "read" | "ambiguous" | "unmatched" | "unreadable" | "not_needed";
export interface DropCandidate { claim_ref: string; item_seq: number; doc_type: string; service_name: string; service_date: string }
export interface DropResult {
  file: string; status: DropStatus; by: string | null; claim_ref: string | null; item_seq: number | null;
  service_name?: string; sufficient: boolean | null; candidates: DropCandidate[]; message_en?: string; message_ar?: string;
  scan: PaperReading["scan"];
}
export interface DropJob {
  status: "running" | "done" | "failed"; papers: number; results: DropResult[] | null;
  summary: Record<DropStatus | "enough" | "papers", number> | null;
}
export function dropPapers(token: string, files: File[]): Promise<{ job: string; papers: number }> {
  const form = new FormData();
  for (const f of files) form.append("files", f);
  return json(withBranch("/v1/recovery/papers/bulk"), { method: "POST", body: form }, token);
}
export const dropStatus = (token: string, job: string) => json<DropJob>(`/v1/recovery/papers/bulk/${encodeURIComponent(job)}`, {}, token);

// ---- the test bench (a demonstration organization only; rcm/recovery_agent/evaluation/bench.py) ----------------------
export type PaperVerdict = "enough" | "not_enough" | "unreadable";

export interface BenchPaper {
  key: string;
  filename: string;
  kind: "pdf" | "docx" | "txt" | "scan";
  title_en: string;
  title_ar: string;
  expected: PaperVerdict;
  /** after a run */
  got?: PaperVerdict;
  ok?: boolean;
}

export interface BenchCase {
  key: string;
  claim_ref: string;
  item_seq: number;
  title_en: string;
  title_ar: string;
  /** what a denial specialist would do */
  lesson_en: string;
  lesson_ar: string;
  expected: { bucket: Bucket; pathway: Pathway; doc_type: string | null };
  expected_paper: Bilingual | null;
  papers: BenchPaper[];
  got?: { bucket: Bucket; pathway: Pathway; doc_type: string | null } | null;
  got_paper?: Bilingual | null;
  ok?: boolean;
}

export interface BenchPage {
  /** the cases are in this organization's data (the nightly reset writes them) */
  written: boolean;
  cases: BenchCase[];
  summary: { lines: number; lines_ok: number; papers: number; papers_ok: number } | null;
}

export const getBench = (token: string, run = false) =>
  json<BenchPage>(`/v1/recovery/bench${qs({ run: run ? "true" : undefined })}`, ...auth(token));

export async function benchPaper(token: string, paper: BenchPaper): Promise<File> {
  const res = await request(`/v1/recovery/bench/papers/${encodeURIComponent(paper.key)}`, undefined, token);
  const blob = await res.blob();
  return new File([blob], paper.filename, { type: blob.type });
}

// ---- talking to the agent about a package (backlog 16, rcm/recovery_agent/chat.py) ----------------------------------
export interface ChatMessage {
  id: number; role: "person" | "agent"; status: "done" | "working" | "proposed" | "applied" | "dismissed" | "failed";
  created_by: string; created_at: string; text?: string; kind?: "command" | "answer" | "rewrite";
  text_en?: string; text_ar?: string; evidence?: { id: string; n: number; summary: string }[];
  proposal?: { letter_en?: string; letter_ar?: string };
}
export const getChat = (token: string, packageId: number) =>
  json<{ messages: ChatMessage[]; model: boolean }>(`/v1/recovery/packages/${packageId}/chat`, ...auth(token));
export const sayToAgent = (token: string, packageId: number, text: string) =>
  json<ChatMessage>(`/v1/recovery/packages/${packageId}/chat`, ...auth(token, post({ text })));
export const decideChat = (token: string, messageId: number, action: "apply" | "dismiss") =>
  json<ChatMessage>(`/v1/recovery/chat/${messageId}/${action}`, ...auth(token, post({})));

// ---- the organization's style guide (backlog 16, rcm/recovery_agent/style.py) ----------------------------------------
export interface StyleBody { salutation_en: string; salutation_ar: string; closing_en: string; closing_ar: string; drop: string[]; payers: Record<string, { drop: string[] }> }
export interface StyleVersion { number: number; status: "draft" | "active" | "retired"; body: StyleBody; created_by: string; created_at: string; activated_by: string | null }
export const getStyle = (token: string) =>
  json<{ versions: StyleVersion[]; suggestions: { payer: string; drop: string; letters: number }[] }>("/v1/recovery/style", ...auth(token));
export const saveStyle = (token: string, body: StyleBody) =>
  json<{ number: number }>("/v1/recovery/style", ...auth(token, { method: "PUT", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } }));
export const activateStyle = (token: string, n: number) => json<{ number: number }>(`/v1/recovery/style/${n}/activate`, ...auth(token, post({})));

// ---- the settlement dossier (C24, rcm/recovery_agent/settlement.py) --------------------------------------------------
export type CommitteeOutcome = "agreed_paid" | "agreed_closed" | "to_chi";
export interface SettlementLine { payer: string; claim: string; item: number; service: string; code: string; amount: number; rounds: number; answer: string; decided: string; committee: CommitteeOutcome | "" }
export interface SettlementPayer { payer: string; lines: number; amount: number; approved: boolean; approval: { by: string; at: string } | null }
export const getSettlement = (token: string) => json<{ lines: SettlementLine[]; payers: SettlementPayer[] }>(withBranch("/v1/recovery/settlement"), ...auth(token));
export const recordCommittee = (token: string, body: { claim_ref: string; item_seq: number; outcome: CommitteeOutcome; met_on: string }) =>
  json(withBranch("/v1/recovery/settlement/committee"), ...auth(token, post(body)));
export const approveSettlement = (token: string, payer: string) => json(withBranch("/v1/recovery/settlement/approve"), ...auth(token, post({ payer })));
export const getDossier = (token: string, payer: string, lang: "ar" | "en") =>
  json<{ html: string; lines: number }>(withBranch(`/v1/recovery/settlement/dossier?payer=${encodeURIComponent(payer)}&lang=${lang}`), ...auth(token));

// ---- coverage: tables of benefits and the registration card (C20, C6) ------------------------------------------------
export interface BenefitRow { benefit: string; limit: string; unit: string; period: string; note: string; policy_class?: string }
export const getBenefits = (token: string) =>
  json<{ tables: { id: number; payer: string; policy_class: string; rows: BenefitRow[] }[]; needed: { payer: string; lines: number; at_stake: number }[] }>(withBranch("/v1/recovery/benefits"), ...auth(token));
export function uploadBenefits(token: string, payer: string, policyClass: string, file: File) {
  const form = new FormData();
  form.append("payer", payer);
  form.append("policy_class", policyClass || "all");
  form.append("file", file);
  return json<{ payer: string; rows: number }>("/v1/recovery/benefits", { method: "POST", body: form }, token);
}
export const getEligibilityCard = (token: string, lang: "ar" | "en") =>
  json<{ html: string; reasons: number }>(withBranch(`/v1/recovery/eligibility-card?lang=${lang}`), ...auth(token));

/** A line was opened (staff time, C47): the time and the line only. */
export const workOpened = (token: string, claimRef: string, seq: number) =>
  request(withBranch("/v1/recovery/work/opened"), post({ claim_ref: claimRef, item_seq: seq }), token);

/** A pattern turned into one action (C54): every ready line of the payer and reason prepared at once. */
export const actOnPattern = (token: string, payer: string, reasonCode: string) =>
  json<{ prepared?: number; lines: number; claims: number }>(withBranch("/v1/recovery/patterns/act"), ...auth(token, post({ payer, reason_code: reasonCode })));
/** The finance director's page (C52), printed from the browser. */
export const getExecutive = (token: string, lang: "ar" | "en") =>
  json<{ html: string }>(withBranch(`/v1/recovery/executive?lang=${lang}`), ...auth(token));
