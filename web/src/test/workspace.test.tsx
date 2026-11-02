import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import type { Me } from "../shared/api/client";
import { AuthContext, type AuthState } from "../app/auth";
import { WorkspacePage } from "../app/pages/WorkspacePage";
import { LanguageProvider } from "../shared/i18n";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
afterEach(() => vi.unstubAllGlobals());

function mount(me: Partial<Me>) {
  const value: AuthState = {
    token: "tok", me: { user: "sara", name: "Sara Ahmed", role: "operator", tenant_id: "h1", tenant_name: "Doha Clinic", ...me },
    status: "ready", ended: null, error: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
  };
  return render(<MemoryRouter><AuthContext.Provider value={value}><LanguageProvider><WorkspacePage /></LanguageProvider></AuthContext.Provider></MemoryRouter>);
}

describe("WorkspacePage", () => {
  it("lists the person's services, each with one sentence on what waits there, and no figures in boxes", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url.startsWith("/v1/recovery/triage")) {
        return json({ summary: { items: 12, claims: 9, at_stake: 48250, close_owners: {}, buckets: {
          ready: { items: 5, claims: 4, at_stake: 1 }, document: { items: 3, claims: 3, at_stake: 1 },
          close: { items: 4, claims: 2, at_stake: 1 }, review: { items: 0, claims: 0, at_stake: 0 } } },
          lines: [], total: 12, payers: [], synthetic: false });
      }
      if (url.startsWith("/v1/claims")) return json({ total: 4, claims: [] });
      if (url === "/v1/dictation/encounters") return json({ encounters: [{ status: "draft" }, { status: "draft" }, { status: "checked" }] });
      return json({ error: { code: "not_found", message: url } }, 404);
    }));
    mount({ products: ["recovery", "claims", "documentation"] });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Workspace");  // no greeting
    const recovery = screen.getByTestId("ws-recovery");
    expect(await within(recovery).findByText("Denied lines: 12 · ready to send: 5 · waiting for one paper: 3")).toBeInTheDocument();
    expect(within(recovery).getByRole("link")).toHaveAttribute("href", "/recovery");
    expect(await within(screen.getByTestId("ws-claims")).findByText("Unbilled claims to check: 4")).toBeInTheDocument();
    expect(await within(screen.getByTestId("ws-documentation")).findByText("Waiting for a doctor's approval: 2")).toBeInTheDocument();
    expect(screen.queryByTestId("ws-insights")).toBeNull(); // not this person's
    expect(document.querySelector(".kpis, .ws-money, .ws-figure")).toBeNull();
  });

  it("a row that cannot load says so and leaves the others", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (url.startsWith("/v1/claims")
      ? json({ total: 0, claims: [] }) : json({ error: { code: "internal_error", message: "x" } }, 500))));
    mount({ products: ["recovery", "claims"] });
    expect(await within(screen.getByTestId("ws-recovery")).findByText(/Could not load this now/)).toBeInTheDocument();
    expect(await screen.findByText("No unbilled claims loaded.")).toBeInTheDocument();
  });

  it("someone with no open service is told why", () => {
    mount({ products: [] });
    expect(screen.getByRole("heading", { level: 1, name: "No service is open for your account" })).toBeInTheDocument();
  });
});
