/** Dictation: a doctor's recording or text to a coded clinical form, the approval and the check (rcm/products/documentation/api.py). */
import { json, type Lang, type Light } from "./client";

export const FORM_SECTIONS = ["chief_complaint", "history_of_present_illness", "physical_examination",
  "investigations_and_labs", "treatment_plan"] as const;
export type Section = (typeof FORM_SECTIONS)[number];
export type ClinicalForm = Record<Section, string>;
export const NOT_DOCUMENTED = "Not documented";

export interface CodeSuggestion {
  code: string;
  code_type: "ICD-10-AM" | "SBS";
  official_english_description: string;
  block_title?: string | null;
  confidence: "high" | "medium" | "low" | "none";
  score: number;
  doctor_approved: boolean;
}

/** source "history": a known condition read from the history (coded, but not the working diagnosis) */
/** `specify`: for an unspecified first diagnosis code, the more specific codes the doctor can pick in one click. */
export interface PhraseCodes { phrase: string; confidence: string; suggestions: CodeSuggestion[]; specify?: CodeSuggestion[]; source?: "dictation" | "history" }
export interface Flag { section: Section; kind: "boilerplate_removed" | "unsupported_number" | "unsupported_dose" | "not_english"; text: string }
export interface Gap { key: string; text_en: string; text_ar: string }

export interface CheckLine {
  code: string;
  description: string;
  light: Light;
  assessment?: string | null;
  p_cut: number | null;
  reason_family?: string | null;
  headline: string | null;
  next_steps: string[];
  rules: { id: string; message: string }[];
}

export interface Encounter {
  encounter_id: string;
  /** processing / failed only on a server that works in the background (RCM_DICTATION_ASYNC). */
  status: "processing" | "failed" | "draft" | "approved" | "checked";
  payer: string | null;
  department: string | null;
  provider_id: string | null;
  has_member: boolean;
  audio_stored: boolean;
  language: string | null;
  duration_s: number | null;
  transcription: string;
  clinical_form: ClinicalForm;
  verification: { flags?: Flag[]; gaps?: Gap[]; needs_review?: Section[]; error?: string };
  suggested_diagnoses: PhraseCodes[];
  suggested_procedures: PhraseCodes[];
  approved: { diagnoses: CodeSuggestion[]; procedures: (CodeSuggestion & { quantity: number; amount: number })[] } | null;
  check: { lines: CheckLine[]; risk: number | null; note?: string; model?: string } | null;
  denial_risk_score: number | null;
  /** source "pending": the note is still being written (background work); poll the encounter. */
  necessity_note: { text: string; source: "model" | "template" | "pending"; model?: string } | null;
  structured_by: string | null;
  created_at: string;
  /** The claim this dictation's note joined (rcm.dictation.link), if any. */
  claim_ref?: string | null;
  /** While processing: "transcribing", then "structuring" once the transcript is saved (rcm.dictation.service). */
  stage?: "transcribing" | "structuring" | null;
  /** Seconds the speech step and the form step took. */
  timings?: { stt_s?: number; structure_s?: number } | null;
  /** English terms, numbers and doses the recognizer was unsure of (rcm.dictation.review). */
  low_confidence?: UnsureSpan[];
  /** What was corrected after the recognizer, or listed for the doctor to check. */
  corrections?: Correction[];
}

export interface UnsureSpan { text: string; start: number | null; end: number | null; probability: number }
export interface Correction {
  kind: "abbreviation_case" | "tooth_number" | "tooth_from_position" | "tooth_not_fdi" | "drug_in_arabic_script";
  from: string;
  to?: string;
}

/** A claim of the same patient the approved note could join. */
export interface LinkableClaim { claim_ref: string; payer: string; department: string | null; service_date: string; answered: boolean; has_note: boolean; linked: boolean }
export interface LinkResult { claim_ref: string; doc_ref: string; sections: number; attached: boolean }
export const getEncounterClaims = (token: string, id: string) =>
  json<{ claims: LinkableClaim[] }>(`/v1/dictation/encounters/${encodeURIComponent(id)}/claims`, undefined, token);
export const linkEncounter = (token: string, id: string, claimRef: string) =>
  json<LinkResult>(`/v1/dictation/encounters/${encodeURIComponent(id)}/link`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ claim_ref: claimRef }),
  }, token);

export interface EncounterRow { encounter_id: string; status: string; payer: string | null; department: string | null;
  denial_risk_score: number | null; created_at: string; structured_by: string | null }

export interface ProcessInput {
  text?: string;
  audio?: Blob;
  filename?: string;
  payer?: string;
  department?: string;
  member_id?: string;
  provider_id?: string;
}

export function processDictation(token: string, input: ProcessInput): Promise<Encounter> {
  const form = new FormData();
  if (input.audio) form.append("file", input.audio, input.filename ?? "dictation.webm");
  for (const key of ["text", "payer", "department", "member_id", "provider_id"] as const) {
    const value = input[key];
    if (value && value.trim()) form.append(key, value.trim());
  }
  return json<Encounter>("/v1/dictation/process", { method: "POST", body: form }, token);
}

export const listEncounters = (token: string) =>
  json<{ encounters: EncounterRow[] }>("/v1/dictation/encounters", undefined, token);
export const getEncounter = (token: string, id: string) =>
  json<Encounter>(`/v1/dictation/encounters/${encodeURIComponent(id)}`, undefined, token);

export interface ApproveInput {
  clinical_form: ClinicalForm;
  diagnoses: string[];
  procedures: { code: string; quantity: number; amount: number }[];
  payer?: string;
  department?: string;
  age_years?: number;
  lang: Lang;
}

export const approveAndPredict = (token: string, id: string, body: ApproveInput) =>
  json<Encounter>(`/v1/dictation/encounters/${encodeURIComponent(id)}/approve-and-predict`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, token);

export interface CodeSearch { system: string; code_type: string; confidence: string; catalog: { origin?: string; edition?: string };
  suggestions: CodeSuggestion[] }

export const searchCodes = (token: string, q: string, system: "icd10am" | "sbs", limit = 6) =>
  json<CodeSearch>(`/v1/codes/search?${new URLSearchParams({ q, system, limit: String(limit) })}`, undefined, token);

export interface SampleSummary { total: number; by_origin: Record<string, number>; latest: { ref: string; origin: string; created_at: string }[] }
export const getSamples = (token: string) => json<SampleSummary>("/v1/dictation/samples", undefined, token);
export function uploadSamples(token: string, file: File, replace = false): Promise<{ loaded: number; replaced: number }> {
  const form = new FormData();
  form.append("file", file);
  return json(`/v1/dictation/samples/upload?replace=${replace}`, { method: "POST", body: form }, token);
}
