import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { TriagePanel } from "../app/components/claims/TriagePanel";
import { BenchPanel } from "../app/components/claims/BenchPanel";
import type { PaperReading, TriageLine, TriagePage } from "../shared/api/claims";

const auth = (role = "operator") => ({
  token: "tok", me: { user: "op", role, tenant_id: "h1" }, status: "ready" as const, error: null, ended: null,
  signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
});
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

const BASE: TriageLine = {
  claim_ref: "T-1", payer: "BUPA", payer_ar: "بوبا", encounter_class: "AMB", service_date: "2025-03-01", item_seq: 1,
  service_code: "RAD1", sbs_code: null, service_name: "MRI LUMBAR SPINE WITHOUT CONTRAST", service_kind: "imaging",
  code: "MN-1-1", meaning_en: "Service is not clinically justified", meaning_ar: "الخدمة غير مبررة طبياً", payer_note: null,
  info_request: null, at_stake: 900, bucket: "document", pathway: "re_adjudication",
  summary_en: "Nothing in the record says why this service was needed.", summary_ar: "لا يذكر الملف سبب الحاجة.",
  fix_en: null, fix_ar: null, action: "clinician_task", route: null, confidence: 0, owner: "documentation",
  deadline: "2999-03-25", waiting: false, payer_due: null, package: null,
  request: {
    doc_type: "opd_note", alternatives: [], named_by_payer: false,
    label_en: "Upload the outpatient progress note of the visit only", label_ar: "ارفع ملاحظة الطبيب في العيادة لتاريخ الزيارة فقط",
    why_en: "MN-1-1: the doctor's note of that visit shows why it was ordered.", why_ar: "تبيّن ملاحظة الطبيب سبب الطلب.",
    look_for: [
      { key: "indication", en: "why this service was needed", ar: "سبب الحاجة إلى هذه الخدمة", required: true },
      { key: "exam", en: "the examination findings", ar: "نتائج الفحص السريري", required: true },
      { key: "red_flags", en: "warning signs", ar: "علامات الخطورة", required: false },
    ],
    groups: [["indication"], ["exam", "vitals"]], extras: ["red_flags"],
  },
  on_file: [{ doc_ref: "DOC-1", doc_type: "clinical_note", title: "Clinic visit note" }],
  resolution: null, claim_lines: 2, claim_at_stake: 1100,
  queue: "physician", small: false, partly_paid: false, encounter_type: "outpatient", state: null,
  chance: 0.65, basis: "prior", expected: 585, score: 585,
};
const READY: TriageLine = {
  ...BASE, claim_ref: "T-3", service_name: "CONSULTATION", code: "AD-1-2", bucket: "ready", pathway: "cancel_reissue",
  summary_en: "The diagnosis sent does not fit the clinician's specialty.", summary_ar: "التشخيص لا يتوافق مع التخصص.",
  fix_en: "Cancel the claim (WI) and send it again.", fix_ar: "ألغِ المطالبة (WI) وأرسلها من جديد.", action: "human_review",
  owner: "coding", request: null, on_file: [], at_stake: 200, claim_lines: 1, claim_at_stake: 200,
  package: { id: 7, status: "draft", round: 1, sent_on: null }, queue: "specialist", chance: 0.8, basis: "agent",
  expected: 160, score: 160, partly_paid: true,
};
const cell = (items: number, at_stake = 0) => ({ items, at_stake, expected: 0 });
const VIEWS0 = { ready: cell(0), document: cell(0), writeoff: cell(0), patient: cell(0), review: cell(0), done: cell(0) };
const PAGE: TriagePage = {
  summary: {
    buckets: { ready: { items: 1, claims: 1, at_stake: 200 }, document: { items: 1, claims: 1, at_stake: 900 },
      close: { items: 3, claims: 2, at_stake: 450 }, review: { items: 0, claims: 0, at_stake: 0 } },
    items: 5, claims: 4, at_stake: 1550, expected: 745, close_owners: { approvals: { items: 3, at_stake: 450 } },
    queues: { specialist: { ...VIEWS0, ready: cell(1, 200), writeoff: cell(3, 450) }, physician: { ...VIEWS0, document: cell(1, 900) } },
    decided: { written_off: { items: 0, at_stake: 0 }, patient_collection: { items: 0, at_stake: 0 } },
  },
  lines: [READY, BASE], total: 2, payers: ["BUPA"], synthetic: false, my_payers: null,
  settings: { small_sar: 150, output: "portal", four_eyes: false },
};
const NOT_ENOUGH: PaperReading = {
  claim_ref: "T-1", item_seq: 1, doc_type: "opd_note", title: "pasted text", sufficient: false, read_by: "rules",
  found: [{ key: "exam", en: "the examination findings", ar: "نتائج الفحص السريري", quote: "O/E tenderness at L4-L5.", section: "p1" }],
  missing: [{ key: "indication", en: "why this service was needed", ar: "سبب الحاجة إلى هذه الخدمة" }],
  justification: null, cdi_query: { en: "Documentation query: claim T-1, item 1. It does not state: why.", ar: "استفسار توثيق: المطالبة T-1." },
  communication: null, communication_notes: [], correction: null, unsupported: [], stored: true, doc_ref: "DOC-T-1-U1",
};
const ENOUGH: PaperReading = {
  ...NOT_ENOUGH, sufficient: true, title: "note.txt", missing: [], cdi_query: null,
  found: [{ key: "indication", en: "why this service was needed", ar: "سبب الحاجة", quote: "MRI LUMBAR SPINE is needed to assess compression.", section: "p1" }],
  justification: { en: "Re-adjudication request: claim T-1, item 1.", ar: "طلب إعادة تقييم: المطالبة T-1، البند 1." },
  communication: { resourceType: "Communication", reasonCode: [{ coding: [{ code: "re-adjudication" }] }] },
  communication_notes: [{ en: "Item 1: the ClaimItemSequence extension is not in the IG package.", ar: "البند 1: امتداد ClaimItemSequence." }],
};

