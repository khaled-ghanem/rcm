import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { BulkDrop } from "../app/components/claims/BulkDrop";

/* A folder of papers dropped at once (C10): the server matches and reads; a paper that could belong to two lines is
 * placed by the person, sent again to the line chosen. */

const auth = {
  token: "tok", me: { user: "clerk", role: "operator", tenant_id: "h1" }, status: "ready" as const, error: null, ended: null,
  signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
};
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => window.localStorage.setItem("rcm.lang", "en"));
afterEach(() => { vi.unstubAllGlobals(); window.localStorage.clear(); });

describe("the bulk drop", () => {
  it("reads the sure matches and lets the person place the doubtful one", async () => {
    const done = {
      status: "done", papers: 2,
      summary: { read: 1, ambiguous: 1, unmatched: 0, unreadable: 0, not_needed: 0, enough: 1, papers: 2 },
      results: [
        { file: "CLM-7_note.pdf", status: "read", by: "claim", claim_ref: "CLM-7", item_seq: 1, sufficient: true, candidates: [], scan: null },
        { file: "CLM-9.pdf", status: "ambiguous", by: "claim", claim_ref: null, item_seq: null, sufficient: null, scan: null,
          candidates: [{ claim_ref: "CLM-9", item_seq: 1, doc_type: "operative_report", service_name: "KNEE ARTHROSCOPY", service_date: "2026-10-12" },
            { claim_ref: "CLM-9", item_seq: 2, doc_type: "lab_result", service_name: "CBC", service_date: "2026-10-12" }] },
      ],
    };
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/v1/recovery/papers/bulk") && init?.method === "POST") return json({ job: "j1", papers: 2, status: "running" }, 202);
      if (url === "/v1/recovery/papers/bulk/j1") return json(done);
      if (url === "/v1/recovery/claims/CLM-9/items/2/evaluate") return json({ sufficient: false });
      return json({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    const onDone = vi.fn();
    render(<MemoryRouter><AuthContext.Provider value={auth}><LanguageProvider><BulkDrop onDone={onDone} /></LanguageProvider></AuthContext.Provider></MemoryRouter>);
    const files = [new File(["note"], "CLM-7_note.pdf", { type: "application/pdf" }), new File(["x"], "CLM-9.pdf", { type: "application/pdf" })];
    await userEvent.upload(screen.getByTestId("drop-input"), files);
    expect(await screen.findByTestId("drop-summary")).toHaveTextContent("2 papers: 1 read on their lines (1 enough), 1 for you to place");
    const sent = fetchMock.mock.calls.find(([u, i]) => String(u).startsWith("/v1/recovery/papers/bulk") && i?.method === "POST")?.[1]?.body as FormData;
    expect(sent.getAll("files")).toHaveLength(2);
    const list = screen.getByTestId("drop-list");
    expect(list).toHaveTextContent("Pick the line");
    await userEvent.click(within(list).getByRole("button", { name: /Claim CLM-9, item 2/ }));
    await waitFor(() => expect(list).toHaveTextContent("Read on claim CLM-9: not enough yet."));
    const placed = fetchMock.mock.calls.find(([u]) => String(u).endsWith("/items/2/evaluate"))?.[1]?.body as FormData;
    expect((placed.get("file") as File).name).toBe("CLM-9.pdf");
    expect(onDone).toHaveBeenCalled();
  });
});
