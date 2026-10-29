import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { MappingPanel, SavedMappings } from "../app/components/MappingPanel";
import type { UnresolvedName } from "../shared/api/client";

const authFor = (role: string) => ({
  token: "tok", me: { user: "u", role, tenant_id: "demo" }, status: "ready" as const, error: null, ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
});
const wrap = (ui: React.ReactNode, role = "operator") =>
  render(<AuthContext.Provider value={authFor(role)}><LanguageProvider>{ui}</LanguageProvider></AuthContext.Provider>);

const unresolved: UnresolvedName[] = [
  { field: "service", name: "Complete blood count", lines: 12, suggestions: ["CBC WITH AUTOMATED DIFFERENTIAL"] },
  { field: "payer", name: "Some new payer", lines: 3, suggestions: [] },
];

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

afterEach(() => vi.unstubAllGlobals());

describe("MappingPanel", () => {
  it("lists every unresolved name with its count and presets the first suggestion", () => {
    wrap(<MappingPanel unresolved={unresolved} onScore={() => {}} />);
    const rows = screen.getAllByTestId("mapping-row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText("Complete blood count")).toBeInTheDocument();
    expect(within(rows[0]).getByText("12")).toBeInTheDocument();
    expect(within(rows[0]).getByRole("combobox")).toHaveValue("CBC WITH AUTOMATED DIFFERENTIAL");
    expect(within(rows[1]).getByRole("combobox")).toHaveValue("");
    expect(screen.getByText(/marked Not assessed/)).toBeInTheDocument();
  });

  it("saves one mapping and marks the row saved; the save button needs a target", async () => {
    const fetchMock = vi.fn(async () => json(200, { id: 1, field: "service", source: "Complete blood count", target: "CBC WITH AUTOMATED DIFFERENTIAL" }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<MappingPanel unresolved={unresolved} onScore={() => {}} />);
    const rows = screen.getAllByTestId("mapping-row");
    expect(within(rows[1]).getByRole("button", { name: /Save mapping/ })).toBeDisabled();
    await userEvent.click(within(rows[0]).getByRole("button", { name: /Save mapping/ }));
    await waitFor(() => expect(within(rows[0]).getByText("Saved")).toBeInTheDocument());
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/v1/mapping");
    expect(init.method).toBe("PUT");
    expect(JSON.parse(String(init.body))).toEqual({ field: "service", source: "Complete blood count", target: "CBC WITH AUTOMATED DIFFERENTIAL" });
  });

  it("shows the server's message and keeps the row editable when saving fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(422, { error: { code: "invalid_alias", message: "the target is not a name the model knows" } })));
    wrap(<MappingPanel unresolved={unresolved} onScore={() => {}} />);
    const row = screen.getAllByTestId("mapping-row")[0];
    await userEvent.click(within(row).getByRole("button", { name: /Save mapping/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("the target is not a name the model knows");
    expect(within(row).getByRole("button", { name: /Save mapping/ })).toBeEnabled();
  });

  it("viewers see the table read-only, with no inputs or save buttons", () => {
    wrap(<MappingPanel unresolved={unresolved} onScore={() => {}} />, "viewer");
    expect(screen.getByText(/Only operators can save mappings/)).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", { name: /Save mapping/ })).toBeNull();
    expect(screen.getAllByTestId("mapping-row")).toHaveLength(2);
  });

  it("Score the file calls back, and is disabled while busy", async () => {
    const onScore = vi.fn();
    const { rerender } = wrap(<MappingPanel unresolved={unresolved} onScore={onScore} />);
    await userEvent.click(screen.getByRole("button", { name: "Score the file" }));
    expect(onScore).toHaveBeenCalledTimes(1);
    rerender(<AuthContext.Provider value={authFor("operator")}><LanguageProvider><MappingPanel unresolved={unresolved} onScore={onScore} busy /></LanguageProvider></AuthContext.Provider>);
    expect(screen.getByRole("button", { name: "Score the file" })).toBeDisabled();
  });
});

describe("SavedMappings", () => {
  const aliases = [{ id: 7, field: "payer", source: "Typed", target: "BUPA ARABIA" }];

  it("lists saved mappings and deletes one", async () => {
    const fetchMock = vi.fn(async (_u: string, init?: RequestInit) =>
      init?.method === "DELETE" ? json(200, { status: "deleted" }) : json(200, { aliases }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<SavedMappings />);
    expect(await screen.findByText("Typed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Delete mapping for Typed/ }));
    await waitFor(() => expect(screen.getByText("No saved mappings.")).toBeInTheDocument());
    expect(String(fetchMock.mock.calls[1][0])).toBe("/v1/mapping/7");
  });

  it("viewers cannot delete", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(200, { aliases })));
    wrap(<SavedMappings />, "viewer");
    await screen.findByText("Typed");
    expect(screen.queryByRole("button", { name: /Delete/ })).toBeNull();
  });

  it("is left out entirely when the list cannot be loaded", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(500, { error: { code: "x", message: "boom" } })));
    const { container } = wrap(<SavedMappings />);
    await waitFor(() => expect(container.querySelector(".saved-mappings")).toBeNull());
  });
});
