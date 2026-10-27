/** The correction worklist: a batch's lines grouped by request with the issues to fix (rcm/batch/worklist.py). */
import { json, type Lang, type Light } from "./client";

export type IssueKind = "documentation" | "price" | "duplicate" | "no_pa" | "data" | "review";
export const ISSUE_KINDS: readonly IssueKind[] = ["documentation", "price", "duplicate", "no_pa", "data", "review"];
export type Risk = "high" | "mid" | "skip";
export type MarkStatus = "done" | "dismissed";
export type DismissReason = "already_documented" | "payer_accepts" | "intended" | "data_wrong" | "other";
export const DISMISS_REASONS: readonly DismissReason[] = ["already_documented", "payer_accepts", "intended", "data_wrong", "other"];

export interface Issue {
  key: string;
  kind: IssueKind;
  /** rule: a fired rule (with its pack and measured precision); model: the model's alert; check: an implausible value. */
  source: "rule" | "model" | "check";
  rule_id?: string;
  pack?: string | null;
  action?: string | null;
  code: string | null;
  title: string;
  why: string | null;
  fix: string | null;
  precision: number | null;
  lift: number | null;
  p_cut?: number | null;
  row: number;
  service: string | null;
  service_code: string | null;
  mark: MarkStatus | null;
  mark_reason: DismissReason | null;
}

export interface RequestLine {
  row: number;
  service: string | null;
  service_code: string | null;
  amount: number;
  light: Light;
  p_cut: number | null;
  has_issue: boolean;
}

export interface WorkRequest {
  request_id: string;
  payer: string | null;
  department: string | null;
  service_date: string | null;
  amount: number;
  at_risk: number;
  max_p_cut: number | null;
  risk: Risk;
  kinds: IssueKind[];
  issues: Issue[];
  lines: RequestLine[];
  corrected: boolean;
}

export interface WorklistSummary {
  requests: number;
  corrected: number;
  by_kind: Record<IssueKind, number>;
  by_risk: Record<Risk, number>;
  at_risk: number;
  amount: number;
  top_kind: IssueKind | null;
}

export interface WorklistPage {
  total: number;
  page: number;
  page_size: number;
  summary: WorklistSummary;
  requests: WorkRequest[];
}

export interface WorklistQuery {
  kind?: IssueKind | null;
  risk?: Risk | null;
  q?: string;
  open_only?: boolean;
  lang: Lang;
  page?: number;
  page_size?: number;
}

export function worklistQueryString(q: WorklistQuery): string {
  const p = new URLSearchParams({ lang: q.lang });
  if (q.kind) p.set("kind", q.kind);
  if (q.risk) p.set("risk", q.risk);
  if (q.q?.trim()) p.set("q", q.q.trim());
  if (q.open_only) p.set("open_only", "true");
  if (q.page) p.set("page", String(q.page));
  if (q.page_size) p.set("page_size", String(q.page_size));
  return p.toString();
}

export const getWorklist = (token: string, batchId: string, q: WorklistQuery) =>
  json<WorklistPage>(`/v1/batches/${encodeURIComponent(batchId)}/requests?${worklistQueryString(q)}`, undefined, token);

export const markIssue = (token: string, batchId: string, issue: Issue, requestId: string,
                          status: MarkStatus | "open", reason?: DismissReason) =>
  json<{ issue_key: string; status: MarkStatus | null; reason?: DismissReason | null }>(
    `/v1/batches/${encodeURIComponent(batchId)}/marks`,
    { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ issue_key: issue.key, request_id: requestId, status, reason: reason ?? null,
                             kind: issue.kind, rule_id: issue.rule_id ?? null }) },
    token);
