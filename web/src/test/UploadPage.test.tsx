import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { UploadPage } from "../app/pages/UploadPage";

const auth = {
  token: "tok",
  me: { user: "dev", role: "admin", tenant_id: "demo" },
  status: "ready" as const,
  error: null,
  ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
};

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function Landed() {
  return <p data-testid="landed">{useLocation().pathname}</p>;
}

const DONE = () => screen.findByTestId("landed");

function setup() {
  return render(
    <AuthContext.Provider value={auth}>
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route path="/" element={<UploadPage pollMs={10} />} />
          <Route path="/batches/:id" element={<Landed />} />
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  );
}

const CLEAN_CHECK = { total_lines: 10, matched_lines: 0, unresolved: [] };

const file = () => new File(["a,b"], "claims.csv", { type: "text/csv" });

afterEach(() => vi.unstubAllGlobals());

describe("UploadPage", () => {
  it("uploads, polls until done, then opens the result page", async () => {
    const statuses = ["running", "done"];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("/v1/mapping/check")) return json(200, CLEAN_CHECK);
      if (url.includes("/v1/mapping")) return json(200, { aliases: [] });
      if (url.includes("/v1/batches?lang=") && init?.method === "POST") return json(202, { batch_id: "b1", status: "queued" });
      const status = statuses.shift() ?? "done";
      return json(200, { batch_id: "b1", status, rows_total: 10, rows_done: status === "done" ? 10 : 4, error: null, filename: "claims.csv" });
    });
    vi.stubGlobal("fetch", fetchMock);
    setup();

    await userEvent.upload(screen.getByTestId("file-input"), file());
    expect(await DONE()).toBeInTheDocument();
    expect(screen.getByTestId("landed")).toHaveTextContent("/batches/b1");
    const call = fetchMock.mock.calls.find(([url]) => String(url).includes("/v1/batches?lang=en"))!;
    expect((call[1]!.headers as Headers).get("Authorization")).toBe("Bearer tok");
    expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(4);
  });

  it("shows the server error when the upload is rejected", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(413, { error: { code: "payload_too_large", message: "File is larger than 50 MB" } })));
    setup();
    await userEvent.upload(screen.getByTestId("file-input"), file());
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("File is larger than 50 MB"));
    expect(screen.queryByTestId("landed")).toBeNull();
  });

  it("shows the failure message when the batch fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === "POST"
        ? json(202, { batch_id: "b2", status: "queued" })
        : json(200, { batch_id: "b2", status: "failed", rows_total: null, rows_done: null, error: "Missing column: payer", filename: "claims.csv" })));
    setup();
    await userEvent.upload(screen.getByTestId("file-input"), file());
    expect(await screen.findByRole("alert")).toHaveTextContent("Missing column: payer");
  });
});

describe("UploadPage: name check before scoring", () => {
  const UNRESOLVED = {
    total_lines: 10, matched_lines: 4,
    unresolved: [{ field: "service", name: "Complete blood count", lines: 6, suggestions: ["CBC WITH AUTOMATED DIFFERENTIAL"] }],
  };

  function router(check: () => Response, extra: string[] = []) {
    return vi.fn(async (url: string, init?: RequestInit) => {
      extra.push(`${init?.method ?? "GET"} ${url}`);
      if (url.includes("/v1/mapping/check")) return check();
      if (url.includes("/v1/mapping")) return json(200, { aliases: [] });
      if (url.includes("/v1/batches?lang=") && init?.method === "POST") return json(202, { batch_id: "b1", status: "queued" });
      return json(200, { batch_id: "b1", status: "done", rows_total: 10, rows_done: 10, error: null, filename: "claims.csv" });
    });
  }

  it("shows the mapping panel instead of scoring when names are unresolved, then scores on request", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", router(() => json(200, UNRESOLVED), calls));
    setup();
    await userEvent.upload(screen.getByTestId("file-input"), file());
    expect(await screen.findByTestId("mapping-panel")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST /v1/batches"))).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Score the file" }));
    expect(await DONE()).toBeInTheDocument();
    expect(calls.filter((c) => c.startsWith("POST /v1/batches"))).toHaveLength(1);
  });

  it("scores straight away and says how many lines were matched when nothing is unresolved", async () => {
    vi.stubGlobal("fetch", router(() => json(200, { total_lines: 10, matched_lines: 4, unresolved: [] })));
    setup();
    await userEvent.upload(screen.getByTestId("file-input"), file());
    expect(await DONE()).toBeInTheDocument();
    expect(screen.queryByTestId("mapping-panel")).toBeNull();
    expect(screen.getByTestId("landed")).toHaveTextContent("/batches/b1");
  });

  it.each([
    ["409 no name list", () => json(409, { error: { code: "no_reference", message: "no list" } })],
    ["500 server error", () => json(500, { error: { code: "internal_error", message: "boom" } })],
    ["malformed body", () => json(200, { unexpected: true })],
  ])("the check is advisory: %s falls through to a normal upload", async (_name, check) => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", router(check, calls));
    setup();
    await userEvent.upload(screen.getByTestId("file-input"), file());
    expect(await DONE()).toBeInTheDocument();
    expect(screen.queryByTestId("mapping-panel")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(calls.filter((c) => c.startsWith("POST /v1/batches"))).toHaveLength(1);
  });
});

describe("UploadPage: recent files", () => {
  it("lists tenant history with status chips and links to each result page", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url.includes("/v1/mapping")) return json(200, { aliases: [] });
      return json(200, { batches: [
        { batch_id: "b9", filename: "march.xlsx", status: "done", rows_total: 1200, created_at: "2026-03-05T10:00:00Z" },
        { batch_id: "b8", filename: "feb.csv", status: "failed", rows_total: null, created_at: "2026-02-05T10:00:00Z" },
      ] });
    }));
    setup();
    const items = await screen.findAllByTestId("recent-item");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("march.xlsx");
    expect(items[0].querySelector('[data-testid="status-chip"]')).toHaveTextContent("Ready");
    expect(items[1].querySelector('[data-testid="status-chip"]')).toHaveTextContent("Failed");
    expect(screen.getByRole("link", { name: "Open results for march.xlsx" })).toHaveAttribute("href", "/batches/b9");
  });

  it("shows an empty message when nothing was checked yet", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (url.includes("/v1/mapping") ? json(200, { aliases: [] }) : json(200, { batches: [] }))));
    setup();
    expect(await screen.findByText(/No files checked yet/)).toBeInTheDocument();
  });
});
