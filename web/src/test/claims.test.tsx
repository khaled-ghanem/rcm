import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { PackageDrawer } from "../app/components/claims/PackageDrawer";
import { ClaimsPage } from "../app/pages/ClaimsPage";

const auth = (role = "operator") => ({
  token: "tok", me: { user: "op", role, tenant_id: "h1" }, status: "ready" as const, error: null, ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
});
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

const ACTION = {
  item_seq: 2, action: "appeal", route: "corrected_resubmission", reason_code: "BE-1-4", confidence: 0.9, at_stake: 108.41,
  note: "Approval PA-1 covers the service; resubmit with it referenced.", note_ar: "الموافقة PA-1 تغطي الخدمة: أعد رفع المطالبة مع ذكر رقمها.",
};
const PACKAGE = {
  version: 1,
  readiness: { state: "ready_for_review", blockers: [], sending_items: [2], correction_items: [], can_approve: true, can_mark_sent: false },
  id: 7, claim_ref: "CLM-1", round: 1, status: "draft", agent: "playbook-v1", payer: "BUPA", at_stake: 108.41, priority: 97.57,
  deadline: "2026-04-30", sending: true, created_at: "2026-04-15T10:00:00Z", reviewed_by: null, sent_on: null, actions: [ACTION],
  tasks: [{ kind: "document", owner: "clinician", item_seq: 3, text: "Provide the lab result.", text_ar: "قدّم نتيجة التحليل." }],
};
const DETAIL = {
  ...PACKAGE,
  body: {
    letter_en: "Dear claims team,\nApproval PA-1 [1] covers item 2.", letter_ar: "السادة فريق المطالبات،\nالموافقة PA-1 [1] تغطي البند 2.",
    citations: ["pa:PA-1#P09"], evidence: [{ id: "pa:PA-1#P09", kind: "approval", summary: "Approval PA-1 for P09, valid to 2026-04-30." }],
    attachments: [], corrections: { pa_refs: ["PA-1"] }, usage: { tool_calls: 12, llm_calls: 0 },
    sheet: [{ kind: "resubmission", title_en: "New claim in NPHIES, linked to the original", title_ar: "مطالبة جديدة في نفيس مرتبطة بالمطالبة الأصلية",
      items: [2], lines: [
        { en: "Claim.related: claim CLM-1, relationship \"prior\". The original claim is not edited.", ar: "Claim.related: المطالبة CLM-1 بعلاقة «prior»." },
        { en: "Claim.insurance.preAuthRef: add PA-1.", ar: "Claim.insurance.preAuthRef: أضف PA-1." }] }],
  },
};
const CLAIM = {
  claim_ref: "CLM-1", payer: "BUPA", encounter_type: "outpatient", department: "", service_date: "2026-03-31", submitted_on: "2026-04-02",
  diagnoses: [], pa_refs: [], documents: [],
  items: [{ seq: 2, service_code: "P09", service_name: "PRIMA-D3", service_category: "PHARMACY", quantity: 1, unit_price: 108.41, amount: 108.41,
    decisions: [{ round: 1, outcome: "denied", approved_qty: null, approved_amount: 0, reason_codes: ["BE-1-4"], remark: null, info_request: null, decided_on: "2026-04-15" }] }],
};
const QUEUE = {
  claims: [{ claim_ref: "CLM-1", payer: "BUPA", service_date: "2026-03-31", denied_items: 1, at_stake: 108.41, decided_on: "2026-04-15",
    deadline: "2026-04-30", payer_due: null, package: PACKAGE, stage: "to_approve", pending_items: [], answered_items: [], next_action: "review", timeline: [] }],
  stages: { to_approve: 1, to_send: 0, waiting: 0, answered: 0, closed: 0 }, overdue: 0,
  total: 1638, at_stake: 838667, payers: ["BUPA", "TAWUNIYA"],
};
const SUMMARY = { packages: { draft: 1 }, expected_recovery: 97.57, recovered: 0 };
const REPORT = {
  claim_ref: "DRAFT", stored: false, payer: "BUPA", service_date: "2026-03-01", encounter_type: "outpatient", as_of: "2026-03-03", contract: null,
  verdict: "fix", summary: { items: 1, billed: 120, problems: { high: 1, medium: 0, info: 0 }, amount_blocked: 120, expected_cut: null },
  fix_first: [{ seq: 1, code: "BE-1-4", severity: "high", amount: 120, text_en: "An approval covers this service but the claim does not reference it: add PA-7.", text_ar: "أضف PA-7." }],
  items: [{ seq: 1, service_code: "LAB1", service_name: "HBA1C", quantity: 1, unit_price: 120, amount: 120, blocking: true,
    problems: [{ code: "BE-1-4", severity: "high", text_en: "An approval covers this service but the claim does not reference it: add PA-7.", text_ar: "أضف PA-7." }],
    risk: null, facts: {}, outcome: null }],
  notes: [{ key: "no_contract", text_en: "No contract with this payer is on file for the service date.", text_ar: "لا يوجد عقد." }],
  model: null,
};

