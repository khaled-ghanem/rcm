import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, vi } from "vitest";
import type { Me } from "../shared/api/client";
import App from "../app/App";
import { AuthContext, type AuthState } from "../app/auth";
import { forgetSiteSettings } from "../shared/hooks";
import { LanguageProvider } from "../shared/i18n";
import { AdminDemosPage } from "../app/pages/admin/AdminDemosPage";
import { AdminUsersPage } from "../app/pages/admin/AdminUsersPage";
import { BookPage } from "../site/pages/BookPage";
import { HomePage } from "../site/pages/HomePage";
import { LegalPage } from "../site/pages/LegalPage";
import { PRIVACY, TERMS } from "../site/pages/legalText";
import { LoginPage } from "../app/pages/LoginPage";
import { ServiceIntroPage } from "../site/pages/ServiceIntroPage";
import SiteApp from "../site/SiteApp";
import { UploadCenterPage } from "../app/pages/UploadCenterPage";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
afterEach(() => { vi.unstubAllGlobals(); window.localStorage.clear(); forgetSiteSettings(); delete window.paypal; });

/** /v1/site as the booking service answers it (closed: no calendar connected). */
function site(over: { fee?: number | null; open?: boolean; paypal?: string | null; email?: string | null; whatsapp?: string | null } = {}) {
  return {
    linkedin_url: null, contact_email: over.email ?? null, support_email: over.email ?? null, booking_fee_usd: over.fee ?? null,
    whatsapp: over.whatsapp ?? null,
    booking: { open: over.open ?? false, currency: "USD", slot_minutes: 45, paypal_client_id: over.paypal ?? null },
  };
}

function auth(me: Partial<Me> | null, over: Partial<AuthState> = {}): AuthState {
  return {
    token: me ? "tok" : null,
    me: me ? { user: "khaled", role: "admin", tenant_id: "h1", ...me } : null,
    status: me ? "ready" : "signed_out",
    ended: null, error: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
    ...over,
  };
}

function Where() {
  const { pathname, search } = useLocation();
  return <span data-testid="where">{pathname + search}</span>;
}

function mount(ui: React.ReactNode, path: string, value: AuthState, route = "*") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthContext.Provider value={value}>
        <LanguageProvider>
          <Routes>
            <Route path={route} element={ui} />
            <Route path="/where/*" element={<Where />} />
          </Routes>
        </LanguageProvider>
      </AuthContext.Provider>
    </MemoryRouter>,
  );
}

describe("HomePage", () => {
  it("sells two solutions, recover first, fitted to the organization, with a free diagnosis session as the way in", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(site({ whatsapp: "201014689818" }))));
    mount(<HomePage />, "/", auth(null));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Every denied riyal has a Teriaq.");
    expect(screen.getByText("AI")).toBeInTheDocument(); // the tagline says what is inside
    // the hero's picture: the cycle in two halves, before a request is sent and after the payer answers
    const cycle = within(screen.getByRole("group", { name: /revenue cycle in two halves/ }));
    expect(cycle.getByText("Prior authorization")).toBeInTheDocument();
    expect(cycle.getByText("Resubmission and appeal")).toBeInTheDocument();
    // "recover" is the large one, where to start, holding Denial Recovery and the Denial X-ray; "prevent" the other three
    const recover = within(screen.getByRole("article", { name: "Recover" }));
    expect(recover.getByText("Start here")).toBeInTheDocument();
    expect(recover.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["/services/recovery", "/services/insights"]);
    const prevent = within(screen.getByRole("article", { name: "Prevent" }));
    expect(prevent.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual([
      "/services/prior-auth", "/services/claims", "/services/documentation",
    ]);
    expect(screen.getByRole("heading", { level: 2, name: "A solution fitted to your organization" })).toBeInTheDocument();
    // the way in for a visitor: the free diagnosis session (hero, how we start, the closing band), its length from the
    // booking service, and WhatsApp beside it at the end
    expect(screen.getAllByRole("link", { name: /Book the free diagnosis session/ }).map((a) => a.getAttribute("href"))).toEqual(["/book", "/book", "/book"]);
    expect((await screen.findAllByText(/^45 minutes/, undefined, { timeout: 4000 })).length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: /Chat with us on WhatsApp/ }).getAttribute("href")).toMatch(/^https:\/\/wa\.me\/201014689818\?text=Hello/);
    expect(document.body.textContent).not.toMatch(/CEO/);
  });
});

