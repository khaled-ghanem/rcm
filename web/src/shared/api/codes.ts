/** SBS V3 codes: search, validity, and the review queue of a hospital's internal codes (rcm/api/code_routes.py). */
import { json } from "./client";

export type MappingStatus = "suggested" | "confirmed" | "rejected" | "unmatched";
export const MAPPING_STATUSES: MappingStatus[] = ["suggested", "confirmed", "rejected", "unmatched"];

export interface SbsCandidate {
  code: string;
  description: string;
  block_title: string;
  chapter: number | null;
  score: number;
  coverage: number;
  partial: boolean;
  conflict: boolean;
}

export interface CodeMapping {
  internal_code: string;
  internal_name: string;
  category: string | null;
  lines: number;
  status: MappingStatus;
  standard_codes: string[];
  confidence: "high" | "medium" | "low" | "none" | null;
  method: "matcher" | "llm" | "person";
  candidates: SbsCandidate[];
  updated_by: string;
  updated_at: string;
}

export interface MappingPage {
  total: number;
  by_status: Partial<Record<MappingStatus, number>>;
  mappings: CodeMapping[];
}

const qs = (p: Record<string, string | number | undefined>) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(p)) if (v !== undefined && v !== "") q.set(k, String(v));
  return q.toString() ? `?${q}` : "";
};
const send = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const searchSbs = (token: string, q: string, category?: string) =>
  json<{ query: string; confidence: string; candidates: SbsCandidate[] }>(`/v1/codes/sbs/search${qs({ q, category, limit: 10 })}`, undefined, token);
export const listMappings = (token: string, p: { status?: string; q?: string; limit?: number; offset?: number } = {}) =>
  json<MappingPage>(`/v1/codes/mappings${qs(p)}`, undefined, token);
export const suggestFromClaims = (token: string) =>
  json<{ suggested: number; unmatched: number; kept: number; drugs: number }>("/v1/codes/mappings/suggest", send("POST", { from_claims: true }), token);
export const decideMapping = (token: string, internalCode: string, status: "confirmed" | "rejected", codes: string[] = []) =>
  json<CodeMapping>(`/v1/codes/mappings/${encodeURIComponent(internalCode)}`, send("PUT", { status, codes }), token);
