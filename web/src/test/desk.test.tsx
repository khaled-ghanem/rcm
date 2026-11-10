import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { TriagePanel } from "../app/components/claims/TriagePanel";
import { TriageDrawer } from "../app/components/claims/TriageDrawer";
import { CardsPanel } from "../app/components/claims/CardsPanel";
import { ReportPanel } from "../app/components/claims/ReportPanel";
import { AskPage } from "../app/pages/AskPage";
import type { PaperReading, TriageLine, TriagePage } from "../shared/api/claims";

/* The claims physician's desk (docs/services/recovery.md, "The claims physician's desk"): the three lanes and the escalation bar, the split
 * screen with the criteria checklist, asking the treating doctor and taking the late entry, the doctor's own page, the
 * criteria cards and the report. */

const auth = (role = "operator") => ({
  token: "tok", me: { user: "doc", role, tenant_id: "h1" }, status: "ready" as const, error: null, ended: null,
  signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
});
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const wrap = (ui: React.ReactNode, role = "operator") => (
  <MemoryRouter><AuthContext.Provider value={auth(role)}><LanguageProvider>{ui}</LanguageProvider></AuthContext.Provider></MemoryRouter>
);

const LINE: TriageLine = {
  claim_ref: "T-9", payer: "BUPA", payer_ar: "بوبا", encounter_class: "AMB", service_date: "2026-10-14", item_seq: 1,
  service_code: "RAD1", sbs_code: null, service_name: "MRI KNEE", service_kind: "imaging", code: "MN-1-1",
  meaning_en: "Service is not clinically justified", meaning_ar: "الخدمة غير مبررة طبياً", payer_note: null, info_request: null,
  at_stake: 1450, bucket: "document", pathway: "re_adjudication", summary_en: "Nothing says why.", summary_ar: "لا يذكر السبب.",
  fix_en: null, fix_ar: null, action: "clinician_task", route: null, confidence: 0, owner: "documentation",
  deadline: "2999-03-25", waiting: false, payer_due: null, package: null,
  request: { doc_type: "opd_note", alternatives: [], named_by_payer: false, label_en: "Upload the note only", label_ar: "ارفع الملاحظة فقط",
    why_en: "why", why_ar: "السبب", look_for: [{ key: "indication", en: "why it was needed", ar: "سبب الحاجة", required: true }],
    groups: [["indication"]], extras: [] },
  on_file: [], resolution: null, claim_lines: 1, claim_at_stake: 1450, queue: "physician", small: false, partly_paid: false,
  encounter_type: "outpatient", state: null, chance: 0.6, basis: "prior", expected: 870, score: 870,
  department: "ORTHOPEDICS", doctor: "Dr. Fahad", query: null,
};
const READING: PaperReading = {
  claim_ref: "T-9", item_seq: 1, doc_type: "opd_note", title: "visit note.txt", sufficient: false, read_by: "rules",
  found: [{ key: "exam", en: "the exam", ar: "الفحص", quote: "O/E effusion of the right knee.", section: "p1" }],
  missing: [{ key: "indication", en: "why it was needed", ar: "سبب الحاجة" }], justification: null,
  cdi_query: { en: "Documentation query", ar: "استفسار توثيق" }, communication: null, communication_notes: [], correction: null,
  unsupported: [], stored: true, doc_ref: "DOC-T-9-U1",
  paper: [{ ref: "p1", text: "Knee pain. O/E effusion of the right knee. MRI KNEE requested." }],
  review: {
    card: { key: "generic", version: null, status: "generic", title_en: "The clinical triangle", title_ar: "المثلث", sources: [], payer: [] },
    findings: [
      { key: "indication", type: "indication", en: "why it was needed", ar: "سبب الحاجة", evidence_en: "a statement of need", evidence_ar: "",
        status: "not_found", quote: null, section: null, by: "rules" },
      { key: "exam", type: "exam", en: "the exam", ar: "الفحص", evidence_en: "", evidence_ar: "", status: "met",
        quote: "O/E effusion of the right knee.", section: "p1", by: "rules" },
    ],
    verdict: "ask_doctor", ask: ["indication"], read_by: "rules", mode: "supervised", model: null,
  },
};
const cell = (items: number, at_stake = 0) => ({ items, at_stake, expected: 0 });
const VIEWS0 = { ready: cell(0), document: cell(0), writeoff: cell(0), patient: cell(0), review: cell(0), done: cell(0) };
const PAGE: TriagePage = {
  summary: {
    buckets: { ready: { items: 0, claims: 0, at_stake: 0 }, document: { items: 1, claims: 1, at_stake: 1450 },
      close: { items: 0, claims: 0, at_stake: 0 }, review: { items: 0, claims: 0, at_stake: 0 } },
    items: 1, claims: 1, at_stake: 1450, expected: 870, close_owners: {},
    queues: { specialist: { ...VIEWS0 }, physician: { ...VIEWS0, document: cell(1, 1450) } },
    decided: { written_off: { items: 0, at_stake: 0 }, patient_collection: { items: 0, at_stake: 0 } },
    escalation: { items: 1, at_stake: 1450, expected: 870, overdue: 1 },
  },
  lines: [{ ...LINE, query: { id: 4, status: "open", state: "open", created_at: "2026-11-01T08:00:00Z", expires_at: "2026-11-04T08:00:00Z",
    answered_at: null, clinician: "Dr. Fahad", hours_open: 50, overdue: true }, hours_left: 30 }],
  total: 1, payers: ["BUPA"], synthetic: false, my_payers: null, settings: { small_sar: 150, output: "portal", four_eyes: false, reviewer: "supervised" },
  departments: ["ORTHOPEDICS", "INTERNAL MEDICINE"], my_departments: null, desks: ["physician"],
};

