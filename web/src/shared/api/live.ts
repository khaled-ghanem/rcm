/** Teriaq Live: API keys for hospital systems and a console to try the scoring API (rcm/api/api_keys.py). */
import { json, parseError } from "./client";

export interface ApiKeyRow {
  id: number;
  name: string;
  prefix: string;
  role: "viewer" | "operator";
  created_by: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  services?: string[] | null;
  expires_at?: string | null;
  provider_id?: string | null;
  site_id?: number | null;
}

export const listApiKeys = (token: string) => json<{ keys: ApiKeyRow[] }>("/v1/admin/api-keys", undefined, token);
export const createApiKey = (token: string, name: string, role: "viewer" | "operator" = "operator", options?: { services?: string[]; expires_at?: string; provider_id?: string; site_id?: number }) =>
  json<ApiKeyRow & { key: string }>("/v1/admin/api-keys",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, role, ...options }) }, token);
export async function revokeApiKey(token: string, id: number): Promise<void> {
  const res = await fetch(`${import.meta.env.VITE_API_URL ?? ""}/v1/admin/api-keys/${id}`, {
    method: "DELETE", headers: { Authorization: `Bearer ${token}` } });
  if (!res.ok) throw await parseError(res);  // 204 has no body, so not through json()
}

export interface ConsoleResult {
  status: number;
  serverMs: number | null;
  roundTripMs: number;
  body: unknown;
}

/** Send a scoring request as-is (with the session or with an API key) and report status, timing and the answer. */
export async function sendScore(body: string, lang: string, auth: { token?: string; apiKey?: string }): Promise<ConsoleResult> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (auth.apiKey) headers["X-API-Key"] = auth.apiKey;
  else if (auth.token) headers.Authorization = `Bearer ${auth.token}`;
  const started = performance.now();
  const res = await fetch(`${import.meta.env.VITE_API_URL ?? ""}/v1/score?lang=${encodeURIComponent(lang)}`, { method: "POST", headers, body });
  const roundTripMs = performance.now() - started;
  let parsed: unknown = null;
  try {
    parsed = await res.json();
  } catch {
    parsed = null;
  }
  const server = res.headers.get("X-Response-Time-Ms");
  return { status: res.status, serverMs: server ? Number(server) : null, roundTripMs, body: parsed };
}

export const SAMPLE_REQUEST = {
  tenant_id: "demo",
  lines: [
    { line_id: "1", request_id: "REQ-1001", request_datetime: "2026-03-01T10:15:00", payer: "BUPA", department: "INTERNAL MEDICINE",
      service_category: "INVESTIGATIONS", service_code: "73050-18-50", service_name: "HBA1C", quantity: 1, amount: 120,
      age_years: 54, icd_codes: ["E11.9"], chief_complaint: "follow up of type 2 diabetes" },
    { line_id: "2", request_id: "REQ-1001", request_datetime: "2026-03-01T10:15:00", payer: "BUPA", department: "INTERNAL MEDICINE",
      service_category: "INVESTIGATIONS", service_code: "73100-00-90", service_name: "COMPLETE BLOOD COUNT (CBC)", quantity: 1,
      amount: 60, age_years: 54, icd_codes: ["E11.9"], chief_complaint: "follow up of type 2 diabetes" },
  ],
};

const line = (over: Record<string, unknown>) => ({
  line_id: "1", request_id: "REQ-2001", request_datetime: "2026-03-01T10:15:00", quantity: 1, age_years: 46, ...over,
});

/** Sample cases for the console. They are sent to the real API: the answer is the model's and the rules', never canned. */
export const SCENARIOS = {
  documented: SAMPLE_REQUEST,
  no_complaint: {
    tenant_id: "demo",
    lines: [line({ payer: "BUPA", department: "ORTHOPAEDICS", service_category: "INVESTIGATIONS", service_code: "FMXRAY1131",
                   service_name: "MRI KNEE RIGHT WITHOUT CONTRAST", amount: 5600, icd_codes: [], chief_complaint: "" })],
  },
  routine_visit: {
    tenant_id: "demo",
    lines: [line({ request_id: "REQ-2002", payer: "MEDGULF", department: "INTERNAL MEDICINE", service_category: "OTHER PROCEDURES",
                   service_code: "CONS", service_name: "OPD CONSULTATION", amount: 190, icd_codes: ["R10.4"],
                   chief_complaint: "abdominal pain for 3 days" })],
  },
} as const;
export type Scenario = keyof typeof SCENARIOS;
