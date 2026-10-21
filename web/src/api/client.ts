import type { MsgKey } from "../i18n/en";

// Types mirror docs/openapi.json; endpoints without a declared schema are typed from the server code.
const BASE: string = import.meta.env.VITE_API_URL ?? "";

/** UI/API language; sent as ?lang= on scoring endpoints. */
export type Lang = "en" | "ar";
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
  detail?: string | null;
  direction: "up" | "down";
}

export interface RuleFired {
  id: string;
  action: string;
  family: string;
  message: string;
}

export interface DataNote {
  code: string;
  field: string;
  /** Already localized by the API. */
  message: string;
  value?: string | null;
  suggestions: string[];
}

export interface UnseenName {
  field: string;
  name: string;
  lines: number;
  first_seen: string;
  last_seen: string;
}

export interface ReviewNamesResponse {
  names: UnseenName[];
}

/** "not_assessed": the model has never seen the payer or the service, so no probabilities exist. */
export type Assessment = "scored" | "not_assessed";

export interface LineResult {
  line_id: string;
  light: Light;
  /** Absent in older responses; treat as "scored". */
  assessment?: Assessment;
  /** True when p_cut is close to the review threshold; the light is unchanged. */
  borderline?: boolean;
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
  data_notes?: DataNote[];
  explanation?: ExplanationOut | null;
  error?: string | null;
}

/** Names the loaded model knows: payers, departments and services. */
export type RefField = "payer" | "department" | "service";

export interface ReferenceOption {
  value: string;
  /** Service codes; only for field=service. */
  codes?: string[];
  /** Usual service category; only for field=service. */
  category?: string | null;
}

export interface ReferenceOptionsResponse {
  field: RefField;
  options: ReferenceOption[];
}

export interface Alias {
  id: string | number;
  field: RefField;
  source: string;
  target: string;
  created_by?: string;
  created_at?: string;
}

export interface AliasInput {
  field: RefField;
  source: string;
  target: string;
}

export interface UnresolvedName {
  field: RefField;
  name: string;
  lines: number;
  suggestions: string[];
}

export interface MappingCheck {
  total_lines: number;
  matched_lines: number;
  unresolved: UnresolvedName[];
}

export interface ModelInfo {
  name: string;
  version: string;
  rules_version: string;
  normalizer_version: string;
}

