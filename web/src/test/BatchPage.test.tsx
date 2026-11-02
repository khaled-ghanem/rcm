import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { BatchPage } from "../app/pages/BatchPage";
import { AUTH, json, linesPage, makeLine, makeSummary, mockApi, type MockOpts } from "./mockBatch";

function Where() {
  return <span data-testid="loc">{useLocation().pathname}</span>;
}

const show = () =>
  render(
    <AuthContext.Provider value={AUTH}>
      <LanguageProvider>
        <MemoryRouter initialEntries={["/batches/b1"]}>
          <Routes>
            <Route path="/batches/:id" element={<BatchPage pollMs={10} />} />
            <Route path="/prior-auth" element={<Where />} />
          </Routes>
        </MemoryRouter>
      </LanguageProvider>
    </AuthContext.Provider>,
  );

const lineCalls = (calls: string[]) => calls.filter((c) => c.includes("/lines?")).map((c) => new URL(c.split(" ")[1], "http://x").searchParams);

const last = <T,>(a: T[]) => a[a.length - 1];

beforeEach(() => { window.localStorage.clear(); window.localStorage.setItem("rcm.lang", "en"); });
afterEach(() => vi.unstubAllGlobals());

describe("BatchPage", () => {
  it("renders the KPI numbers from the summary and the header", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    expect(await screen.findByRole("heading", { level: 2, name: "claims_march.xlsx" })).toBeInTheDocument();
    expect(screen.getByTestId("kpi-lines")).toHaveTextContent("1,200");
    expect(screen.getByTestId("kpi-action")).toHaveTextContent("300");
    expect(screen.getByTestId("kpi-action")).toHaveTextContent("25%");
    expect(screen.getByTestId("kpi-risk")).toHaveTextContent("450,000");
    expect(screen.getByTestId("kpi-cut")).toHaveTextContent("120,500");
    expect(screen.getByTestId("kpi-na")).toHaveTextContent("50");
    expect(screen.getByTestId("kpi-borderline")).toHaveTextContent("35");
    expect(screen.queryByTestId("kpi-actual")).toBeNull();
    expect(screen.getByRole("button", { name: "Download Excel" })).toBeInTheDocument();
    expect(screen.getByTestId("batch-period")).toHaveTextContent("Mar 1, 2026");
  });

  it("opens with a one-sentence verdict, three headline figures and a start-here list", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    const verdict = await screen.findByTestId("verdict");
    expect(verdict).toHaveTextContent("300 lines need a look before you send");
    expect(verdict).toHaveTextContent("450,000 SAR");
    expect(screen.getByTestId("kpi-ready")).toHaveTextContent("%");
    const payers = within(screen.getByTestId("fix-payers"));
    const rows = payers.getAllByRole("button");
    expect(rows[0]).toHaveTextContent("Bupa");
    expect(rows[1]).toHaveTextContent("Tawuniya");
    expect(screen.getByTestId("fix-reasons")).toBeInTheDocument();
  });

  it("says the file is ready when nothing is flagged, and has no start-here list", async () => {
    const base = makeSummary();
    const clear = makeSummary({
      totals: { ...base.totals, flagged: 0, red: 0, yellow: 0, green: 1150 },
      amounts: { ...base.amounts, flagged: 0 },
      by_payer: [], reasons: [], rules: [],
    });
    vi.stubGlobal("fetch", mockApi({ summary: clear }).fn);
    show();
    expect(await screen.findByTestId("verdict")).toHaveTextContent("Nothing needs action");
    expect(screen.queryByTestId("fix-first")).toBeNull();
  });

  it("keeps the detail sections closed, except data quality when something needs checking", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    await screen.findByTestId("verdict");
    expect(screen.getByTestId("details-where")).not.toHaveAttribute("open");
    expect(screen.getByTestId("details-why")).not.toHaveAttribute("open");
    expect(screen.getByTestId("details-numbers")).not.toHaveAttribute("open");
    expect(screen.getByTestId("details-quality")).toHaveAttribute("open");
    expect(within(screen.getByTestId("details-quality")).getByText(/to check/)).toBeInTheDocument();
  });

  it("closes the quality section when every check is fine", async () => {
    const base = makeSummary();
    const q = { ...base.quality, no_clinical_share: 0.1, unmapped_lines: 0, unmapped_names: 0, repeat_key_coverage: 0.95 };
    vi.stubGlobal("fetch", mockApi({ summary: makeSummary({ quality: q, unmapped: [] }) }).fn);
    show();
    await screen.findByTestId("verdict");
    expect(screen.getByTestId("details-quality")).not.toHaveAttribute("open");
  });

  it("shows a verdict and the riyal sign in Arabic", async () => {
    window.localStorage.setItem("rcm.lang", "ar");
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    const verdict = await screen.findByTestId("verdict");
    expect(verdict).toHaveTextContent("ر.س");
    expect(verdict).toHaveTextContent("قبل الإرسال");
  });

  it("shows four separate figures: total value, amount at risk, lines to review, and lines that passed checks", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    await screen.findByTestId("verdict");
    expect(screen.getByTestId("kpi-total")).toHaveTextContent("2,000,000");
    expect(screen.getByTestId("kpi-risk")).toHaveTextContent("450,000");
    expect(screen.getByTestId("kpi-action")).toHaveTextContent("300");
    const ready = screen.getByTestId("kpi-ready");
    expect(ready).toHaveTextContent("71%"); // 850 of 1,200 lines
    expect(ready).toHaveTextContent("850 lines passed the checks");
    expect(ready).toHaveTextContent("not an insurer approval");
    // flagged (300) = likely cut (90) + needs review (210), and never mixed with the 850 that passed
    expect(screen.getByTestId("kpi-action")).toHaveTextContent("90 likely cut, 210 to review");
  });

  it("the priority button opens the likely-cut lines, and the export note says the Excel has every line", async () => {
    const m = mockApi();
    vi.stubGlobal("fetch", m.fn);
    show();
    await screen.findByTestId("verdict");
    expect(screen.getByText(/all 1,200 lines, not only the filtered ones/)).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("review-priority"));
    await waitFor(() => expect(last(lineCalls(m.calls)).get("light")).toBe("red"));
    expect(screen.getByTestId("review-priority")).toHaveTextContent("Review likely-cut lines (90)");
  });

  it("offers the yellow lines when nothing is likely cut, and no priority button when nothing is flagged", async () => {
    const base = makeSummary();
    vi.stubGlobal("fetch", mockApi({ summary: makeSummary({ totals: { ...base.totals, red: 0, yellow: 300 } }) }).fn);
    show();
    expect(await screen.findByTestId("review-priority")).toHaveTextContent("Review lines that need review (300)");
  });

  it("has no priority button when nothing is flagged", async () => {
    const base = makeSummary();
    vi.stubGlobal("fetch", mockApi({ summary: makeSummary({ totals: { ...base.totals, red: 0, yellow: 0, flagged: 0, green: 1150 }, amounts: { ...base.amounts, flagged: 0 } }) }).fn);
    show();
    await screen.findByTestId("verdict");
    expect(screen.queryByTestId("review-priority")).toBeNull();
  });

  it("labels the green status as passing checks, not as an insurer approval", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    await screen.findAllByTestId("line-row");
    expect(screen.queryByText("Likely approved")).toBeNull();
    expect(screen.getAllByText("Passed checks").length).toBeGreaterThan(0);
  });

  it("never shows an insurer decision column: this is a pre-submission tool", async () => {
    vi.stubGlobal("fetch", mockApi({
      summary: makeSummary({ actual: { rejected: 1, partial: 0, approved: 1, caught_rejected: 1, caught_share: 1 } }),
      lines: () => linesPage([makeLine(1, { actual_status: "rejected" }), makeLine(2, { actual_status: "approved", light: "green" })]),
    }).fn);
    show();
    const table = await screen.findByTestId("lines-table");
    expect(within(table).queryByRole("columnheader", { name: "Insurer decision" })).toBeNull();
    expect(within(table).queryByText("Rejected")).toBeNull();
  });

  it("keeps the first action out of the table; it lives in the claim drawer", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    const table = await screen.findByTestId("lines-table");
    expect(within(table).queryByRole("columnheader", { name: "First action" })).toBeNull();
    expect(within(table).queryByText("Attach the previous report")).toBeNull();
  });

  async function openFirstLine(opts: MockOpts = {}) {
    const api = mockApi(opts);
    vi.stubGlobal("fetch", api.fn);
    show();
    await screen.findAllByTestId("line-row");
    await userEvent.click(screen.getByRole("button", { name: "Open details for row 1" }));
    return { api, drawer: await screen.findByRole("dialog") };
  }

  it("shows what this payer did with the service here before, when the organization's answers say so", async () => {
    const memory = { lines: 350, denied_lines: 119, rate: 0.34, rate_low: 0.29, rate_high: 0.39, from_month: "2025-01", to_month: "2025-12",
      codes: [{ code: "MN-1-1", share: 0.6 }, { code: "SE-1-6", share: 0.2 }] };
    const { drawer } = await openFirstLine({ lines: () => linesPage([makeLine(1, { payer_memory: memory }), makeLine(2)]) });
    const section = within(drawer).getByTestId("drawer-memory");
    expect(section).toHaveTextContent("What this payer did here before");
    expect(section).toHaveTextContent("Bupa denied 34% of the 350 lines of this service it answered for you (2025-01 to 2025-12).");
    expect(section).toHaveTextContent("Mostly: MN-1-1 (60%), SE-1-6 (20%).");
  });

  it("has no payer-memory section before any answers are uploaded", async () => {
    const { drawer } = await openFirstLine();
    expect(within(drawer).queryByTestId("drawer-memory")).toBeNull();
  });

  it("separates what can be changed from the background in the drawer", async () => {
    const { drawer } = await openFirstLine();
    const changeable = within(drawer).getByTestId("why-changeable").nextElementSibling as HTMLElement;
    expect(changeable).toHaveTextContent("Diagnosis (missing)");
    expect(changeable).not.toHaveTextContent("Quantity"); // a factor that lowers the risk is not a thing to fix
    expect(within(drawer).getByTestId("why-context").nextElementSibling).toHaveTextContent("Payer Bupa");
  });

  it("shows the model-worded advice above the standard steps, labelled as AI and checked", async () => {
    const { api, drawer } = await openFirstLine({
      advice: { source: "llm", headline: "Add the diagnosis first.", steps: ["Add a supporting diagnosis."], why: ["Diagnosis is missing."],
                model: "m", cached: false, fallback_reason: null },
    });
    const box = await within(drawer).findByTestId("advice-llm");
    expect(box).toHaveTextContent("Add the diagnosis first.");
    expect(box).toHaveTextContent("Add a supporting diagnosis.");
    expect(box).toHaveTextContent("checked before it was shown");
    expect(within(drawer).getByText("Standard steps")).toBeInTheDocument();
    expect(within(drawer).getAllByText("Attach the previous report").length).toBe(1); // the standard wording is still there
    expect(api.calls.some((c) => /\/lines\/1\/advice\?lang=en$/.test(c))).toBe(true);
  });

  it("shows only the standard steps when the model is off, fails, or the line is green", async () => {
    const { drawer } = await openFirstLine();
    await waitFor(() => expect(within(drawer).queryByTestId("advice-loading")).toBeNull());
    expect(within(drawer).queryByTestId("advice-llm")).toBeNull();
    expect(within(drawer).getByText("Attach the previous report")).toBeInTheDocument();
  });

  it("keeps the standard steps when the advice request fails", async () => {
    const { drawer } = await openFirstLine({ advice: () => json(500, { error: { code: "internal_error", message: "x" } }) });
    await waitFor(() => expect(within(drawer).queryByTestId("advice-loading")).toBeNull());
    expect(within(drawer).queryByTestId("advice-llm")).toBeNull();
    expect(within(drawer).getByText("Attach the previous report")).toBeInTheDocument();
  });

  it("does not ask for advice on a green line", async () => {
    const api = mockApi({ lines: () => linesPage([makeLine(1, { light: "green", p_cut: 0.05, factors: [] })]) });
    vi.stubGlobal("fetch", api.fn);
    show();
    await screen.findAllByTestId("line-row");
    await userEvent.click(screen.getByRole("button", { name: "Open details for row 1" }));
    await screen.findByRole("dialog");
    expect(api.calls.some((c) => c.includes("/advice"))).toBe(false);
  });

  it("tells the person when the file already holds the insurer's answers", async () => {
    vi.stubGlobal("fetch", mockApi({ summary: makeSummary({ file: { kind: "adjudicated", response_columns: ["LastStatus"], status_share: 1 } }) }).fn);
    show();
    expect(await screen.findByTestId("file-kind-note")).toHaveTextContent("already has the insurer's answers");
  });

  it("names the clinical columns that are missing or mostly empty, and says age is not needed", async () => {
    const file = {
      kind: "submission" as const, response_columns: [], status_share: 0,
      clinical_columns: { ICDCODE: { present: false, filled_share: 0 }, ChiefComplains: { present: true, filled_share: 0.1 }, Age: { present: false, filled_share: 0 } },
    };
    vi.stubGlobal("fetch", mockApi({ summary: makeSummary({ file }) }).fn);
    show();
    const card = await screen.findByTestId("quality-noClinical");
    expect(card).toHaveTextContent("The column ICDCODE is not in this file.");
    expect(card).toHaveTextContent("ChiefComplains has a value on only");
    expect(card).toHaveTextContent("Age is not needed");
    expect(card).not.toHaveTextContent("column Age");
  });

  it("shows no file note for a normal submission file", async () => {
    vi.stubGlobal("fetch", mockApi({ summary: makeSummary({ file: { kind: "submission", response_columns: [], status_share: 0 } }) }).fn);
    show();
    await screen.findByTestId("verdict");
    expect(screen.queryByTestId("file-kind-note")).toBeNull();
  });

  describe("Arabic interface", () => {
    const arabicSummary = () => makeSummary({
      labels: { Bupa: "بوبا العربية", Tawuniya: "التعاونية", Radiology: "الأشعة", "MRI Brain": "رنين الدماغ" },
      rules: [{ id: "R-12", title: "Repeated imaging", title_ar: "تكرار الأشعة", family: "MN", lines: 44 }],
    });
    const arabicLine = (row: number) => makeLine(row, {
      payer_label: "بوبا العربية", department_label: "الأشعة", service_label: "رنين مغناطيسي للدماغ", category_label: "الفحوصات",
    });

    it("shows names, filter options and rule titles in Arabic while the filter keeps sending the English key", async () => {
      window.localStorage.setItem("rcm.lang", "ar");
      const api = mockApi({ summary: arabicSummary(), lines: () => linesPage([arabicLine(1)]) });
      vi.stubGlobal("fetch", api.fn);
      show();
      const table = await screen.findByTestId("lines-table");
      expect(within(table).getByText("رنين مغناطيسي للدماغ")).toBeInTheDocument();
      expect(within(table).getByText("بوبا العربية")).toBeInTheDocument();
      expect(within(table).queryByText("MRI Brain")).toBeNull();
      const payer = screen.getByLabelText("جهة الدفع");
      expect(within(payer).getByRole("option", { name: "بوبا العربية" })).toHaveValue("Bupa");
      await userEvent.selectOptions(payer, "Bupa");
      await waitFor(() => expect(last(lineCalls(api.calls)).get("payer")).toBe("Bupa"));
      expect(screen.getByTestId("filter-chip")).toHaveTextContent("بوبا العربية");
    });

    it("falls back to the English name when a name has no Arabic form", async () => {
      window.localStorage.setItem("rcm.lang", "ar");
      vi.stubGlobal("fetch", mockApi({ summary: makeSummary({ labels: {} }), lines: () => linesPage([makeLine(1, { payer_label: null })]) }).fn);
      show();
      const table = await screen.findByTestId("lines-table");
      expect(within(table).getByText("Bupa")).toBeInTheDocument();
    });

    it("opens the drawer with Arabic names", async () => {
      window.localStorage.setItem("rcm.lang", "ar");
      vi.stubGlobal("fetch", mockApi({ summary: arabicSummary(), lines: () => linesPage([arabicLine(1)]) }).fn);
      show();
      await screen.findAllByTestId("line-row");
      await userEvent.click(screen.getAllByRole("button", { name: /^فتح/ })[0]);
      const facts = within(await screen.findByRole("dialog")).getByTestId("drawer-facts");
      expect(facts).toHaveTextContent("رنين مغناطيسي للدماغ");
      expect(facts).toHaveTextContent("الفحوصات");
      expect(facts).not.toHaveTextContent("Imaging");
    });

    it("asks for the advice in Arabic and refetches when the language changes", async () => {
      window.localStorage.setItem("rcm.lang", "ar");
      const api = mockApi({ summary: arabicSummary(), lines: () => linesPage([arabicLine(1)]) });
      vi.stubGlobal("fetch", api.fn);
      show();
      await screen.findAllByTestId("line-row");
      await userEvent.click(screen.getAllByRole("button", { name: /^فتح/ })[0]);
      await screen.findByRole("dialog");
      await waitFor(() => expect(api.calls.some((c) => /\/lines\/1\/advice\?lang=ar$/.test(c))).toBe(true));
    });
  });

  it("opens a line from its Details button and splits the drawer into labelled sections", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    await screen.findAllByTestId("line-row");
    await userEvent.click(screen.getByRole("button", { name: "Open details for row 1" }));
    const drawer = await screen.findByRole("dialog");
    for (const name of ["Claim information", "Risk assessment", "Why it needs attention", "Recommended next step", "Review outcome"]) {
      expect(within(drawer).getByRole("heading", { name: new RegExp(`^${name}`) })).toBeInTheDocument();
    }
    expect(within(drawer).getByText(/not a promise of what this payer will decide/)).toBeInTheDocument();
    // there is no decision-recording endpoint yet: the drawer says so instead of offering a fake button
    expect(within(drawer).getByTestId("outcome-unavailable")).toHaveTextContent("not available yet");
    expect(within(drawer).queryByRole("button", { name: /accept|reject/i })).toBeNull();
  });

  it("shows how many of each payer's own lines are flagged, not only the amount", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    await screen.findByTestId("fix-first");
    expect(within(screen.getByTestId("fix-payers")).getAllByRole("button")[0]).toHaveTextContent("10 of 40 lines flagged");
  });

  it("shows the actual-status card and comparison panel when the file has outcomes", async () => {
    const actual = { rejected: 40, partial: 10, approved: 100, caught_rejected: 35, caught_share: 0.7 };
    vi.stubGlobal("fetch", mockApi({ summary: makeSummary({ actual }) }).fn);
    show();
    expect(await screen.findByTestId("kpi-actual")).toHaveTextContent("40");
    expect(screen.getByTestId("actual-caught")).toHaveTextContent("Flagged 35 of 50");
  });

  it("warns when a check fires on most lines of the file, and is quiet otherwise", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    const quiet = show();
    expect(await screen.findByTestId("quality-suspect")).toHaveTextContent("-");
    quiet.unmount();
    const quality = { ...makeSummary().quality, suspect_checks: [{ kind: "rule" as const, id: "AD-MISSING-FIELD", lines: 970, share: 0.97 }] };
    vi.stubGlobal("fetch", mockApi({ summary: makeSummary({ quality }) }).fn);
    show();
    const item = await screen.findByTestId("quality-suspect");
    expect(item).toHaveTextContent("AD-MISSING-FIELD");
    expect(item).toHaveTextContent("97%");
    expect(item).toHaveTextContent("Worth checking");
  });

  it("polls until the batch is done before loading results", async () => {
    const { fn, calls } = mockApi({ statuses: ["running", "running", "done"] });
    vi.stubGlobal("fetch", fn);
    show();
    await screen.findByRole("heading", { level: 2, name: "claims_march.xlsx" });
    expect(calls.filter((c) => /\/v1\/batches\/b1$/.test(c)).length).toBeGreaterThanOrEqual(3);
  });

  it("loads the needs-action view by default, sorted by amount", async () => {
    const { fn, calls } = mockApi();
    vi.stubGlobal("fetch", fn);
    show();
    await screen.findAllByTestId("line-row");
    const q = lineCalls(calls)[0];
    expect(q.get("view")).toBe("needs_action");
    expect(q.get("sort")).toBe("amount");
    expect(q.get("order")).toBe("desc");
    expect(q.get("page_size")).toBe("50");
  });

  it("clicking a payer bar filters the table, shows a chip, and the chip removes it", async () => {
    const { fn, calls } = mockApi();
    vi.stubGlobal("fetch", fn);
    show();
    await screen.findAllByTestId("line-row");
    await userEvent.click(within(screen.getByTestId("rank-payer")).getByRole("button", { name: /Bupa/ }));
    await waitFor(() => expect(lineCalls(calls).some((q) => q.get("payer") === "Bupa")).toBe(true));
    const chip = await screen.findByTestId("filter-chip");
    expect(chip).toHaveTextContent("Bupa");
    await userEvent.click(within(chip).getByRole("button", { name: /Remove filter/ }));
    expect(screen.queryByTestId("filter-chip")).toBeNull();
    await waitFor(() => expect(last(lineCalls(calls)).get("payer")).toBeNull());
  });

  it("sends reason family, light and search filters to the API", async () => {
    const { fn, calls } = mockApi();
    vi.stubGlobal("fetch", fn);
    show();
    await screen.findAllByTestId("line-row");
    await userEvent.selectOptions(screen.getByLabelText("Reason family"), "MN");
    await userEvent.selectOptions(screen.getByLabelText("Status"), "red");
    await userEvent.type(screen.getByLabelText("Search lines"), "mri");
    await waitFor(() => {
      const q = last(lineCalls(calls));
      expect(q.get("family")).toBe("MN");
      expect(q.get("light")).toBe("red");
      expect(q.get("q")).toBe("mri");
      expect(q.get("page")).toBe("1");
    });
  });

  it("clicking a reason code applies the code filter", async () => {
    const { fn, calls } = mockApi();
    vi.stubGlobal("fetch", fn);
    show();
    await screen.findAllByTestId("line-row");
    await userEvent.click(within(screen.getByTestId("why-families")).getByRole("button", { name: /MN-1-1/ }));
    await waitFor(() => expect(last(lineCalls(calls)).get("code")).toBe("MN-1-1"));
  });

  it("switches tabs and requests the matching view", async () => {
    const { fn, calls } = mockApi();
    vi.stubGlobal("fetch", fn);
    show();
    await screen.findAllByTestId("line-row");
    await userEvent.click(screen.getByRole("tab", { name: /All lines/ }));
    await waitFor(() => expect(last(lineCalls(calls)).get("view")).toBe("all"));
    expect(screen.getByRole("tab", { name: /All lines/ })).toHaveAttribute("aria-selected", "true");
    await userEvent.click(screen.getByRole("tab", { name: /Not assessed/ }));
    await waitFor(() => expect(last(lineCalls(calls)).get("view")).toBe("not_assessed"));
  });

  it("the Not assessed tab opens name matching for the unresolved names of the file", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    await screen.findAllByTestId("line-row");
    await userEvent.click(screen.getByRole("tab", { name: /Not assessed/ }));
    await userEvent.click(await screen.findByRole("button", { name: /Fix names \(1\)/ }));
    const panel = await screen.findByTestId("mapping-panel");
    expect(within(panel).getByText("Complete blood count")).toBeInTheDocument();
    expect(within(panel).getByText("30")).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole("button", { name: "Upload the file again" }));
    expect(await screen.findByTestId("loc")).toHaveTextContent("/prior-auth");
  });

  it("opens the drawer on row click, closes it with Esc and restores focus to the row", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    const rows = await screen.findAllByTestId("line-row");
    await userEvent.click(rows[0]);
    const drawer = await screen.findByRole("dialog");
    expect(within(drawer).getByText("Likely cut: repeated imaging")).toBeInTheDocument();
    expect(within(drawer).getByText("Attach the previous report")).toBeInTheDocument();
    expect(within(drawer).getByText("Same imaging repeated within 30 days")).toBeInTheDocument();
    expect(within(drawer).getByRole("meter")).toHaveAttribute("aria-valuenow", "82");
    expect(within(drawer).getByTestId("reason-badge")).toHaveTextContent("Medical necessity");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getAllByTestId("line-row")[0]).toHaveFocus();
  });

  it("opens the drawer with Enter on a focused row", async () => {
    vi.stubGlobal("fetch", mockApi().fn);
    show();
    const rows = await screen.findAllByTestId("line-row");
    rows[1].focus();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("shows an empty state, and a retry button when lines fail to load", async () => {
    let fail = true;
    const base = mockApi({ lines: () => linesPage([]) });
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).includes("/lines?") && fail) return json(500, { error: { code: "boom", message: "Server broke" } });
      return base.fn(url, init);
    }));
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent("Server broke");
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/Nothing needs action/)).toBeInTheDocument();
  });

  it("shows a not-found message for a batch of another tenant", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(404, { error: { code: "not_found", message: "no" } })));
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent(/not found/i);
  });

  it("renders in Arabic with RTL and keeps numbers in LTR spans", async () => {
    window.localStorage.setItem("rcm.lang", "ar");
    vi.stubGlobal("fetch", mockApi({ lines: () => linesPage([makeLine(1)], 120) }).fn);
    show();
    expect(await screen.findByText("الأسطر المفحوصة")).toBeInTheDocument();
    expect(document.documentElement.dir).toBe("rtl");
    expect(screen.getByTestId("kpi-lines").querySelector('bdi[dir="ltr"]')).toHaveTextContent("1,200");
    expect(screen.getByRole("tab", { name: /تتطلب إجراءً/ })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "التالي" })).toBeInTheDocument();
  });
});