beforeEach(() => window.localStorage.setItem("rcm.lang", "en"));
afterEach(() => { vi.unstubAllGlobals(); window.localStorage.clear(); });

describe("the physician's desk", () => {
  it("has three lanes, an escalation bar with the director's report, and the departments the physician reviews", async () => {
    const urls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => { urls.push(url); return url.startsWith("/v1/recovery/triage") ? json(PAGE) : json({}, 404); }));
    render(wrap(<TriagePanel canEdit canApprove={false} />));
    // a person who decides only the physician's desk opens on it, with no queue switch to choose from
    await waitFor(() => expect(screen.getByTestId("tri-tab-escalation")).toBeInTheDocument());
    expect(screen.getByTestId("tri-queue-specialist")).toBeInTheDocument();
    const tabs = screen.getByTestId("tri-tabs");
    expect(within(tabs).getAllByRole("button").map((x) => x.textContent)).toEqual(["Ready to appeal0", "Needs the treating doctor1", "Escalation1"]);
    expect((await screen.findAllByTestId("tri-row"))[0]).toHaveTextContent("No answer from the doctor for 50 h");
    await userEvent.click(within(tabs).getByTestId("tri-tab-escalation"));
    await waitFor(() => expect(urls.some((u) => u.includes("view=escalation"))).toBe(true));
    expect(await screen.findByTestId("tri-escalation")).toHaveTextContent("1 clinical lines need attention now; 1 doctors have not answered for 48 hours.");
    expect(screen.getByTestId("tri-director")).toHaveTextContent("The medical director's report");
    expect(screen.getAllByTestId("tri-row")[0]).toHaveTextContent("30 h left");
    await userEvent.click(screen.getByTestId("tri-mine-dept-open"));
    expect(await screen.findByTestId("tri-mine-dept")).toHaveTextContent("Choose the departments you review");
  });

  it("shows the paper beside the checklist, the trial verdict, and asks the treating doctor for a link and a PIN", async () => {
    const posted: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("/links") && init?.method === "POST") {
        posted.push({ url, body: JSON.parse(String(init.body)) });
        return json({ id: 5, token: "abc", pin: "482913", expires_at: "2026-11-06T10:00:00Z", questions: 1, clinician: "Dr. Fahad",
          path: "/ask/abc", url: "https://teriaq.example/app/ask/abc" }, 201);
      }
      if (url.includes("/links")) return json({ links: [] });
      if (url.includes("/label")) { posted.push({ url, body: JSON.parse(String(init?.body)) }); return json({ reviewer: "ask_doctor", physician: "ask" }, 201); }
      if (url.startsWith("/v1/recovery/clinicians")) return json({ clinicians: [] });
      return json({}, 404);
    }));
    render(wrap(<TriageDrawer line={{ ...LINE, resolution: READING }} canEdit decides onRead={() => {}} onOpenPackage={() => {}} onClose={() => {}} />));
    expect(screen.getByTestId("triage-drawer")).toHaveClass("drawer-wide");
    const paper = screen.getByTestId("desk-paper");
    expect(within(paper).getByText("O/E effusion of the right knee.").tagName).toBe("MARK");
    const findings = screen.getAllByTestId("desk-finding");
    expect(findings.map((f) => f.getAttribute("data-status"))).toEqual(["not_found", "met"]);
    expect(screen.getByTestId("desk-checklist")).toHaveTextContent("The clinical triangle (no approved card for this service yet)");
    expect(screen.getByTestId("desk-trial")).toHaveTextContent("trial draft");
    await userEvent.click(screen.getByTestId("desk-label-ask"));
    await waitFor(() => expect(posted.some((p) => p.url.endsWith("/label"))).toBe(true));
    await userEvent.click(screen.getByTestId("desk-ask-open"));
    expect(await screen.findByTestId("desk-ask-who")).toHaveTextContent("Dr. Fahad (from the claim)");
    await userEvent.click(screen.getByTestId("desk-ask-send"));
    expect(await screen.findByTestId("desk-pin")).toHaveTextContent("482913");
    expect(screen.getByTestId("desk-link-url")).toHaveValue("https://teriaq.example/app/ask/abc");
    expect(posted.find((p) => p.url.includes("/links"))?.body).toEqual({});  // the claim's own doctor
  });

  it("takes the doctor's late entry only once it is copied into the medical record", async () => {
    const taken: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/take")) { taken.push(String(init?.body)); return json({ ...READING, sufficient: true, title: "visit note.txt + addendum (late entry)" }); }
      if (url.includes("/links")) return json({ links: [{ id: 5, clinician: "Dr. Fahad", state: "answered", created_by: "doc", created_at: "2026-11-01T08:00:00Z",
        expires_at: "2026-11-04T08:00:00Z", opened_at: "2026-11-01T09:00:00Z", answered_at: "2026-11-01T10:00:00Z", decided_by: null, decided_at: null,
        hours_open: 2, attempts: 0, questions: [{ key: "indication", type: "indication", en: "why it was needed", ar: "سبب الحاجة", numeric: false,
          choices: ["present", "absent", "not_assessed", "other"] }],
        answer: { answers: [{ key: "indication", type: "indication", choice: "present", words: "locking and swelling for 8 weeks despite physiotherapy", value: "" }],
          words: "", none_assessed: false, addendum: { en: "Addendum (late entry) to the visit of 2026-10-14 ...", ar: "ملحق (قيد لاحق) ..." } } }] });
      return json({}, 404);
    }));
    const onRead = vi.fn();
    render(wrap(<TriageDrawer line={{ ...LINE, resolution: READING }} canEdit decides onRead={onRead} onOpenPackage={() => {}} onClose={() => {}} />));
    const take = await screen.findByTestId("desk-take");
    expect(take).toBeDisabled();
    expect(screen.getByTestId("desk-questions")).toHaveTextContent("locking and swelling for 8 weeks despite physiotherapy");
    await userEvent.click(screen.getByTestId("desk-emr"));
    await userEvent.click(take);
    await waitFor(() => expect(taken).toEqual([JSON.stringify({ emr_confirmed: true })]));
    await waitFor(() => expect(onRead).toHaveBeenCalled());
  });
});

