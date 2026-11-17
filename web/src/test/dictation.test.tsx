import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import type { Encounter } from "../shared/api/dictation";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { ClaimLink, DictationPage } from "../app/pages/DictationPage";
import { productOf } from "../shared/products";

const auth = (role = "operator") => ({
  token: "tok", me: { user: "dr", role, tenant_id: "h1" }, status: "ready" as const, error: null, ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
});
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
afterEach(() => { vi.unstubAllGlobals(); window.localStorage.clear(); });

const ENCOUNTER: Encounter = {
  encounter_id: "ENC-1", status: "draft", payer: "BUPA", department: "CARDIOLOGY", provider_id: null, has_member: true,
  audio_stored: false, language: null, duration_s: null, transcription: "مريض بـ chest pain من ساعتين",
  clinical_form: { chief_complaint: "Chest pain for 2 hours.", history_of_present_illness: "Not documented",
    physical_examination: "BP 160/95, SpO2 94%.", investigations_and_labs: "Electrocardiogram.", treatment_plan: "Not documented" },
  verification: { flags: [{ section: "physical_examination", kind: "unsupported_number", text: "94" }],
    gaps: [{ key: "plan", text_en: "Document the treatment plan.", text_ar: "وثّق الخطة العلاجية." }], needs_review: ["physical_examination"] },
  suggested_diagnoses: [{ phrase: "Unstable angina", confidence: "high", suggestions: [
    { code: "I20.0", code_type: "ICD-10-AM", official_english_description: "Unstable angina", confidence: "high", score: 1, doctor_approved: false }] }],
  suggested_procedures: [{ phrase: "Electrocardiogram", confidence: "medium", suggestions: [
    { code: "11700-00-00", code_type: "SBS", official_english_description: "Electrocardiography", confidence: "medium", score: 0.8, doctor_approved: false }] }],
  approved: null, check: null, denial_risk_score: null, necessity_note: null, structured_by: "local-qwen2.5-7b", created_at: "2026-10-23T20:00:00Z",
};

const mount = (role = "operator") =>
  render(<MemoryRouter><AuthContext.Provider value={auth(role)}><LanguageProvider><DictationPage /></LanguageProvider></AuthContext.Provider></MemoryRouter>);

