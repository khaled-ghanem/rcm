import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { PrivacyPanel } from "../app/components/workspace/PrivacyPanel";
import ControlApp, { amountMinor } from "../control/App";

const auth = { token: "synthetic", me: { user: "ad", role: "admin", tenant_id: "h1", platform_owner: true }, status: "ready" as const, error: null, ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {} };
const reply = (body: unknown) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
const money = { currency: "SAR", period: "2026-11", contracted_mrr_minor: 10000, invoiced_minor: 5000, collected_minor: 2000, outstanding_minor: 3000, recorded_costs_minor: 1000, net_cash_minor: 1000 };
function mount(element: React.ReactNode) {
  localStorage.setItem("rcm.lang", "en");
  return render(<MemoryRouter><LanguageProvider><AuthContext.Provider value={auth}>{element}</AuthContext.Provider></LanguageProvider></MemoryRouter>);
}
afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); });

it("does not offer execution or erasure completion before identity verification", async () => {
  const fetcher = vi.fn(async (url: string, _init?: RequestInit) => reply(url.endsWith("policy") ? { policy: null } : { requests: [{ id: "one", kind: "delete", subject_hint: "***1234", state: "pending", due_on: "2026-11-30", summary: {} }] }));
  vi.stubGlobal("fetch", fetcher); mount(<PrivacyPanel />);
  expect(await screen.findByRole("button", { name: "Record identity verification" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Execute approved request" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Record completion of external erasure" })).toBeNull();
  expect(fetcher.mock.calls.every(([, init]) => !init || (init as RequestInit).method !== "POST")).toBe(true);
});

it("loads API usage for the selected month instead of reusing the latest customer snapshot", async () => {
  const fetcher = vi.fn(async (url: string) => {
    if (url.includes("/overview")) return reply({ finance: money, deployments: [], customers: 1, alerts: [], notifications: { configured: false, pending: 0 } });
    if (url.includes("/customers")) return reply({ customers: [{ id: "c1", deployment_id: "d1", tenant_id: "h1", name: "Hospital", members: 1, subscriptions: [], activation: [], usage: { period: "2026-11", services: [{ service: "claims", used: 999 }] } }] });
    if (url.includes("/finance")) return reply({ summary: money, invoices: [], contracts: [], costs: [] });
    if (url.includes("/usage")) return reply({ usage: [{ customer_id: "c1", period: "2026-10", service: "claims", used: 42, reserved: 0, completed_requests: 21, monthly_limit: 100 }] });
    return reply({ events: [] });
  });
  vi.stubGlobal("fetch", fetcher); mount(<ControlApp />);
  await screen.findByText(/External notifications are not configured/);
  fireEvent.click(screen.getByRole("button", { name: "API usage" }));
  const month = screen.getByLabelText("Month");
  fireEvent.change(month, { target: { value: "2026-10" } });
  await waitFor(() => expect(fetcher.mock.calls.some(([url]) => url === "/v1/control/usage?period=2026-10")).toBe(true));
  expect(within(screen.getByRole("table")).getByText("42")).toBeInTheDocument();
  expect(within(screen.getByRole("table")).queryByText("999")).toBeNull();
});

it("converts Arabic and English money into exact minor units and refuses invalid inputs", () => {
  expect(amountMinor("١٢.٣٤")).toBe(1234); expect(amountMinor("0.01")).toBe(1);
  for (const value of ["0", "-1", "1.234", "1e5", "Infinity", "9007199254740992"]) expect(amountMinor(value)).toBeNull();
});