describe("the treating doctor's page", () => {
  it("opens with the PIN and sends balanced answers, never findings to agree to", async () => {
    let answered: unknown = null;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/v1/ask/tok1") return json({ state: "open", expires_at: "2026-11-06T10:00:00Z" });
      if (url === "/v1/ask/tok1/open") {
        return JSON.parse(String(init?.body)).pin === "123456"
          ? json({ visit: { sex: "M", age: "52", mrn: "MRN-40009", department: "ORTHOPEDICS", date: "2026-10-14", payer: "BUPA", service: "MRI KNEE",
              service_code: "RAD1", amount: 1450, code: "MN-1-1", meaning_en: "not justified", meaning_ar: "غير مبرر", doctor: "Dr. Fahad" },
            note: "Knee pain. O/E effusion.", expires_at: "2026-11-06T10:00:00Z",
            questions: [{ key: "indication", type: "indication", en: "why this service was needed", ar: "سبب الحاجة", numeric: false,
              choices: ["present", "absent", "not_assessed", "other"] }] })
          : json({ error: { code: "wrong_pin", message: "Wrong PIN (4 tries left)", details: [] } }, 403);
      }
      if (url === "/v1/ask/tok1/answer") { answered = JSON.parse(String(init?.body)); return json({ answered: true, addendum: true }); }
      return json({}, 404);
    }));
    render(<MemoryRouter initialEntries={["/ask/tok1"]}><LanguageProvider><Routes><Route path="/ask/:token" element={<AskPage />} /></Routes></LanguageProvider></MemoryRouter>);
    const pin = await screen.findByTestId("ask-pin-input");
    await userEvent.type(pin, "000000");
    await userEvent.click(screen.getByRole("button", { name: "Open the question" }));
    expect(await screen.findByText("Wrong PIN (4 tries left).")).toBeInTheDocument();
    await userEvent.clear(pin);
    await userEvent.type(pin, "123456");
    await userEvent.click(screen.getByRole("button", { name: "Open the question" }));
    const card = await screen.findByTestId("ask-card");
    expect(card).toHaveTextContent("MRN-40009");
    expect(within(card).getAllByRole("radio").map((r) => (r as HTMLInputElement).value)).toEqual(["present", "absent", "not_assessed", "other"]);
    expect(screen.getByTestId("ask-send")).toBeDisabled();
    await userEvent.click(within(card).getByLabelText("Present"));
    await userEvent.type(within(card).getByLabelText("What was found, in your words"), "locking for 8 weeks despite physiotherapy");
    await userEvent.click(screen.getByTestId("ask-send"));
    expect(await screen.findByTestId("ask-done")).toHaveTextContent("Thank you: your answer was sent.");
    expect(answered).toEqual({ pin: "123456", answers: [{ key: "indication", choice: "present", words: "locking for 8 weeks despite physiotherapy" }],
      none_assessed: false });
  });

  it("says plainly when the link can no longer be used", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ state: "expired", expires_at: "2026-11-01T10:00:00Z" })));
    render(<MemoryRouter initialEntries={["/ask/old"]}><LanguageProvider><Routes><Route path="/ask/:token" element={<AskPage />} /></Routes></LanguageProvider></MemoryRouter>);
    expect(await screen.findByTestId("ask-closed")).toHaveTextContent("This link has expired");
  });
});

