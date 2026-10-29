import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { IntelligencePage } from "../app/pages/IntelligencePage";
import { RecoveryPage } from "../app/pages/RecoveryPage";

const auth = (role = "operator") => ({
  token: "tok", me: { user: "op", role, tenant_id: "demo" }, status: "ready" as const, error: null, ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
});
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

const opp = (over = {}) => ({
  dim: "payer", value: "BUPA", label: "BUPA", lines: 400, denied_lines: 120, rate: 0.3, rate_low: 0.26, rate_high: 0.35, baseline_rate: 0.15,
  amount: 40000, amount_denied: 12000, what_if: 6000, reason_group: "documentation", reason_group_label: "Missing documentation",
  owner_label: "Doctors and clinical documentation", fixability: "high", fixability_label: "Mostly preventable",
  action_label: "Make the missing clinical documentation a required step before submission", ...over,
});
const INTEL = {
  empty: false, min_lines: 30,
  scope: { files: 2, lines: 1200, unknown_lines: 3, first_month: "2026-01", last_month: "2026-03", months: ["2026-01", "2026-02", "2026-03"], payers: [{ value: "BUPA", label: "BUPA" }] },
  kpis: { lines: 1200, amount: 200000, denied_lines: 180, amount_denied: 30000, rejected_lines: 150, partial_lines: 30, denial_rate: 0.15, denial_rate_low: 0.13, denial_rate_high: 0.17,
    amount_rate: 0.15, addressable_amount: 21000, addressable_share: 0.7, late_approved_lines: 12, late_approved_amount: 900 },
  trend: [{ month: "2026-01", lines: 500, denied_lines: 60, rate: 0.12, amount: 80000, amount_denied: 9000, partial_month: false },
    { month: "2026-02", lines: 600, denied_lines: 100, rate: 0.17, amount: 90000, amount_denied: 15000, partial_month: false },
    { month: "2026-03", lines: 40, denied_lines: 6, rate: 0.15, amount: 5000, amount_denied: 800, partial_month: true }],
  reasons: [{ reason_group: "documentation", reason_group_label: "Missing documentation", lines: 90, amount_denied: 16000, share: 0.53, owner_label: "Doctors", fixability: "high", fixability_label: "Mostly preventable", action_label: "Complete it" }],
  hotspots: [{ ...opp(), top_reason: "documentation", top_reason_label: "Missing documentation", top_reason_share: 0.6 }], by_reason: [opp()], hidden_segments: 4,
  backtest: { assessed_lines: 1200, denied_lines: 180, caught_lines: 90, caught_share: 0.5, amount_denied: 30000, caught_amount: 20000, caught_amount_share: 0.67, false_alarm_share: 0.1 },
};

const theCase = (over = {}) => ({
  case_id: "555|SE-1-2", request_id: "555", payer: "BUPA", payer_label: "BUPA", reason_group: "documentation", reason_group_label: "Missing documentation",
  reason_code: "SE-1-2", reason_text: "SE-1-2 missing report", payer_remark: "", lines: 2, amount_denied: 800, amount: 900, outcome_label: "Rejected",
  services: ["CBC", "CRP", "TSH"], service_date: "2026-01-10", decision_date: "2026-01-12", age_days: 40, owner_label: "Doctors",
  fixability: "high", fixability_label: "Mostly preventable", action_label: "Complete the documentation",
  checklist: [{ key: "clinical_notes", label: "Clinical notes of the visit" }, { key: "doctor_signature", label: "Doctor's signature and stamp" }],
  late_approval: { late_approved: 30, denied: 70, share: 0.3 }, tracked_history: null, status: "open", recovered_amount: null, note: null, updated_at: null, ...over,
});

afterEach(() => { vi.unstubAllGlobals(); window.localStorage.clear(); });

const mount = (ui: React.ReactElement, role = "operator") =>
  render(<MemoryRouter><AuthContext.Provider value={auth(role)}><LanguageProvider>{ui}</LanguageProvider></AuthContext.Provider></MemoryRouter>);