beforeEach(() => window.localStorage.setItem("rcm.lang", "en"));
afterEach(() => { vi.unstubAllGlobals(); window.localStorage.clear(); });

const mount = (role = "operator") =>
  render(<MemoryRouter><AuthContext.Provider value={auth(role)}><LanguageProvider><TriagePanel canEdit={role !== "viewer"} /></LanguageProvider></AuthContext.Provider></MemoryRouter>);

describe("TriagePanel", () => {
  it("sums the money in one sentence, two queues with counts on their tabs, sortable columns, one action per row", async () => {
    const fetchMock = vi.fn(async (url: string) => (url.startsWith("/v1/recovery/triage") ? json(PAGE) : json({}, 404)));
    vi.stubGlobal("fetch", fetchMock);
    mount();
    expect(await screen.findByTestId("tri-tabs")).toBeInTheDocument();
    expect(screen.queryByTestId("tri-kpis")).toBeNull();  // the figures are on the Report tab, not on the work list
    expect(screen.getByTestId("tri-queue-specialist")).toHaveTextContent("Rejections & coding specialist");
    expect(screen.getByTestId("tri-queue-physician")).toHaveTextContent("Claims physician");
    const tabs = screen.getByTestId("tri-tabs");
    expect(within(tabs).getAllByRole("button").map((x) => x.textContent)).toEqual(["Ready now1", "Write-off basket3"]);  // empty views hidden
    expect(screen.getByTestId("tri-tab-ready")).toHaveAttribute("aria-current", "page");
    expect(screen.queryByTestId("tri-intake")).toBeNull();  // with data loaded the intake is behind "New file"
    expect(screen.getByTestId("tri-ribbon")).toHaveTextContent("New file");  // the page's actions (in the page header when there is one)
    await userEvent.click(screen.getByTestId("tri-group-physician"));  // each section of the queue list opens and closes
    expect(screen.getByTestId("tri-nav-physician-ready")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("tri-nav-toggle"));  // and the list hides
    expect(screen.queryByTestId("tri-queue-specialist")).toBeNull();
    await userEvent.click(screen.getByTestId("tri-nav-toggle"));
    expect(screen.queryByTestId("tri-owners")).toBeNull();  // only with the write-off basket
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("queue=specialist") && String(u).includes("view=ready"))).toBe(true);
    const rows = screen.getAllByTestId("tri-row");
    expect(rows[0]).toHaveTextContent("Cancel and send again");
    expect(rows[0]).toHaveTextContent("partly paid");
    expect(within(rows[0]).getByTestId("tri-act")).toHaveTextContent("Review & approve");
    expect(within(rows[1]).getByTestId("tri-expected")).toHaveTextContent("585");  // an initial estimate, marked
    expect(screen.getByText(/An initial estimate by denial code/)).toBeInTheDocument();
    expect(within(rows[1]).getByTestId("tri-act")).toHaveTextContent("Upload the paper");
    await userEvent.click(screen.getByTestId("tri-sort-amount"));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes("sort=amount"))).toBe(true));
    await userEvent.click(screen.getByTestId("tri-tab-writeoff"));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes("view=writeoff"))).toBe(true));
    expect(within(screen.getByTestId("tri-tabs")).getByTestId("tri-tab-writeoff")).toHaveAttribute("aria-current", "page");
    expect(await screen.findByTestId("tri-owners")).toHaveTextContent("Where the closed denials started");
    expect(screen.getByTestId("tri-batch")).toHaveTextContent("3 lines (450 SAR) where the denial is right");
    expect(screen.getByTestId("tri-batch-decide")).toHaveTextContent("Approve the write-off of 3 lines");
  });

  it("approves the write-off basket in one action, and only the approver may", async () => {
    const calls: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/v1/recovery/lines/")) {
        calls.push({ url, body: JSON.parse(String(init?.body)) });
        return json({ done: 3, skipped: 0 });
      }
      return url.startsWith("/v1/recovery/triage") ? json(PAGE) : json({}, 404);
    }));
    mount();
    await userEvent.click(await screen.findByTestId("tri-tab-writeoff"));
    await userEvent.click(await screen.findByTestId("tri-batch-decide"));
    expect(await screen.findByTestId("tri-notice")).toHaveTextContent("Done: 3. Left as they were: 0.");
    expect(calls[0].url).toBe("/v1/recovery/lines/writeoff");
    expect(calls[0].body).toEqual({ filters: { queue: "specialist", view: "writeoff" } });
  });

  it("puts the one paper first in the drawer of a line that needs it", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (url.startsWith("/v1/recovery/triage") ? json(PAGE) : json({}, 404))));
    mount();
    await userEvent.click(await screen.findByRole("button", { name: "Upload the paper: Open claim T-1 item 1" }));
    const drawer = await screen.findByTestId("triage-drawer");
    const sections = within(drawer).getAllByTestId(/^tri-(paper|what)$/);
    expect(sections.map((x) => x.dataset.testid)).toEqual(["tri-paper", "tri-what"]);
    expect(sections[0]).toHaveTextContent("Only one paper is needed for this line");
  });

  it("reads a pasted paper: not enough asks the doctor, enough gives the justification and the NPHIES message", async () => {
    let reading = NOT_ENOUGH;
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/v1/recovery/triage")) return json(PAGE);
      if (url === "/v1/recovery/claims/T-1/items/1/evaluate" && init?.method === "POST") return json(reading);
      return json({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    mount();
    await userEvent.click(await screen.findByRole("button", { name: "Upload the paper: Open claim T-1 item 1" }));
    const drawer = await screen.findByTestId("triage-drawer");
    const paper = within(drawer).getByTestId("tri-paper");
    expect(paper).toHaveTextContent("Upload the outpatient progress note of the visit only");
    expect(within(paper).getByTestId("tri-look")).toHaveTextContent("why this service was needed");
    expect(within(paper).getByTestId("tri-look")).not.toHaveTextContent("warning signs");
    expect(within(paper).getByTestId("tri-extras")).toHaveTextContent("Also quoted when the paper has them: warning signs.");
    await userEvent.click(within(paper).getByText("No file? Paste the text instead"));
    await userEvent.type(within(paper).getByLabelText("The paper's text"), "O/E tenderness at L4-L5.");
    await userEvent.click(within(paper).getByRole("button", { name: "Read the pasted text" }));
    const result = await within(drawer).findByTestId("tri-result");
    expect(within(result).getByTestId("tri-verdict")).toHaveTextContent("Not enough yet: ask the treating doctor");
    expect(within(result).getByTestId("tri-missing")).toHaveTextContent("why this service was needed");
    expect(within(result).getByTestId("tri-quotes")).toHaveTextContent("O/E tenderness at L4-L5.");
    expect(within(result).getByTestId("tri-text")).toHaveValue("Documentation query: claim T-1, item 1. It does not state: why.");
    const body = fetchMock.mock.calls.find(([u]) => String(u).endsWith("/evaluate"))?.[1]?.body as FormData;
    expect(body.get("text")).toBe("O/E tenderness at L4-L5.");

    reading = ENOUGH;
    await userEvent.click(within(paper).getByRole("button", { name: "Read this paper" }));
    await waitFor(() => expect(within(drawer).getByTestId("tri-verdict")).toHaveTextContent("Enough to answer the payer"));
    expect(within(drawer).getByTestId("tri-text")).toHaveValue("Re-adjudication request: claim T-1, item 1.");
    await userEvent.click(within(drawer).getByRole("button", { name: "Arabic" }));
    expect(within(drawer).getByTestId("tri-text")).toHaveValue("طلب إعادة تقييم: المطالبة T-1، البند 1.");
    expect(within(drawer).getByTestId("tri-message")).toHaveTextContent("For your integration team: the NPHIES message (Communication)");
    expect(within(drawer).getByTestId("tri-portal-pdf")).toHaveTextContent("Download one PDF for the portal");  // portal mode
    const calls = fetchMock.mock.calls.filter(([u]) => String(u).endsWith("/evaluate"));
    expect((calls[1][1]?.body as FormData).get("doc_ref")).toBe("DOC-1");
  });

  it("a ready line opens the claim's package, and a viewer cannot upload", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url.startsWith("/v1/recovery/triage")) return json(PAGE);
      if (url === "/v1/claims/T-3") return json({ claim_ref: "T-3", payer: "BUPA", items: [], documents: [] });
      if (url === "/v1/recovery/packages/7") return json({ id: 7, claim_ref: "T-3", round: 1, status: "draft", actions: [], tasks: [], body: { letter_en: "", letter_ar: "", citations: [], evidence: [], attachments: [], corrections: {}, usage: {} } });
      return json({}, 404);
    }));
    mount("viewer");
    await userEvent.click(await screen.findByRole("button", { name: "Open claim T-1 item 1" }));
    expect(within(await screen.findByTestId("triage-drawer")).getByTestId("tri-paper")).toHaveTextContent("Your role can look but not upload papers.");
    await userEvent.click(screen.getByRole("button", { name: "Open claim T-3 item 1" }));
    const drawer = await screen.findByTestId("triage-drawer");
    expect(within(drawer).getByTestId("tri-what")).toHaveTextContent("Cancel the claim (WI) and send it again.");
    await userEvent.click(within(drawer).getByTestId("tri-open-package"));
    expect(await screen.findByTestId("package-drawer")).toBeInTheDocument();
  });

  it("marks a paper read from a scan and shows what a prescription covers", async () => {
    const scanned = { ...ENOUGH, scan: { engine: "tesseract", languages: "ara+eng", confidence: 91.4, pages_read: 1, pages_total: 1 },
      quantity_check: { status: "more_than_prescribed", quantity: 30, covers: 14, quote: "1 tab BID x 7 days.", section: "p1" } };
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/v1/recovery/triage")) return json(PAGE);
      if (url === "/v1/recovery/claims/T-1/items/1/evaluate" && init?.method === "POST") return json(scanned);
      return json({}, 404);
    }));
    mount();
    await userEvent.click(await screen.findByRole("button", { name: "Upload the paper: Open claim T-1 item 1" }));
    const drawer = await screen.findByTestId("triage-drawer");
    await userEvent.click(within(drawer).getByRole("button", { name: "Read this paper" }));
    expect(await within(drawer).findByTestId("tri-scan")).toHaveTextContent("Read by machine from a scan (confidence 91%)");
    expect(within(drawer).getByTestId("tri-qty")).toHaveTextContent("The prescription covers 14 units but 30 were claimed");
  });

  it("moves through the lines with the keyboard and shows the next line in the open drawer", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (url.startsWith("/v1/recovery/triage") ? json(PAGE) : json({}, 404))));
    mount();
    const rows = await screen.findAllByTestId("tri-row");
    expect(rows[0]).toHaveClass("is-cursor");
    await userEvent.keyboard("j");
    expect(screen.getAllByTestId("tri-row")[1]).toHaveClass("is-cursor");
    await userEvent.keyboard("{Enter}");
    const drawer = await screen.findByTestId("triage-drawer");
    const second = screen.getAllByTestId("tri-row")[1].getAttribute("data-line")!.split("|")[0];
    expect(drawer).toHaveTextContent(second);
    await userEvent.keyboard("k");  // with the drawer open, J / K show the next or previous line in it
    const first = screen.getAllByTestId("tri-row")[0].getAttribute("data-line")!.split("|")[0];
    await waitFor(() => expect(screen.getByTestId("triage-drawer")).toHaveTextContent(first));
  });

  it("says why a scan cannot be read, in Arabic", async () => {
    window.localStorage.setItem("rcm.lang", "ar");
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/v1/recovery/triage")) return json(PAGE);
      if (init?.method === "POST") {
        return json({ error: { code: "unreadable_document", message: "This is an image", details: [{ ar: "هذا الملف صورة: قراءة الصور غير متاحة بعد." }] } }, 422);
      }
      return json({}, 404);
    }));
    mount();
    await userEvent.click(await screen.findByRole("button", { name: /افتح المطالبة .T-1. البند .1./ }));  // names are isolated (FSI / PDI)
    const drawer = await screen.findByTestId("triage-drawer");
    await userEvent.type(within(drawer).getByLabelText("نص المستند"), "x");
    await userEvent.click(within(drawer).getByRole("button", { name: "اقرأ النص الملصق" }));
    expect(await within(drawer).findByRole("alert")).toHaveTextContent("هذا الملف صورة: قراءة الصور غير متاحة بعد.");
  });

  it("starts with step 1 open and no numbers when nothing is loaded", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      if (url.startsWith("/v1/claims/upload/preview")) return json({ ready: true, kind: "claims" });  // our template: no question
      if (url.startsWith("/v1/claims/upload")) return json({ kind: "nphies", answers: 2, already_stored: 0, information_requests: 0, claims_not_on_file: 0 }, 201);
      return json({ ...PAGE, lines: [], total: 0, summary: { ...PAGE.summary, items: 0, claims: 0, at_stake: 0, close_owners: {} } });
    }));
    mount();
    const intake = await screen.findByTestId("tri-intake");
    expect(intake).toHaveTextContent("Upload the denied claims file");
    expect(screen.queryByTestId("tri-kpis")).toBeNull();  // never a number before there is data
    const input = within(intake).getAllByTestId("file-input")[0] as HTMLInputElement;
    await userEvent.upload(input, new File(["x"], "scan.pdf", { type: "application/pdf" }), { applyAccept: false });
    expect(await within(intake).findByText(/Upload the payers' NPHIES messages as JSON/)).toBeInTheDocument();
    await userEvent.upload(input, new File(['{"resourceType":"Bundle"}'], "answers.json", { type: "application/json" }));
    await waitFor(() => expect(calls).toContain("POST /v1/claims/upload?kind=nphies"));
    await userEvent.upload(input, new File(["claim_ref"], "claims.csv", { type: "text/csv" }));
    await waitFor(() => expect(calls).toContain("POST /v1/claims/upload?kind=claims"));
    expect(calls).toContain("POST /v1/claims/upload/preview?kind=claims");  // the columns are checked first
  });

  it("asks which column is which when the sheet is in another layout, then loads with the person's choice", async () => {
    const forms: FormData[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/v1/claims/upload/preview")) {
        return json({ kind: "claims", mapping: { claim_ref: "Claim Numbr", payer: "Insurer", service_date: "DOS", service_code: "Code", amount: "Gross" },
          guessed: ["claim_ref"], unmapped: [], dropped: ["Patient Name"], missing: [], date_order: "ambiguous", signature: "s",
          profile: null, ready: false, fields: ["claim_ref", "payer", "service_date", "service_code", "amount", "mrn"],
          required: ["claim_ref", "payer", "service_date", "service_code"],
          columns: ["Claim Numbr", "Insurer", "Patient Name", "DOS", "Code", "Gross"], rows: 1,
          sample: [{ claim_ref: "W-1", payer: "BUPA", service_date: "03/04/2025", service_code: "RAD1", amount: "1800" }] });
      }
      if (url.startsWith("/v1/claims/upload")) { forms.push(init?.body as FormData); return json({ kind: "claims", claims: 1, items: 1, replaced: 0 }, 201); }
      return json({ ...PAGE, lines: [], total: 0, summary: { ...PAGE.summary, items: 0, claims: 0, at_stake: 0, close_owners: {} } });
    }));
    mount();
    const intake = await screen.findByTestId("tri-intake");
    const input = within(intake).getAllByTestId("file-input")[0] as HTMLInputElement;
    await userEvent.upload(input, new File(["x"], "waseel.csv", { type: "text/csv" }));
    const mapper = await screen.findByTestId("column-mapper");
    expect(within(mapper).getByTestId("map-dropped")).toHaveTextContent("Never read or kept: Patient Name");
    expect(within(mapper).getByTestId("map-claim_ref")).toHaveValue("Claim Numbr");
    expect(within(mapper).getByTestId("map-confirm")).toBeDisabled();  // the date order is not chosen yet
    await userEvent.selectOptions(within(mapper).getByTestId("map-order").querySelector("select")!, "MDY");
    await userEvent.click(within(mapper).getByTestId("map-confirm"));
    await waitFor(() => expect(forms).toHaveLength(1));
    expect(JSON.parse(String(forms[0].get("fields")))).toMatchObject({ claim_ref: "Claim Numbr", amount: "Gross" });
    expect(forms[0].get("date_order")).toBe("MDY");
    expect(forms[0].get("profile_name")).toBe("waseel");
  });
});

