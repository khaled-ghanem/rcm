import { withBranch } from "./branchState";
import type { MsgKey } from "../i18n/en";
import type { MadeInvitation } from "./admin";

// Types mirror the server's OpenAPI schema (`/openapi.json`, outside prod); endpoints without a declared
// schema are typed from the server code.

const BASE: string = import.meta.env.VITE_API_URL ?? "";
/** A path of the API as the browser reaches it (beacons and links that do not go through json()). */
export const apiUrl = (path: string) => BASE + path;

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
  /** "actionable": something to change before sending; "context": describes the situation only. */
  kind?: "actionable" | "context";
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
  /** The name shown in the app (the account's display name). */
  name?: string;
  role: string;
  /** "admin" when this session came through the admin console sign-in. */
  console?: "app" | "admin";
  tenant_id: string;
  tenant_name?: string;
  /** recovery | prior_auth | claims | documentation | insights: the services this person sees (usable and theirs). */
  products?: string[];
  /** The tenant's subscriptions (absent or empty for a tenant without dated subscriptions). */
  subscriptions?: SubscriptionState[];
  /** An admin of Teriaq's own tenant signed in through the admin console: the owner console is theirs. */
  platform_owner?: boolean;
  /** A Teriaq support session in this hospital's console (docs/SECURITY.md, "Support sessions"): when it ends and why it was opened. */
  support?: { session_id: number; ends_at: string; reason: string } | null;
  /** Two-step sign-in (docs/SECURITY.md, "Two-step sign-in"): on for this person, and whether it is required of them; none for a demo. */
  mfa?: { enabled: boolean; required: boolean } | null;
  /** The person's role in each service they see (the app hides what the role does not allow). */
  service_roles?: ServiceRoles;
  tenant_kind?: OrgKind;
}

export type ServiceId = "recovery" | "prior_auth" | "claims" | "documentation" | "insights";
export type SubscriptionPhase = "active" | "trial" | "grace" | "scheduled" | "expired" | "suspended";

export interface SubscriptionState {
  service: ServiceId;
  state: SubscriptionPhase;
  plan: "trial" | "standard" | "enterprise";
  seats: number | null;
  starts_on: string | null;
  ends_on: string | null;
  grace_until: string | null;
  days_left: number | null;
  read_only: boolean;
}

export interface Session {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  role: string;
  console: "app" | "admin";
}

export interface Account {
  id: number;
  username: string;
  display_name: string;
  role: "viewer" | "operator" | "branch_admin" | "admin";
  active: boolean;
  created_by: string;
  created_at: string;
  last_login_at: string | null;
  email?: string | null;
  /** The services this person may use; null = all of the hospital's. */
  services?: ServiceId[] | null;
  /** The branches this person works at (their network ranges apply); null = all of them. */
  sites?: number[] | null;
  /** Two-step sign-in is on for this account. */
  mfa?: boolean;
  /** The person's role in each service (docs/ARCHITECTURE.md, "Access model"); null = an account from before service roles. */
  service_roles?: ServiceRoles | null;
}

/** A person's role in each service; a service missing from the map is not theirs. */
export type ServiceRoles = Partial<Record<ServiceId, string>>;
export type OrgKind = "hospital" | "medical_complex" | "clinic" | "lab" | "radiology" | "group" | "other";

/** A service the hospital can give people: how many may use it now, of how many seats. */
export interface AssignableService { service: ServiceId; state: SubscriptionPhase; seats: number | null; used: number }

export interface OwnerService extends SubscriptionState {
  grace_days: number | null;
  note: string;
  suspended: boolean;
  /** How many branches it covers (null = all of them), which the customer chose, and the contract price per month. */
  sites_limit?: number | null;
  site_ids?: number[] | null;
  monthly_price?: number | null;
  billing?: "monthly" | "annual" | null;
}
export interface OwnerTenant {
  id: string;
  name: string;
  kind?: OrgKind;
  created_at: string;
  platform: boolean;
  /** No dated subscriptions: its services come from its configuration and never end. */
  legacy: boolean;
  services: OwnerService[];
  people: number;
  admins: { id?: number; username: string; display_name: string; has_email: boolean; mfa?: boolean }[];
  usage: { files: number; claims: number; packages: number; dictations: number };
  /** Served by its own model or the general one, and a trained candidate waiting (with its comparison's verdict). */
  model?: { own: boolean; version: string | null; candidate: boolean; passed: boolean | null } | null;
}
export interface ModelMetrics { pr_auc: number; roc_auc: number; ece: number; recall_at_p70: number; lift_top_decile: number }
export interface TenantModel {
  own: boolean;
  production: Record<string, string> | null;
  candidate: Record<string, string> | null;
  previous: Record<string, string> | null;
  report: {
    created_at: string; held_out_lines: number; passed: boolean; reasons: string[];
    candidate_metrics: ModelMetrics; general_metrics: ModelMetrics; candidate: Record<string, string>;
  } | null;
}
export const getTenantModel = (token: string, tenant: string) =>
  json<TenantModel>(`/v1/owner/tenants/${encodeURIComponent(tenant)}/model`, undefined, token);
