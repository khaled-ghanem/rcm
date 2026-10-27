import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import type { Me, ServiceRoles } from "../shared/api/client";
import { AuthContext, inAdminConsole, isManager, type AuthState } from "../app/auth";
import { ServiceRolesEditor } from "../app/components/admin/ServiceRoles";
import { adminSections } from "../app/pages/admin/AdminLayout";
import { AdminSubscriptionPage } from "../app/pages/admin/AdminSubscriptionPage";
import { OwnerPricingPage } from "../app/pages/owner/OwnerPricingPage";
import { LanguageProvider } from "../shared/i18n";
import { canApprove, canChange, levelIn } from "../shared/roles";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
afterEach(() => { vi.unstubAllGlobals(); });

function auth(me: Partial<Me>): AuthState {
  return { token: "tok", me: { user: "sara", role: "admin", tenant_id: "noor", console: "admin", ...me }, status: "ready", ended: null,
    error: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {} };
}

function mount(ui: React.ReactNode, me: Partial<Me> = {}) {
  return render(<MemoryRouter><AuthContext.Provider value={auth(me)}><LanguageProvider>{ui}</LanguageProvider></AuthContext.Provider></MemoryRouter>);
}

function server(routes: Record<string, (body: unknown) => Response>) {
  const calls: { key: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : null;
    calls.push({ key, body });
    return routes[key] ? routes[key](body) : json({ error: { code: "not_found", message: key } }, 404);
  }));
  return calls;
}

describe("a role in each service", () => {
  it("decides what the app offers", () => {
    const preparer = { user: "p", role: "operator", tenant_id: "t", service_roles: { recovery: "preparer" } } as Me;
    expect(canChange(preparer, "recovery") && !canApprove(preparer, "recovery")).toBe(true);
    expect(levelIn(preparer, "claims")).toBe(-1);  // not theirs
    const coder = { ...preparer, service_roles: { documentation: "coder" } } as Me;
    expect(canChange(coder, "documentation") && !canApprove(coder, "documentation")).toBe(true);
    const older = { user: "o", role: "operator", tenant_id: "t" } as Me;  // a server or account from before service roles
    expect(canApprove(older, "recovery")).toBe(true);
    expect(levelIn({ ...older, role: "viewer" }, "recovery")).toBe(0);
  });

  it("is edited service by service, from a template", async () => {
    let seen: ServiceRoles = {};
    function Host() {
      const [value, setValue] = useState<ServiceRoles>({});
      seen = value;
      return <ServiceRolesEditor idPrefix="t" value={value} onChange={setValue}
        services={[{ service: "recovery", state: "active", seats: null, used: 1 }, { service: "documentation", state: "active", seats: 3, used: 2 }]} />;
    }
    mount(<Host />);
    await userEvent.click(screen.getByRole("button", { name: "Claims officer" }));
    expect(seen).toEqual({ recovery: "preparer" });  // only the organization's services
    await userEvent.selectOptions(screen.getByLabelText(/Clinical Documentation/), "clinician");
    await userEvent.selectOptions(screen.getByLabelText(/Denial Recovery/), "");
    expect(seen).toEqual({ documentation: "clinician" });
    expect(screen.getByText(/2 of 3/)).toBeInTheDocument();
  });

  it("a branch admin's console is people, branches and activity", () => {
    const branchAdmin = { user: "n", role: "branch_admin", tenant_id: "t", console: "admin" } as Me;
    expect(inAdminConsole(branchAdmin) && isManager("branch_admin")).toBe(true);  // they get in through the admin door
    expect(inAdminConsole({ ...branchAdmin, console: "app" }) || inAdminConsole({ ...branchAdmin, role: "operator" })).toBe(false);
    const sections = adminSections({ role: "branch_admin", products: ["recovery", "claims", "prior_auth"] }).map((s) => s.to);
    expect(sections).toEqual(["/admin/users", "/admin/security", "/admin/activity"]);
    expect(adminSections({ role: "admin", products: ["recovery"] }).map((s) => s.to)).toContain("/admin/subscription");
  });
});

