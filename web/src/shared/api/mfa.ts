/**
 * Two-step sign-in (docs/admin.md, phase 2): the second step of signing in, setting the authenticator app up, the
 * person's own settings, the hospital's policy, and an administrator's reset of someone who lost their phone.
 */
import type { HospitalSettings, Scope } from "./admin";
import { json, postJson, type Account, type Session } from "./client";

export interface MfaSetup {
  /** The key to type in by hand when the QR code cannot be scanned. */
  secret: string;
  uri: string;
  /** The QR code as an SVG data address (an image's source). */
  qr: string;
}
export interface MfaState {
  enabled: boolean;
  required: boolean;
  enabled_at: string | null;
  recovery_left: number;
}
export type SignedInWithCode = Session & { mfa_used: "otp" | "recovery"; recovery_left: number };

const post = (body?: unknown): RequestInit => (body === undefined ? { method: "POST" } : postJson(body));

export const verifyMfa = (ticket: string, code: string) => json<SignedInWithCode>("/v1/auth/mfa", post({ mfa_token: ticket, code }));
export const setupMfaAtSignIn = (ticket: string) => json<MfaSetup>("/v1/auth/mfa/setup", post({ mfa_token: ticket }));
export const activateMfaAtSignIn = (ticket: string, code: string) =>
  json<{ recovery_codes: string[]; session: Session }>("/v1/auth/mfa/activate", post({ mfa_token: ticket, code }));

export const getMyMfa = (token: string) => json<MfaState>("/v1/me/mfa", undefined, token);
export const setupMyMfa = (token: string) => json<MfaSetup>("/v1/me/mfa/setup", post(), token);
export const activateMyMfa = (token: string, code: string) => json<{ recovery_codes: string[] }>("/v1/me/mfa/activate", post({ code }), token);
export const renewRecoveryCodes = (token: string, code: string) =>
  json<{ recovery_codes: string[] }>("/v1/me/mfa/recovery-codes", post({ code }), token);
export const disableMyMfa = (token: string, code: string) => json<MfaState>("/v1/me/mfa/disable", post({ code }), token);

export const setMfaPolicy = (token: string, policy: "admins" | "all") =>
  json<HospitalSettings>("/v1/admin/settings/mfa", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ policy }) }, token);
export const resetMfa = (token: string, scope: Scope, accountId: number) =>
  json<Account>(scope.kind === "admin" ? `/v1/admin/users/${accountId}/mfa/reset`
    : `/v1/owner/tenants/${encodeURIComponent(scope.tenant)}/users/${accountId}/mfa/reset`, post(), token);