export const changeTenantModel = (token: string, tenant: string, action: "promote" | "rollback") =>
  json<TenantModel>(`/v1/owner/tenants/${encodeURIComponent(tenant)}/model/${action}`, { method: "POST" }, token);
export interface ServiceTerms {
  starts_on: string;
  ends_on: string;
  plan?: "trial" | "standard" | "enterprise";
  seats?: number | null;
  grace_days?: number;
  suspended?: boolean;
  note?: string;
  sites_limit?: number | null;
  monthly_price?: number | null;
  billing?: "monthly" | "annual" | null;
}
export const listOwnerTenants = (token: string) => json<{ tenants: OwnerTenant[]; today: string }>("/v1/owner/tenants", undefined, token);
/** A new hospital; its first admin is invited by e-mail (`invitation` holds the link, once) unless a password is given. */
export const createOwnerTenant = (token: string, body: {
  id: string; name: string; kind?: OrgKind; admin: { username?: string; display_name?: string; email?: string; password?: string };
  services: (ServiceTerms & { service: ServiceId })[];
}) => json<OwnerTenant & { invitation?: MadeInvitation }>("/v1/owner/tenants", postJson(body), token);
export const setOwnerService = (token: string, tenant: string, service: ServiceId, terms: ServiceTerms) =>
  json<SubscriptionState>(`/v1/owner/tenants/${encodeURIComponent(tenant)}/services/${service}`, { ...postJson(terms), method: "PUT" }, token);
export async function removeOwnerService(token: string, tenant: string, service: ServiceId): Promise<void> {
  await request(`/v1/owner/tenants/${encodeURIComponent(tenant)}/services/${service}`, { method: "DELETE" }, token);
}
export const runReminders = (token: string, dryRun: boolean) =>
  json<{ due: { tenant_id: string; service: ServiceId; kind: string; ends_on: string }[]; dry_run: boolean }>(
    "/v1/owner/reminders/run", postJson({ dry_run: dryRun }), token);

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
  kind?: "audit" | "adjudicated";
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
  title_ar?: string | null;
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
  /** English name -> Arabic name, for the names in this file that have an Arabic form. */
  labels?: Record<string, string>;
  /** What the file contains: "adjudicated" means it already carries the insurer's answers (the Auditor ignores them). */
  file?: {
    kind: "submission" | "adjudicated";
    response_columns: string[];
    status_share: number;
    /** For ICDCODE, ChiefComplains and Age: is the column in the file, and how many lines have a value. */
    clinical_columns?: Record<string, { present: boolean; filled_share: number }>;
  };
  actual: null | {
    rejected: number;
    partial: number;
    approved: number;
    caught_rejected: number;
    caught_share: number;
  };
  /** A synthetic tenant: the model's real hold-out instead of a comparison with random answers. */
  measured?: Measured | null;
}

