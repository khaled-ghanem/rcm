import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { AdminDemosPage } from "../app/pages/admin/AdminDemosPage";
import ControlApp from "../control/App";
import { LanguageProvider } from "../shared/i18n";

// The owner's demo keys in Control (issue, show once, revoke with a reason), and the demo's own page that defers to it.
const SECRET = "tq_demo_SYNTHETICsecretKEYshownONCE000";
const owner = { token: "synthetic", me: { user: "ad", role: "admin", tenant_id: "teriaq", platform_owner: true }, status: "ready" as const,
  error: null, ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {} };
const money = { currency: "SAR", period: "2026-11", contracted_mrr_minor: 0, invoiced_minor: 0, collected_minor: 0, outstanding_minor: 0, recorded_costs_minor: 0, net_cash_minor: 0 };
const invite = { id: "d1", name: "Dr Sara", organization: "Doha Clinic", email: "sara@clinic.example", prefix: "tq_demo_ABCD", state: "active",
  expires_at: "2099-01-01T00:00:00Z", revoked_at: null, revoked_reason: null, created_by: "ad", created_at: "2026-11-01T10:00:00Z" };
const demoNode = (over: Record<string, unknown> = {}) => ({ id: "n1", name: "Demo", environment: "demo", product: "suite", region: "unverified",
  console_url: null, last_seen: null, stale: true, enabled: true, snapshot: {}, entitlements_pulled_at: null, ...over });
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function control(nodes: unknown[], invites: unknown[] = [invite], lang = "en") {
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST" && url === "/v1/control/demo-invites") return reply({ ...invite, id: "d2", name: "Mr Ali", key: SECRET }, 201);
    if (init?.method === "POST" && url.endsWith("/revoke")) return reply({ ...invite, state: "revoked" });
    if (url === "/v1/control/demo-invites") return reply({ invites });
    if (url.includes("/overview")) return reply({ finance: money, deployments: nodes, customers: 0, alerts: [], notifications: { configured: true, pending: 0 } });
    if (url.includes("/customers")) return reply({ customers: [] });
    if (url.includes("/finance")) return reply({ summary: money, invoices: [], contracts: [], costs: [] });
    if (url.includes("/usage")) return reply({ usage: [] });
    if (url.includes("/organizations")) return reply({ organizations: [] });
    if (url.includes("/subscriptions")) return reply({ subscriptions: [] });
    if (url.includes("/api-keys")) return reply({ keys: [] });
    return reply({ events: [] });
  });
  vi.stubGlobal("fetch", fetcher);
  localStorage.setItem("rcm.lang", lang);
  render(<MemoryRouter><LanguageProvider><AuthContext.Provider value={owner}><ControlApp /></AuthContext.Provider></LanguageProvider></MemoryRouter>);
  return fetcher;
}

afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); });

const open = async (name = "Demo keys") => fireEvent.click(await screen.findByRole("button", { name }));

it("lists the keys without their hash, issues one, shows it once and drops it when the dialog closes", async () => {
  const fetcher = control([demoNode({ entitlements_pulled_at: "2026-11-11T10:00:00Z" })]);
  await open();
  expect(await screen.findByText("Dr Sara")).toBeInTheDocument();
  expect(screen.getByText("tq_demo_ABCD")).toBeInTheDocument();
  expect(screen.getByText(/The demo last pulled its keys/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Issue a demo key" }));
  fireEvent.change(screen.getByLabelText("Prospect"), { target: { value: "Mr Ali" } });
  fireEvent.change(screen.getByLabelText(/Days it works/), { target: { value: "14" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByDisplayValue(SECRET)).toBeInTheDocument();
  expect(screen.getByText(/It will not be shown again/)).toBeInTheDocument();
  const posted = fetcher.mock.calls.find(([url, init]) => url === "/v1/control/demo-invites" && init?.method === "POST");
  expect(JSON.parse(String(posted?.[1]?.body))).toEqual({ name: "Mr Ali", organization: "", email: "", days: 14 });
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  await waitFor(() => expect(screen.queryByDisplayValue(SECRET)).toBeNull());
  expect(document.body.innerHTML).not.toContain(SECRET);
  expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain(SECRET);
});

it("revokes a key only with a reason of 8 characters or more", async () => {
  const fetcher = control([demoNode()]);
  await open();
  fireEvent.click(await screen.findByRole("button", { name: "Revoke key" }));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Write a reason of at least 8 characters.")).toBeInTheDocument();
  expect(fetcher.mock.calls.some(([url]) => String(url).endsWith("/revoke"))).toBe(false);
  fireEvent.change(screen.getByLabelText("Why is this key revoked?"), { target: { value: "The prospect asked us to stop" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(fetcher.mock.calls.some(([url]) => url === "/v1/control/demo-invites/d1/revoke")).toBe(true));
  const call = fetcher.mock.calls.find(([url]) => url === "/v1/control/demo-invites/d1/revoke");
  expect(JSON.parse(String(call?.[1]?.body))).toEqual({ reason: "The prospect asked us to stop" });
});

it("says whether the demo is registered and has pulled its keys", async () => {
  control([demoNode()]);
  await open();
  expect(await screen.findByText(/has not pulled its keys from Control yet/)).toBeInTheDocument();
});

it("says so when no deployment is registered as the demo", async () => {
  control([demoNode({ environment: "production" })]);
  await open();
  expect(await screen.findByText(/No deployment is registered as the demo/)).toBeInTheDocument();
});

it("is in Arabic too", async () => {
  control([demoNode({ entitlements_pulled_at: "2026-11-11T10:00:00Z" })], [invite], "ar");
  await open("مفاتيح العرض التجريبي");
  expect(await screen.findByText("Dr Sara")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "إصدار مفتاح عرض تجريبي" })).toBeInTheDocument();
  expect(screen.getByText(/آخر مرة سحب فيها العرض مفاتيحه/)).toBeInTheDocument();
});

function demoPage(managed: boolean, lang = "en") {
  vi.stubGlobal("fetch", vi.fn(async () => reply({ invites: [{ ...invite, id: 1, uses: 2, last_used_at: null }], demo_tenant: "sandbox", managed_by_control: managed })));
  localStorage.setItem("rcm.lang", lang);
  const admin = { ...owner, me: { user: "sara", role: "admin", tenant_id: "teriaq", console: "admin" as const } };
  render(<MemoryRouter><LanguageProvider><AuthContext.Provider value={admin}><AdminDemosPage /></AuthContext.Provider></LanguageProvider></MemoryRouter>);
}

it("the demo's own page says keys are issued in Control and offers neither making nor revoking", async () => {
  demoPage(true);
  const note = await screen.findByTestId("demo-managed");
  expect(note).toHaveTextContent("issued and revoked in Teriaq Control");
  expect(await screen.findByTestId("demo-invites")).toHaveTextContent("Dr Sara");
  expect(screen.queryByRole("button", { name: "Make the key" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Revoke" })).toBeNull();
});

it("the demo's own page keeps its form and revoke button when it does not pull from Control", async () => {
  demoPage(false);
  expect(await screen.findByTestId("demo-invites")).toHaveTextContent("Dr Sara");
  expect(screen.queryByTestId("demo-managed")).toBeNull();
  expect(screen.getByRole("button", { name: "Make the key" })).toBeInTheDocument();
  expect(within(screen.getByTestId("demo-invites")).getByRole("button", { name: "Revoke" })).toBeInTheDocument();
});

it("the demo's own page says it in Arabic", async () => {
  demoPage(true, "ar");
  expect(await screen.findByTestId("demo-managed")).toHaveTextContent("ترياق للإدارة");
});
