import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, vi } from "vitest";
import type { Me, MfaChallenge, Session } from "../shared/api/client";
import { AuthContext, type AuthState } from "../app/auth";
import { AccountPage } from "../app/pages/AccountPage";
import { LoginPage } from "../app/pages/LoginPage";
import { AdminSecurityPage } from "../app/pages/admin/AdminSecurityPage";
import { AdminUsersPage } from "../app/pages/admin/AdminUsersPage";
import { LanguageProvider } from "../shared/i18n";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fail = (status: number, code: string) => json({ error: { code, message: code, details: null } }, status);
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const SESSION: Session = { access_token: "session", token_type: "bearer", expires_in: 3600, role: "admin", console: "admin" };
const SETUP = { secret: "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", uri: "otpauth://totp/Teriaq:sara?secret=JBSW", qr: "data:image/svg+xml;charset=utf-8,%3Csvg%2F%3E" };
const CODES = Array.from({ length: 10 }, (_, i) => `abcd${i}-efgh${i}`);

function auth(me: Partial<Me> | null, over: Partial<AuthState> = {}): AuthState {
  return {
    token: me ? "tok" : null, me: me ? { user: "sara", role: "admin", tenant_id: "h1", ...me } : null,
    status: me ? "ready" : "signed_out", ended: null, error: null,
    signIn: async () => {}, signInDemo: async () => {}, signOut: () => {}, ...over,
  };
}

function Where() {
  return <span data-testid="where">{useLocation().pathname}</span>;
}

function mount(ui: React.ReactNode, path: string, value: AuthState) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthContext.Provider value={value}>
        <LanguageProvider>
          <Routes>
            <Route path={path} element={ui} />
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