describe("the demo's test cases", () => {
  const CASE = {
    key: "mn-scan-clinic", claim_ref: "T-1", item_seq: 1, title_en: "MRI in the clinic not justified (MN-1-1)", title_ar: "رنين",
    lesson_en: "The doctor's note must say why.", lesson_ar: "يجب أن تذكر الملاحظة السبب.",
    expected: { bucket: "document", pathway: "re_adjudication", doc_type: "opd_note" },
    expected_paper: { en: "outpatient progress note of the visit", ar: "ملاحظة الطبيب" },
    papers: [{ key: "mn-scan-clinic-enough", filename: "mn-scan-clinic-enough.pdf", kind: "pdf", title_en: "Clinic note that states the reason", title_ar: "ملاحظة", expected: "enough" }],
  };

  it("runs the cases and reads a sample paper in one click", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/v1/recovery/triage")) return json({ ...PAGE, synthetic: true });
      if (url === "/v1/recovery/bench") return json({ written: true, cases: [CASE], summary: null });
      if (url === "/v1/recovery/bench?run=true") {
        return json({ written: true, cases: [{ ...CASE, ok: true, got: CASE.expected, got_paper: CASE.expected_paper, papers: [{ ...CASE.papers[0], got: "enough", ok: true }] }],
          summary: { lines: 1, lines_ok: 1, papers: 1, papers_ok: 1 } });
      }
      if (url === "/v1/recovery/bench/papers/mn-scan-clinic-enough") return new Response(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
      if (url === "/v1/recovery/claims/T-1/items/1/evaluate" && init?.method === "POST") return json(ENOUGH);
      return json({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    // the test cases are a settings page of their own (Recovery > Settings > Test cases), not part of the work list
    render(<MemoryRouter><AuthContext.Provider value={auth()}><LanguageProvider><BenchPanel plain onCases={() => undefined} onShow={() => undefined} /></LanguageProvider></AuthContext.Provider></MemoryRouter>);
    const bench = await screen.findByTestId("tri-bench");
    expect(within(bench).getByTestId("bench-row")).toHaveTextContent("MRI in the clinic not justified");
    await userEvent.click(within(bench).getByTestId("bench-run"));
    expect(await within(bench).findByTestId("bench-summary")).toHaveTextContent("1 of 1 lines sorted as expected · 1 of 1 papers read as expected");
    expect(within(bench).getByTestId("bench-row")).toHaveTextContent("As expected");
    cleanup();
    mount();
    expect(await screen.findByTestId("tri-tabs")).toBeInTheDocument();
    expect(screen.queryByTestId("tri-bench")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Upload the paper: Open claim T-1 item 1" }));
    const samples = await screen.findByTestId("tri-samples");
    expect(samples).toHaveTextContent("Clinic note that states the reason");
    expect(samples).toHaveTextContent("Should read as: enough");
    await userEvent.click(within(samples).getByRole("button", { name: "Read it" }));
    expect(await screen.findByTestId("tri-verdict")).toHaveTextContent("Enough to answer the payer");
    const sent = fetchMock.mock.calls.find(([u]) => String(u).endsWith("/evaluate"))?.[1]?.body as FormData;
    expect((sent.get("file") as File).name).toBe("mn-scan-clinic-enough.pdf");
  });
  it("shows what other departments can unlock, and saves the prices of the denied services only", async () => {
    const posts: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/v1/recovery/needs/prices")) { posts.push({ url, body: JSON.parse(String(init?.body)) }); return json({ contract: "PRICES-MEDGULF", prices: 1 }, 201); }
      if (url.startsWith("/v1/recovery/needs")) {
        return json({ packets: [
          { kind: "prices", lines: 2, at_stake: 1800, expected: 1500, payers: [{ payer: "MEDGULF", lines: 2, at_stake: 1800,
            services: [{ service_code: "PRC3", service_name: "LASER SKIN TREATMENT", lines: 2, at_stake: 1800, claims: 2 }] }] },
          { kind: "approvals", lines: 1, at_stake: 1800, expected: 1530, payers: [{ payer: "TAWUNIYA", lines: 1, at_stake: 1800, from: "2026-10-12", to: "2026-10-16" }] },
        ] });
      }
      return url.startsWith("/v1/recovery/triage") ? json(PAGE) : json({}, 404);
    }));
    mount();
    await userEvent.click(await screen.findByTestId("tri-requests"));  // the requests are a place in the side list
    const strip = await screen.findByTestId("needs");
    expect(within(strip).getByTestId("needs-approvals")).toHaveTextContent("Unlocks 1 lines, 1,800 SAR.");
    expect(within(strip).getByTestId("needs-approvals-sheet")).toHaveTextContent("Sheet for the approvals desk");
    const prices = within(strip).getByTestId("needs-prices");
    await userEvent.type(within(prices).getByRole("spinbutton"), "900");
    await userEvent.tab();  // a price is saved when its field is left
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(await within(prices).findByTestId("needs-price-saved")).toHaveTextContent("saved");
    expect(posts[0].body).toEqual({ payer: "MEDGULF", prices: [{ service_code: "PRC3", price: 900 }] });
  });
});