describe("the cards and the report", () => {
  it("lists the criteria cards and lets the physician approve the organization's own draft with a named clinician", async () => {
    const acted: string[] = [];
    const card = { key: "knee-xray", shared: false, title_en: "Knee X-ray", title_ar: "أشعة الركبة", match: {},
      versions: [{ number: 1, status: "draft", author: "doc", clinical_reviewer: null, approved_by: null, approved_at: null, activated_at: null,
        created_at: "2026-11-01", body: { criteria: [{ key: "indication", type: "indication", en: "why", ar: "لماذا" }], groups: [["indication"]],
          sources: [{ title: "Our imaging policy" }] } }] };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/v1/recovery/cards") return json({ cards: [card, { ...card, key: "mri-lumbar", shared: true, title_en: "MRI of the lumbar spine" }] });
      if (url.endsWith("/approve")) { acted.push(url); return json({ key: "knee-xray", version: 1, status: "approved" }); }
      if (url.startsWith("/v1/recovery/cards/knee-xray")) return json({ ...card, payer_criteria: [] });
      return json({}, 404);
    }));
    render(wrap(<CardsPanel decides />));
    const table = await screen.findByTestId("cards-table");
    expect(within(table).getAllByRole("row").length).toBe(3);
    await userEvent.click(within(table).getByRole("button", { name: "Knee X-ray" }));
    const detail = await screen.findByTestId("card-detail");
    const approve = within(detail).getByRole("button", { name: "Approve" });
    expect(approve).toBeDisabled();  // a named clinician first
    await userEvent.type(within(detail).getByLabelText("Reviewing clinician"), "Dr. Lama");
    await userEvent.click(approve);
    await waitFor(() => expect(acted).toEqual(["/v1/recovery/cards/knee-xray/versions/1/approve"]));
  });

  it("shows what was prepared, sent and won, and where denials start", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/v1/recovery/scorecard") {
        const c = { lines: 2, amount: 900 };
        const cat = { prepared: c, sent: c, answered: c, won: { lines: 1, amount: 450 }, inside_deadline: { sent: 2, inside: 2, rate: 1 } };
        return json({ categories: { fast_cash: cat, clinical: cat, contract: cat }, approve_hours_median: 3, physician_review_hours_median: 1,
          doctors: { asked: 4, answered: 3, within_48h: 2, turnaround_hours_median: 20 }, small_lines_recovered: 120,
          reviewer: { labels: 5, agreed: 4, rate: 0.8 }, pilot: null });
      }
      if (url.includes("/prevention")) return json({ by: "team", groups: [{ key: "documentation", lines: 9, at_stake: 5400, codes: [{ code: "MN-1-1", lines: 7 }] }] });
      return json({}, 404);
    }));
    render(wrap(<ReportPanel doctors={false} />));
    expect(await screen.findByTestId("report-score")).toHaveTextContent("Clinical appeals");
    expect(screen.getByTestId("report-kpis")).toHaveTextContent("Reviewer labels 5, agreement 80%");
    expect(await screen.findByTestId("report-prevention")).toHaveTextContent("Documentation");
    expect(screen.queryByTestId("report-by-doctor")).toBeNull();  // by treating doctor: the physicians and the administrator
  });
});
