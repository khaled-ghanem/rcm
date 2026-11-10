/** The claims physician's desk and its measures (rcm/products/recovery/desk_api.py; docs/services/recovery.md, "The claims physician's desk"): the
 * questions to the treating doctors, the doctor's own page (no sign-in), the criteria cards, the reviewer's labels, the
 * scorecard, the prevention report and the validation month. */
import { withBranch } from "./branchState";
import { json, request } from "./client";
import type { CardRef, PaperReading } from "./claims";

const auth = (token: string, init: RequestInit = {}): [RequestInit, string] => [init, token];
const post = (body?: unknown): RequestInit =>
  body === undefined ? { method: "POST" } : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
const put = (body: unknown): RequestInit => ({ method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const line = (claimRef: string, seq: number) => `/v1/recovery/claims/${encodeURIComponent(claimRef)}/items/${seq}`;

// ---- questions to the treating doctors (C9, C35, C43, C44) --------------------------------------------------------------
export type Choice = "present" | "absent" | "not_assessed" | "other";
export interface Question { key: string; type: string; en: string; ar: string; numeric: boolean; choices: Choice[]; day?: number; date?: string }
export interface DoctorAnswer {
  answers: { key: string; type: string; choice: Choice; words: string; value: string; day?: number | null; date?: string | null }[];
  words: string;
  none_assessed: boolean;
  addendum: { en: string; ar: string } | null;
}
export interface LinkRow {
  id: number; clinician: string | null;
  state: "open" | "answered" | "used" | "closed" | "revoked" | "locked" | "expired";
  created_by: string; created_at: string; expires_at: string; opened_at: string | null; answered_at: string | null;
  decided_by: string | null; decided_at: string | null; hours_open: number; attempts: number;
  questions: Question[]; answer: DoctorAnswer | null;
}
export interface MadeLink { id: number; token: string; pin: string; expires_at: string; questions: number; clinician: string | null; path: string; url: string | null }
export interface ClinicianRow { id: number; name: string; department: string | null; channel: string; active: boolean; has_contact: boolean; questions: number }

export const getLinks = (token: string, claimRef: string, seq: number) =>
  json<{ links: LinkRow[] }>(withBranch(`${line(claimRef, seq)}/links`), ...auth(token));
export const askDoctor = (token: string, claimRef: string, seq: number,
  who: { clinician_id?: number; clinician?: { name: string; department?: string; phone?: string; email?: string } } = {}) =>
  json<MadeLink>(withBranch(`${line(claimRef, seq)}/links`), ...auth(token, post(who)));
export const takeAddendum = (token: string, id: number, emrConfirmed: boolean) =>
  json<PaperReading>(`/v1/recovery/links/${id}/take`, ...auth(token, post({ emr_confirmed: emrConfirmed })));
export const closeQuestion = (token: string, id: number) =>
  json<{ done: number; skipped: number }>(`/v1/recovery/links/${id}/close`, ...auth(token, post()));
export const revokeQuestion = (token: string, id: number) => json<{ id: number; state: string }>(`/v1/recovery/links/${id}/revoke`, ...auth(token, post()));
export const getClinicians = (token: string) => json<{ clinicians: ClinicianRow[] }>("/v1/recovery/clinicians", ...auth(token));

/** The link the doctor opens: the platform's address when the server knows it, else this one. */
export function linkUrl(made: MadeLink): string {
  if (made.url) return made.url;
  const base = `${window.location.origin}${import.meta.env.BASE_URL ?? "/"}`.replace(/\/$/, "");
  return `${base}${made.path}`;
}

// ---- the doctor's own page: no sign-in, the link and the PIN -----------------------------------------------------------
export interface DoctorCard {
  visit: {
    sex: string | null; age: string | null; mrn: string | null; department: string | null; date: string; payer: string;
    payer_ar?: string | null; service: string; service_code: string; amount: number; code: string | null;
    meaning_en: string | null; meaning_ar: string | null; doctor: string | null; visit_class?: string | null;
  };
  note: string | null;
  questions: Question[];
  expires_at: string;
}
export const askPeek = (linkToken: string) =>
  json<{ state: LinkRow["state"]; expires_at: string }>(`/v1/ask/${encodeURIComponent(linkToken)}`);
export const askOpen = (linkToken: string, pin: string) =>
  json<DoctorCard>(`/v1/ask/${encodeURIComponent(linkToken)}/open`, post({ pin }));
export const askAnswer = (linkToken: string, body: { pin: string; answers: { key: string; choice: Choice; words?: string; value?: string }[];
  words?: string; none_assessed?: boolean }) =>
  json<{ answered: boolean; addendum: boolean }>(`/v1/ask/${encodeURIComponent(linkToken)}/answer`, post(body));

// ---- the line: its paper, the physician's verdict --------------------------------------------------------------------------
export const getLinePaper = (token: string, claimRef: string, seq: number) =>
  json<{ doc_ref: string; title: string; sections: { ref: string; text: string }[]; quotes: string[] }>(
    withBranch(`${line(claimRef, seq)}/paper`), ...auth(token));
export const labelLine = (token: string, claimRef: string, seq: number, verdict: "agree" | "ask" | "valid") =>
  json<{ reviewer: string; physician: string }>(`${line(claimRef, seq)}/label`, ...auth(token, post({ verdict })));
export const putMyDepartments = (token: string, departments: string[] | null) =>
  json<{ departments: string[] | null }>("/v1/me/departments", ...auth(token, put({ departments })));

// ---- the criteria cards (C31, C36) -----------------------------------------------------------------------------------------
export interface CardVersion {
  number: number; status: "draft" | "approved" | "active" | "retired";
  body: { criteria: { key: string; type: string; en: string; ar: string; evidence_en?: string; evidence_ar?: string; codes?: string[] }[];
    groups: string[][]; sources: CardRef["sources"]; note_en?: string; note_ar?: string };
  author: string; clinical_reviewer: string | null; approved_by: string | null; approved_at: string | null;
  activated_at: string | null; created_at: string;
}
export interface CardRow { key: string; shared: boolean; title_en: string; title_ar: string; match: Record<string, unknown>; versions: CardVersion[] }
export interface PayerCondition { id: number; payer: string; kind: "diagnosis" | "note"; text: string; codes: string[]; source: string; created_by: string; created_at: string }
export const listCards = (token: string) => json<{ cards: CardRow[] }>("/v1/recovery/cards", ...auth(token));
export const getCard = (token: string, key: string) =>
  json<CardRow & { payer_criteria: PayerCondition[] }>(`/v1/recovery/cards/${encodeURIComponent(key)}`, ...auth(token));
export const cardAction = (token: string, key: string, number: number, action: "approve" | "activate", reviewer?: string) =>
  json<{ key: string; version: number; status: string }>(`/v1/recovery/cards/${encodeURIComponent(key)}/versions/${number}/${action}`,
    ...auth(token, post(action === "approve" ? { reviewer } : undefined)));
export const addPayerCondition = (token: string, key: string,
  body: { payer: string; kind: "diagnosis" | "note"; text: string; codes: string[]; source: string }) =>
  json<{ id: number }>(`/v1/recovery/cards/${encodeURIComponent(key)}/payer-criteria`, ...auth(token, post(body)));
export const removePayerCondition = (token: string, id: number) =>
  request(`/v1/recovery/payer-criteria/${id}`, { method: "DELETE" }, token);

// ---- measures: the scorecard (C47), the prevention report (C50) ---------------------------------------------------------
export type Category = "fast_cash" | "clinical" | "contract";
type Cell = { lines: number; amount: number };
export interface Scorecard {
  categories: Record<Category, { prepared: Cell; sent: Cell; answered: Cell; won: Cell;
    inside_deadline: { sent: number; inside: number; rate: number | null } }>;
  approve_hours_median: number | null;
  physician_review_hours_median: number | null;
  doctors: { asked: number; answered: number; within_48h: number; turnaround_hours_median: number | null };
  small_lines_recovered: number;
  reviewer: { labels: number; agreed: number; rate: number | null };
  staff?: { claims: number; hours: number; hours_per_1000_sar: number | null; method_en: string; method_ar: string };
  pilot: { payers: string[]; starts_on: string; ends_on: string; baseline?: { denied: number; team_recovered: number; lines: number } | null } | null;
}
export const getScorecard = (token: string) => json<Scorecard>("/v1/recovery/scorecard", ...auth(token));
export interface PreventionGroup { key: string; lines: number; at_stake: number; codes: { code: string; lines: number }[] }
export const getPrevention = (token: string, by: "team" | "department" | "doctor") =>
  json<{ by: string; groups: PreventionGroup[] }>(withBranch(`/v1/recovery/prevention?by=${by}`), ...auth(token));

// ---- the validation month (C49): the owner console ----------------------------------------------------------------------
export type Pilot = { payers: string[]; starts_on: string; ends_on: string; baseline?: { denied: number; team_recovered: number; lines: number } | null };
export const getPilot = (token: string, tenantId: string) =>
  json<{ pilot: Pilot | null; has_uploads: boolean }>(`/v1/owner/tenants/${encodeURIComponent(tenantId)}/pilot`, ...auth(token));
export const setPilot = (token: string, tenantId: string, body: { payers: string[]; starts_on: string; ends_on: string }) =>
  json<{ payers: string[]; starts_on: string; ends_on: string }>(`/v1/owner/tenants/${encodeURIComponent(tenantId)}/pilot`, ...auth(token, put(body)));
export const endPilot = (token: string, tenantId: string) =>
  request(`/v1/owner/tenants/${encodeURIComponent(tenantId)}/pilot`, { method: "DELETE" }, token);
export const purgePilot = (token: string, tenantId: string, confirm: string) =>
  json<{ deleted: Record<string, number> }>(`/v1/owner/tenants/${encodeURIComponent(tenantId)}/pilot/purge`, ...auth(token, post({ confirm })));

// ---- the printed round sheet (C42, rcm/recovery_agent/rounds.py) -----------------------------------------------------
export interface RoundDoctor { clinician_id: number; name: string; department: string | null; questions: number }
export interface SheetAnswer {
  link_id: number; index: number; key: string; en: string; ar: string; claim_ref: string; item_seq: number; state: string;
  choice: Choice | null; ink: Partial<Record<Choice, number>>;
}
export interface SheetReading { answers: SheetAnswer[]; signed: boolean | null; foreign_codes: number }
export const getRoundDoctors = (token: string) => json<{ doctors: RoundDoctor[] }>("/v1/recovery/rounds", ...auth(token));
export const getRoundSheet = (token: string, clinicianId: number, lang: "ar" | "en") =>
  json<{ html: string; questions: number }>(`/v1/recovery/rounds/${clinicianId}/sheet?lang=${lang}`, ...auth(token));
export function readRoundSheet(token: string, photo: File): Promise<SheetReading> {
  const form = new FormData();
  form.append("photo", photo);
  return json<SheetReading>("/v1/recovery/rounds/read", { method: "POST", body: form }, token);
}
export const confirmSheet = (token: string, linkId: number, body: { answers: { key: string; choice: Choice; words?: string }[]; words: string; signed: boolean }) =>
  json<{ answered: boolean; addendum: boolean }>(`/v1/recovery/links/${linkId}/sheet-answer`, ...auth(token, post(body)));

/** The kept paper's own PDF, for the page view (C34); rejects when the paper was not kept as a PDF. */
export async function getPaperOriginal(token: string, claimRef: string, seq: number): Promise<ArrayBuffer> {
  const r = await request(`/v1/recovery/claims/${encodeURIComponent(claimRef)}/items/${seq}/paper/original`, {}, token);
  return r.arrayBuffer();
}