describe("IntelligencePage", () => {
  it("every chart narrows the view: a reason, a month, a group; chips undo it and the lines follow", async () => {
    const calls: string[] = [];
    const where = { department: { rows: [{ dim: "department", value: "ORTHO", label: "ORTHO", lines: 300, denied_lines: 90, rate: 0.3,
      amount_denied: 9000, share: 0.3, top_reason: "documentation", top_reason_label: "Missing documentation", top_reason_share: 0.8 }], hidden: 2 } };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      calls.push(String(url));
      if (String(url).startsWith("/v1/outcomes/lines")) return json({ total: 1, page: 1, page_size: 25, lines: [{ row: 2, request_id: "555", service_date: "2026-01-10",
        payer_label: "BUPA", department_label: "ORTHO", service_label: "MRI KNEE", service_code: "X1", amount: 900, amount_denied: 800,
        outcome_label: "Rejected", reason_group: "documentation", reason_group_label: "Missing documentation", reason_text: null,
        chi_codes: "SE-1-2", stale_denial: false, auditor_light: "red" }] });
      return json({ ...INTEL, breakdowns: where });
    }));
    mount(<IntelligencePage />);
    await screen.findByTestId("intel-verdict");
    expect(await within(screen.getByTestId("intel-lines")).findByText("MRI KNEE")).toBeInTheDocument();
    const last = (prefix: string) => [...calls].reverse().find((u) => u.startsWith(prefix)) ?? "";
    await userEvent.click(within(screen.getByTestId("intel-reasons")).getByRole("button", { name: /Missing documentation/ }));
    await waitFor(() => expect(last("/v1/outcomes/intelligence")).toContain("reason=documentation"));
    expect(last("/v1/outcomes/lines")).toContain("reason=documentation");
    await userEvent.click(within(screen.getByTestId("intel-trend")).getByRole("button", { name: /2026-02/ }));
    await waitFor(() => expect(last("/v1/outcomes/intelligence")).toMatch(/from_month=2026-02.*to_month=2026-02/));
    await userEvent.click(screen.getByRole("tab", { name: "Department" }));
    await userEvent.click(within(screen.getByTestId("intel-where")).getByRole("button", { name: /ORTHO/ }));
    await waitFor(() => expect(last("/v1/outcomes/intelligence")).toContain("department=ORTHO"));
    expect(screen.getByText(/2 smaller groups are not shown/)).toBeInTheDocument();
    await userEvent.click(within(screen.getByTestId("intel-chips")).getByRole("button", { name: /Remove the filter Reason/ }));
    await waitFor(() => expect(last("/v1/outcomes/intelligence")).not.toContain("reason="));
    await userEvent.click(screen.getByRole("button", { name: "Clear all filters" }));
    await waitFor(() => expect(last("/v1/outcomes/intelligence")).not.toContain("department="));
  });

  it("an opportunity opens its own lines", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => { calls.push(String(url)); return json(INTEL); }));
    mount(<IntelligencePage />);
    await screen.findByTestId("intel-verdict");
    await userEvent.click(within(screen.getAllByTestId("opp")[0]).getByRole("button", { name: "Show these lines" }));
    await waitFor(() => {
      const lines = [...calls].reverse().find((u) => u.startsWith("/v1/outcomes/lines")) ?? "";
      expect(lines).toContain("payer=BUPA");
      expect(lines).toContain("reason=documentation");
    });
  });

  it("shows the executive blocks with their numbers", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(INTEL)));
    mount(<IntelligencePage />);
    expect(await screen.findByTestId("intel-verdict")).toHaveTextContent("30,000 SAR were denied (15% of lines)");
    expect(screen.getByTestId("kpi-rate")).toHaveTextContent("13% to 17%");
    expect(screen.getByTestId("kpi-preventable")).toHaveTextContent("70% of the denied amount");
    expect(screen.getByTestId("kpi-caught")).toHaveTextContent("67%");
    const opps = screen.getAllByTestId("opp");
    expect(opps).toHaveLength(1);
    expect(opps[0]).toHaveTextContent("30% denied against 15% on average (120 of 400 lines)");
    expect(within(opps[0]).getByText("Could be kept").parentElement).toHaveTextContent("6,000");
    expect(screen.getByTestId("opps-hidden")).toHaveTextContent("4 smaller or less certain groups");
    expect(screen.getByTestId("intel-backtest")).toHaveTextContent("90 of the 180 denied lines");
    expect(screen.getByTestId("intel-scope")).toHaveTextContent("3 lines without a clear outcome");
  });

  it("in a synthetic tenant shows the model's real hold-out with its source instead of a back-test on drawn answers", async () => {
    const measured = { lines: 319483, precision: 0.736, recall: 0.46, alert_share: 0.159 };
    vi.stubGlobal("fetch", vi.fn(async () => json({ ...INTEL, backtest: null, measured })));
    mount(<IntelligencePage />);
    const card = await screen.findByTestId("intel-measured");
    expect(card).toHaveTextContent("319,483 lines");
    expect(card).toHaveTextContent("74% of its alerts were real denials");
    expect(card).toHaveTextContent("caught 46% of the denials");
    expect(card).toHaveTextContent("synthetic");
    expect(screen.queryByTestId("intel-backtest")).toBeNull();
    expect(screen.queryByTestId("kpi-caught")).toBeNull();
  });

  it("sends the filters to the API and the language with them", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => json(INTEL));
    vi.stubGlobal("fetch", fetchMock);
    mount(<IntelligencePage />);
    await screen.findByTestId("intel-verdict");
    await userEvent.selectOptions(screen.getByLabelText("Payer"), "BUPA");
    await userEvent.selectOptions(screen.getByLabelText("From month"), "2026-02");
    await waitFor(() => {
      const last = String(fetchMock.mock.calls[fetchMock.mock.calls.length - 1][0]);
      expect(last).toContain("payer=BUPA");
      expect(last).toContain("from_month=2026-02");
      expect(last).toContain("lang=en");
    });
  });

  it("says plainly when no group is a clear finding", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ ...INTEL, by_reason: [], hotspots: [], hidden_segments: 0 })));
    mount(<IntelligencePage />);
    expect(await screen.findByTestId("opps-none")).toHaveTextContent("at least 30 lines");
  });

  it("offers the upload when nothing is loaded yet", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (String(url).includes("/v1/batches") ? json({ batches: [] }) : json({ empty: true }))));
    mount(<IntelligencePage />);
    expect(await screen.findByTestId("intel-empty")).toBeInTheDocument();
    expect(screen.getByTestId("answers-upload")).toBeInTheDocument();
  });

  it("uploads an answers file with kind=adjudicated and reloads when it is done", async () => {
    let loaded = false;
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url);
      if (u.includes("/v1/batches?") && init?.method === "POST") return json({ batch_id: "a1", status: "queued", kind: "adjudicated" }, 202);
      if (u.includes("/v1/batches/a1")) { loaded = true; return json({ batch_id: "a1", status: "done", rows_total: 5, rows_done: 5, error: null, filename: "answers.csv" }); }
      if (u.includes("/v1/batches?")) return json({ batches: [] });
      return json(loaded ? INTEL : { empty: true });
    });
    vi.stubGlobal("fetch", fetchMock);
    mount(<IntelligencePage />);
    await screen.findByTestId("intel-empty");
    await userEvent.upload(screen.getByTestId("file-input"), new File(["a,b"], "answers.csv", { type: "text/csv" }));
    expect(await screen.findByTestId("intel-verdict")).toBeInTheDocument();
    const post = fetchMock.mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === "POST")!;
    expect(String(post[0])).toContain("kind=adjudicated");
  });

  it("shows the server's refusal of a file without answers, in Arabic when the interface is Arabic", async () => {
    window.localStorage.setItem("rcm.lang", "ar");
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url);
      if (u.includes("/v1/batches?") && init?.method === "POST") return json({ batch_id: "a1", status: "queued" }, 202);
      if (u.includes("/v1/batches/a1")) return json({ batch_id: "a1", status: "failed", rows_total: 0, rows_done: 0, filename: "x.csv", error: "This file has no payer answers (status of each line). Upload it in the Auditor, or export it again with the status columns." });
      if (u.includes("/v1/batches?")) return json({ batches: [] });
      return json({ empty: true });
    }));
    mount(<IntelligencePage />);
    await screen.findByTestId("intel-empty");
    await userEvent.upload(screen.getByTestId("file-input"), new File(["a"], "x.csv"));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("لا يحتوي على ردود شركات التأمين");
    expect(alert.textContent).not.toMatch(/[A-Za-z]/);
  });

  it("has no English words on screen in Arabic apart from names, codes and numbers", async () => {
    window.localStorage.setItem("rcm.lang", "ar");
    const arabic = { ...INTEL, scope: { ...INTEL.scope, payers: [{ value: "BUPA", label: "بوبا" }] },
      by_reason: [opp({ label: "بوبا", reason_group_label: "نقص في التوثيق", owner_label: "الأطباء", fixability_label: "يمكن تفاديه غالباً", action_label: "أكمل التوثيق" })],
      hotspots: [], reasons: [{ ...INTEL.reasons[0], reason_group_label: "نقص في التوثيق", owner_label: "الأطباء", fixability_label: "يمكن تفاديه غالباً", action_label: "أكمل التوثيق" }] };
    vi.stubGlobal("fetch", vi.fn(async () => json(arabic)));
    const { container } = mount(<IntelligencePage />);
    await screen.findByTestId("intel-verdict");
    const text = (container.textContent ?? "").replace(/\s+/g, " ");
    expect(text).toContain("تم رفض");
    expect(text.replace(/\d{4}-\d{2}/g, "")).not.toMatch(/[A-Za-z]/);
  });
});