/** The model's hold-out at its alert policy (rcm/models/measured.py). */
export interface Measured {
  lines: number;
  precision: number;
  recall: number;
  alert_share: number;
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

/** What this payer did with this service at this organization, from its own answer files (rcm.outcomes.memory). */
export interface PayerMemory {
  lines: number;
  denied_lines: number;
  rate: number;
  rate_low: number;
  rate_high: number;
  codes: { code: string; share: number }[];
  from_month: string | null;
  to_month: string | null;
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
  /** The names in the requested language (the Arabic form when the interface is Arabic and one exists). `payer`, `department`
   *  and `service_name` stay in English because they are the keys the filters use. */
  payer_label?: string | null;
  department_label?: string | null;
  service_label?: string | null;
  category_label?: string | null;
  /** The model's strongest factors for a flagged line. Absent in reports written before they were stored. */
  factors?: Factor[];
  /** None until the organization's answers are uploaded, or when this payer answered too few lines of the service. */
  payer_memory?: PayerMemory | null;
  actual_status: string | null;
}

/** "llm": worded by a language model and checked against the evidence; "template": the standard wording. */
export interface LineAdvice {
  source: "llm" | "template";
  headline: string;
  steps: string[];
  why: string[];
  model: string | null;
  cached: boolean;
  fallback_reason: string | null;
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

let onUnauthorized: (() => void) | null = null;
let onRefreshed: ((session: Session) => void) | null = null;
/** The session the browser's refresh cookie may renew: the person's own (never a support tab's or a demo's). */
let refreshable: string | null = null;
/** A session that was renewed -> the one that replaced it, so a call made with the old one uses the new one. */
const replaced = new Map<string, string>();
let refreshing: Promise<Session | null> | null = null;

/** Called when a signed-in call answers 401 and the session cannot be renewed: the app asks to sign in again. */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

/** Called with the new session after a silent renewal (the app keeps it and re-renders with it). */
export function setRefreshedHandler(handler: ((session: Session) => void) | null): void {
  onRefreshed = handler;
}

/** Which session a 401 may renew from the refresh cookie (null: none, e.g. a support tab). */
export function setRefreshable(token: string | null): void {
  refreshable = token;
}

function latest(token?: string): string | undefined {
  let current = token;
  for (let hops = 0; current && replaced.has(current) && hops < 20; hops += 1) current = replaced.get(current);
  return current;
}

/**
 * A new session from the browser's refresh cookie (HttpOnly: this page never reads it), or null when there is none
 * that works. One request at a time: calls that fail together wait for the same renewal.
 */
export function refreshSession(): Promise<Session | null> {
  if (!refreshing) {
    refreshing = fetch(`${BASE}/v1/auth/refresh`, { method: "POST", credentials: "include" })
      .then(async (res) => (res.ok ? ((await res.json()) as Session) : null))
      .catch(() => null)
      .finally(() => { refreshing = null; });
  }
  return refreshing;
}

/** Ends this browser's refresh cookie on the server (signing out); trusted browsers stay trusted. */
export function signOutServer(): Promise<void> {
  return fetch(`${BASE}/v1/auth/logout`, { method: "POST", credentials: "include" }).then(() => undefined, () => undefined);
}

async function send(path: string, init: RequestInit, token?: string): Promise<Response> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  try {
    // the sign-in routes read and set the HttpOnly sign-in cookies, also when the API is on another origin
    return await fetch(`${BASE}${path}`, { ...init, headers, ...(path.startsWith("/v1/auth/") ? { credentials: "include" as const } : {}) });
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection and try again.");
  }
}

export async function request(path: string, init: RequestInit = {}, token?: string): Promise<Response> {
  let used = latest(token);
  let res = await send(path, init, used);
  if (res.status === 401 && used && used === refreshable) {
    // the short session ended: renew it from the refresh cookie and try once more, without asking for the password
    const session = await refreshSession();
    if (session) {
      if (used !== session.access_token) replaced.set(used, session.access_token);
      refreshable = session.access_token;
      onRefreshed?.(session);
      used = session.access_token;
      res = await send(path, init, used);
    }
  }
  if (!res.ok) {
    const error = await parseError(res);
    if (res.status === 401 && used) onUnauthorized?.();
    throw error;
  }
  return res;
}

export async function json<T>(path: string, init?: RequestInit, token?: string): Promise<T> {
  return (await request(path, init, token)).json() as Promise<T>;
}

export function devToken(userId = "dev", tenantId = "demo", role = "admin"): Promise<{ access_token: string }> {
  const q = new URLSearchParams({ user_id: userId, tenant_id: tenantId, role });
  return json(`/v1/dev/token?${q}`, { method: "POST" });
}

export const getMe = (token: string) => json<Me>("/v1/me", undefined, token);

export const postJson = (body: unknown): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});
/** After a right password: a session, or the second step (an app code, or setting the app up when required). */
export interface MfaChallenge {
  mfa: "verify" | "enroll";
  mfa_token: string;
  expires_in: number;
  console: "app" | "admin";
  /** How long "trust this browser" lasts, in days (0 or absent: not offered). */
  trust_days?: number;
}
export const isChallenge = (x: Session | MfaChallenge): x is MfaChallenge => "mfa" in x;
export const signIn = (username: string, password: string, console: "app" | "admin") =>
  json<Session | MfaChallenge>("/v1/auth/login", postJson({ username, password, console }));