function route(url: string, init?: RequestInit) {
  if (url.startsWith("/v1/recovery/followup")) return json(QUEUE);
  if (url === "/v1/recovery/summary") return json(SUMMARY);
  if (url.startsWith("/v1/recovery/patterns")) return json({ patterns: [{ payer: "BUPA", reason_code: "BE-1-4", at_stake: 5400 }] });
  if (url === "/v1/recovery/packages/7") return json(DETAIL);
  if (url === "/v1/recovery/packages/7/approve") return json({ ...PACKAGE, status: "approved" });
  if (url === "/v1/claims/CLM-1") return json(CLAIM);
  if (url.startsWith("/v1/claims?")) return json({ total: 0, claims: [] });
  if (url === "/v1/claims/check" && init?.method === "POST") return json(REPORT);
  return json({ error: { code: "not_found", message: `unexpected ${url}` } }, 404);
}

afterEach(() => { vi.unstubAllGlobals(); window.localStorage.clear(); });

const mount = (path = "/claims", role = "operator") =>
  render(<MemoryRouter initialEntries={[path]}><AuthContext.Provider value={auth(role)}><LanguageProvider><ClaimsPage /></LanguageProvider></AuthContext.Provider></MemoryRouter>);

const mountReply = () => render(<MemoryRouter><AuthContext.Provider value={auth()}><LanguageProvider>
  <PackageDrawer row={{ claim_ref: "CLM-1", payer: "BUPA", denied_items: 1, at_stake: 108.41, deadline: null, payer_due: null, package: { id: 7 } }} canEdit onChanged={vi.fn()} onClose={vi.fn()} />
</LanguageProvider></AuthContext.Provider></MemoryRouter>);

describe("Reply safety and correction review", () => {
  it("does not offer approval for an old draft and explicitly updates it", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/v1/recovery/packages/7") return json({ ...DETAIL, readiness: { ...PACKAGE.readiness, state: "stale", blockers: ["stale_reply"], can_approve: false } });
      if (url === "/v1/recovery/claims/CLM-1/prepare") return json({ ...PACKAGE, id: 8 });
      if (url === "/v1/recovery/packages/8") return json({ ...DETAIL, id: 8 });
      return route(url, init);
    });
    vi.stubGlobal("fetch", fetchMock);
    mountReply();
    expect(await screen.findByText("This reply needs an update")).toBeInTheDocument();
    expect(screen.queryByTestId("pkg-approve")).toBeNull();
    expect(screen.queryByText(/This reply covers/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Update saved draft" }));
    expect(await screen.findByTestId("pkg-approve")).toBeEnabled();
    expect(fetchMock.mock.calls.filter(([url]) => url.endsWith("/prepare"))).toHaveLength(1);
  });

  it("requires the source, exact correction and a fresh attestation before approval", async () => {
    const detail = { ...DETAIL, actions: [{ ...ACTION, action: "correct" }], tasks: [], body: { ...DETAIL.body, letter_en: "", letter_ar: "" },
      readiness: { ...PACKAGE.readiness, correction_items: [2] } };
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => url === "/v1/recovery/packages/7" ? json(detail) : route(url, init));
    vi.stubGlobal("fetch", fetchMock);
    mountReply();
    const form = await screen.findByTestId("correction-review");
    const approve = screen.getByTestId("pkg-approve");
    expect(approve).toBeDisabled();
    await userEvent.type(within(form).getByLabelText("Source record or document reference"), "SYNTHETIC-RECORD-REF");
    await userEvent.type(within(form).getByLabelText("Verified error and exact correction"), "Principal diagnosis type was missing in the submitted field");
    await userEvent.click(within(form).getByRole("checkbox"));
    expect(approve).toBeEnabled();
    await userEvent.type(within(form).getByLabelText("Verified error and exact correction"), ".");
    expect(approve).toBeDisabled();
    await userEvent.click(within(form).getByRole("checkbox"));
    await userEvent.click(approve);
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => url.endsWith("/approve"))).toBe(true));
    const body = JSON.parse(String(fetchMock.mock.calls.find(([url]) => url.endsWith("/approve"))?.[1]?.body));
    expect(body.version).toBe(1);
    expect(body.correction_reviews).toEqual([{ item_seq: 2, source_reference: "SYNTHETIC-RECORD-REF", change: "Principal diagnosis type was missing in the submitted field.", confirmed: true }]);
  });

  it("blocks sending an approved reply whose sources changed", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => url === "/v1/recovery/packages/7"
      ? json({ ...DETAIL, status: "approved", readiness: { ...PACKAGE.readiness, state: "stale", blockers: ["stale_reply"], can_mark_sent: false } }) : route(url, init)));
    mountReply();
    expect(await screen.findByText("This reply needs an update")).toBeInTheDocument();
    expect(screen.getByTestId("pkg-sent")).toBeDisabled();
    expect(screen.getByText(/Return the approval for amendment first/)).toBeInTheDocument();
  });
});