describe("ServiceIntroPage", () => {
  it("introduces a service to a visitor and offers the way in and the other services", () => {
    mount(<ServiceIntroPage />, "/services/claims", auth(null), "/services/:slug");
    expect(screen.getByRole("heading", { level: 1, name: "Claim Check" })).toBeInTheDocument();
    // its four features, life without and with Teriaq, and a way in at the top and at the end
    expect(screen.getByRole("heading", { level: 3, name: "Codes, approvals and coverage, checked" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 3, name: "Real-time from your hospital system" })).toBeInTheDocument();
    expect(screen.getByText("Errors found after the payer denies")).toBeInTheDocument();
    expect(screen.getByText("Errors caught before the claim is sent")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Book the free diagnosis session/ }).map((a) => a.getAttribute("href"))).toEqual(["/book", "/book"]);
    expect(screen.getByRole("link", { name: /Part of Prevent/ })).toHaveAttribute("href", "/#solutions"); // the solution it belongs to
    expect(screen.getAllByRole("link", { name: /Sign in to use it/ })[0]).toHaveAttribute("href", "/signin?next=%2Fclaims");
    expect(screen.getByRole("link", { name: /Denial Recovery/ })).toHaveAttribute("href", "/services/recovery");
  });
});

describe("LoginPage", () => {
  it("signs a person in and goes on to the page they asked for", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ demo: false })));
    const signIn = vi.fn(async () => {});
    mount(<LoginPage console="app" />, "/login?next=%2Fwhere%2Frecovery", auth(null, { signIn }), "/login");
    await userEvent.type(screen.getByLabelText("User name"), " nurse.ops ");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse battery");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(signIn).toHaveBeenCalledWith("nurse.ops", "correct horse battery", "app");
    expect(await screen.findByTestId("where")).toHaveTextContent("/where/recovery");
    expect(screen.queryByRole("button", { name: /Try the demo/ })).toBeNull();
  });

  it("the admin door says it is the admin console and words a refusal plainly", async () => {
    const { ApiError } = await import("../shared/api/client");
    const signIn = vi.fn(async () => { throw new ApiError(403, "not_admin", "This account is not an administrator"); });
    mount(<LoginPage console="admin" />, "/admin/login", auth(null, { signIn }), "/admin/login");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Admin console sign-in");
    await userEvent.type(screen.getByLabelText("User name"), "nurse.ops");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse battery");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This account is not an administrator. Use the staff sign-in.");
    expect(signIn).toHaveBeenCalledWith("nurse.ops", "correct horse battery", "admin");
    expect(screen.getByRole("link", { name: /Staff sign-in/ })).toHaveAttribute("href", "/login");
  });

  it("opens the demo only with a key from the admin, and sends everyone else to book one", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ demo: true })));
    const signInDemo = vi.fn(async () => {});
    mount(<LoginPage console="app" />, "/login", auth(null, { signInDemo }), "/login");
    await userEvent.click(screen.getByRole("button", { name: /Show/ }));
    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "text");
    expect(screen.getByRole("link", { name: /Book the free diagnosis session/ })).toHaveAttribute("href", "/book");
    await userEvent.click(await screen.findByRole("button", { name: /I have a demo key/ }));
    await userEvent.type(screen.getByLabelText("Demo key"), " tq_demo_abcdefgh ");
    await userEvent.click(screen.getByRole("button", { name: /Open the demo/ }));
    expect(signInDemo).toHaveBeenCalledWith("tq_demo_abcdefgh");
  });

  it("opens with the demo-key field when the site's \"I have a demo key\" sent the visitor", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ demo: true })));
    mount(<LoginPage console="app" />, "/login?key=1", auth(null), "/login");
    expect(await screen.findByLabelText("Demo key")).toHaveFocus(); // once the server says demo keys are accepted
  });
});