/** A demo key the admin gave after the introductory meeting opens the synthetic demo. */
export const signInDemo = (key: string) => json<Session>("/v1/auth/demo", postJson({ key }));
export const getAuthOptions = () => json<{ demo: boolean }>("/v1/auth/options");
export interface SiteSettings {
  linkedin_url: string | null;
  /** The owner's address (booking, privacy policy, terms). */
  contact_email: string | null;
  /** The site's WhatsApp number as wa.me takes it (digits only); null = no WhatsApp button. Older servers omit it. */
  whatsapp?: string | null;
  /** Where subscribers who cannot reach the platform write (falls back to contact_email on the server). */
  support_email: string | null;
  /** The booking fee in USD; 0 = free, null = no fee shown and nothing to pay. */
  booking_fee_usd: number | null;
  booking: {
    /** The owner's calendar is connected (and PayPal, when there is a fee). */
    open: boolean;
    currency: string;
    slot_minutes: number;
    /** PayPal's public client id for its buttons; null when nothing is paid. */
    paypal_client_id: string | null;
    /** Paying by card on Paymob's page: the amount in its currency (EGP unless Paymob enables another); null = no card. */
    card: { currency: string; amount: number } | null;
  };
}
export const getSiteSettings = () => json<SiteSettings>("/v1/site");

/** A booking of the introductory meeting (rcm.booking): held while the visitor pays, then confirmed. */
export interface Booking {
  id: string;
  /** held (kept while paying) -> confirmed; paid = the money is in and the invitation follows shortly. */
  status: "held" | "paid" | "confirmed" | "released";
  start: string;
  end: string;
  hold_until: string | null;
  order_id: string | null;
  meet_url: string | null;
  fee: number | null;
  currency: string;
  provider: "paypal" | "paymob" | null;
  /** Paymob's page for this booking while it waits to be paid by card. */
  checkout_url: string | null;
  /** "paid_time_taken": paid by card after the time was taken meanwhile (the owner writes to agree another). */
  problem: string | null;
}
export interface BookingForm {
  start: string;
  name: string;
  email: string;
  organization: string;
  role: string;
  notes: string;
  lang: Lang;
  visitor_tz: string;
  provider?: "paypal" | "paymob";
}
export const getBooking = (id: string) => json<Booking>(`/v1/booking/${id}`);
/** The signed result Paymob put in the visitor's return address, for the server to check and settle. */
export const paymobReturn = (id: string, params: Record<string, string>) =>
  json<Booking>(`/v1/booking/${id}/paymob-return`, postJson({ params }));
export const getBookingSlots = () => json<{ slots: string[]; slot_minutes: number }>("/v1/booking/slots");
export const holdBooking = (form: BookingForm) => json<Booking>("/v1/booking", postJson(form));
export const confirmBooking = (id: string, orderId: string | null) =>
  json<Booking>(`/v1/booking/${id}/confirm`, postJson({ order_id: orderId ?? "" }));
/** Whether the visitor approved the PayPal order (asked when PayPal's window closes without saying). */
export const bookingApproved = (id: string, orderId: string) =>
  json<{ approved: boolean }>(`/v1/booking/${id}/approved`, postJson({ order_id: orderId }));
export const releaseBooking = (id: string) => request(`/v1/booking/${id}/release`, { method: "POST" }).then(() => undefined);
export interface DemoInvite {
  id: number;
  name: string;
  organization: string;
  email: string;
  prefix: string;
  state: "active" | "expired" | "revoked";
  expires_at: string;
  created_by: string;
  created_at: string;
  last_used_at: string | null;
  uses: number;
}
export const listDemoInvites = (token: string) =>
  json<{ invites: DemoInvite[]; demo_tenant: string | null }>("/v1/admin/demo-invites", undefined, token);
export const createDemoInvite = (token: string, body: { name: string; organization?: string; email?: string; days?: number }) =>
  json<DemoInvite & { key: string }>("/v1/admin/demo-invites", postJson(body), token);
export async function revokeDemoInvite(token: string, id: number): Promise<void> {
  await request(`/v1/admin/demo-invites/${id}`, { method: "DELETE" }, token);  // 204 has no body, so not through json()
}
export const listAccounts = (token: string) =>
  json<{ users: Account[]; services?: AssignableService[]; roles?: Partial<Record<ServiceId, string[]>>;
    templates?: Record<string, ServiceRoles> }>("/v1/admin/users", undefined, token);
