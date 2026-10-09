// Types mirror docs/openapi.json; endpoints without a declared schema are typed from the server code.
const BASE: string = import.meta.env.VITE_API_URL ?? "";

export type Light = "green" | "yellow" | "red" | "grey";
export type Confidence = "high" | "medium" | "low";

export interface CanonicalLine {
  line_id: string;
  request_id: string;
  visit_datetime?: string | null;
  request_datetime: string;
  payer: string;
  grade?: string | null;
  department?: string | null;
  service_category: string;
  service_code: string;
  service_name?: string | null;
  quantity: number;
  amount: number;
  age_years?: number | null;
  icd_codes: string[];
  chief_complaint?: string | null;
  company_name?: string | null;
}

export interface CanonicalRequest {
  tenant_id: string;
  lines: CanonicalLine[];
}

export interface ExplanationOut {
  headline: string;
  bullets: string[];
  next_steps: string[];
  caveats: string[];
  footer: string;
}

export interface Factor {
  label: string;
  direction: "up" | "down";
}

export interface RuleFired {
  id: string;
  action: string;
  family: string;
  message: string;
}

export interface LineResult {
  line_id: string;
  light: Light;
  p_approved?: number | null;
  p_partial?: number | null;
  p_reject?: number | null;
  p_cut?: number | null;
  confidence?: Confidence | null;
  model_used?: "full" | "no_clinical" | null;
  clinical_quality?: "ok" | "missing_fields" | "defect_month" | null;
  reason_family?: string | null;
  reason_p?: number | null;
  rules_fired: RuleFired[];
  actions: string[];
  top_factors: Factor[];
  explanation?: ExplanationOut | null;
  error?: string | null;
}

export interface ModelInfo {
  name: string;
  version: string;
  rules_version: string;
  normalizer_version: string;
}

export interface ScoreResponse {
  tenant_id: string;
  model: ModelInfo;
  batch_warning?: string | null;
  latency_ms: number;
  lines: LineResult[];
}

export interface Me {
  user: string;
  role: string;
  tenant_id: string;
}

export interface RuleInfo {
  id: string;
  title: string;
  action: string;
  family: string;
  stats: Record<string, unknown> | null;
}

export interface ModelsResponse {
  model: ModelInfo;
  metrics: Record<string, unknown>;
  thresholds: Record<string, number | string | null>;
  defect_months: string[];
  rules: RuleInfo[];
}

export type BatchStatusName = "queued" | "running" | "done" | "failed" | string;

export interface BatchStatus {
  batch_id: string;
  status: BatchStatusName;
  rows_total: number | null;
  rows_done: number | null;
  error: string | null;
  filename: string;
}

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown[];
  constructor(status: number, code: string, message: string, details: unknown[] = []) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

/** Build an ApiError from a failed response, handling {error}, FastAPI {detail} and non-JSON bodies. */
export async function parseError(res: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  const b = body as {
    error?: { code?: string; message?: string; details?: unknown[] };
    detail?: unknown;
  } | null;
  if (b?.error && typeof b.error.message === "string") {
    return new ApiError(res.status, b.error.code ?? "error", b.error.message, b.error.details ?? []);
  }
  if (b && Array.isArray(b.detail)) {
    const msg = (b.detail as { loc?: (string | number)[]; msg?: string }[])
      .map((d) => `${(d.loc ?? []).filter((p) => p !== "body").join(".")}: ${d.msg ?? ""}`)
      .join("; ");
    return new ApiError(res.status, "validation_error", msg, b.detail);
  }
  if (b && typeof b.detail === "string") return new ApiError(res.status, "error", b.detail);
  return new ApiError(res.status, "http_error", `Request failed (${res.status} ${res.statusText || "error"})`);
}

async function request(path: string, init: RequestInit = {}, token?: string): Promise<Response> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection and try again.");
  }
  if (!res.ok) throw await parseError(res);
  return res;
}

async function json<T>(path: string, init?: RequestInit, token?: string): Promise<T> {
  return (await request(path, init, token)).json() as Promise<T>;
}

export function devToken(userId = "dev", tenantId = "demo", role = "admin"): Promise<{ access_token: string }> {
  const q = new URLSearchParams({ user_id: userId, tenant_id: tenantId, role });
  return json(`/v1/dev/token?${q}`, { method: "POST" });
}

export const getMe = (token: string) => json<Me>("/v1/me", undefined, token);
export const getModels = (token: string) => json<ModelsResponse>("/v1/models", undefined, token);

export const score = (token: string, body: CanonicalRequest) =>
  json<ScoreResponse>(
    "/v1/score",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
    token,
  );

export function uploadBatch(token: string, file: File): Promise<{ batch_id: string; status: BatchStatusName }> {
  const form = new FormData();
  form.append("file", file);
  return json("/v1/batches", { method: "POST", body: form }, token);
}

export const getBatch = (token: string, id: string) =>
  json<BatchStatus>(`/v1/batches/${encodeURIComponent(id)}`, undefined, token);

export async function downloadBatchResult(token: string, id: string): Promise<{ blob: Blob; filename: string }> {
  const res = await request(`/v1/batches/${encodeURIComponent(id)}/result`, undefined, token);
  const cd = res.headers.get("Content-Disposition") ?? "";
  const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  return { blob: await res.blob(), filename: m ? decodeURIComponent(m[1]) : `result_${id}.xlsx` };
}

export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.code && e.code !== "http_error" ? `${e.message} (${e.code})` : e.message;
  return e instanceof Error ? e.message : "Something went wrong.";
}