describe("DictationPage", () => {
  it("writes the form, shows what needs review, and checks the approved codes", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (url === "/v1/dictation/process") return json(ENCOUNTER, 201);
      if (url === "/v1/dictation/encounters/ENC-1") return json(ENCOUNTER);
      if (url.endsWith("/approve-and-predict")) {
        return json({ ...ENCOUNTER, status: "checked", denial_risk_score: 0.72,
          check: { risk: 0.72, lines: [{ code: "11700-00-00", description: "Electrocardiography", light: "yellow", p_cut: 0.72,
            headline: "This line may be questioned by the payer.", next_steps: ["Document the clinical reason."], rules: [] }] },
          necessity_note: { text: "Chest pain for 2 hours supports the request.", source: "model" } });
      }
      if (url.startsWith("/v1/dictation/encounters")) return json({ encounters: [] });
      return json({ options: [] });
    }));
    mount();
    await userEvent.type(screen.getByLabelText("Or type / paste the dictation"), "chest pain");
    await userEvent.click(screen.getByRole("button", { name: "Write the form" }));
    expect(await screen.findByLabelText("Physical examination")).toHaveValue("BP 160/95, SpO2 94%.");
    expect(screen.getByText(/Number not in the dictation/)).toBeInTheDocument();
    expect(screen.getByText("Document the treatment plan.")).toBeInTheDocument();
    const dx = screen.getByRole("region", { name: "Diagnoses (ICD-10-AM)" });
    await userEvent.click(within(dx).getByRole("checkbox", { name: /Unstable angina/ }));
    const px = screen.getByRole("region", { name: "Services and procedures (SBS)" });
    await userEvent.click(within(px).getByRole("checkbox", { name: /Electrocardiography/ }));
    await userEvent.clear(within(px).getByLabelText("Amount"));
    await userEvent.type(within(px).getByLabelText("Amount"), "150");
    await userEvent.click(screen.getByRole("button", { name: "Approve & run the pre-submission check" }));
    expect(await screen.findByTestId("dict-check")).toHaveTextContent("Chance the payer cuts the request: 72%");
    expect(screen.getByText("Chest pain for 2 hours supports the request.")).toBeInTheDocument();
    const approve = calls.find((c) => c.url.endsWith("/approve-and-predict"))!;
    const body = JSON.parse(String(approve.init!.body));
    expect(body.diagnoses).toEqual(["I20.0"]);
    expect(body.procedures).toEqual([{ code: "11700-00-00", quantity: 1, amount: 150 }]);
    expect(body.clinical_form.physical_examination).toBe("BP 160/95, SpO2 94%.");
  });

  it("marks conditions from the history and warns under a low-confidence match", async () => {
    const enc: Encounter = {
      ...ENCOUNTER,
      suggested_diagnoses: [...ENCOUNTER.suggested_diagnoses, { phrase: "Hypertension", confidence: "medium", source: "history", suggestions: [
        { code: "I10", code_type: "ICD-10-AM", official_english_description: "Essential (primary) hypertension", confidence: "medium", score: 1, doctor_approved: false }] }],
      suggested_procedures: [{ phrase: "Resting ECG", confidence: "low", suggestions: [
        { code: "11712-00-00", code_type: "SBS", official_english_description: "Cardiovascular stress test", confidence: "low", score: 0.5, doctor_approved: false }] }],
    };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/v1/dictation/process") return json(enc, 201);
      if (url === "/v1/dictation/encounters/ENC-1") return json(enc);
      if (url.startsWith("/v1/dictation/encounters")) return json({ encounters: [] });
      return json({ options: [] });
    }));
    mount();
    await userEvent.type(screen.getByLabelText("Or type / paste the dictation"), "chest pain");
    await userEvent.click(screen.getByRole("button", { name: "Write the form" }));
    const dx = await screen.findByRole("region", { name: "Diagnoses (ICD-10-AM)" });
    expect(within(dx).getByText("From the history:")).toBeInTheDocument();
    expect(within(dx).getAllByText("Said:")).toHaveLength(1); // the working diagnosis
    expect(within(dx).queryByTestId("codes-low")).toBeNull();
    const px = screen.getByRole("region", { name: "Services and procedures (SBS)" });
    expect(within(px).getByTestId("codes-low")).toHaveTextContent("Low confidence");
  });

  it("offers the more specific codes under an unspecified one and swaps it in one click", async () => {
    const opt = (code: string, d: string) => ({ code, code_type: "ICD-10-AM" as const, official_english_description: d, confidence: "low" as const, score: 0, doctor_approved: false });
    const enc: Encounter = {
      ...ENCOUNTER,
      suggested_diagnoses: [{ phrase: "acute otitis media", confidence: "high", source: "dictation",
        suggestions: [opt("H66.9", "Otitis media, unspecified"), opt("H66.0", "Acute suppurative otitis media")],
        specify: [opt("H66.0", "Acute suppurative otitis media"), opt("H65.0", "Acute serous otitis media")] }],
    };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/v1/dictation/process") return json(enc, 201);
      if (url === "/v1/dictation/encounters/ENC-1") return json(enc);
      if (url.startsWith("/v1/dictation/encounters")) return json({ encounters: [] });
      return json({ options: [] });
    }));
    mount();
    await userEvent.type(screen.getByLabelText("Or type / paste the dictation"), "otitis");
    await userEvent.click(screen.getByRole("button", { name: "Write the form" }));
    const dx = await screen.findByRole("region", { name: "Diagnoses (ICD-10-AM)" });
    const specify = within(dx).getByTestId("code-specify");
    expect(specify).toHaveTextContent("More specific?");
    expect(within(dx).getAllByText("Acute suppurative otitis media")).toHaveLength(1); // offered once, as an option
    await userEvent.click(within(dx).getByRole("checkbox")); // the doctor first ticks the unspecified code
    await userEvent.click(within(specify).getByRole("button", { name: /Acute suppurative otitis media/ }));
    expect(within(specify).getByRole("button", { name: /Acute suppurative otitis media/ })).toHaveAttribute("aria-pressed", "true");
    const picked = within(dx).getByText("Approved (1)").closest(".picked") as HTMLElement;
    expect(within(picked).getByText("H66.0")).toBeInTheDocument();
    expect(within(picked).queryByText("H66.9")).toBeNull(); // the unspecified code gave way
  });

  it("on a CPU server the form is written in the background and the page waits for it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let polls = 0;
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/v1/dictation/process") return json({ ...ENCOUNTER, status: "processing", structured_by: null }, 202);
      if (url === "/v1/dictation/encounters/ENC-1") { polls += 1; return json(polls < 2 ? { ...ENCOUNTER, status: "processing" } : ENCOUNTER); }
      if (url.startsWith("/v1/dictation/encounters")) return json({ encounters: [] });
      return json({ options: [] });
    }));
    try {
      mount();
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      await user.type(screen.getByLabelText("Or type / paste the dictation"), "chest pain");
      await user.click(screen.getByRole("button", { name: "Write the form" }));
      expect(await screen.findByTestId("dict-working")).toHaveTextContent("Writing the form");
      await vi.advanceTimersByTimeAsync(7000);
      expect(await screen.findByLabelText("Physical examination")).toHaveValue("BP 160/95, SpO2 94%.");
      expect(polls).toBeGreaterThanOrEqual(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows what was heard while the form is written, with unsure words marked and every change listed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const heard = { ...ENCOUNTER, status: "processing" as const, stage: "structuring" as const, clinical_form: null as unknown as Encounter["clinical_form"],
      transcription: "مريض بـ chest pain، 500 mg PO BID، سن 16",
      low_confidence: [{ text: "chest pain", start: 0.4, end: 1, probability: 0.03 }],
      corrections: [{ kind: "abbreviation_case" as const, from: "bid", to: "BID" },
        { kind: "drug_in_arabic_script" as const, from: "أوجمنتين" }] };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/v1/dictation/process") return json({ ...ENCOUNTER, status: "processing", stage: "transcribing", structured_by: null }, 202);
      if (url === "/v1/dictation/encounters/ENC-1") return json(heard);
      if (url.startsWith("/v1/dictation/encounters")) return json({ encounters: [] });
      return json({ options: [] });
    }));
    try {
      mount();
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      await user.type(screen.getByLabelText("Or type / paste the dictation"), "chest pain");
      await user.click(screen.getByRole("button", { name: "Write the form" }));
      expect(await screen.findByTestId("dict-working")).toHaveTextContent("Writing the form");
      await vi.advanceTimersByTimeAsync(4000);
      const shown = await screen.findByTestId("dict-heard");
      expect(within(shown).getByText("chest pain").tagName).toBe("MARK");
      expect(shown).toHaveTextContent("500 mg PO BID");
      const fixes = within(shown).getByRole("list", { name: "Changed or to check" });
      expect(fixes).toHaveTextContent("\u201cbid\u201d written as \u201cBID\u201d.");
      expect(fixes).toHaveTextContent("a drug name in Arabic letters");
      expect(screen.getByTestId("dict-working")).toHaveTextContent("The form is being written");
    } finally {
      vi.useRealTimers();
    }
  });

  it("says plainly why a recording was not processed and starts over", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/v1/dictation/process") {
        return json({ ...ENCOUNTER, status: "failed", verification: { error: "nothing could be heard in the recording" } }, 202);
      }
      if (url.startsWith("/v1/dictation/encounters")) return json({ encounters: [] });
      return json({ options: [] });
    }));
    mount();
    await userEvent.type(screen.getByLabelText("Or type / paste the dictation"), "chest pain");
    await userEvent.click(screen.getByRole("button", { name: "Write the form" }));
    expect(await screen.findByTestId("dict-failed")).toHaveTextContent("Nothing could be heard in the recording");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(screen.getByRole("button", { name: "Write the form" })).toBeInTheDocument();
  });

  it("belongs to the documentation product", () => {
    expect(productOf("/documentation")).toBe("documentation");
    expect(productOf("/documentation/codes")).toBe("documentation");
  });
});


