import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, vi } from "vitest";
import type { Me } from "../shared/api/client";
import { AuthContext, type AuthState } from "../app/auth";
import { SsoCard, SsoReturnPage } from "../app/components/sso/Sso";
import { LoginPage } from "../app/pages/LoginPage";
import { LanguageProvider } from "../shared/i18n";
import { goTo } from "../shared/navigate";

vi.mock("../shared/navigate", () => ({ goTo: vi.fn() }));
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fail = (status: number, code: string) => json({ error: { code, message: code, details: null } }, status);
afterEach(() => { vi.unstubAllGlobals(); vi.mocked(goTo).mockReset(); window.location.hash = ""; });

function auth(me: Partial<Me> | null, over: Partial<AuthState> = {}): AuthState {
  return {
    token: me ? "tok" : null, me: me ? { user: "it.admin", role: "admin", tenant_id: "noor", ...me } : null,
    status: me ? "ready" : "signed_out", ended: null, error: null,
    signIn: async () => {}, signInDemo: async () => {}, signOut: () => {}, ...over,
  };
}

function Where() {
  const { pathname, search } = useLocation();
  return <span data-testid="where">{pathname + search}</span>;
}

function mount(ui: React.ReactNode, path: string, value: AuthState, route = path.split("?")[0]) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthContext.Provider value={value}>
        <LanguageProvider>
          <Routes>
            <Route path={route} element={ui} />
            <Route path="*" element={<Where />} />
          </Routes>
        </LanguageProvider>
      </AuthContext.Provider>
    </MemoryRouter>,
  );
}

function server(routes: Record<string, (body: unknown) => Response>) {
  const calls: { key: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : null;
    calls.push({ key, body });
    return routes[key] ? routes[key](body) : fail(404, "not_found");
  }));
  return calls;
}

describe("signing in with the organization's account", () => {
  it("sends the person to their organization's sign-in", async () => {
    const calls = server({
      "GET /v1/auth/options": () => json({ demo: false }),
      "POST /v1/auth/sso/start": () => json({ url: "https://login.microsoftonline.com/x/authorize?state=s", provider: "entra" }),
    });
    mount(<LoginPage console="app" />, "/login", auth(null));
    await userEvent.click(screen.getByRole("button", { name: "Sign in with your organization's account" }));
    await userEvent.type(screen.getByLabelText("Your work e-mail"), "sara@noor.example");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://login.microsoftonline.com/x/authorize?state=s"));
    expect(calls.find((c) => c.key === "POST /v1/auth/sso/start")!.body).toEqual({ email: "sara@noor.example", console: "app" });
  });

  it("says why when the provider's answer was refused", () => {
    server({ "GET /v1/auth/options": () => json({ demo: false }) });
    mount(<LoginPage console="app" />, "/login?sso=sso_no_account", auth(null));
    expect(screen.getByText(/You have no account here yet/)).toBeInTheDocument();
  });

  it("an unknown code still reads as a failed sign-in", () => {
    server({ "GET /v1/auth/options": () => json({ demo: false }) });
    mount(<LoginPage console="app" />, "/login?sso=<script>", auth(null));
    expect(screen.getByText(/did not complete/)).toBeInTheDocument();
  });

  it("takes the session from the fragment and opens the console it was for", async () => {
    window.location.hash = "#t=sess&e=3600&r=admin&c=admin";
    const startWith = vi.fn(async () => {});
    mount(<SsoReturnPage />, "/sso", auth(null, { startWith }));
    expect(await screen.findByTestId("where")).toHaveTextContent("/admin");
    expect(startWith).toHaveBeenCalledWith({ access_token: "sess", token_type: "bearer", expires_in: 3600, role: "admin", console: "admin" });
    expect(window.location.hash).toBe("");
  });
});

describe("the hospital's admin connects its provider", () => {
  it("connects Microsoft Entra with the hospital's domains", async () => {
    const redirect = "https://teriaq.example/v1/auth/sso/callback";
    const calls = server({
      "GET /v1/admin/sso": () => json({ connection: null, redirect_uri: redirect }),
      "PUT /v1/admin/sso": (b) => json({ connection: { ...(b as object), issuer: "x", has_secret: true, updated_by: "it.admin",
        updated_at: "2026-10-27T08:00:00Z", last_used_at: null, domains: ["noor.example", "noor.sa"] }, redirect_uri: redirect }),
    });
    mount(<SsoCard />, "/admin/security", auth({ console: "admin" }));
    expect(await screen.findByText("Not connected.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(screen.getByLabelText("Redirect address to register at the provider")).toHaveValue(redirect);
    await userEvent.type(screen.getByLabelText("Directory (tenant) ID"), "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b");
    await userEvent.type(screen.getByLabelText("Application (client) ID"), "client-1");
    await userEvent.type(screen.getByLabelText("Client secret"), "s3cret");
    await userEvent.type(screen.getByLabelText("E-mail domains"), "noor.example, noor.sa");
    await userEvent.click(screen.getByRole("checkbox", { name: /Staff must sign in this way/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    const card = await screen.findByRole("region", { name: "Sign-in with the hospital's accounts" });
    expect(await within(card).findByText("Connected: Microsoft Entra ID")).toBeInTheDocument();
    expect(within(card).getByText("staff must use it")).toBeInTheDocument();
    expect(calls.find((c) => c.key === "PUT /v1/admin/sso")!.body).toEqual({
      provider: "entra", directory: "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b", issuer: "", client_id: "client-1", client_secret: "s3cret",
      domains: ["noor.example", "noor.sa"], join: "invited", default_role: "viewer", enforce: true, active: true,
    });
  });
});
