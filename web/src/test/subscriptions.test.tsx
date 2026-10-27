import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import type { Me, SubscriptionState } from "../shared/api/client";
import { AuthContext, type AuthState } from "../app/auth";
import { SubscriptionBanner, urgentSubscription } from "../app/components/SubscriptionBanner";
import { LanguageProvider } from "../shared/i18n";
import { OwnerTenantsPage } from "../app/pages/admin/OwnerTenantsPage";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
afterEach(() => { vi.unstubAllGlobals(); window.sessionStorage.clear(); });

function auth(me: Partial<Me>): AuthState {
  return {
    token: "tok", me: { user: "khaled", role: "admin", tenant_id: "teriaq", ...me }, status: "ready", ended: null, error: null,
    signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
  };
}

function mount(ui: React.ReactNode, value: AuthState) {
  return render(
    <MemoryRouter><AuthContext.Provider value={value}><LanguageProvider>{ui}</LanguageProvider></AuthContext.Provider></MemoryRouter>,
  );
}

const sub = (over: Partial<SubscriptionState>): SubscriptionState => ({
  service: "claims", state: "active", plan: "standard", seats: null, starts_on: "2026-01-01", ends_on: "2026-11-05",
  grace_until: "2026-11-19", days_left: 9, read_only: false, ...over,
});

describe("SubscriptionBanner", () => {
  it("speaks first of a service in its grace days, then of the one ending soonest", () => {
    expect(urgentSubscription([sub({ days_left: 40 })], ["claims"])).toBeNull();
    expect(urgentSubscription([sub({ days_left: 9 }), sub({ service: "recovery", days_left: 3 })], ["claims", "recovery"])?.service).toBe("recovery");
    expect(urgentSubscription([sub({ days_left: 3 }), sub({ service: "insights", state: "grace", read_only: true })], ["claims", "insights"])?.service).toBe("insights");
    expect(urgentSubscription([sub({ days_left: 3 })], ["recovery"])).toBeNull(); // not a service this person uses
  });

  it("says when the subscription ends, and can be hidden for the session", async () => {
    mount(<SubscriptionBanner />, auth({ products: ["claims"], subscriptions: [sub({ days_left: 9 })] }));
    expect(screen.getByRole("status")).toHaveTextContent(/Claim Check: your subscription ends in 9 days/);
    await userEvent.click(screen.getByRole("button", { name: "Hide" }));
    expect(screen.queryByRole("status")).toBeNull();
  });
});

describe("OwnerTenantsPage", () => {
  const tenants = [
    { id: "teriaq", name: "Teriaq", created_at: "2026-10-01T00:00:00Z", platform: true, legacy: true, services: [], people: 1,
      admins: [{ username: "khaled", display_name: "Khaled", has_email: true }], usage: { files: 0, claims: 0, packages: 0, dictations: 0 } },
    { id: "doha-clinic", name: "Doha Clinic", created_at: "2026-10-20T00:00:00Z", platform: false, legacy: false, people: 4,
      admins: [{ username: "doha.admin", display_name: "Dr. Admin", has_email: false }], usage: { files: 2, claims: 120, packages: 9, dictations: 3 },
      services: [
        { ...sub({ days_left: 9 }), grace_days: 14, note: "INV-2026-014", suspended: false },
        { ...sub({ service: "recovery", state: "grace", ends_on: "2026-10-20", days_left: -6, read_only: true }), grace_days: 14, note: "", suspended: false },
      ] },
  ];

  it("lists each hospital with its services' states, what needs the owner, and the way to its own page", async () => {
    const withModel = [tenants[0], { ...tenants[1], model: { own: false, version: null, candidate: true, passed: true } }];
    vi.stubGlobal("fetch", vi.fn(async () => json({ tenants: withModel, today: "2026-10-27" })));
    mount(<OwnerTenantsPage />, auth({ console: "admin", platform_owner: true }));
    const list = await screen.findByTestId("tenants");
    const doha = within(list).getByRole("article", { name: "Doha Clinic" });
    expect(within(doha).getByText("Grace (read-only)")).toBeInTheDocument();
    expect(within(doha).getByText(/An administrator has no e-mail/)).toBeInTheDocument();
    expect(within(doha).getByText("A trained model beat the general one")).toBeInTheDocument();
    expect(within(doha).getByRole("link", { name: /Open the organization/ })).toHaveAttribute("href", "/owner/hospitals/doha-clinic");
    expect(screen.getByText("Ending within 30 days").nextSibling).toHaveTextContent("1");
    // the platform's own tenant is listed but is not a hospital to manage
    expect(within(within(list).getByRole("article", { name: "Teriaq" })).queryByRole("link")).toBeNull();
  });

  it("creates a hospital and invites its first admin by e-mail (nobody else ever knows the password)", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    const invitation = { id: 7, email: "it@wakra.example", display_name: "", role: "admin", services: null, sites: null, prefix: "tq_inv_abcd",
      state: "pending", expires_at: "2026-11-03T00:00:00Z", created_by: "teriaq:khaled", created_at: "2026-10-27T00:00:00Z", accepted_at: null };
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (init?.method === "POST") {
        return json({ ...tenants[1], id: "wakra", name: "Al Wakra Hospital", invitation: { invitation, token: "tq_inv_secret", link: null, mailed: false } }, 201);
      }
      return json({ tenants, today: "2026-10-27" });
    }));
    mount(<OwnerTenantsPage />, auth({ console: "admin", platform_owner: true }));
    await screen.findByTestId("tenants");
    await userEvent.click(screen.getByRole("button", { name: "New organization" }));
    await userEvent.type(screen.getByLabelText("Organization name"), "Al Wakra Hospital");
    await userEvent.type(screen.getByLabelText("Organization code"), "wakra");
    expect(screen.queryByLabelText(/password/i)).toBeNull();
    await userEvent.type(screen.getByLabelText("E-mail"), "it@wakra.example");
    await userEvent.click(screen.getByRole("checkbox", { name: /Claim Check/ }));
    await userEvent.click(screen.getByRole("button", { name: "Create the organization" }));
    expect(await screen.findByText(/Al Wakra Hospital is ready/)).toBeInTheDocument();
    expect(screen.getByText(/Send this link to it@wakra.example/)).toBeInTheDocument();
    expect((screen.getByLabelText("Invitation link") as HTMLInputElement).value).toMatch(/\/invite\/tq_inv_secret$/);
    const made = JSON.parse(String(calls.find((c) => c.init?.method === "POST")!.init!.body));
    expect(made.id).toBe("wakra");
    expect(made.admin).toEqual({ email: "it@wakra.example" });
    expect(made.services.map((s: { service: string }) => s.service)).toEqual(["recovery", "claims"]);
  });
});