export const createAccount = (token: string, body: {
  username: string; display_name?: string; role: Account["role"]; password: string; email?: string; services?: ServiceId[] | null;
}) => json<Account>("/v1/admin/users", postJson(body), token);
export const updateAccount = (token: string, id: number,
  body: Partial<{ display_name: string; role: Account["role"]; active: boolean; password: string; email: string;
    services: ServiceId[]; all_services: boolean; sites: number[]; all_sites: boolean; service_roles: ServiceRoles }>) =>
  json<Account>(`/v1/admin/users/${id}`, { ...postJson(body), method: "PUT" }, token);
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

export type BatchKind = "audit" | "adjudicated";

/** `kind` "adjudicated" is a file with the payers' answers (Intelligence and Recovery); the default is a file before submission. */
export function uploadBatch(
  token: string,
  file: File,
  lang: Lang,
  kind: BatchKind = "audit",
): Promise<{ batch_id: string; status: BatchStatusName }> {
  const form = new FormData();
  form.append("file", file);
  return json(withBranch(`/v1/batches?${new URLSearchParams({ lang, kind })}`, "site_id"), { method: "POST", body: form }, token);
}

export const getBatches = (token: string, kind: BatchKind = "audit") =>
  json<{ batches: BatchListItem[] }>(withBranch(`/v1/batches?${new URLSearchParams({ kind })}`), undefined, token);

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

export const getLineAdvice = (token: string, id: string, row: number, lang: Lang) =>
  json<LineAdvice>(`/v1/batches/${encodeURIComponent(id)}/lines/${row}/advice?${new URLSearchParams({ lang })}`, undefined, token);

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

type T = ((key: MsgKey, params?: Record<string, string | number>) => string) & { readonly lang?: string };

/** Server error codes whose message the interface says in its own language. */
const API_CODE_KEYS: Record<string, MsgKey> = {
  reply_blocked: "quality.reply.blockedError",
  unauthorized: "err.api.unauthorized", forbidden: "err.api.forbidden", not_found: "err.api.not_found", not_ready: "err.api.not_ready",
  no_reference: "err.api.no_reference", payload_too_large: "err.api.payload_too_large", rate_limited: "err.api.rate_limited",
  reload_failed: "err.api.reload_failed", model_unavailable: "err.api.model_unavailable", validation_error: "err.api.validation_error",
  internal_error: "err.api.internal_error", bad_upload: "err.api.bad_upload", invalid_alias: "err.api.invalid_alias",
  sandbox_tenant: "err.api.sandbox_tenant", data_key: "err.api.data_key",
  invalid_credentials: "err.api.invalid_credentials", not_admin: "err.api.not_admin", last_admin: "err.api.last_admin",
  invalid_account: "err.api.invalid_account", no_demo: "err.api.no_demo",
  invalid_demo_key: "err.api.invalid_demo_key", demo_key_expired: "err.api.demo_key_expired",
  service_not_subscribed: "err.api.service_not_subscribed", service_not_assigned: "err.api.service_not_assigned",
  operator_only: "err.api.operator_only", entitlements_stale: "err.api.entitlements_stale",
  keys_from_control: "err.api.keys_from_control", managed_by_control: "err.api.managed_by_control",
  subscription_expired: "err.api.subscription_expired", subscription_read_only: "err.api.subscription_read_only",
  subscription_suspended: "err.api.subscription_suspended", seats_full: "err.api.seats_full", not_owner: "err.api.not_owner",
  tenant_exists: "err.api.tenant_exists", invalid_tenant: "err.api.invalid_tenant", gate_failed: "err.api.gate_failed",
  not_approved: "err.api.not_approved", claim_not_found: "err.api.claim_not_found",
  invalid_site: "err.api.invalid_site", network_lockout: "err.api.network_lockout", network_blocked: "err.api.network_blocked",
  support_ended: "err.api.support_ended", support_scope: "err.api.support_scope", support_not_allowed: "err.api.support_not_allowed",
  invalid_invitation: "err.api.invalid_invitation", invitation_used: "err.api.invitation_used",
  training_busy: "err.api.training_busy", training_state: "err.api.training_state",
  site_required: "err.api.site_required", site_scope: "err.api.site_scope",
  service_role: "err.api.service_role", branch_scope: "err.api.branch_scope", sites_limit: "err.api.sites_limit",
  sites_all: "err.api.sites_all", invalid_pricing: "err.api.invalid_pricing", four_eyes: "err.api.four_eyes",
  invalid_code: "err.api.invalid_code", mfa_ticket: "err.api.mfa_ticket", mfa_required: "err.api.mfa_required",
  mfa_self: "err.api.mfa_self", mfa_on: "err.api.mfa_on", mfa_off: "err.api.mfa_off", no_account: "err.api.no_account",
  sso_none: "err.api.sso_none", sso_required: "err.api.sso_required", sso_domain_taken: "err.api.sso_domain_taken",
  sso_discovery: "err.api.sso_discovery", invalid_sso: "err.api.invalid_sso",
  unreadable_document: "err.api.unreadable_document", no_paper_needed: "err.api.no_paper_needed",
  invalid_request: "err.api.invalid_request", not_synthetic: "err.api.not_synthetic",
  // the claims physician's desk (sprint 3)
  desk_role: "err.api.desk_role", not_asked: "err.api.not_asked", emr_required: "err.api.emr_required",
  link_state: "err.api.link_state", link_answered: "err.api.link_answered", link_expired: "err.api.link_expired",
  link_locked: "err.api.link_locked", link_revoked: "err.api.link_revoked", link_used: "err.api.link_answered",
  link_closed: "err.api.link_answered", wrong_pin: "err.api.wrong_pin", invalid_link: "err.api.invalid_link",
  invalid_answer: "err.api.invalid_answer", no_review: "err.api.no_review", shared_card: "err.api.shared_card",
  card_lifecycle: "err.api.card_lifecycle", exists: "err.api.exists", confirm: "err.api.confirm",
};