function recoveryFetch(cases: unknown[], extra: (url: string, init?: RequestInit) => Response | null = () => null) {
  return vi.fn(async (url: string, init?: RequestInit) => {
    const u = String(url);
    const custom = extra(u, init);
    if (custom) return custom;
    if (u.includes("/recovery/summary")) {
      return json({ empty: false, cases: 3, counts: { open: 3, in_progress: 0, appealed: 0, recovered: 0, lost: 0, closed: 0 }, amount_total: 2000, amount_working: 2000, recovered_amount: 0, recovery_rate: null, oldest_days: 40 });
    }
    if (u.includes("/recovery/cases")) {
      return json({ empty: false, total: cases.length, page: 1, page_size: 25, payers: [{ value: "BUPA", label: "BUPA" }], reason_groups: [{ value: "documentation", label: "Missing documentation" }], cases });
    }
    return json({ batches: [] });
  });
}

describe("RecoveryPage", () => {
  it("lists the cases with amount, age and status and the summary", async () => {
    vi.stubGlobal("fetch", recoveryFetch([theCase(), theCase({ case_id: "9|MN-1-1", request_id: "9", services: ["X"], amount_denied: 100, age_days: null })]));
    mount(<RecoveryPage />);
    const rows = await screen.findAllByTestId("rec-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("555");
    expect(rows[0]).toHaveTextContent("800");
    expect(rows[0]).toHaveTextContent("+1");
    expect(rows[1]).toHaveTextContent("-");
    expect(await screen.findByTestId("rec-kpis")).toHaveTextContent("40");
    expect(screen.getByTestId("rec-count")).toHaveTextContent("2 case(s)");
  });

  it("opens a case, shows the evidence and the checklist, and saves a status with the recovered amount", async () => {
    const fetchMock = recoveryFetch([theCase()], (u, init) => (u.includes("/recovery/status") && init?.method === "PUT" ? json({ case_id: "555|SE-1-2", status: "recovered", recovered_amount: 500, note: null }) : null));
    vi.stubGlobal("fetch", fetchMock);
    mount(<RecoveryPage />);
    await userEvent.click(await screen.findByRole("button", { name: /Open case 555/ }));
    const drawer = await screen.findByTestId("case-drawer");
    expect(within(drawer).getByTestId("case-reason")).toHaveTextContent("SE-1-2 missing report");
    expect(within(drawer).getByTestId("case-evidence")).toHaveTextContent("30%");
    expect(within(drawer).getAllByRole("checkbox")).toHaveLength(2);
    await userEvent.selectOptions(within(drawer).getByLabelText("Status"), "recovered");
    await userEvent.type(within(drawer).getByLabelText("Amount recovered (SAR)"), "500");
    await userEvent.click(within(drawer).getByTestId("save-status"));
    await waitFor(() => {
      const put = fetchMock.mock.calls.find(([, i]) => (i as RequestInit | undefined)?.method === "PUT")!;
      expect(JSON.parse((put[1] as RequestInit).body as string)).toEqual({ case_id: "555|SE-1-2", status: "recovered", recovered_amount: 500, note: null });
    });
    expect(await within(drawer).findByRole("status")).toHaveTextContent("Saved");
  });

  it("does not let a negative recovered amount be saved", async () => {
    vi.stubGlobal("fetch", recoveryFetch([theCase()]));
    mount(<RecoveryPage />);
    await userEvent.click(await screen.findByRole("button", { name: /Open case/ }));
    const drawer = await screen.findByTestId("case-drawer");
    await userEvent.selectOptions(within(drawer).getByLabelText("Status"), "recovered");
    await userEvent.type(within(drawer).getByLabelText("Amount recovered (SAR)"), "-5");
    expect(within(drawer).getByTestId("save-status")).toBeDisabled();
  });

  it("drafts the letter, says where it came from, and lets the person edit it", async () => {
    const letter = { source: "template", subject: "Request for reconsideration - claim 555", body: "Dear BUPA", model: null, fallback_reason: "llm_disabled", enclosures: [] };
    const fetchMock = recoveryFetch([theCase()], (u, init) => (u.includes("/recovery/letter") && init?.method === "POST" ? json(letter) : null));
    vi.stubGlobal("fetch", fetchMock);
    mount(<RecoveryPage />);
    await userEvent.click(await screen.findByRole("button", { name: /Open case/ }));
    await userEvent.click(await screen.findByTestId("draft-letter"));
    const box = await screen.findByRole("textbox", { name: "Appeal letter" });
    expect(box).toHaveValue("Request for reconsideration - claim 555\n\nDear BUPA");
    expect(screen.getByTestId("letter-source")).toHaveTextContent("Standard wording");
    await userEvent.type(box, " ok");
    expect(box).toHaveValue("Request for reconsideration - claim 555\n\nDear BUPA ok");
    const post = fetchMock.mock.calls.find(([, i]) => (i as RequestInit | undefined)?.method === "POST")!;
    expect(JSON.parse((post[1] as RequestInit).body as string)).toEqual({ case_id: "555|SE-1-2", lang: "en" });
  });

  it("a viewer can look but not change or draft", async () => {
    vi.stubGlobal("fetch", recoveryFetch([theCase()]));
    mount(<RecoveryPage />, "viewer");
    await userEvent.click(await screen.findByRole("button", { name: /Open case/ }));
    const drawer = await screen.findByTestId("case-drawer");
    expect(within(drawer).getByTestId("save-status")).toBeDisabled();
    expect(within(drawer).getByTestId("draft-letter")).toBeDisabled();
    expect(within(drawer).getByText(/can look but not change/)).toBeInTheDocument();
  });

  it("filters by status, payer and search through the API", async () => {
    const fetchMock = recoveryFetch([theCase()]);
    vi.stubGlobal("fetch", fetchMock);
    mount(<RecoveryPage />);
    await screen.findAllByTestId("rec-row");
    await userEvent.selectOptions(screen.getByLabelText("Status"), "recovered");
    await userEvent.selectOptions(screen.getByLabelText("Payer"), "BUPA");
    await userEvent.type(screen.getByLabelText("Search"), "555");
    await waitFor(() => {
      const calls = fetchMock.mock.calls.filter(([u]) => String(u).includes("/recovery/cases"));
      const last = String(calls[calls.length - 1][0]);
      expect(last).toContain("status=recovered");
      expect(last).toContain("payer=BUPA");
      expect(last).toContain("q=555");
    });
  });

  it("Arabic case drawer has no English words besides ids and codes", async () => {
    window.localStorage.setItem("rcm.lang", "ar");
    const ar = theCase({ payer_label: "بوبا", reason_group_label: "نقص في التوثيق", reason_text: "تقرير ناقص", outcome_label: "مرفوض", services: ["تحليل دم"], owner_label: "الأطباء",
      fixability_label: "يمكن تفاديه غالباً", action_label: "أكمل التوثيق", checklist: [{ key: "clinical_notes", label: "الملاحظات الطبية للزيارة" }] });
    vi.stubGlobal("fetch", recoveryFetch([ar]));
    mount(<RecoveryPage />);
    await userEvent.click(await screen.findByRole("button", { name: /فتح الحالة/ }));
    const drawer = await screen.findByTestId("case-drawer");
    const text = (drawer.textContent ?? "").replace(/\s+/g, " ").replace(/SE-1-2/g, "").replace(/\d{4}-\d{2}-\d{2}/g, "");
    expect(text).not.toMatch(/[A-Za-z]/);
    const page = screen.getByTestId("rec-table").textContent!.replace(/SE-1-2/g, "");
    expect(page).not.toMatch(/[A-Za-z]/);
  });

  it("offers the upload when there is nothing to work yet", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (String(url).includes("/v1/batches") ? json({ batches: [] }) : json({ empty: true, total: 0, cases: [] }))));
    mount(<RecoveryPage />);
    expect(await screen.findByTestId("rec-empty")).toBeInTheDocument();
  });
});