describe("App routes", () => {
  it("asks for a sign-in before a service and keeps where the person was going", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ demo: false })));
    render(
      <MemoryRouter initialEntries={["/recovery?x=1"]}>
        <AuthContext.Provider value={auth(null)}><LanguageProvider><App /></LanguageProvider></AuthContext.Provider>
      </MemoryRouter>,
    );
    expect(await screen.findByRole("heading", { level: 1, name: "Sign in to Teriaq" })).toBeInTheDocument();
  });

  it("the admin console needs the admin sign-in even for an administrator", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ demo: false })));
    render(
      <MemoryRouter initialEntries={["/admin/users"]}>
        <AuthContext.Provider value={auth({ role: "admin", console: "app" })}><LanguageProvider><App /></LanguageProvider></AuthContext.Provider>
      </MemoryRouter>,
    );
    expect(await screen.findByRole("heading", { level: 1, name: "Admin console sign-in" })).toBeInTheDocument();
  });
});

describe("navigation", () => {
  it("survives browsers whose scrollTo returns a Promise (an effect may only return a clean-up)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(site())));
    const original = window.scrollTo;
    window.scrollTo = (() => Promise.resolve()) as unknown as typeof window.scrollTo;
    try {
      render(<MemoryRouter initialEntries={["/book"]}><LanguageProvider><SiteApp /></LanguageProvider></MemoryRouter>);
      await userEvent.click(await screen.findByRole("link", { name: "Home" }));
      expect(await screen.findByRole("heading", { level: 1, name: /Every denied riyal/ })).toBeInTheDocument();
    } finally {
      window.scrollTo = original;
    }
  });

  it("the platform's sign-in page leads home and to booking on the site", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ demo: false })));
    render(
      <MemoryRouter initialEntries={["/recovery"]}>
        <AuthContext.Provider value={auth(null)}><LanguageProvider><App /></LanguageProvider></AuthContext.Provider>
      </MemoryRouter>,
    );
    expect(await screen.findByRole("heading", { level: 1, name: "Sign in to Teriaq" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Home/ })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: /Book the free diagnosis session/ })).toHaveAttribute("href", "/book");
  });
});

describe("UploadCenterPage", () => {
  it("lists the file kinds of the hospital's services and explains the one picked", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ batches: [] })));
    mount(<UploadCenterPage />, "/upload", auth({ role: "operator", products: ["recovery", "insights"] }));
    const kinds = screen.getAllByRole("radio");
    expect(kinds.map((k) => within(k).getByText(/./, { selector: ".upc-type-name" }).textContent)).toEqual([
      "Claims and denials", "Prior approvals", "Member coverage", "Payer answers from NPHIES", "Payer answer file",
    ]);
    expect(screen.getByText("Choose a file type above first.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: /Prior approvals/ }));
    const panel = screen.getByTestId("upc-panel");
    expect(within(panel).getByText("pa_ref")).toBeInTheDocument();
    expect(within(panel).getByText(/Goes to Denial Recovery/)).toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: /Download a template/ })).toBeInTheDocument();
  });

  it("takes the payers' NPHIES messages as JSON, without a CSV template, and says what landed", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (url.startsWith("/v1/claims/upload")) {
        return json({ kind: "nphies", answers: 2, already_stored: 0, information_requests: 1, claims_not_on_file: 3, examples_not_on_file: [], not_answers: {} }, 201);
      }
      return json({ batches: [] });
    }));
    mount(<UploadCenterPage />, "/upload", auth({ role: "operator", products: ["recovery"] }));
    await userEvent.click(screen.getByRole("radio", { name: /Payer answers from NPHIES/ }));
    const panel = screen.getByTestId("upc-panel");
    expect(within(panel).getByText("ClaimResponse")).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: /Download a template/ })).toBeNull();
    const input = within(panel).getByTestId("file-input") as HTMLInputElement;
    expect(input.accept).toContain(".json");
    await userEvent.upload(input, new File(["{}"], "answers.csv", { type: "text/csv" }), { applyAccept: false });
    expect(await within(panel).findByText(/Choose the NPHIES messages as a .json or .ndjson file/)).toBeInTheDocument();
    await userEvent.upload(input, new File(['{"resourceType":"Bundle"}'], "answers.json", { type: "application/json" }));
    expect(await within(panel).findByText(/2 answer\(s\) stored \(0 already there\), 1 information request\(s\); 3 claim\(s\) not on file/)).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/v1/claims/upload?kind=nphies" && c.init?.method === "POST")).toBe(true);
  });

  it("a viewer sees what can be uploaded but cannot pick", () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ batches: [] })));
    mount(<UploadCenterPage />, "/upload", auth({ role: "viewer" }));
    expect(screen.getByText(/Your account can view results only/)).toBeInTheDocument();
    expect(screen.getAllByRole("radio").every((r) => (r as HTMLButtonElement).disabled)).toBe(true);
  });
});

