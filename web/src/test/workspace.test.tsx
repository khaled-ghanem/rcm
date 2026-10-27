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
  it("shows each of the person's services with what it has waiting, and the money", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url.startsWith("/v1/recovery/queue")) {
        return json({ total: 12, at_stake: 48250, payers: [], claims: [{ claim_ref: "C1", deadline: "2026-11-03" }] });
      }
      if (url === "/v1/recovery/summary") return json({ packages: { draft: 3 }, expected_recovery: 20000, recovered: 9100 });
      if (url.startsWith("/v1/claims")) return json({ total: 4, claims: [] });
      if (url === "/v1/dictation/encounters") return json({ encounters: [{ status: "draft" }, { status: "draft" }, { status: "checked" }] });
      return json({ error: { code: "not_found", message: url } }, 404);
    }));
    mount({ products: ["recovery", "claims", "documentation"] });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/Good (morning|evening), Sara/);
    const recovery = await screen.findByRole("article", { name: "Denial Recovery" });
    expect(await within(recovery).findByText("denied claims to recover")).toBeInTheDocument();
    expect(within(recovery).getByText("12")).toBeInTheDocument();
    expect(within(recovery).getByText("packages await your approval").previousSibling).toHaveTextContent("3");
    expect(within(recovery).getByText(/Nearest filing deadline/)).toBeInTheDocument();
    expect(within(recovery).getByRole("link", { name: /Open the recovery queue/ })).toHaveAttribute("href", "/recovery");
    const claims = screen.getByRole("article", { name: "Claim Check" });
    expect(await within(claims).findByText("claims waiting to be checked")).toBeInTheDocument();
    const doc = screen.getByRole("article", { name: /Clinical Documentation/ });
    expect((await within(doc).findByText("forms await a doctor's approval")).previousSibling).toHaveTextContent("2");
    const money = screen.getByRole("region", { name: "The money" });
    expect(within(money).getByText("recovered so far").previousSibling).toHaveTextContent("9,100");
    expect(screen.queryByRole("article", { name: "Denial Insights" })).toBeNull(); // not this person's
  });

  it("a card that cannot load says so and leaves the others", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (url.startsWith("/v1/claims")
      ? json({ total: 0, claims: [] }) : json({ error: { code: "internal_error", message: "x" } }, 500))));
    mount({ products: ["recovery", "claims"] });
    const recovery = await screen.findByRole("article", { name: "Denial Recovery" });
    expect(await within(recovery).findByText(/Could not load this now/)).toBeInTheDocument();
    expect(await screen.findByText("No claim is waiting to be checked.")).toBeInTheDocument();
  });

  it("someone with no open service is told why", () => {
    mount({ products: [] });
    expect(screen.getByRole("heading", { level: 1, name: "No service is open for your account" })).toBeInTheDocument();
  });
});