/** The localized wording of a server error code, when the interface has one (sign-in errors read better without the code). */
export function codeMessage(e: unknown, t: T): string | null {
  return e instanceof ApiError && API_CODE_KEYS[e.code] ? t(API_CODE_KEYS[e.code]) : null;
}

/** Upload problems the server words in English (they also arrive as a failed batch's `error`). */
function serverMessage(message: string, t: T): string | null {
  const missing = /^Missing required columns: \[(.*)\]$/.exec(message);
  if (missing) return t("err.upload.missingColumns", { columns: missing[1].replace(/'/g, "") });
  const exact: Record<string, MsgKey> = {
    "The file is empty.": "err.upload.empty",
    "Only .xlsx and .csv files are supported.": "err.upload.type",
    "The file could not be read as a spreadsheet.": "err.upload.unreadable",
    "The file has a header but no data rows.": "err.upload.noRows",
    "Processing failed": "err.upload.processing",
    "The history is a CSV or an Excel (.xlsx) file.": "err.history.type",
    "The file is empty or larger than 200 MB.": "err.history.size",
    "The file could not be read.": "err.upload.unreadable",
    "The history has fewer than 100 lines.": "err.history.short",
  };
  if (message.startsWith("This file has no payer answers")) return t("err.upload.noAnswers");
  if (exact[message]) return t(exact[message]);
  if (/^The file has more than \d+ rows\.$/.test(message)) return t("err.upload.tooManyRows");
  const history = /^The history needs these columns: (.*)\.$/.exec(message);
  if (history) return t("err.history.columns", { columns: history[1] });
  return null;
}

/**
 * Message for display. Pass the translator from useT() to localize client-generated messages;
 * messages that come from the server are shown as sent.
 */
export function errorMessage(e: unknown, t?: T): string {
  if (e instanceof LocalError) return t ? t(e.key) : e.message;
  if (e instanceof ApiError) {
    if (t && e.code === "network_error") return t("err.network");
    if (t && e.code === "http_error") return t("err.http", { status: e.status });
    // The server words its errors in English; in Arabic the interface says them itself. English keeps the server's detail.
    const known = t?.lang === "ar" ? serverMessage(e.message, t) ?? (API_CODE_KEYS[e.code] ? t(API_CODE_KEYS[e.code]) : null) : null;
    if (known) return known;
    return e.code && e.code !== "http_error" ? `${e.message} (${e.code})` : e.message;
  }
  if (e instanceof Error) return (t?.lang === "ar" && serverMessage(e.message, t)) || e.message;
  return t ? t("err.generic") : "Something went wrong.";
}