async function signInWithPassword() {
  await userEvent.type(screen.getByLabelText("User name"), "sara");
  await userEvent.type(screen.getByLabelText("Password"), "a long passphrase");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("the second step of signing in", () => {
  const verify: MfaChallenge = { mfa: "verify", mfa_token: "ticket", expires_in: 300, console: "admin" };

  it("asks for the app's code after the password, then signs in", async () => {
    const calls = server({ "POST /v1/auth/mfa": () => json({ ...SESSION, mfa_used: "otp", recovery_left: 10 }) });
    const startWith = vi.fn(async () => {});
    mount(<LoginPage console="admin" />, "/admin/login", auth(null, { signIn: vi.fn(async () => verify), startWith }));
    await signInWithPassword();
    expect(await screen.findByRole("heading", { name: "Enter your code" })).toBeInTheDocument();
    const field = screen.getByLabelText("Code from the app");
    expect(field).toHaveAttribute("autocomplete", "one-time-code");
    await userEvent.type(field, "12a3 456");  // only digits stay
    expect(field).toHaveValue("123456");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByTestId("where")).toHaveTextContent("/owner");
    expect(calls[0]).toEqual({ key: "POST /v1/auth/mfa", body: { mfa_token: "ticket", code: "123456", remember: false } });
    expect(startWith).toHaveBeenCalledWith(expect.objectContaining({ access_token: "session" }));
  });

  it("trusts the browser for the server's number of days unless the person unticks it", async () => {
    const calls = server({ "POST /v1/auth/mfa": () => json({ ...SESSION, mfa_used: "otp", recovery_left: 10 }) });
    mount(<LoginPage console="app" />, "/login",
      auth(null, { signIn: vi.fn(async () => ({ ...verify, console: "app" as const, trust_days: 30 })), startWith: vi.fn(async () => {}) }));
    await signInWithPassword();
    const trust = await screen.findByRole("checkbox", { name: /Trust this browser for 30 days/ });
    expect(trust).toBeChecked();
    await userEvent.type(screen.getByLabelText("Code from the app"), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(calls.find((c) => c.key === "POST /v1/auth/mfa")?.body).toEqual({ mfa_token: "ticket", code: "123456", remember: true }));
  });

  it("does not offer trust when the server does not", async () => {
    server({});
    mount(<LoginPage console="app" />, "/login", auth(null, { signIn: vi.fn(async () => ({ ...verify, console: "app" as const, trust_days: 0 })) }));
    await signInWithPassword();
    await screen.findByLabelText("Code from the app");
    expect(screen.queryByTestId("mfa-trust")).toBeNull();
  });

  it("takes a recovery code instead, and says how many are left", async () => {
    server({ "POST /v1/auth/mfa": () => json({ ...SESSION, mfa_used: "recovery", recovery_left: 3 }) });
    const startWith = vi.fn(async () => {});
    mount(<LoginPage console="app" />, "/login", auth(null, { signIn: vi.fn(async () => ({ ...verify, console: "app" as const })), startWith }));
    await signInWithPassword();
    await userEvent.click(await screen.findByRole("button", { name: "Use a recovery code instead" }));
    await userEvent.type(screen.getByLabelText("Recovery code"), "abcde-fghjk");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/You have 3 recovery codes left/)).toBeInTheDocument();
    expect(startWith).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    await waitFor(() => expect(startWith).toHaveBeenCalled());
  });

  it("offers to sign in again when the step expired", async () => {
    server({ "POST /v1/auth/mfa": () => fail(401, "mfa_ticket") });
    mount(<LoginPage console="admin" />, "/admin/login", auth(null, { signIn: vi.fn(async () => verify) }));
    await signInWithPassword();
    await userEvent.type(await screen.findByLabelText("Code from the app"), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/This sign-in step has expired/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign in again" }));
    expect(screen.getByLabelText("User name")).toBeInTheDocument();
  });

  it("sets the app up when the organization requires it, and shows the recovery codes once", async () => {
    const calls = server({
      "POST /v1/auth/mfa/setup": () => json(SETUP),
      "POST /v1/auth/mfa/activate": () => json({ recovery_codes: CODES, session: SESSION }),
    });
    const startWith = vi.fn(async () => {});
    mount(<LoginPage console="admin" />, "/admin/login",
      auth(null, { signIn: vi.fn(async () => ({ ...verify, mfa: "enroll" as const })), startWith }));
    await signInWithPassword();
    expect(await screen.findByRole("heading", { name: "Set up two-step sign-in" })).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: "QR code for the authenticator app" })).toHaveAttribute("src", expect.stringMatching(/^data:image\/svg\+xml/));
    expect(screen.getByTestId("mfa-secret")).toHaveTextContent("JBSW Y3DP EHPK 3PXP");
    await userEvent.type(screen.getByLabelText("Code from the app"), "654321");
    await userEvent.click(screen.getByRole("button", { name: "Confirm and turn on" }));
    const list = await screen.findByTestId("recovery-codes");
    expect(within(list).getAllByRole("listitem")).toHaveLength(10);
    const go = screen.getByRole("button", { name: "Continue" });
    expect(go).toBeDisabled();  // only once the codes are saved
    await userEvent.click(screen.getByRole("checkbox", { name: "I have saved these codes" }));
    await userEvent.click(go);
    await waitFor(() => expect(startWith).toHaveBeenCalledWith(SESSION));
    expect(calls.find((c) => c.key === "POST /v1/auth/mfa/activate")!.body).toEqual({ mfa_token: "ticket", code: "654321", remember: false });
  });
});

describe("My account", () => {
  it("turns two-step sign-in on from the account page", async () => {
    let enabled = false;
    const calls = server({
      "GET /v1/me/mfa": () => json({ enabled, required: false, enabled_at: enabled ? "2026-10-27T08:00:00Z" : null, recovery_left: enabled ? 10 : 0 }),
      "POST /v1/me/mfa/setup": () => json(SETUP),
      "POST /v1/me/mfa/activate": () => { enabled = true; return json({ recovery_codes: CODES }); },
    });
    mount(<AccountPage />, "/account", auth({ role: "operator", mfa: { enabled: false, required: false } }));
    expect(await screen.findByText("Off")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Turn on two-step sign-in" }));
    await userEvent.type(await screen.findByLabelText("Code from the app"), "111222");
    await userEvent.click(screen.getByRole("button", { name: "Confirm and turn on" }));
    await userEvent.click(await screen.findByRole("checkbox", { name: "I have saved these codes" }));
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(await screen.findByText(/On since/)).toBeInTheDocument();
    expect(screen.getByText("Recovery codes left: 10")).toBeInTheDocument();
    expect(calls.find((c) => c.key === "POST /v1/me/mfa/activate")!.body).toEqual({ code: "111222" });
  });

  it("cannot turn off what the organization requires, but can make new recovery codes", async () => {
    const calls = server({
      "GET /v1/me/mfa": () => json({ enabled: true, required: true, enabled_at: "2026-10-27T08:00:00Z", recovery_left: 2 }),
      "POST /v1/me/mfa/recovery-codes": () => json({ recovery_codes: CODES }),
    });
    mount(<AccountPage />, "/account", auth({ mfa: { enabled: true, required: true } }));
    expect(await screen.findByText("required for you")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "New recovery codes" }));
    await userEvent.type(screen.getByLabelText("Code from the app"), "333444");
    const renew = screen.getAllByRole("button", { name: "New recovery codes" });
    await userEvent.click(renew[renew.length - 1]);
    expect(await screen.findByTestId("recovery-codes")).toBeInTheDocument();
    expect(calls.find((c) => c.key === "POST /v1/me/mfa/recovery-codes")!.body).toEqual({ code: "333444" });
  });

  it("says a demo has no account of its own", () => {
    mount(<AccountPage />, "/account", auth({ user: "demo:abc", mfa: null }));
    expect(screen.getByText(/has no account of its own/)).toBeInTheDocument();
  });
});

