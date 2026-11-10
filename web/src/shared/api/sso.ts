/**
 * Signing in with the hospital's own accounts (docs/SECURITY.md, "Hospital sign-in (SSO)"): starting it from the sign-in page, and the
 * connection the hospital's admin sets (and Teriaq's owner may switch off or stop enforcing).
 */
import { json, postJson, request } from "./client";

export type SsoProvider = "entra" | "google" | "oidc";
export interface SsoConnection {
  provider: SsoProvider;
  issuer: string;
  directory: string | null;
  client_id: string;
  has_secret: boolean;
  domains: string[];
  join: "invited" | "domain";
  default_role: "viewer" | "operator";
  enforce: boolean;
  active: boolean;
  updated_by: string;
  updated_at: string;
  last_used_at: string | null;
}
export interface SsoInput {
  provider: SsoProvider;
  directory?: string | null;
  issuer?: string | null;
  client_id: string;
  client_secret?: string | null;
  domains: string[];
  join: "invited" | "domain";
  default_role: "viewer" | "operator";
  enforce: boolean;
  active: boolean;
}
export interface SsoSettings { connection: SsoConnection | null; redirect_uri: string }

/** The provider's sign-in address for this e-mail's hospital (the server sets a cookie that binds it to this browser). */
export const startSso = (email: string, console: "app" | "admin") =>
  json<{ url: string; provider: SsoProvider }>("/v1/auth/sso/start", { ...postJson({ email, console }), credentials: "same-origin" });

export const getSso = (token: string) => json<SsoSettings>("/v1/admin/sso", undefined, token);
export const saveSso = (token: string, body: SsoInput) =>
  json<SsoSettings>("/v1/admin/sso", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, token);
export async function removeSso(token: string): Promise<void> {
  await request("/v1/admin/sso", { method: "DELETE" }, token);  // 204: no body
}
export const ownerSso = (token: string, tenant: string, body: { active?: boolean; enforce?: boolean }) =>
  json<{ connection: SsoConnection }>(`/v1/owner/tenants/${encodeURIComponent(tenant)}/sso`,
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, token);