describe("AdminUsersPage", () => {
  it("lists the hospital's accounts, invites a person to some branches and changes a role", async () => {
    const users = [
      { id: 1, username: "khaled", display_name: "Khaled", role: "admin", active: true, created_by: "bootstrap", created_at: "2026-10-24T08:00:00Z", last_login_at: "2026-10-24T09:00:00Z", sites: null },
      { id: 2, username: "nurse.ops", display_name: "Nurse Ops", role: "operator", active: true, created_by: "khaled", created_at: "2026-10-24T08:00:00Z", last_login_at: null, sites: [11] },
    ];
    const sites = [
      { id: 11, name: "Main campus", city: "Riyadh", timezone: "Asia/Riyadh", ip_ranges: ["10.1.0.0/16"], active: true, created_at: "2026-10-24T08:00:00Z" },
      { id: 12, name: "North clinic", city: "Riyadh", timezone: "Asia/Riyadh", ip_ranges: [], active: true, created_at: "2026-10-24T08:00:00Z" },
    ];
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (url === "/v1/admin/invitations" && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        return json({ invitation: { id: 5, ...body, prefix: "tq_inv_abcd", state: "pending", expires_at: "2026-11-03T00:00:00Z", created_by: "khaled",
          created_at: "2026-10-27T00:00:00Z", accepted_at: null }, token: "tq_inv_secret", link: "https://app.example/invite/tq_inv_secret", mailed: true }, 201);
      }
      if (url === "/v1/admin/users/2" && init?.method === "PUT") return json({ ...users[1], role: "viewer" });
      if (url === "/v1/admin/users") {
        return json({ users, services: [{ service: "recovery", state: "active", seats: null, used: 2 }, { service: "claims", state: "active", seats: 5, used: 2 }] });
      }
      if (url === "/v1/admin/sites") return json({ sites, address: "10.1.2.3" });
      if (url === "/v1/admin/invitations") return json({ invitations: [] });
      if (url === "/v1/admin/api-keys") return json({ keys: [] });
      return json({ error: { code: "not_found", message: url } }, 404);
    }));
    mount(<AdminUsersPage />, "/admin/users", auth({ user: "khaled", role: "admin", console: "admin" }));
    const table = await screen.findByTestId("accounts");
    expect(within(table).getByText("(you)")).toBeInTheDocument();
    expect(within(table).getByText("Not yet")).toBeInTheDocument();
    expect(within(table).getAllByRole("button", { name: "Suspend" })).toHaveLength(1); // never yourself
    expect(within(table).getByText("Main campus")).toBeInTheDocument(); // nurse.ops works at one branch
    expect(screen.queryByLabelText(/Temporary password/)).toBeNull(); // nobody chooses a password for someone else

    await userEvent.type(screen.getByLabelText("E-mail"), "coder1@hospital.example");
    await userEvent.type(screen.getByLabelText("Name shown in the app"), "Coder One");
    await userEvent.selectOptions(screen.getByLabelText("Role"), "operator");
    await userEvent.click(screen.getByRole("button", { name: "Viewer only" }));  // a template of service roles
    const branches = screen.getByRole("group", { name: "Branches" });
    await userEvent.click(within(branches).getByRole("radio", { name: "Only some branches" }));
    await userEvent.click(within(branches).getByRole("checkbox", { name: "North clinic" }));
    await userEvent.click(screen.getByRole("button", { name: "Send the invitation" }));
    expect(await screen.findByText(/The invitation was e-mailed to coder1@hospital.example/)).toBeInTheDocument();
    expect((screen.getByLabelText("Invitation link") as HTMLInputElement).value).toBe("https://app.example/invite/tq_inv_secret");
    const made = calls.find((c) => c.url === "/v1/admin/invitations" && c.init?.method === "POST")!;
    expect(JSON.parse(String(made.init!.body))).toMatchObject({ email: "coder1@hospital.example", display_name: "Coder One", role: "operator",
      sites: [12], service_roles: { recovery: "viewer", claims: "viewer" } });

    await userEvent.selectOptions(within(table).getByLabelText("Role of nurse.ops"), "branch_admin");
    await waitFor(() => expect(calls.some((c) => c.url === "/v1/admin/users/2" && c.init?.method === "PUT")).toBe(true));
  });

  it("lets a branch admin change their staff, never their own row", async () => {
    const users = [
      { id: 3, username: "nadia", display_name: "Nadia", role: "branch_admin", active: true, created_by: "khaled", created_at: "2026-10-24T08:00:00Z", last_login_at: null, sites: [11] },
      { id: 2, username: "nurse.ops", display_name: "Nurse Ops", role: "operator", active: true, created_by: "nadia", created_at: "2026-10-24T08:00:00Z", last_login_at: null, sites: [11] },
    ];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/v1/admin/users") return json({ users, services: [{ service: "recovery", state: "active", seats: null, used: 2 }] });
      if (url === "/v1/admin/sites") return json({ sites: [{ id: 11, name: "Main campus", city: null, timezone: "Asia/Riyadh", ip_ranges: [], active: true, created_at: "2026-10-24T08:00:00Z" }], address: "10.1.2.3" });
      if (url === "/v1/admin/invitations") return json({ invitations: [] });
      return json({ error: { code: "not_found", message: url } }, 404);
    }));
    mount(<AdminUsersPage />, "/admin/users", auth({ user: "nadia", role: "branch_admin", console: "admin" }));
    const table = await screen.findByTestId("accounts");
    expect(within(table).queryByLabelText("Role of nadia")).toBeNull();  // the API refuses it: shown, not offered
    const staff = within(table).getByLabelText("Role of nurse.ops");
    expect(within(staff).getAllByRole("option").map((o) => (o as HTMLOptionElement).value)).toEqual(["operator", "viewer"]);
    expect(within(table).getAllByRole("button", { name: "New password" })).toHaveLength(1);
    expect(screen.queryByRole("heading", { name: "API keys" })).toBeNull();  // the organization's admin only
  });
});

