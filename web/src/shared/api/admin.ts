/**
 * Administration (docs/ARCHITECTURE.md, "Owner console and organization admin"): branches and network ranges, invitations, support sessions, the audit log and a
 * hospital's history uploads. Each call exists twice where both consoles act: the hospital's admin on its own
 * hospital (/v1/admin/...) and Teriaq's owner on any hospital (/v1/owner/tenants/<id>/...). `Scope` picks one.
 */
import type { SsoConnection } from "./sso";
import { json, request, type Account, type OwnerTenant, type ServiceId, type ServiceRoles, type Session, type TenantModel } from "./client";

export type NetworkMode = "off" | "monitor" | "enforce";

export interface Site {
  id: number;
  name: string;
  city: string;
  timezone: string;
  ip_ranges: string[];
  active: boolean;
  created_at: string;
}
export interface SiteInput {
  name?: string;
  city?: string;
  timezone?: string;
  ip_ranges?: string[];
  active?: boolean;
}
export interface HospitalSettings {
  network: { mode: NetworkMode };
  support: { allowed: boolean; until: string | null; open_now: boolean };
  /** Who must use two-step sign-in, and (with counts) how many use it and how many who must have not set it up. */
  mfa: { policy: "admins" | "all"; people?: number; enabled?: number; missing?: number };
  /** The caller's address as the server sees it (to add it to a branch). */
  address?: string | null;
}
export interface Invitation {
  id: number;
  email: string;
  display_name: string;
  role: Account["role"];
  services: ServiceId[] | null;
  sites: number[] | null;
  service_roles?: ServiceRoles | null;
  prefix: string;
  state: "pending" | "accepted" | "expired" | "revoked";
  expires_at: string;
  created_by: string;
  created_at: string;
  accepted_at: string | null;
}
export interface InvitationInput {
  email: string;
  display_name?: string;
  role?: Account["role"];
  services?: ServiceId[] | null;
  sites?: number[] | null;
  service_roles?: ServiceRoles | null;
  days?: number;
}
export interface MadeInvitation {
  invitation: Invitation;
  /** Shown once: the link is <platform>/invite/<token>. */
  token: string;
  /** The full link when the server knows the platform's address (RCM_APP_URL). */
  link: string | null;
  mailed: boolean;
}
export interface SupportSession {
  id: number;
  opened_by: string;
  reason: string;
  started_at: string;
  ends_at: string;
  ended_at: string | null;
  ended_by: string | null;
  active: boolean;
}
export interface AuditEvent {
  id: number;
  at: string;
  user: string;
  action: string;
  object_type: string;
  object_id: string;
  ip: string | null;
  detail: Record<string, unknown> | null;
  tenant_id?: string;
}
export interface ModelReport {
  passed: boolean;
  reasons: string[];
  held_out_lines: number | null;
  candidate: string | null;
  candidate_metrics: Record<string, number | null>;
  general_metrics: Record<string, number | null>;
}
export interface TrainingRun {
  id: number;
  filename: string;
  rows: number;
  status: "uploaded" | "training" | "done" | "failed" | "discarded";
  uploaded_by: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  report: ModelReport | null;
}
export interface HospitalModel {
  own: boolean;
  version: string | null;
  previous: boolean;
  report: ModelReport | null;
  runs: TrainingRun[];
}

