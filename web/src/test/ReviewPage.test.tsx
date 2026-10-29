import { render, screen, within } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { ReviewPage } from "../app/pages/ReviewPage";

const auth = {
  token: "tok",
  me: { user: "op", role: "operator", tenant_id: "demo" },
  status: "ready" as const,
  error: null,
  ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
};

const show = () =>
  render(<AuthContext.Provider value={auth}><LanguageProvider><ReviewPage /></LanguageProvider></AuthContext.Provider>);

afterEach(() => { vi.unstubAllGlobals(); window.localStorage.clear(); });

describe("ReviewPage", () => {
  it("renders the table with localized fields and ltr names", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ names: [
      { field: "payer", name: "BRAND NEW PAYER", lines: 7, first_seen: "2026-10-01T08:00:00+00:00", last_seen: "2026-10-09T10:30:00+00:00" },
      { field: "service", name: "شرح خدمة", lines: 2, first_seen: "2026-10-01T08:00:00+00:00", last_seen: "2026-10-02T11:00:00+00:00" },
    ] }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    show();
    const rows = await screen.findAllByRole("row");
    expect(rows).toHaveLength(3);
    const first = within(rows[1]);
    expect(first.getByText("Payer")).toBeInTheDocument();
    expect(first.getByText("BRAND NEW PAYER").closest("td")).toHaveAttribute("dir", "ltr");
    expect(first.getByText("7")).toBeInTheDocument();
    expect(first.getByText("2026-10-09 10:30")).toBeInTheDocument();
    expect(within(rows[2]).getByText("Service")).toBeInTheDocument();
    const calls = fetchMock.mock.calls as unknown as [string, RequestInit][];
    const [url, init] = calls.find(([u]) => u.startsWith("/v1/review/names"))!; // the saved mappings load beside it
    expect(url).toContain("/v1/review/names?limit=100");
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer tok");
  });

  it("shows a localized empty state", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ names: [] }), { status: 200 })));
    show();
    expect(await screen.findByText(/No unseen names/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows an error state, e.g. a 403 for non-operators", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(
      JSON.stringify({ error: { code: "forbidden", message: "Operator role required" } }), { status: 403 })));
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent("Operator role required");
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("localizes a network failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("down"); }));
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the server");
  });
});