describe("the hospital's administration", () => {
  it("requires two-step sign-in of everyone", async () => {
    const settings = { network: { mode: "off" }, support: { allowed: false, until: null, open_now: false }, address: null,
      mfa: { policy: "admins", people: 5, enabled: 2, missing: 1 } };
    const calls = server({
      "GET /v1/admin/settings": () => json(settings),
      "GET /v1/admin/sites": () => json({ sites: [], address: null }),
      "GET /v1/admin/support-sessions": () => json({ sessions: [] }),
      "PUT /v1/admin/settings/mfa": () => json({ ...settings, mfa: { policy: "all", people: 5, enabled: 2, missing: 3 } }),
    });
    mount(<AdminSecurityPage />, "/admin/security", auth({ console: "admin" }));
    const card = await screen.findByRole("region", { name: "Two-step sign-in" });
    expect(within(card).getByText(/2 of 5 people use it/)).toHaveTextContent("1 will set it up at their next sign-in");
    await userEvent.click(within(card).getByRole("radio", { name: /Everyone/ }));
    await waitFor(() => expect(calls.find((c) => c.key === "PUT /v1/admin/settings/mfa")?.body).toEqual({ policy: "all" }));
  });

  it("resets the two-step sign-in of someone who lost their phone, after asking", async () => {
    const users = [
      { id: 1, username: "sara", display_name: "Sara", role: "admin", active: true, created_by: "x", created_at: "2026-10-24T08:00:00Z", last_login_at: null, mfa: true },
      { id: 2, username: "ali", display_name: "Ali", role: "admin", active: true, created_by: "x", created_at: "2026-10-24T08:00:00Z", last_login_at: null, mfa: true },
      { id: 3, username: "nurse", display_name: "Nurse", role: "operator", active: true, created_by: "x", created_at: "2026-10-24T08:00:00Z", last_login_at: null, mfa: false },
    ];
    const calls = server({
      "GET /v1/admin/users": () => json({ users }),
      "GET /v1/admin/sites": () => json({ sites: [], address: null }),
      "GET /v1/admin/invitations": () => json({ invitations: [] }),
      "GET /v1/admin/api-keys": () => json({ keys: [] }),
      "POST /v1/admin/users/2/mfa/reset": () => json({ ...users[1], mfa: false }),
    });
    const ask = vi.spyOn(window, "confirm").mockReturnValue(true);
    mount(<AdminUsersPage />, "/admin/users", auth({ user: "sara", console: "admin" }));
    const table = await screen.findByTestId("accounts");
    expect(within(table).getAllByText("Two-step")).toHaveLength(2);
    const resets = within(table).getAllByRole("button", { name: "Reset two-step" });
    expect(resets).toHaveLength(1);  // never one's own, never someone without it
    await userEvent.click(resets[0]);
    expect(ask).toHaveBeenCalledWith(expect.stringContaining("Ali"));
    await waitFor(() => expect(calls.some((c) => c.key === "POST /v1/admin/users/2/mfa/reset")).toBe(true));
  });
});
