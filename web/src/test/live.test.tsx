import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import { AuthContext } from "../app/auth";
import { LanguageProvider } from "../shared/i18n";
import { ApiKeysPanel } from "../app/components/admin/ApiKeysPanel";
import { LivePage } from "../app/pages/LivePage";

const auth = (role = "admin") => ({
  token: "tok", me: { user: "ad", role, tenant_id: "h1", products: ["prior_auth", "claims"] }, status: "ready" as const, error: null, ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
});
const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers });

afterEach(() => { vi.unstubAllGlobals(); window.localStorage.clear(); });

const mount = (role = "admin") =>
  render(<MemoryRouter><AuthContext.Provider value={auth(role)}><LanguageProvider><LivePage /></LanguageProvider></AuthContext.Provider></MemoryRouter>);

describe("LivePage", () => {
  it("creates a key in the admin console, shows it once, and the console sends a request with it", async () => {
    const keys: unknown[] = [];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/v1/admin/api-keys" && init?.method === "POST") {
        const row = { id: 1, name: "HIS", prefix: "tq_live_abcd", role: "operator", created_by: "ad", created_at: "2026-10-23T10:00:00Z", last_used_at: null, revoked_at: null };
        keys.push(row);
        return json({ ...row, key: "tq_live_abcdefgh" }, 201);
      }
      if (url === "/v1/admin/sites") return json({ sites: [] });
      if (url === "/v1/admin/api-usage") return json({ period: "2026-11", services: [] });
      if (url === "/v1/admin/api-keys") return json({ keys });
      if (url.startsWith("/v1/score")) return json({ lines: [{ line_id: "1", light: "yellow", p_cut: 0.42, explanation: { headline: "Likely cut" } }] }, 200, { "X-Response-Time-Ms": "41.2" });
      return json({ error: { code: "not_found", message: url } }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    const admin = render(<MemoryRouter><AuthContext.Provider value={auth("admin")}><LanguageProvider><ApiKeysPanel /></LanguageProvider></AuthContext.Provider></MemoryRouter>);
    const panel = await screen.findByTestId("live-keys");
    await userEvent.type(within(panel).getByLabelText("Name"), "HIS");
    fireEvent.change(within(panel).getByLabelText("Key expires on"), { target: { value: "2027-01-01" } });
    await userEvent.click(within(panel).getByRole("button", { name: "Create a key" }));
    expect(await screen.findByTestId("live-new-key")).toHaveTextContent("tq_live_abcdefgh");
    admin.unmount();
    mount();
    await userEvent.type(screen.getByLabelText("API key (optional)"), "tq_live_abcdefgh");
    expect(screen.getByLabelText("API key (optional)")).toHaveAttribute("type", "password");
    expect(screen.getByTestId("live-curl")).not.toHaveTextContent("tq_live_abcdefgh");
    await userEvent.click(screen.getByTestId("live-send"));
    const result = await screen.findByTestId("live-result");
    expect(result).toHaveTextContent("Status 200 · server 41 ms");
    expect(result).toHaveTextContent("Likely cut");
    const call = fetchMock.mock.calls.find(([u]) => String(u).startsWith("/v1/score"));
    expect((call?.[1]?.headers as Record<string, string>)["X-API-Key"]).toBe("tq_live_abcdefgh");
    await waitFor(() => expect(JSON.parse(String(call?.[1]?.body)).tenant_id).toBe("h1"));
  });

  it("keeps key management out of the service (it lives in the admin console)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ keys: [] })));
    mount("operator");
    expect(await screen.findByTestId("live-console")).toBeInTheDocument();
    expect(screen.queryByTestId("live-keys")).toBeNull();
  });

  it("a sample case fills the request and clears the last answer", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ keys: [] })));
    mount("operator");
    await userEvent.click(await screen.findByRole("radio", { name: "MRI with no complaint" }));
    const request = screen.getByLabelText("Request (JSON)") as HTMLTextAreaElement;
    expect(request.value).toContain("FMXRAY1131");
    expect(JSON.parse(request.value).tenant_id).toBe("h1");
    expect(screen.getAllByText("not documented", { selector: "dd" })).toHaveLength(2);  // no diagnosis, no complaint
  });
});
