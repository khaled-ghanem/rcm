import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, vi } from "vitest";
import type { Me, Session } from "../shared/api/client";
import { AuthContext, type AuthState } from "../app/auth";
import { InvitePage, SupportStartPage } from "../app/pages/InvitePage";
import { AdminActivityPage, AdminSecurityPage } from "../app/pages/admin/AdminSecurityPage";
import { AdminHome } from "../app/pages/admin/AdminLayout";
import { OwnerHospitalPage } from "../app/pages/owner/OwnerPages";
import { LanguageProvider } from "../shared/i18n";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fail = (status: number, code: string, message = code) => json({ error: { code, message, details: null } }, status);
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); window.location.hash = ""; });

function auth(me: Partial<Me> | null, over: Partial<AuthState> = {}): AuthState {
  return {
    token: me ? "tok" : null, me: me ? { user: "khaled", role: "admin", tenant_id: "h1", ...me } : null,
    status: me ? "ready" : "signed_out", ended: null, error: null,
    signIn: async () => {}, signInDemo: async () => {}, signOut: () => {}, ...over,
  };
}

function Where() {
  const { pathname } = useLocation();
  return <span data-testid="where">{pathname}</span>;
}

function mount(ui: React.ReactNode, path: string, value: AuthState, route = "*") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthContext.Provider value={value}>
        <LanguageProvider>
          <Routes>
            <Route path={route} element={ui} />
            <Route path="/admin" element={<Where />} />
            <Route path="/" element={<Where />} />
          </Routes>
        </LanguageProvider>
      </AuthContext.Provider>
    </MemoryRouter>,
  );
}

/** Answers by "METHOD path"; every call is recorded with its parsed body. */
function server(routes: Record<string, (body: unknown) => Response>) {
  const calls: { key: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : null;
    calls.push({ key, body });
    const answer = routes[key] ?? routes[key.replace(/\?.*$/, "")];
    return answer ? answer(body) : fail(404, "not_found", key);
  }));
  return calls;
}

describe("InvitePage", () => {
  const preview = { hospital: "Doha Clinic", email: "sara.k@doha.example", display_name: "Sara K", role: "operator", state: "pending", expires_at: "2026-11-03T00:00:00Z" };

  it("lets the invited person choose their own user name and password, then signs them in", async () => {
    const session: Session = { access_token: "new", token_type: "bearer", expires_in: 3600, role: "operator", console: "app" };
    const calls = server({
      "GET /v1/auth/invitations/tq_inv_abc": () => json(preview),
      "POST /v1/auth/invitations/tq_inv_abc": () => json({ ...session, account: { id: 9, username: "sara.k" } }, 201),
    });
    const startWith = vi.fn(async () => {});
    mount(<InvitePage />, "/invite/tq_inv_abc", auth(null, { startWith }), "/invite/:token");
    expect(await screen.findByText(/You are invited to Doha Clinic as Staff/)).toBeInTheDocument();
    expect(screen.getByLabelText("User name")).toHaveValue("sara.k");
    const join = screen.getByRole("button", { name: "Create my account" });
    await userEvent.type(screen.getByLabelText("Password"), "a strong passphrase");
    await userEvent.type(screen.getByLabelText("Password again"), "a strong passphrasx");
    expect(screen.getByText("The two passwords are not the same.")).toBeInTheDocument();
    expect(join).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("Password again"));
    await userEvent.type(screen.getByLabelText("Password again"), "a strong passphrase");
    await userEvent.click(join);
    expect(await screen.findByTestId("where")).toHaveTextContent(/^\/$/);
    expect(calls.find((c) => c.key.startsWith("POST"))!.body).toEqual({ username: "sara.k", password: "a strong passphrase", display_name: "Sara K" });
    expect(startWith).toHaveBeenCalledWith(expect.objectContaining({ access_token: "new" }));
  });

  it("says when the invitation was already used, and offers no form", async () => {
    server({ "GET /v1/auth/invitations/tq_inv_old": () => json({ ...preview, state: "accepted" }) });
    mount(<InvitePage />, "/invite/tq_inv_old", auth(null), "/invite/:token");
    expect(await screen.findByRole("alert")).toHaveTextContent(/already used/);
    expect(screen.queryByLabelText("Password")).toBeNull();
  });

  it("says when the link is not valid at all", async () => {
    server({ "GET /v1/auth/invitations/nope": () => fail(404, "invalid_invitation", "This invitation link is not valid") });
    mount(<InvitePage />, "/invite/nope", auth(null), "/invite/:token");
    expect(await screen.findByText("This invitation link is not valid.")).toBeInTheDocument();
  });
});