describe("BookPage", () => {
  const SLOTS = ["2026-11-02T08:00:00Z", "2026-11-02T09:00:00Z", "2026-11-03T08:00:00Z"];
  const held = { id: "a".repeat(32), status: "held", start: SLOTS[1], end: "2026-11-02T09:45:00Z", hold_until: null,
    order_id: "ORDER1", meet_url: null, fee: 50, currency: "USD" };

  /** A booking service: the routes the page calls, each call recorded with its body. */
  function server(settings: ReturnType<typeof site>, answers: Record<string, () => Response> = {}) {
    const calls: { path: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      const path = url.replace(/^https?:\/\/[^/]+/, "");
      calls.push({ path, body: init?.body ? JSON.parse(String(init.body)) : null });
      if (answers[path]) return answers[path]();
      if (path === "/v1/site") return json(settings);
      if (path === "/v1/booking/slots") return json({ slots: SLOTS, slot_minutes: 45 });
      if (path === "/v1/booking") return json({ ...held, start: (calls[calls.length - 1].body as { start: string }).start }, 201);
      if (path.endsWith("/confirm")) return json({ ...held, status: "confirmed", meet_url: "https://meet.google.com/abc-defg-hij" });
      if (path.endsWith("/release")) return new Response(null, { status: 204 });
      if (path.endsWith("/approved")) return json({ approved: false });
      return json({ error: { code: "not_found", message: "no" } }, 404);
    }));
    return calls;
  }

  /** PayPal's buttons as a plain button: a click makes the order on our server, then approves it. */
  function fakePayPal() {
    window.paypal = {
      Buttons: (opts) => ({
        render: async (el: HTMLElement) => {
          const b = document.createElement("button");
          b.textContent = "Pay with PayPal";
          b.onclick = async () => { await opts.onApprove({ orderID: await opts.createOrder() }); };
          el.appendChild(b);
        },
        close: () => undefined,
      }),
    };
  }

  async function fillDetails() {
    await userEvent.type(screen.getByLabelText(/Full name/), "Dr Sara");
    await userEvent.type(screen.getByLabelText(/Work e-mail/), "sara@hospital.example");
    await userEvent.type(screen.getByLabelText(/Hospital or organization/), "Al Noor Hospital");
  }

  it("books a paid meeting: Confirm works only after the payment is approved, and the price is said once", async () => {
    const calls = server(site({ open: true, fee: 50, paypal: "pub-id", email: "ceo@teriaq.example" }));
    fakePayPal();
    mount(<BookPage />, "/book", auth(null), "/book");
    // with a fee the title stops saying "free" (it says so once the booking service has answered)
    expect(await screen.findByRole("heading", { level: 1, name: "A diagnosis session (45 minutes)" }, { timeout: 4000 })).toBeInTheDocument();
    expect(await screen.findByText(/Only .*\$50.* to book/, undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 3, name: "Pay the booking fee" })).toBeInTheDocument(); // a step, no price
    expect(screen.getByText(/pay the booking fee\. Your booking is confirmed/)).toBeInTheDocument();
    expect(screen.getAllByText(/Only .*\$/)).toHaveLength(1); // the meeting card only
    expect(screen.getByRole("link", { name: /I have a demo key/ })).toHaveAttribute("href", "/login?key=1");
    const confirm = screen.getByRole("button", { name: "Confirm booking" });
    expect(confirm).toBeDisabled();
    expect(screen.getByText("Choose a time and fill in your details to pay.")).toBeInTheDocument();

    const times = await screen.findAllByRole("button", { pressed: false, name: /AM|PM/ });
    await userEvent.click(times[1]);
    expect(times[1]).toHaveAttribute("aria-pressed", "true");
    await fillDetails();
    expect(confirm).toBeDisabled(); // details and time alone are not enough: the fee first
    await userEvent.click(await screen.findByRole("button", { name: "Pay with PayPal" }));
    expect(await screen.findByText(/Payment approved/)).toBeInTheDocument();
    expect(screen.getByText(/\$50.* is charged when you confirm/)).toBeInTheDocument();
    const hold = calls.find((c) => c.path === "/v1/booking")!.body as Record<string, string>;
    expect(hold).toMatchObject({ start: SLOTS[1], name: "Dr Sara", email: "sara@hospital.example", organization: "Al Noor Hospital", lang: "en" });
    expect(hold.visitor_tz).toBeTruthy();

    expect(confirm).toBeEnabled();
    await userEvent.click(confirm);
    expect(await screen.findByText("Your meeting is booked")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open the video link/ })).toHaveAttribute("href", "https://meet.google.com/abc-defg-hij");
    expect(calls.find((c) => c.path.endsWith("/confirm"))!.body).toEqual({ order_id: "ORDER1" });
  });

  it("waits on PayPal's window, and closing it keeps the time and the same order for the next try", async () => {
    const calls = server(site({ open: true, fee: 50, paypal: "pub-id" }));
    let order = "";
    window.paypal = {
      Buttons: (opts) => ({
        render: async (el: HTMLElement) => {
          const add = (text: string, act: () => Promise<void> | void) => {
            const b = document.createElement("button");
            b.textContent = text;
            b.onclick = () => { void act(); };
            el.appendChild(b);
          };
          add("Pay with PayPal", async () => { order = await opts.createOrder(); });
          add("Close PayPal", () => opts.onCancel?.());
          add("Approve in PayPal", () => opts.onApprove({ orderID: order }));
        },
        close: () => undefined,
      }),
    };
    mount(<BookPage />, "/book", auth(null), "/book");
    await userEvent.click((await screen.findAllByRole("button", { pressed: false, name: /AM|PM/ }, { timeout: 4000 }))[0]);
    await fillDetails();
    await userEvent.click(await screen.findByRole("button", { name: "Pay with PayPal" }));
    expect(await screen.findByText(/Finish the payment in PayPal's window/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Close PayPal" }));
    expect(screen.queryByText(/Finish the payment in PayPal's window/)).toBeNull();
    expect(screen.getByRole("button", { name: "Confirm booking" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Pay with PayPal" }));
    await userEvent.click(screen.getByRole("button", { name: "Approve in PayPal" }));
    expect(await screen.findByText(/Payment approved/)).toBeInTheDocument();
    expect(calls.filter((c) => c.path === "/v1/booking")).toHaveLength(1); // one time held, one order
    expect(calls.some((c) => c.path.endsWith("/release"))).toBe(false);
    expect(screen.getByRole("button", { name: "Confirm booking" })).toBeEnabled();
  });

  it("unlocks Confirm when PayPal's window closes as cancelled but PayPal has the approval", async () => {
    const calls = server(site({ open: true, fee: 50, paypal: "pub-id" }), {
      [`/v1/booking/${"a".repeat(32)}/approved`]: () => json({ approved: true }),
    });
    window.paypal = {
      Buttons: (opts) => ({
        render: async (el: HTMLElement) => {
          const b = document.createElement("button");
          b.textContent = "Pay with PayPal";
          b.onclick = async () => { await opts.createOrder(); opts.onCancel?.(); };  // approved, but reported as a cancel
          el.appendChild(b);
        },
        close: () => undefined,
      }),
    };
    mount(<BookPage />, "/book", auth(null), "/book");
    await userEvent.click((await screen.findAllByRole("button", { pressed: false, name: /AM|PM/ }, { timeout: 4000 }))[0]);
    await fillDetails();
    await userEvent.click(await screen.findByRole("button", { name: "Pay with PayPal" }));
    expect(await screen.findByText(/Payment approved/)).toBeInTheDocument();
    expect(calls.find((c) => c.path.endsWith("/approved"))!.body).toEqual({ order_id: "ORDER1" });
    expect(screen.getByRole("button", { name: "Confirm booking" })).toBeEnabled();
  });

  it("a free booking needs no payment: Confirm books it at once", async () => {
    server(site({ open: true, fee: 0 }), { "/v1/booking": () => json({ ...held, status: "confirmed", order_id: null, fee: null, meet_url: "https://meet.google.com/x" }, 201) });
    mount(<BookPage />, "/book", auth(null), "/book");
    expect(await screen.findByText("Free of charge", undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "A free diagnosis session (45 minutes)" })).toBeInTheDocument();
    expect(screen.getByText("45 minutes with Teriaq's team")).toBeInTheDocument(); // the session's length, no one's title
    expect(document.body.textContent).not.toMatch(/CEO/);
    expect(screen.queryByRole("heading", { name: "Pay the booking fee" })).toBeNull();
    await userEvent.click((await screen.findAllByRole("button", { pressed: false, name: /AM|PM/ }))[0]);
    await fillDetails();
    const confirm = screen.getByRole("button", { name: "Confirm booking" });
    expect(confirm).toBeEnabled();
    await userEvent.click(confirm);
    expect(await screen.findByText("Your meeting is booked")).toBeInTheDocument();
  });

  it("a time taken meanwhile asks for another and shows the free times again", async () => {
    const calls = server(site({ open: true, fee: 0 }), {
      "/v1/booking": () => json({ error: { code: "slot_taken", message: "That time is no longer free", details: [] } }, 409),
    });
    mount(<BookPage />, "/book", auth(null), "/book");
    await userEvent.click((await screen.findAllByRole("button", { pressed: false, name: /AM|PM/ }, { timeout: 4000 }))[0]);
    await fillDetails();
    await userEvent.click(screen.getByRole("button", { name: "Confirm booking" }));
    expect(await screen.findByText("That time was just taken. Please choose another.")).toBeInTheDocument();
    await waitFor(() => expect(calls.filter((c) => c.path === "/v1/booking/slots")).toHaveLength(2));
    expect(screen.getByRole("button", { name: "Confirm booking" })).toBeDisabled();
  });

  it("says booking opens soon until the calendar is connected", async () => {
    server(site({ email: "ceo@teriaq.example" }));
    mount(<BookPage />, "/book", auth(null), "/book");
    expect(await screen.findByText("Online booking opens soon.", undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.queryByText(/to book/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Confirm booking" })).toBeNull();
    expect(screen.getByRole("link", { name: "ceo@teriaq.example" })).toHaveAttribute("href", "mailto:ceo@teriaq.example");
  });
});

describe("LegalPage", () => {
  it("has the same sections in both languages", () => {
    for (const doc of [PRIVACY, TERMS]) {
      expect(doc.sections.ar.length).toBe(doc.sections.en.length);
      doc.sections.en.forEach((s, i) => {
        expect(doc.sections.ar[i].li?.length).toBe(s.li?.length);
        expect(doc.sections.ar[i].p?.length).toBe(s.p?.length);
        expect(JSON.stringify(doc.sections.ar[i]).includes("{email}")).toBe(JSON.stringify(s).includes("{email}"));
      });
    }
  });

  it("shows the privacy policy with the contact address and Google's Limited Use statement", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(site({ email: "ceo@teriaq.example" }))));
    mount(<LegalPage kind="privacy" />, "/privacy", auth(null), "/privacy");
    expect(screen.getByRole("heading", { level: 1, name: "Privacy policy" })).toBeInTheDocument();
    expect(screen.getByText(/Limited Use requirements/)).toBeInTheDocument();
    expect((await screen.findAllByRole("link", { name: "ceo@teriaq.example" }, { timeout: 4000 }))[0]).toHaveAttribute("href", "mailto:ceo@teriaq.example");
    expect(screen.getByRole("link", { name: /Terms of use/ })).toHaveAttribute("href", "/terms");
  });
});

describe("AdminDemosPage", () => {
  it("makes a key for a person, shows it once and lists who has one", async () => {
    const invites = [{ id: 1, name: "Dr. Sara", organization: "Doha Clinic", email: "", prefix: "tq_demo_abcd", state: "active",
      expires_at: "2026-10-31T10:00:00Z", created_by: "khaled", created_at: "2026-10-24T10:00:00Z", last_used_at: null, uses: 0 }];
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (url === "/v1/admin/demo-invites" && init?.method === "POST") return json({ ...invites[0], id: 2, name: "Mr. Ali", key: "tq_demo_secretsecret" }, 201);
      return json({ invites, demo_tenant: "sandbox" });
    }));
    mount(<AdminDemosPage />, "/admin/demos", auth({ role: "admin", console: "admin" }));
    expect(await screen.findByTestId("demo-invites")).toHaveTextContent("Dr. Sara");
    expect(screen.getByText(/opens the synthetic demo \(sandbox\)/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Name"), "Mr. Ali");
    await userEvent.type(screen.getByLabelText("Organization"), "Al Wakra Hospital");
    await userEvent.click(screen.getByRole("button", { name: "Make the key" }));
    expect(await screen.findByTestId("demo-new-key")).toHaveTextContent("tq_demo_secretsecret");
    const made = calls.find((c) => c.init?.method === "POST")!;
    expect(JSON.parse(String(made.init!.body))).toEqual({ name: "Mr. Ali", organization: "Al Wakra Hospital", email: "", days: 7 });
  });
});