describe("ClaimLink", () => {
  it("proposes the patient's claims and attaches the approved note to the chosen one", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (url.endsWith("/link")) return json({ claim_ref: "CLM-2", doc_ref: "DOC-CLM-2-D1", sections: 4, attached: false });
      return json({ claims: [
        { claim_ref: "CLM-1", payer: "BUPA", department: null, service_date: "2026-10-20", answered: false, has_note: false, linked: false },
        { claim_ref: "CLM-2", payer: "BUPA", department: null, service_date: "2026-09-01", answered: true, has_note: false, linked: false },
      ] });
    }));
    const onFresh = vi.fn();
    const value = { ...auth(), me: { user: "dr", role: "operator", tenant_id: "h1", products: ["documentation", "recovery"] } };
    render(<MemoryRouter><AuthContext.Provider value={value}><LanguageProvider>
      <ClaimLink encounter={{ ...ENCOUNTER, status: "checked" }} onFresh={onFresh} />
    </LanguageProvider></AuthContext.Provider></MemoryRouter>);
    expect(await screen.findByRole("radio", { name: /CLM-1/ })).toBeChecked(); // the nearest claim is proposed
    expect(screen.getByText("Answered by the payer")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: /CLM-2/ }));
    await userEvent.click(screen.getByRole("button", { name: "Attach to this claim" }));
    expect(await screen.findByText(/Added to the file of/)).toBeInTheDocument(); // answered: kept on file
    expect(JSON.parse(String(calls.find((c) => c.url.endsWith("/link"))!.init!.body))).toEqual({ claim_ref: "CLM-2" });
    expect(onFresh).toHaveBeenCalledWith(expect.objectContaining({ claim_ref: "CLM-2" }));
  });

  it("is not offered to a hospital without claims or recovery", () => {
    const value = { ...auth(), me: { user: "dr", role: "operator", tenant_id: "h1", products: ["documentation"] } };
    const { container } = render(<MemoryRouter><AuthContext.Provider value={value}><LanguageProvider>
      <ClaimLink encounter={{ ...ENCOUNTER, status: "checked" }} onFresh={() => {}} />
    </LanguageProvider></AuthContext.Provider></MemoryRouter>);
    expect(container).toBeEmptyDOMElement();
  });
});