describe("ClaimsPage", () => {
  it("keeps the latest stage selection when an older filter request finishes later", async () => {
    let finishOlder!: (response: Response) => void;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("stage=to_send")) return new Promise<Response>((resolve) => { finishOlder = resolve; });
      if (url.includes("stage=waiting")) return json({ ...QUEUE, total: 1, claims: [{ ...QUEUE.claims[0], claim_ref: "LATEST", stage: "waiting", next_action: "follow_up" }] });
      return route(url, init);
    }));
    mount();
    await screen.findByTestId("agent-row");
    await userEvent.click(screen.getByRole("button", { name: /Approved, to send/ }));
    expect(screen.queryByTestId("agent-row")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Awaiting payer/ }));
    expect(await screen.findByTestId("agent-row")).toHaveTextContent("LATEST");
    await act(async () => { finishOlder(json({ ...QUEUE, total: 1, claims: [{ ...QUEUE.claims[0], claim_ref: "STALE" }] })); });
    expect(screen.getByTestId("agent-row")).toHaveTextContent("LATEST");
    expect(screen.queryByText("STALE")).toBeNull();
  });

  it("hides stale rows after a failed filter request and lets the person retry", async () => {
    let failed = true;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("stage=to_send")) return failed ? json({ error: { code: "server_error", message: "Refresh failed" } }, 500) : json({ ...QUEUE, total: 0, claims: [] });
      return route(url, init);
    }));
    mount();
    await screen.findByTestId("agent-row");
    await userEvent.click(screen.getByRole("button", { name: /Approved, to send/ }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.queryByTestId("agent-row")).toBeNull();
    failed = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No replies in this selection")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    await userEvent.click(screen.getAllByRole("button", { name: "Clear filters" })[0]);
    expect(await screen.findByTestId("agent-row")).toHaveTextContent("CLM-1");
  });

  it("distinguishes staff closure from a payer response and offers a decision action", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => url.startsWith("/v1/recovery/followup")
      ? json({ ...QUEUE, total: 1, claims: [{ ...QUEUE.claims[0], stage: "closed", next_action: "view_record" }] }) : route(url, init)));
    mount();
    const row = await screen.findByTestId("agent-row");
    expect(row).toHaveTextContent("Closed by staff decision");
    expect(row).not.toHaveTextContent("Response recorded");
    expect(within(row).getByRole("button", { name: "View decision" })).toBeInTheDocument();
  });

  it("lists denied claims and opens the agent's package for review", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => route(url, init));
    vi.stubGlobal("fetch", fetchMock);
    mount();
    expect(await screen.findByTestId("followup-summary")).toHaveTextContent("1 to review");
    expect(screen.getByTestId("agent-row")).toHaveTextContent("Target passed");
    expect(String(fetchMock.mock.calls.find(([u]) => String(u).startsWith("/v1/recovery/followup"))?.[0])).toContain("limit=25");
    const row = screen.getByTestId("agent-row");
    expect(row).toHaveTextContent("CLM-1");
    expect(row).toHaveTextContent("To review");
    await userEvent.click(within(row).getByRole("button", { name: "Open claim CLM-1" }));
    const drawer = await screen.findByTestId("package-drawer");
    const action = await within(drawer).findByTestId("pkg-action");
    expect(action).toHaveTextContent("Appeal");
    expect(action).toHaveTextContent("Corrected resubmission");
    expect(action).toHaveTextContent("PRIMA-D3");
    expect(action).not.toHaveTextContent("Chance 90%"); // a playbook prior is not a validated success probability
    expect(within(drawer).getByTestId("pkg-tasks")).toHaveTextContent("Treating clinician");
    expect(within(drawer).getByTestId("pkg-letter")).toHaveTextContent("Correct the claim: add approval PA-1");
    const sheet = within(drawer).getByTestId("pkg-sheet");
    expect(sheet).toHaveTextContent("What to do in NPHIES");
    expect(sheet).toHaveTextContent("New claim in NPHIES, linked to the original");
    expect(sheet).toHaveTextContent('Claim.related: claim CLM-1, relationship "prior"');
    expect(sheet).toHaveTextContent("Claim.insurance.preAuthRef: add PA-1.");

    const letter = within(drawer).getByRole("textbox", { name: /Letter to the payer \(English\)/ });
    await userEvent.type(letter, " Thank you.");
    await userEvent.click(within(drawer).getByTestId("pkg-approve"));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => u === "/v1/recovery/packages/7/approve")).toBe(true));
    const call = fetchMock.mock.calls.find(([u]) => u === "/v1/recovery/packages/7/approve");
    const body = JSON.parse(String(call?.[1]?.body));
    expect(body.letter_en).toContain("Thank you.");
    expect(body.letter_ar).toBeUndefined(); // only the edited letter is sent back for checking
  });

  it("shows the agent's notes in Arabic", async () => {
    window.localStorage.setItem("rcm.lang", "ar");
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => route(url, init)));
    mount();
    await userEvent.click(await screen.findByRole("button", { name: /CLM-1/ }));
    const action = await screen.findByTestId("pkg-action");
    expect(action).toHaveTextContent("أعد رفع المطالبة مع ذكر رقمها");
    expect(action).toHaveTextContent("اعتراض");
  });

  it("records only selected response lines and requires the cumulative accepted amount", async () => {
    const second = { ...ACTION, item_seq: 3 };
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/v1/recovery/packages/7") return json({ ...DETAIL, status: "sent", actions: [ACTION, second] });
      if (url === "/v1/claims/CLM-1") return json({ ...CLAIM, items: [...CLAIM.items, { ...CLAIM.items[0], seq: 3 }] });
      if (url === "/v1/recovery/claims/CLM-1/responses") return json({ claim_ref: "CLM-1", round: 2, items: 1 }, 201);
      return route(url, init);
    });
    vi.stubGlobal("fetch", fetchMock);
    mount();
    await userEvent.click(await screen.findByRole("button", { name: "Open claim CLM-1" }));
    const answer = await screen.findByTestId("pkg-answer");
    const save = within(answer).getByTestId("pkg-save-answer");
    expect(save).toBeDisabled();
    expect(within(answer).getAllByRole("spinbutton")[0]).toBeDisabled();
    await userEvent.click(within(answer).getByRole("checkbox", { name: "Item 2" }));
    expect(within(answer).getAllByRole("spinbutton")[0]).toBeEnabled();
    expect(within(answer).getAllByRole("spinbutton")[1]).toBeDisabled();
    expect(save).toBeDisabled();
    await userEvent.selectOptions(within(answer).getAllByRole("combobox")[0], "denied");
    await userEvent.type(within(answer).getAllByRole("spinbutton")[0], "20");
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => url.endsWith("/responses"))).toBe(true));
    const call = fetchMock.mock.calls.find(([url]) => url.endsWith("/responses"));
    const body = JSON.parse(String(call?.[1]?.body));
    expect(body.items).toEqual([{ item_seq: 2, outcome: "denied", approved_amount: 20, reason_codes: [] }]);
    expect(body.received_on).toBeNull();
  });

  it("keeps clinical approval out of the administrative approver's drawer", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => url === "/v1/recovery/packages/7" ? json({ ...DETAIL, desk: "physician" }) : route(url, init)));
    const state = { ...auth(), me: { ...auth().me, service_roles: { recovery: "approver" } } };
    render(<MemoryRouter><AuthContext.Provider value={state}><LanguageProvider><PackageDrawer row={QUEUE.claims[0]} canEdit canApprove onChanged={() => {}} onClose={() => {}} /></LanguageProvider></AuthContext.Provider></MemoryRouter>);
    await screen.findByTestId("pkg-action");
    expect(screen.queryByTestId("pkg-approve")).toBeNull();
    expect(screen.getByTestId("pkg-decide")).toHaveTextContent("authorized reviewer");
  });

  it("checks a typed claim without storing it", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => route(url, init));
    vi.stubGlobal("fetch", fetchMock);
    mount("/claims?tab=check");
    expect(await screen.findByTestId("check-no-drafts")).toBeInTheDocument();
    const form = screen.getByTestId("check-form");
    await userEvent.type(within(form).getByLabelText("Payer"), "Bupa");
    await userEvent.type(within(form).getByLabelText("Member ID"), "M-1");
    await userEvent.type(within(form).getByLabelText("Code"), "LAB1");
    await userEvent.type(within(form).getByLabelText("Unit price"), "120");
    await userEvent.click(within(form).getByRole("button", { name: "Check this claim" }));
    expect(await screen.findByTestId("check-verdict")).toHaveTextContent("Fix before sending: 1 problem(s) the payer will deny");
    expect(screen.getByTestId("check-fix-first")).toHaveTextContent("add PA-7");
    expect(screen.getByTestId("check-notes")).toHaveTextContent("No contract");
    const sent = JSON.parse(String(fetchMock.mock.calls.find(([u]) => u === "/v1/claims/check")?.[1]?.body));
    expect(sent).toMatchObject({ payer: "Bupa", member_id: "M-1", items: [{ service_code: "LAB1", quantity: 1, unit_price: 120 }] });
  });

  it("lets viewers look but not load data", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => route(url, init)));
    mount("/claims?tab=data", "viewer");
    expect(await screen.findByText("Your role can look but not load data.")).toBeInTheDocument();
    for (const button of screen.getAllByRole("button", { name: "Load" })) expect(button).toBeDisabled();
  });

  it("reviews a proposed SBS code and confirms the chosen ones", async () => {
    const mappings = {
      total: 1, by_status: { suggested: 1, confirmed: 4 },
      mappings: [{ internal_code: "LAB-1", internal_name: "SGPT (ALT)", category: "INVESTIGATIONS", lines: 900, status: "suggested",
        standard_codes: ["73050-36-00"], confidence: "high", method: "matcher", updated_by: "u1", updated_at: "2026-10-23T10:00:00Z",
        candidates: [
          { code: "73050-36-00", description: "Measurement of alanine amino transferase", block_title: "Liver function", chapter: 21, score: 9, coverage: 1, partial: false, conflict: false },
          { code: "73050-35-90", description: "Measurement of aspartate amino transferase", block_title: "Liver function", chapter: 21, score: 4, coverage: 0.5, partial: false, conflict: false },
        ] }],
    };
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/v1/codes/mappings?")) return json(mappings);
      if (url === "/v1/codes/mappings/LAB-1" && init?.method === "PUT") return json({ ...mappings.mappings[0], status: "confirmed" });
      return route(url, init);
    });
    vi.stubGlobal("fetch", fetchMock);
    mount("/claims?tab=codes");
    expect(await screen.findByTestId("codes-kpis")).toHaveTextContent("Confirmed4");
    const row = screen.getByTestId("codes-row");
    expect(row).toHaveTextContent("SGPT (ALT)");
    expect(row).toHaveTextContent("73050-36-00");
    expect(row).toHaveTextContent("high match");
    await userEvent.click(within(row).getByRole("button", { name: "Review" }));
    const review = await screen.findByTestId("mapping-review");
    await userEvent.click(within(review).getByRole("checkbox", { name: /73050-35-90/ }));
    await userEvent.click(within(review).getByRole("button", { name: "Confirm the selected codes" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) => u === "/v1/codes/mappings/LAB-1" && i?.method === "PUT")).toBe(true));
    const put = fetchMock.mock.calls.find(([u, i]) => u === "/v1/codes/mappings/LAB-1" && i?.method === "PUT");
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({ status: "confirmed", codes: ["73050-36-00", "73050-35-90"] });
  });

  it("shows the rules' package at once and takes the model's refined version when it lands", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    let prepared = false;
    let refined = false;
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/v1/recovery/followup")) return json({ ...QUEUE, claims: [{ ...QUEUE.claims[0], package: prepared ? PACKAGE : null }] });
      if (url === "/v1/recovery/claims/CLM-1/prepare") { prepared = true; return json({ ...PACKAGE, refining: true }, 201); }
      if (url === "/v1/recovery/packages/7") {
        return json(refined ? { ...DETAIL, agent: "hybrid-v1", body: { ...DETAIL.body, letter_en: "Refined letter [1]." } } : DETAIL);
      }
      return route(url, init);
    });
    vi.stubGlobal("fetch", fetchMock);
    try {
      render(<MemoryRouter><AuthContext.Provider value={auth()}><LanguageProvider><PackageDrawer row={{ claim_ref: "CLM-1", payer: "BUPA", denied_items: 1, at_stake: 108.41, deadline: null, payer_due: null, package: null }} canEdit onClose={() => {}} onChanged={() => {}} /></LanguageProvider></AuthContext.Provider></MemoryRouter>);
      const drawer = await screen.findByTestId("package-drawer");
      await user.click(await within(drawer).findByRole("button", { name: "Prepare with the agent" }));
      expect(await within(drawer).findByText(/A language model is refining/)).toBeInTheDocument();
      const letter = within(drawer).getByRole("textbox", { name: /Letter to the payer \(English\)/ });
      expect(letter).toHaveValue(DETAIL.body.letter_en); // the rules' letter, usable at once
      refined = true;
      await act(async () => { vi.advanceTimersByTime(6000); });
      await waitFor(() => expect(within(drawer).queryByText(/A language model is refining/)).toBeNull());
      expect(within(drawer).getByRole("textbox", { name: /Letter to the payer \(English\)/ })).toHaveValue("Refined letter [1].");
    } finally {
      vi.useRealTimers();
    }
  });

  it("names payers in Arabic in the Arabic queue, patterns and check", async () => {
    window.localStorage.setItem("rcm.lang", "ar");
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/v1/recovery/followup")) return json({ ...QUEUE, claims: [{ ...QUEUE.claims[0], payer_ar: "بوبا العربية" }] });
      if (url.startsWith("/v1/recovery/patterns")) {
        return json({ patterns: [{ payer: "BUPA", payer_ar: "بوبا العربية", reason_code: "BE-1-4", at_stake: 5400 }] });
      }
      return route(url, init);
    });
    vi.stubGlobal("fetch", fetchMock);
    mount();
    const row = await screen.findByTestId("agent-row");
    expect(row).toHaveTextContent("بوبا العربية");
    expect(row).not.toHaveTextContent("BUPA");
    expect(screen.getByTestId("followup-table")).toHaveTextContent("بوبا العربية");
  });

  it("shows no risk column while the risk model is synthetic, only the rules' problems and why", async () => {
    const hidden = {
      ...REPORT, payer_ar: "بوبا العربية",
      model: { version: "v1", numbers_shown: false, heads: {} },
      notes: [{ key: "risk_hidden", text_en: "Risk numbers are hidden until the model is trained on this organization's own answered claims.", text_ar: "أرقام المخاطر مخفية." }],
    };
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) =>
      url === "/v1/claims/check" ? json(hidden) : route(url, init)));
    mount("/claims?tab=check");
    const form = await screen.findByTestId("check-form");
    await userEvent.type(within(form).getByLabelText("Payer"), "Bupa");
    await userEvent.type(within(form).getByLabelText("Code"), "LAB1");
    await userEvent.type(within(form).getByLabelText("Unit price"), "120");
    await userEvent.click(within(form).getByRole("button", { name: "Check this claim" }));
    const items = await screen.findByTestId("check-items");
    expect(within(items).queryByText("Risk")).toBeNull();
    expect(within(items).getByText(/add PA-7/)).toBeInTheDocument();
    expect(screen.getByTestId("check-kpis")).not.toHaveTextContent("Expected");
    expect(screen.getByTestId("check-notes")).toHaveTextContent("Risk numbers are hidden");
  });
});