export interface ScoreResponse {
  tenant_id: string;
  lang?: Lang;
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

/** One row of the tenant's batch history (GET /v1/batches). */
export interface BatchListItem {
  batch_id: string;
  filename: string;
  status: BatchStatusName;
  rows_total: number | null;
  created_at: string;
}

/** A ranked group (payer, service or department) in the batch summary. */
export interface GroupStat {
  name: string;
  lines: number;
  flagged: number;
  flagged_share: number;
  flagged_amount: number;
  expected_cut_amount: number;
}

export interface ReasonStat {
  /** "MN-1-1" style, or just the family when there is no sub-code. */
  code: string;
  family: string;
  lines: number;
  amount: number;
}

export interface RuleStat {
  id: string;
  title: string;
  family: string;
  lines: number;
}

export interface BatchSummary {
  batch_id: string;
  filename: string;
  period: { from: string | null; to: string | null };
  totals: {
    lines: number;
    requests: number;
    red: number;
    yellow: number;
    green: number;
    flagged: number;
    not_assessed: number;
    borderline: number;
    with_actual_status: number;
  };
  amounts: { requested: number; flagged: number; expected_cut: number };
  by_payer: GroupStat[];
  by_service: GroupStat[];
  by_department: GroupStat[];
  reasons: ReasonStat[];
  rules: RuleStat[];
  quality: {
    no_clinical_share: number;
    repeat_key_coverage: number;
    unmapped_lines: number;
    unmapped_names: number;
    /** Rules or checks that fire on more than half of the lines: the file or its setup is the likely cause. */
    suspect_checks: { kind: "rule" | "check"; id: string; lines: number; share: number }[];
  };
  unmapped: UnresolvedName[];
  actual: null | {
    rejected: number;
    partial: number;
    approved: number;
    caught_rejected: number;
    caught_share: number;
  };
}

export type LinesView = "needs_action" | "not_assessed" | "all";
export type LinesSort = "amount" | "p_cut" | "payer" | "service" | "department";

export interface LinesQuery {
  view: LinesView;
  family?: string;
  code?: string;
  payer?: string;
  service?: string;
  department?: string;
  light?: string;
  q?: string;
  sort?: LinesSort;
  /** Language of the explanation, advice and notes. Every batch stores both, so switching needs no re-upload. */
  lang?: Lang;
  order?: "asc" | "desc";
  page?: number;
  page_size?: number;
}

export interface BatchLine {
  row: number;
  request_id: string;
  service_date: string | null;
  payer: string;
  department: string | null;
  service_category: string | null;
  service_code: string | null;
  service_name: string | null;
  quantity: number | null;
  amount: number;
  light: Light;
  assessment: Assessment;
  borderline: boolean;
  p_cut: number | null;
  reason_family: string | null;
  reason_code: string | null;
  rules: { id: string; message: string }[];
  advice: string[];
  notes: string[];
  explanation: ExplanationOut | null;
  actual_status: string | null;
}

export interface BatchLinesPage {
  total: number;
  page: number;
  page_size: number;
  lines: BatchLine[];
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

export const score = (token: string, body: CanonicalRequest, lang: Lang) =>
  json<ScoreResponse>(
    `/v1/score?${new URLSearchParams({ lang })}`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
    token,
  );

export const getReviewNames = (token: string, limit = 100) =>
  json<ReviewNamesResponse>(`/v1/review/names?${new URLSearchParams({ limit: String(limit) })}`, undefined, token);

export const getReferenceOptions = (token: string, field: RefField, q = "", limit = 8) =>
  json<ReferenceOptionsResponse>(
    `/v1/reference/options?${new URLSearchParams({ field, q, limit: String(limit) })}`,
    undefined,
    token,
  );

export const getAliases = (token: string) => json<{ aliases: Alias[] }>("/v1/mapping", undefined, token);

export const saveAlias = (token: string, body: AliasInput) =>
  json<Alias>(
    "/v1/mapping",
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
    token,
  );

export const deleteAlias = (token: string, id: Alias["id"]) =>
  json<{ status: string }>(`/v1/mapping/${encodeURIComponent(String(id))}`, { method: "DELETE" }, token);

/** Reads the file and reports names the model cannot match; nothing is scored. */
export function checkMapping(token: string, file: File): Promise<MappingCheck> {
  const form = new FormData();
  form.append("file", file);
  return json("/v1/mapping/check", { method: "POST", body: form }, token);
}

export function uploadBatch(
  token: string,
  file: File,
  lang: Lang,
): Promise<{ batch_id: string; status: BatchStatusName }> {
  const form = new FormData();
  form.append("file", file);
  return json(`/v1/batches?${new URLSearchParams({ lang })}`, { method: "POST", body: form }, token);
}

export const getBatches = (token: string) => json<{ batches: BatchListItem[] }>("/v1/batches", undefined, token);

export const getBatchSummary = (token: string, id: string) =>
  json<BatchSummary>(`/v1/batches/${encodeURIComponent(id)}/summary`, undefined, token);

/** Empty filters are left out of the query string. */
export function linesQueryString(q: LinesQuery): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) {
    if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  }
  return p.toString();
}

export const getBatchLines = (token: string, id: string, q: LinesQuery) =>
  json<BatchLinesPage>(`/v1/batches/${encodeURIComponent(id)}/lines?${linesQueryString(q)}`, undefined, token);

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

/** An error raised by the UI itself; carries a dictionary key so it is translated when displayed. */
export class LocalError extends Error {
  key: MsgKey;
  constructor(key: MsgKey) {
    super(key);
    this.name = "LocalError";
    this.key = key;
  }
}

type T = (key: MsgKey, params?: Record<string, string | number>) => string;

/**
 * Message for display. Pass the translator from useT() to localize client-generated messages;
 * messages that come from the server are shown as sent.
 */
export function errorMessage(e: unknown, t?: T): string {
  if (e instanceof LocalError) return t ? t(e.key) : e.message;
  if (e instanceof ApiError) {
    if (t && e.code === "network_error") return t("err.network");
    if (t && e.code === "http_error") return t("err.http", { status: e.status });
    return e.code && e.code !== "http_error" ? `${e.message} (${e.code})` : e.message;
  }
  if (e instanceof Error) return e.message;
  return t ? t("err.generic") : "Something went wrong.";
}