describe("SupportStartPage", () => {
  it("takes the session from the address's fragment, removes it at once and opens the hospital's admin console", async () => {
    window.location.hash = "#t=support.token&e=1800";
    const startSupport = vi.fn(async () => {});
    mount(<SupportStartPage />, "/support", auth(null, { startSupport }), "/support");
    expect(await screen.findByTestId("where")).toHaveTextContent("/admin");
    expect(startSupport).toHaveBeenCalledWith("support.token", 1800);
    expect(window.location.hash).toBe("");
  });

  it("refuses an address without a session", async () => {
    const startSupport = vi.fn(async () => {});
    mount(<SupportStartPage />, "/support", auth(null, { startSupport }), "/support");
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be opened/);
    expect(startSupport).not.toHaveBeenCalled();
  });
});

describe("AdminSecurityPage", () => {
  const settings = { network: { mode: "off" }, support: { allowed: false, until: null, open_now: false }, address: "203.0.113.9",
    mfa: { policy: "admins", people: 3, enabled: 1, missing: 1 } };

  it("adds a branch with the admin's own address, refuses a lock-out and allows support", async () => {
    const calls = server({
      "GET /v1/admin/settings": () => json(settings),
      "GET /v1/admin/sites": () => json({ sites: [], address: "203.0.113.9" }),
      "GET /v1/admin/support-sessions": () => json({ sessions: [] }),
      "POST /v1/admin/sites": (b) => json({ id: 1, active: true, created_at: "2026-10-27T00:00:00Z", ...(b as object) }, 201),
      "PUT /v1/admin/settings/network": () => fail(409, "network_lockout", "Enforcing now would refuse your own address"),
      "PUT /v1/admin/settings/support": (b) => json({ ...settings, support: { ...(b as object), open_now: true } }),
    });
    mount(<AdminSecurityPage />, "/admin/security", auth({ console: "admin" }));
    expect(await screen.findByText("No branches yet.")).toBeInTheDocument();
    expect(screen.getByText("203.0.113.9")).toBeInTheDocument();

    const branches = screen.getByRole("region", { name: "Branches" });
    await userEvent.click(within(branches).getByRole("button", { name: "Add a branch" }));
    await userEvent.type(within(branches).getByLabelText("Branch name"), "Main campus");
    await userEvent.click(within(branches).getByRole("button", { name: "Add my current address (203.0.113.9)" }));
    expect(within(branches).getByLabelText("Network address ranges")).toHaveValue("203.0.113.9");
    await userEvent.click(within(branches).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.key === "POST /v1/admin/sites")).toBe(true));
    expect(calls.find((c) => c.key === "POST /v1/admin/sites")!.body).toEqual({ name: "Main campus", city: "", timezone: "Asia/Riyadh", ip_ranges: ["203.0.113.9"] });

    const network = screen.getByRole("region", { name: "Sign-in from your networks only" });
    await userEvent.click(within(network).getByRole("radio", { name: /Enforce/ }));
    expect(within(network).getByText(/Add the branches' address ranges first/)).toBeInTheDocument();
    await userEvent.click(within(network).getByRole("button", { name: "Save" }));
    expect(await within(network).findByText(/This would refuse your own address/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Allow support access" }));
    await waitFor(() => expect(calls.find((c) => c.key === "PUT /v1/admin/settings/support")?.body).toEqual({ allowed: true, until: null }));
  });

  it("hides the support card from a support session (support never grants itself access)", async () => {
    server({
      "GET /v1/admin/settings": () => json(settings),
      "GET /v1/admin/sites": () => json({ sites: [], address: null }),
    });
    mount(<AdminSecurityPage />, "/admin/security", auth({ console: "admin", support: { session_id: 3, ends_at: "2026-10-27T12:00:00Z", reason: "setup" } }));
    expect(await screen.findByText("No branches yet.")).toBeInTheDocument();
    expect(screen.queryByText("Teriaq support access")).toBeNull();
  });
});

describe("AdminHome in a support session", () => {
  it("offers only the administration: no uploads of the hospital's files, no dictation samples", () => {
    const support = { session_id: 3, ends_at: "2026-10-27T12:00:00Z", reason: "setup" };
    const { unmount } = mount(<AdminHome />, "/admin/home", auth({ console: "admin" }));
    expect(screen.queryByRole("link", { name: /Upload/ })).toBeNull();  // files go to each service's own intake
    expect(screen.getByRole("link", { name: /samples/i })).toBeInTheDocument();
    unmount();
    mount(<AdminHome />, "/admin/home", auth({ console: "admin", support }));
    expect(screen.getByRole("link", { name: /Branches & security/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Upload/ })).toBeNull();
    expect(screen.queryByRole("link", { name: /samples/i })).toBeNull();
  });
});

describe("AdminActivityPage", () => {
  it("says each act in words, names Teriaq's people and support sessions, and pages back", async () => {
    const event = (id: number, over: object = {}) => ({ id, at: "2026-10-27T08:00:00Z", user: "khaled", action: "signed_in_app", object_type: "user", object_id: "khaled", ip: "10.1.2.3", detail: null, ...over });
    const page = [
      event(100, { user: "teriaq:owner", action: "network_mode", detail: { mode: "monitor" } }),
      event(99, { user: "support:3", action: "support_change", object_id: "/v1/admin/sites", detail: { method: "POST" } }),
      ...Array.from({ length: 48 }, (_, i) => event(98 - i)),
    ];
    const calls = server({
      "GET /v1/admin/audit?limit=50": () => json({ events: page }),
      "GET /v1/admin/audit?limit=50&before=51": () => json({ events: [event(50, { action: "invitation_accepted", user: "sara.k" })] }),
    });
    mount(<AdminActivityPage />, "/admin/activity", auth({ console: "admin" }));
    const table = await screen.findByTestId("audit");
    expect(within(table).getByText("Teriaq (owner)")).toBeInTheDocument();
    expect(within(table).getByText("Network check set")).toBeInTheDocument();
    expect(within(table).getByText(/Monitor/)).toBeInTheDocument();
    expect(within(table).getByText("Teriaq support session")).toBeInTheDocument();
    expect(within(table).getByText("POST /v1/admin/sites")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show older" }));
    expect(await within(table).findByText("Invitation accepted")).toBeInTheDocument();
    expect(calls.map((c) => c.key)).toContain("GET /v1/admin/audit?limit=50&before=51");
    expect(screen.queryByRole("button", { name: "Show older" })).toBeNull();
  });
});

describe("OwnerHospitalPage", () => {
  const hospital = {
    id: "doha-clinic", name: "Doha Clinic", created_at: "2026-10-20T00:00:00Z", platform: false, legacy: false, people: 4,
    admins: [{ username: "doha.admin", display_name: "Dr. Admin", has_email: true }], usage: { files: 2, claims: 120, packages: 9, dictations: 3 },
    services: [{ service: "claims", state: "active", plan: "standard", seats: null, starts_on: "2026-01-01", ends_on: "2026-11-05",
      grace_until: "2026-11-19", days_left: 9, read_only: false, grace_days: 14, note: "INV-2026-014", suspended: false }],
    settings: { network: { mode: "enforce" }, support: { allowed: true, until: "2026-11-30", open_now: true },
      mfa: { policy: "admins", people: 4, enabled: 1, missing: 0 } },
    sites: [{ id: 1, name: "Main campus", city: "Doha", timezone: "Asia/Qatar", ip_ranges: ["10.1.0.0/16"], active: true, created_at: "2026-10-20T00:00:00Z" }],
    invitations: [], support_sessions: [],
  };
  const metrics = (pr: number) => ({ pr_auc: pr, roc_auc: 0.84, ece: 0.012, recall_at_p70: 0.55, lift_top_decile: 3.4 });
  const model = {
    own: false, production: null, candidate: { full: "v2" }, previous: null, report: null,
    summary: { passed: true, reasons: [], held_out_lines: 42000, candidate: "v2", candidate_metrics: metrics(0.712), general_metrics: metrics(0.683) },
    runs: [{ id: 4, filename: "history-2025.csv", rows: 52000, status: "uploaded", uploaded_by: "doha.admin", created_at: "2026-10-26T10:00:00Z",
      started_at: null, finished_at: null, error: null, report: null }],
  };
  const base = "/v1/owner/tenants/doha-clinic";
  const owner = () => auth({ console: "admin", platform_owner: true, tenant_id: "teriaq" });
  const routes = (): Record<string, (body: unknown) => Response> => ({
    [`GET ${base}`]: () => json(hospital),
    [`GET ${base}/model`]: () => json(model),
  });

  it("changes a subscription's dates from the hospital's own page", async () => {
    const calls = server({ ...routes(), [`PUT ${base}/services/claims`]: (b) => json({ ...hospital.services[0], ...(b as object) }) });
    mount(<OwnerHospitalPage />, "/owner/hospitals/doha-clinic", owner(), "/owner/hospitals/:id");
    expect(await screen.findByRole("heading", { level: 1, name: "Doha Clinic" })).toBeInTheDocument();
    expect(screen.getByText(/9 days left/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Change" }));
    const ends = screen.getByLabelText("Ends on");
    await userEvent.clear(ends);
    await userEvent.type(ends, "2027-11-05");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.key === `PUT ${base}/services/claims`)).toBe(true));
    expect(calls.find((c) => c.key === `PUT ${base}/services/claims`)!.body).toMatchObject({ ends_on: "2027-11-05", note: "INV-2026-014", grace_days: 14 });
  });

  it("trains on an uploaded history and serves the model that beat the general one", async () => {
    const calls = server({
      ...routes(),
      [`POST ${base}/training`]: () => json({ run_id: 4, status: "training" }, 202),
      [`POST ${base}/model/promote`]: () => json({ own: true, production: { full: "v2" }, candidate: { full: "v2" }, previous: null, report: null }),
    });
    mount(<OwnerHospitalPage />, "/owner/hospitals/doha-clinic", owner(), "/owner/hospitals/:id");
    await userEvent.click(await screen.findByRole("tab", { name: "Model" }));
    expect(await screen.findByText("A trained model beat the general one")).toBeInTheDocument();
    expect(screen.getByText(/latest 42,000 lines/)).toBeInTheDocument();
    expect(screen.getByText("71.2%")).toBeInTheDocument();
    const runs = screen.getByTestId("runs");
    expect(within(runs).getByText("Waiting for training")).toBeInTheDocument();
    await userEvent.click(within(runs).getByRole("button", { name: "Train" }));
    await waitFor(() => expect(calls.find((c) => c.key === `POST ${base}/training`)?.body).toEqual({ run_id: 4 }));
    await userEvent.click(screen.getByRole("button", { name: "Serve it to this hospital" }));
    await waitFor(() => expect(calls.some((c) => c.key === `POST ${base}/model/promote`)).toBe(true));
  });

  it("turns the network check off in an emergency (the owner is never refused)", async () => {
    const calls = server({ ...routes(), [`PUT ${base}/network`]: () => json(hospital.settings) });
    mount(<OwnerHospitalPage />, "/owner/hospitals/doha-clinic", owner(), "/owner/hospitals/:id");
    await userEvent.click(await screen.findByRole("tab", { name: "Branches & network" }));
    expect(screen.getByText("10.1.0.0/16")).toBeInTheDocument();
    await userEvent.click(within(screen.getByRole("radiogroup")).getByRole("radio", { name: /Off/ }));
    await userEvent.click(screen.getByRole("button", { name: "Turn off now (emergency)" }));
    await waitFor(() => expect(calls.find((c) => c.key === `PUT ${base}/network`)?.body).toEqual({ mode: "off" }));
  });

  it("opens a support session with a reason, in a new tab that carries the session only in its fragment", async () => {
    const opened = vi.spyOn(window, "open").mockImplementation(() => null);
    const calls = server({
      ...routes(),
      [`POST ${base}/support`]: (b) => json({ id: 3, opened_by: "teriaq:khaled", started_at: "2026-10-27T08:00:00Z", ends_at: "2026-10-27T08:30:00Z",
        ended_at: null, ended_by: null, active: true, ...(b as object), access_token: "sup.tok", expires_in: 1800 }, 201),
    });
    mount(<OwnerHospitalPage />, "/owner/hospitals/doha-clinic", owner(), "/owner/hospitals/:id");
    await userEvent.click(await screen.findByRole("tab", { name: "Support" }));
    expect(screen.getByText(/allows support sessions until/)).toBeInTheDocument();
    const open = screen.getByRole("button", { name: "Open a support session" });
    expect(open).toBeDisabled(); // a reason first
    await userEvent.type(screen.getByLabelText("Reason (the hospital sees it)"), "help set up the branches");
    await userEvent.selectOptions(screen.getByLabelText("For"), "30");
    await userEvent.click(open);
    await waitFor(() => expect(opened).toHaveBeenCalled());
    expect(calls.find((c) => c.key === `POST ${base}/support`)!.body).toEqual({ reason: "help set up the branches", minutes: 30 });
    expect(String(opened.mock.calls[0][0])).toMatch(/\/support#t=sup\.tok&e=1800$/);
  });

  it("offers no support session while the hospital does not allow one", async () => {
    server({ ...routes(), [`GET ${base}`]: () => json({ ...hospital, settings: { ...hospital.settings, support: { allowed: false, until: null, open_now: false } } }) });
    mount(<OwnerHospitalPage />, "/owner/hospitals/doha-clinic", owner(), "/owner/hospitals/:id");
    await userEvent.click(await screen.findByRole("tab", { name: "Support" }));
    expect(screen.getByText(/does not allow support sessions now/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open a support session" })).toBeNull();
  });
});
