/** Payer settings of the knowledge base (rcm/api/kb_routes.py): the prior-authorization threshold and the windows. */
import { json } from "./client";

export interface PayerSetting {
  payer: string;
  settings: Record<string, number | string | null>;
  origin: string;
  updated_by: string | null;
  updated_at: string | null;
}

export const listPayerSettings = (token: string) =>
  json<{ payers: PayerSetting[]; keys: string[] }>("/v1/admin/kb/payers", undefined, token);
export const savePayerSettings = (token: string, payer: string, settings: Record<string, number | string>) =>
  json<PayerSetting>(`/v1/admin/kb/payers/${encodeURIComponent(payer)}`,
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ settings }) }, token);
