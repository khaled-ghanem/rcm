/** The rules studio: the tenant's rules, their versions, measurement on history and lifecycle (rcm/products/prior_auth/rules.py). */
import { json } from "./client";

export type Pack = "national" | "payer" | "learned" | "custom";
export type RuleStatus = "draft" | "measured" | "approved" | "active" | "paused" | "retired";
export type RuleAction = "soft" | "hard" | "info";
export type VersionAction = "approve" | "activate" | "pause" | "retire";
export type Verdict = "never_fires" | "redundant" | "note_only" | "warning_ok" | "hard_eligible";

export interface Condition { field: string; op: string; value?: unknown }

export interface RuleDefinition {
  id: string;
  title: string;
  title_ar?: string | null;
  family: "MN" | "SE" | "CV" | "BE" | "AD";
  action: RuleAction;
  message: string;
  message_ar?: string | null;
  chi_code?: string | null;
  when: { all: Condition[] };
  scope?: { payers?: string[]; effective_from?: string | null; effective_to?: string | null } | null;
  validation?: boolean;
}

export interface Scenario { alerted_lines: number; alert_share: number | null; alert_precision: number | null }
export interface GroupStat { name: string; lines: number; precision: number | null; lift: number | null }

export interface RuleStats {
  support?: number;
  positives?: number;
  precision?: number | null;
  precision_lower95?: number | null;
  base_rate?: number;
  lift?: number | null;
  share?: number | null;
  overlap?: { lines: number; precision: number | null };
  added?: { lines: number; precision: number | null; lift: number | null };
  simulation?: { current: Scenario; warning: Scenario; note: Scenario & { noted_share: number | null } };
  by_payer?: GroupStat[];
  by_department?: GroupStat[];
  history?: { lines: number; months: string[]; label: string };
  verdict?: Verdict;
}

export interface RuleSummary {
  key: string;
  pack: Pack;
  source: string | null;
  title: string | null;
  title_ar: string | null;
  family: string | null;
  action: RuleAction | null;
  status: RuleStatus;
  serving_version: number | null;
  latest_version: number;
  latest_status: RuleStatus;
  stats: RuleStats | null;
  measured_at: string | null;
}

export interface RuleVersion {
  number: number;
  status: RuleStatus;
  definition: RuleDefinition;
  stats: RuleStats | null;
  measure_state: "running" | "done" | "failed" | null;
  measure_error: string | null;
  created_by: string;
  created_at: string | null;
  measured_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  activated_at: string | null;
}

export interface RuleEvent { version: number | null; action: string; user: string; detail: Record<string, unknown> | null; at: string | null }
export interface RuleDetail extends RuleSummary { versions: RuleVersion[]; events: RuleEvent[] }

export interface RulesMeta {
  packs: Pack[];
  actions: RuleAction[];
  families: string[];
  operators: string[];
  statuses: RuleStatus[];
  version_actions: VersionAction[];
  fields: string[];
}

const JSON_HEADERS = { "Content-Type": "application/json" };

export const listRules = (token: string, pack?: Pack | null, status?: RuleStatus | null) => {
  const p = new URLSearchParams();
  if (pack) p.set("pack", pack);
  if (status) p.set("status", status);
  const qs = p.toString();
  return json<{ rules: RuleSummary[] }>(`/v1/admin/rules${qs ? `?${qs}` : ""}`, undefined, token);
};
export const getRulesMeta = (token: string) => json<RulesMeta>("/v1/admin/rules/meta", undefined, token);
export const getRule = (token: string, key: string) =>
  json<RuleDetail>(`/v1/admin/rules/${encodeURIComponent(key)}`, undefined, token);
export const createRule = (token: string, definition: RuleDefinition, pack: Pack = "custom") =>
  json<RuleDetail>("/v1/admin/rules", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ definition, pack }) }, token);
export const saveDraft = (token: string, key: string, definition: RuleDefinition) =>
  json<RuleDetail>(`/v1/admin/rules/${encodeURIComponent(key)}/draft`,
    { method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({ definition }) }, token);
export const measureVersion = (token: string, key: string, version: number) =>
  json<RuleVersion>(`/v1/admin/rules/${encodeURIComponent(key)}/versions/${version}/measure`, { method: "POST" }, token);
export const versionAction = (token: string, key: string, version: number, action: VersionAction, note?: string) =>
  json<RuleDetail>(`/v1/admin/rules/${encodeURIComponent(key)}/versions/${version}/${action}`,
    { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ note: note ?? null }) }, token);