describe("the organization's subscription", () => {
  const view = (covered: number[], fourEyes = false) => ({
    kind: "medical_complex", recovery: { four_eyes: fourEyes },
    sites: [{ id: 1, name: "North", active: true }, { id: 2, name: "South", active: true }, { id: 3, name: "Old", active: false }],
    services: [
      { service: "recovery", state: "active", plan: "standard", seats: null, starts_on: "2026-01-01", ends_on: "2027-01-01", grace_until: null,
        days_left: 66, read_only: false, sites_limit: 1, site_ids: covered, covered, people: 4, monthly_price: 4500, billing: "annual" },
      { service: "claims", state: "active", plan: "standard", seats: 5, starts_on: "2026-01-01", ends_on: "2027-01-01", grace_until: null,
        days_left: 66, read_only: false, sites_limit: null, site_ids: null, covered: null, people: 3, monthly_price: null, billing: null },
    ],
  });

  it("shows what was bought and lets the admin choose the branches within it", async () => {
    let covered = [1];
    let eyes = false;
    const calls = server({
      "GET /v1/admin/subscription": () => json(view(covered, eyes)),
      "PUT /v1/admin/subscription/recovery/sites": (b) => { covered = (b as { site_ids: number[] }).site_ids; return json(view(covered, eyes)); },
      "PUT /v1/admin/settings/recovery": (b) => { eyes = (b as { four_eyes: boolean }).four_eyes; return json({ four_eyes: eyes }); },
    });
    mount(<AdminSubscriptionPage />);
    const recovery = await screen.findByRole("region", { name: /Denial Recovery/ });
    expect(within(recovery).getByText("Branches covered: 1 of 1")).toBeInTheDocument();
    expect(within(recovery).getByText(/4,500 a month/)).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: /Claim Check/ })).getByText("Every branch")).toBeInTheDocument();
    await userEvent.click(within(recovery).getByRole("checkbox", { name: "South" }));
    expect(within(recovery).getByText(/Branches in your subscription: 1\./)).toBeInTheDocument();  // two picked, one bought
    expect(within(recovery).getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.click(within(recovery).getByRole("checkbox", { name: "North" }));
    await userEvent.click(within(recovery).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.key === "PUT /v1/admin/subscription/recovery/sites")?.body).toEqual({ site_ids: [2] }));
    await userEvent.click(within(recovery).getByRole("checkbox", { name: /Four eyes/ }));
    await waitFor(() => expect(calls.find((c) => c.key === "PUT /v1/admin/settings/recovery")?.body).toEqual({ four_eyes: true }));
  });

  it("is read-only for a branch admin", async () => {
    server({ "GET /v1/admin/subscription": () => json(view([1])) });
    mount(<AdminSubscriptionPage />, { role: "branch_admin" });
    const recovery = await screen.findByRole("region", { name: /Denial Recovery/ });
    expect(within(recovery).getByRole("checkbox", { name: "North" })).toBeDisabled();
    expect(within(recovery).getByRole("checkbox", { name: /Four eyes/ })).toBeDisabled();
  });
});

describe("the owner's prices", () => {
  it("keeps the price book and prices a selection with its discounts", async () => {
    const book = { currency: "SAR", prices: { recovery: 3000, claims: null }, bundle: [[2, 10]], branches: [[2, 10]], annual: 15 };
    const calls = server({
      "GET /v1/owner/pricing": () => json(book),
      "PUT /v1/owner/pricing": (b) => json(b),
      "POST /v1/owner/pricing/quote": () => json({ currency: "SAR", billing: "annual", bundle_pct: 0, annual_pct: 15, list_monthly: 6000,
        net_monthly: 4845, saving_monthly: 1155, due_per_period: 58140,
        lines: [{ service: "recovery", branches: 2, price_from: 3000, list_monthly: 6000, branches_saving: 300, net_monthly: 4845 }] }),
    });
    mount(<OwnerPricingPage />, { tenant_id: "teriaq", platform_owner: true });
    expect(await screen.findByRole("heading", { name: "Price book" })).toBeInTheDocument();
    await userEvent.type(screen.getAllByLabelText("Claim Check")[0], "2000");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect((calls.find((c) => c.key === "PUT /v1/owner/pricing")?.body as { prices: Record<string, number> }).prices)
      .toMatchObject({ recovery: 3000, claims: 2000 }));
    await userEvent.clear(screen.getByLabelText("Branches for Denial Recovery"));
    await userEvent.type(screen.getByLabelText("Branches for Denial Recovery"), "2");
    await userEvent.click(screen.getByRole("radio", { name: /Paid yearly/ }));
    const quote = await screen.findByTestId("quote");
    expect(within(quote).getAllByText("4,845 SAR").length).toBe(2);  // the line and the total
    expect(within(quote).getByText(/Yearly payment: 15% off/)).toBeInTheDocument();
    expect(within(quote).getByText(/Due for the year: 58,140 SAR/)).toBeInTheDocument();
  });

  it("keeps an extra discount per offer and prices an offer in one click", async () => {
    const book = { currency: "SAR", prices: { recovery: 3000, insights: 1000 }, bundle: [[2, 10]], branches: [[2, 10]], annual: 15,
      offers: { recover: 10, prevent: 0 } };
    const calls = server({
      "GET /v1/owner/pricing": () => json(book),
      "PUT /v1/owner/pricing": (b) => json(b),
      "POST /v1/owner/pricing/quote": () => json({ currency: "SAR", billing: "monthly", bundle_pct: 10, offer: "recover", offer_pct: 10,
        annual_pct: 0, list_monthly: 4000, net_monthly: 3240, saving_monthly: 760, due_per_period: 3240,
        lines: [{ service: "recovery", branches: 1, price_from: 3000, list_monthly: 3000, branches_saving: 0, net_monthly: 2430 },
          { service: "insights", branches: 1, price_from: 1000, list_monthly: 1000, branches_saving: 0, net_monthly: 810 }] }),
    });
    mount(<OwnerPricingPage />, { tenant_id: "teriaq", platform_owner: true });
    const prevent = await screen.findByLabelText(/Prevent: extra % off/);
    expect(screen.getByLabelText(/Recover: extra % off/)).toHaveValue(10);
    await userEvent.clear(prevent);
    await userEvent.type(prevent, "5");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect((calls.find((c) => c.key === "PUT /v1/owner/pricing")?.body as { offers: Record<string, number> }).offers)
      .toEqual({ recover: 10, prevent: 5 }));
    await userEvent.click(screen.getByRole("button", { name: "Price the Recover offer" }));
    expect(screen.getByLabelText("Branches for Denial Recovery")).toHaveValue(1);
    expect(screen.getByLabelText("Branches for Denial Insights")).toHaveValue(1);
    const quote = await screen.findByTestId("quote");
    expect(within(quote).getByText("Recover offer: 10% more")).toBeInTheDocument();
    expect(within(quote).getByText("Bundle discount: 10%")).toBeInTheDocument();
  });
});