/** The hospital's own console ("admin"), or the owner console acting on one hospital. */
export type Scope = { kind: "admin" } | { kind: "owner"; tenant: string };
const base = (s: Scope) => (s.kind === "admin" ? "/v1/admin" : `/v1/owner/tenants/${encodeURIComponent(s.tenant)}`);
const send = (method: string, body?: unknown): RequestInit => (
  body === undefined ? { method } : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const getHospitalSettings = (token: string) => json<HospitalSettings>("/v1/admin/settings", undefined, token);
export const setNetworkMode = (token: string, scope: Scope, mode: NetworkMode) =>
  json<HospitalSettings>(`${base(scope)}${scope.kind === "admin" ? "/settings/network" : "/network"}`, send("PUT", { mode }), token);
export const setSupportAccess = (token: string, allowed: boolean, until: string | null) =>
  json<HospitalSettings>("/v1/admin/settings/support", send("PUT", { allowed, until }), token);

export const listSites = (token: string) => json<{ sites: Site[]; address: string | null }>("/v1/admin/sites", undefined, token);
export const addSite = (token: string, scope: Scope, body: SiteInput) => json<Site>(`${base(scope)}/sites`, send("POST", body), token);
export const changeSite = (token: string, scope: Scope, id: number, body: SiteInput) =>
  json<Site>(`${base(scope)}/sites/${id}`, send("PUT", body), token);

export const listInvitations = (token: string) => json<{ invitations: Invitation[] }>("/v1/admin/invitations", undefined, token);
export const invite = (token: string, scope: Scope, body: InvitationInput) =>
  json<MadeInvitation>(`${base(scope)}/invitations`, send("POST", body), token);
export async function revokeInvitation(token: string, scope: Scope, id: number): Promise<void> {
  await request(`${base(scope)}/invitations/${id}`, { method: "DELETE" }, token);  // 204: no body
}

export const listSupportSessions = (token: string) => json<{ sessions: SupportSession[] }>("/v1/admin/support-sessions", undefined, token);
export const endSupportSession = (token: string, scope: Scope, id: number) =>
  json<SupportSession>(scope.kind === "admin" ? `/v1/admin/support-sessions/${id}/end` : `${base(scope)}/support/${id}/end`, send("POST"), token);
export const openSupportSession = (token: string, tenant: string, reason: string, minutes: number) =>
  json<SupportSession & { access_token: string; expires_in: number }>(
    `/v1/owner/tenants/${encodeURIComponent(tenant)}/support`, send("POST", { reason, minutes }), token);

export const listAudit = (token: string, scope: Scope | { kind: "platform" }, before?: number) => {
  const path = scope.kind === "platform" ? "/v1/owner/audit" : `${base(scope)}/audit`;
  return json<{ events: AuditEvent[] }>(`${path}?limit=50${before ? `&before=${before}` : ""}`, undefined, token);
};

export const getHospitalModel = (token: string) => json<HospitalModel>("/v1/admin/model", undefined, token);
export function uploadHistory(token: string, scope: Scope, file: File) {
  const form = new FormData();
  form.append("file", file);
  const path = scope.kind === "admin" ? "/v1/admin/model/history" : `${base(scope)}/history`;
  return json<TrainingRun>(path, { method: "POST", body: form }, token);
}
export async function discardHistory(token: string, scope: Scope, id: number): Promise<void> {
  await request(scope.kind === "admin" ? `/v1/admin/model/runs/${id}` : `${base(scope)}/history/${id}`, { method: "DELETE" }, token);
}
export const startTraining = (token: string, tenant: string, runId: number) =>
  json<{ run_id: number; status: string }>(`/v1/owner/tenants/${encodeURIComponent(tenant)}/training`, send("POST", { run_id: runId }), token);

/** The public side of an invitation. */
export interface InvitationPreview {
  hospital: string;
  email: string;
  display_name: string;
  role: Account["role"];
  state: Invitation["state"];
  expires_at: string;
}
export const previewInvitation = (token: string) => json<InvitationPreview>(`/v1/auth/invitations/${encodeURIComponent(token)}`);
export const acceptInvitation = (token: string, body: { username: string; password: string; display_name?: string }) =>
  json<Session & { account: Account }>(`/v1/auth/invitations/${encodeURIComponent(token)}`, send("POST", body));

/** One hospital in the owner console: its subscription and usage, branches, settings, invitations, support sessions. */
export interface OwnerHospital extends OwnerTenant {
  settings: HospitalSettings;
  sites: Site[];
  invitations: Invitation[];
  support_sessions: SupportSession[];
  /** The hospital's own sign-in, if it set one up. */
  sso?: SsoConnection | null;
}
export const getOwnerHospital = (token: string, tenant: string) =>
  json<OwnerHospital>(`/v1/owner/tenants/${encodeURIComponent(tenant)}`, undefined, token);
/** The owner's view of a hospital's model: the registry's state plus the uploads (the shape the panels show). */
export async function getOwnerModel(token: string, tenant: string): Promise<HospitalModel & { candidate: boolean }> {
  const m = await json<TenantModel & { summary: ModelReport | null; runs: TrainingRun[] }>(
    `/v1/owner/tenants/${encodeURIComponent(tenant)}/model`, undefined, token);
  const waiting = !!m.candidate && JSON.stringify(m.candidate) !== JSON.stringify(m.production);
  return { own: m.own, version: m.production?.full ?? null, previous: !!m.previous, report: m.summary, runs: m.runs, candidate: waiting };
}
