/** Denial Intelligence and Denial Recovery: the payers' answers, analysed (see rcm/products/insights/api.py). */
import type { Measured } from "./client";
import { withBranch } from "./branchState";
import { json, type Lang } from "./client";

/** A choice in a filter: the API filters on `value`, the person reads `label` (in their language). */
export interface FilterOption {
  value: string;
  label: string;
}

export type Fixability = "high" | "medium" | "low";
export type CaseStatus = "open" | "in_progress" | "appealed" | "recovered" | "lost" | "closed";
export const CASE_STATUSES: CaseStatus[] = ["open", "in_progress", "appealed", "recovered", "lost", "closed"];

export interface IntelKpis {
  lines: number;
  amount: number;
  denied_lines: number;
  amount_denied: number;
  rejected_lines: number;
  partial_lines: number;
  denial_rate: number;
  denial_rate_low: number;
  denial_rate_high: number;
  amount_rate: number;
  addressable_amount: number;
  addressable_share: number;
  late_approved_lines: number;
  late_approved_amount: number;
}

export interface TrendPoint {
  month: string;
  lines: number;
  denied_lines: number;
  rate: number;
  amount: number;
  amount_denied: number;
  partial_month: boolean;
}

export interface ReasonRow {
  reason_group: string;
  reason_group_label: string;
  lines: number;
  amount_denied: number;
  share: number;
  owner_label: string;
  fixability: Fixability;
  fixability_label: string;
  action_label: string;
}

export interface Opportunity {
  dim: "payer" | "service_name" | "department" | "service_category";
  value: string;
  label: string;
  lines: number;
  denied_lines: number;
  rate: number;
  rate_low: number;
  rate_high: number;
  baseline_rate: number;
  amount: number;
  amount_denied: number;
  what_if: number;
  reason_group?: string;
  reason_group_label?: string;
  top_reason?: string;
  top_reason_label?: string;
  top_reason_share?: number;
  owner_label: string;
  fixability: Fixability;
  fixability_label: string;
  action_label: string;
}

export interface Backtest {
  assessed_lines: number;
  denied_lines: number;
  caught_lines: number;
  caught_share: number;
  amount_denied: number;
  caught_amount: number;
  caught_amount_share: number;
  false_alarm_share: number;
}

export interface IntelScope {
  files: number;
  lines: number;
  unknown_lines: number;
  first_month: string | null;
  last_month: string | null;
  months: string[];
  payers: FilterOption[];
}

export type Intelligence =
  | { empty: true }
  | {
      empty: false;
      scope: IntelScope;
      min_lines: number;
      kpis: IntelKpis | null;
      trend: TrendPoint[];
      reasons: ReasonRow[];
      hotspots: Opportunity[];
      by_reason: Opportunity[];
      hidden_segments: number;
      /** null in a synthetic tenant, which gets `measured` instead (the model's real hold-out). */
      backtest: Backtest | null;
      measured?: Measured | null;
      /** Absent from servers before the drill-down (2026-10-23). */
      breakdowns?: Partial<Record<Dim, Breakdown>>;
    };

export type Dim = Opportunity["dim"];
export const DIMS: readonly Dim[] = ["payer", "department", "service_name", "service_category"];

export interface BreakdownRow {
  dim: Dim;
  value: string;
  label: string;
  lines: number;
  denied_lines: number;
  rate: number;
  amount_denied: number;
  share: number;
  top_reason: string | null;
  top_reason_label?: string;
  top_reason_share: number;
}

export interface Breakdown { rows: BreakdownRow[]; hidden: number }

/** The view's filters: months, payer, and the drill-down segments (reason, department, service, category). */
export interface IntelQuery {
  from_month?: string;
  to_month?: string;
  payer?: string;
  reason?: string;
  department?: string;
  service?: string;
  category?: string;
}

export interface OutcomeLine {
  row: number;
  request_id: string | null;
  service_date: string | null;
  payer_label: string | null;
  department_label: string | null;
  service_label: string | null;
  service_code: string | null;
  amount: number;
  amount_denied: number;
  outcome_label: string;
  reason_group: string;
  reason_group_label: string;
  reason_text: string | null;
  chi_codes: string | null;
  stale_denial: boolean;
  auditor_light: string | null;
}

export interface OutcomeLinesPage { total: number; page: number; page_size: number; lines?: OutcomeLine[] }

function query(params: Record<string, string | number | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") p.set(k, String(v));
  return p.toString();
}

export const getIntelligence = (token: string, lang: Lang, q: IntelQuery = {}) =>
  json<Intelligence>(withBranch(`/v1/outcomes/intelligence?${query({ lang, ...q })}`), undefined, token);

export interface RecoveryCase {
  case_id: string;
  request_id: string;
  payer: string;
  payer_label: string;
  reason_group: string;
  reason_group_label: string;
  reason_code: string;
  reason_text: string | null;
  payer_remark: string;
  lines: number;
  amount_denied: number;
  amount: number;
  outcome_label: string;
  services: string[];
  service_date: string;
  decision_date: string;
  age_days: number | null;
  owner_label: string;
  fixability: Fixability;
  fixability_label: string;
  action_label: string;
  checklist: { key: string; label: string }[];
  late_approval: { late_approved: number; denied: number; share: number } | null;
  tracked_history: { closed: number; recovered: number; stake: number; got: number } | null;
  status: CaseStatus;
  recovered_amount: number | null;
  note: string | null;
  updated_at: string | null;
}

export type RecoveryCases =
  | { empty: true; total: number; cases: [] }
  | { empty: false; total: number; page: number; page_size: number; payers: FilterOption[]; reason_groups: FilterOption[]; cases: RecoveryCase[] };

export interface RecoveryQuery {
  payer?: string;
  reason_group?: string;
  status?: CaseStatus | "all" | "active";
  q?: string;
  sort?: "amount" | "age" | "payer";
  order?: "asc" | "desc";
  page?: number;
}

export const getRecoveryCases = (token: string, lang: Lang, q: RecoveryQuery = {}) =>
  json<RecoveryCases>(withBranch(`/v1/outcomes/recovery/cases?${query({ lang, ...q })}`), undefined, token);

export type RecoverySummary =
  | { empty: true }
  | {
      empty: false;
      cases: number;
      counts: Record<CaseStatus, number>;
      amount_total: number;
      amount_working: number;
      recovered_amount: number;
      recovery_rate: number | null;
      oldest_days: number | null;
    };

export const getRecoverySummary = (token: string) => json<RecoverySummary>(withBranch("/v1/outcomes/recovery/summary"), undefined, token);

export const setCaseStatus = (
  token: string,
  body: { case_id: string; status: CaseStatus; recovered_amount?: number | null; note?: string | null },
) =>
  json<{ case_id: string; status: CaseStatus; recovered_amount: number | null; note: string | null }>(
    "/v1/outcomes/recovery/status",
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
    token,
  );

export interface AppealLetter {
  source: "llm" | "template";
  subject: string;
  body: string;
  model: string | null;
  fallback_reason: string | null;
  enclosures: string[];
}

export const draftLetter = (token: string, caseId: string, lang: Lang) =>
  json<AppealLetter>(
    withBranch("/v1/outcomes/recovery/letter"),
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ case_id: caseId, lang }) },
    token,
  );

export const getOutcomeLines = (token: string, lang: Lang, q: IntelQuery = {}, page = 1, pageSize = 25) =>
  json<OutcomeLinesPage>(withBranch(`/v1/outcomes/lines?${query({ lang, ...q, page, page_size: pageSize })}`), undefined, token);
