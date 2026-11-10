import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { AuthContext } from "../app/auth";
import ControlApp from "../control/App";
import { subscriptionState } from "../control/Entitlements";
import { ar, en } from "../control/words";
import { LanguageProvider } from "../shared/i18n";

const SECRET = "tq_pa_SYNTHETICsecretKEYshownONCE0000";
const owner = { token: "synthetic", me: { user: "ad", role: "admin", tenant_id: "teriaq", platform_owner: true }, status: "ready" as const,
  error: null, ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {} };
const money = { currency: "SAR", period: "2026-11", contracted_mrr_minor: 0, invoiced_minor: 0, collected_minor: 0, outstanding_minor: 0, recorded_costs_minor: 0, net_cash_minor: 0 };
const org = { id: "o1", tenant_id: "hospital-a", name: "Synthetic Hospital", kind: "hospital", status: "active", created_at: "2026-11-01T10:00:00Z" };
const key = { id: "k1", organization_id: "o1", service: "prior_auth", name: "HIS", prefix: "tq_pa_ABCDEF", role: "operator",
  expires_at: "2027-02-01T00:00:00Z", revoked_at: null, provider_id: null, created_by: "ad", created_at: "2026-11-01T10:00:00Z" };
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function control(auth = owner, keys: unknown[] = []) {
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST" && url === "/v1/control/api-keys") return reply({ ...key, id: "k2", key: SECRET }, 201);
    if (url.includes("/overview")) return reply({ finance: money, deployments: [], customers: 0, alerts: [], notifications: { configured: true, pending: 0 } });
    if (url.includes("/customers")) return reply({ customers: [] });
    if (url.includes("/finance")) return reply({ summary: money, invoices: [], contracts: [], costs: [] });
    if (url.includes("/usage")) return reply({ usage: [] });
    if (url.includes("/organizations")) return reply({ organizations: [org] });
    if (url.includes("/subscriptions")) return reply({ subscriptions: [] });
    if (url.includes("/api-keys")) return reply({ keys });
    return reply({ events: [] });
  });
  vi.stubGlobal("fetch", fetcher);
  localStorage.setItem("rcm.lang", "en");
  render(<MemoryRouter><LanguageProvider><AuthContext.Provider value={auth}><ControlApp /></AuthContext.Provider></LanguageProvider></MemoryRouter>);
  return fetcher;
}

afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); });

it("shows a new key once and drops it when the dialog closes", async () => {
  const fetcher = control();
  fireEvent.click(await screen.findByRole("button", { name: "Organizations and keys" }));
  fireEvent.click(await screen.findByRole("button", { name: "Issue key" }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Hospital HIS" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  const shown = await screen.findByDisplayValue(SECRET);
  expect(shown).toBeInTheDocument();
  expect(screen.getByText(/It will not be shown again/)).toBeInTheDocument();
  const posted = fetcher.mock.calls.find(([url, init]) => url === "/v1/control/api-keys" && init?.method === "POST");
  expect(JSON.parse(String(posted?.[1]?.body))).toMatchObject({ organization_id: "o1", service: "prior_auth", name: "Hospital HIS" });
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  await waitFor(() => expect(screen.queryByDisplayValue(SECRET)).toBeNull());
  expect(document.body.innerHTML).not.toContain(SECRET);
  expect(JSON.stringify({ ...localStorage })).not.toContain(SECRET);
});

it("refuses to revoke a key without a reason", async () => {
  const fetcher = control(owner, [key]);
  fireEvent.click(await screen.findByRole("button", { name: "Organizations and keys" }));
  fireEvent.click(await screen.findByRole("button", { name: "Revoke key" }));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Write a reason of at least 8 characters.")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Why is this key revoked?"), { target: { value: "short" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(fetcher.mock.calls.some(([url]) => String(url).endsWith("/revoke"))).toBe(false);
});

it("keeps the English and Arabic word lists in step", () => {
  expect(Object.keys(ar).sort()).toEqual(Object.keys(en).sort());
  for (const value of Object.values(ar)) expect(value.trim()).not.toBe("");
});

it("shows no Control page to a session that is not the owner's", async () => {
  const fetcher = control({ ...owner, me: { ...owner.me, platform_owner: false } });
  expect(await screen.findByText("This account cannot open the operator platform.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Organizations and keys" })).toBeNull();
  expect(fetcher).not.toHaveBeenCalled();
});

it("computes a subscription's state from its terms as the deployments do", () => {
  const terms = { status: "active" as const, starts_on: "2026-01-01", ends_on: "2026-06-30", grace_days: 14 };
  expect(subscriptionState(terms, "2026-03-01")).toBe("active");
  expect(subscriptionState(terms, "2026-07-10")).toBe("grace");
  expect(subscriptionState(terms, "2026-07-20")).toBe("expired");
  expect(subscriptionState(terms, "2025-12-01")).toBe("scheduled");
  expect(subscriptionState({ ...terms, status: "trial" }, "2026-03-01")).toBe("trial");
  expect(subscriptionState({ ...terms, status: "cancelled" }, "2026-03-01")).toBe("cancelled");
});
