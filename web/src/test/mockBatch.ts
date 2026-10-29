import { vi } from "vitest";
import type { BatchLine, BatchLinesPage, BatchSummary, LineAdvice } from "../shared/api/client";

export const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

export const AUTH = {
  token: "tok",
  me: { user: "dev", role: "admin", tenant_id: "demo" },
  status: "ready" as const,
  error: null,
  ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
};

export function makeSummary(over: Partial<BatchSummary> = {}): BatchSummary {
  const group = (name: string, flagged_amount: number, flagged_share: number) => ({
    name, lines: 40, flagged: 10, flagged_share, flagged_amount, expected_cut_amount: flagged_amount / 2,
  });
  return {
    batch_id: "b1",
    filename: "claims_march.xlsx",
    period: { from: "2026-03-01", to: "2026-03-31" },
    totals: { lines: 1200, requests: 800, red: 90, yellow: 210, green: 850, flagged: 300, not_assessed: 50, borderline: 35, with_actual_status: 0 },
    amounts: { requested: 2_000_000, flagged: 450_000, expected_cut: 120_500 },
    by_payer: [group("Bupa", 200_000, 0.4), group("Tawuniya", 90_000, 0.2)],
    by_service: [group("MRI Brain", 120_000, 0.5)],
    by_department: [group("Radiology", 150_000, 0.3)],
    reasons: [
      { code: "MN-1-1", family: "MN", lines: 120, amount: 200_000 },
      { code: "SE", family: "SE", lines: 60, amount: 90_000 },
    ],
    rules: [{ id: "R-12", title: "Repeated imaging", family: "MN", lines: 44 }],
    quality: { no_clinical_share: 0.42, repeat_key_coverage: 0.9, unmapped_lines: 50, unmapped_names: 2, suspect_checks: [] },
    unmapped: [{ field: "service", name: "Complete blood count", lines: 30, suggestions: ["CBC WITH AUTOMATED DIFFERENTIAL"] }],
    actual: null,
    ...over,
  };
}

export function makeLine(row: number, over: Partial<BatchLine> = {}): BatchLine {
  return {
    row, request_id: `REQ-${row}`, service_date: "2026-03-05", payer: "Bupa", department: "Radiology",
    service_category: "Imaging", service_code: "70551", service_name: "MRI Brain", quantity: 1, amount: 3000 - row,
    light: "red", assessment: "scored", borderline: false, p_cut: 0.82, reason_family: "MN", reason_code: "MN-1-1",
    rules: [{ id: "R-12", message: "Same imaging repeated within 30 days" }],
    advice: ["Attach the previous report"], notes: ["Diagnosis missing"],
    explanation: {
      headline: "Likely cut: repeated imaging", bullets: ["Same MRI billed twice"], next_steps: ["Attach the previous report"],
      caveats: ["Based on 2025 payer history"], footer: "Model v1",
    },
    factors: [
      { label: "Diagnosis", detail: "missing", direction: "up", kind: "actionable" },
      { label: "Payer Bupa", detail: "Bupa", direction: "up", kind: "context" },
      { label: "Quantity", detail: "1", direction: "down", kind: "actionable" },
    ],
    actual_status: null,
    ...over,
  };
}

export const linesPage = (lines: BatchLine[], total = lines.length, page = 1): BatchLinesPage => ({ total, page, page_size: 50, lines });

export interface MockOpts {
  summary?: BatchSummary;
  lines?: (params: URLSearchParams) => BatchLinesPage;
  statuses?: string[];
  recent?: unknown[];
  /** Answer for GET /v1/batches/:id/lines/:row/advice; defaults to the standard wording (model off). */
  advice?: LineAdvice | (() => Response | Promise<Response>);
}

export const TEMPLATE_ADVICE: LineAdvice = {
  source: "template", headline: "", steps: [], why: [], model: null, cached: false, fallback_reason: "llm_disabled",
};

/** Routes the batch endpoints; records every request URL in `calls`. */
export function mockApi(opts: MockOpts = {}) {
  const calls: string[] = [];
  const statuses = [...(opts.statuses ?? ["done"])];
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? "GET"} ${url}`);
    const u = new URL(url, "http://x");
    if (u.pathname === "/v1/batches" && !init?.method) return json(200, { batches: opts.recent ?? [] });
    if (/\/lines\/\d+\/advice$/.test(u.pathname)) {
      const advice = opts.advice ?? TEMPLATE_ADVICE;
      return typeof advice === "function" ? advice() : json(200, advice);
    }
    if (u.pathname.endsWith("/summary")) return json(200, opts.summary ?? makeSummary());
    if (u.pathname.endsWith("/lines")) return json(200, (opts.lines ?? (() => linesPage([makeLine(1), makeLine(2, { light: "yellow", p_cut: 0.5 })])))(u.searchParams));
    if (/^\/v1\/batches\/[^/]+$/.test(u.pathname)) {
      const status = statuses.length > 1 ? statuses.shift()! : statuses[0];
      return json(200, { batch_id: "b1", status, rows_total: 1200, rows_done: status === "done" ? 1200 : 300, error: null, filename: "claims_march.xlsx" });
    }
    if (u.pathname === "/v1/mapping") return json(200, { aliases: [] });
    return json(404, { error: { code: "not_found", message: "nope" } });
  });
  return { fn, calls };
}
