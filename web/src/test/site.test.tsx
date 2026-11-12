import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, vi } from "vitest";
import type { Me } from "../shared/api/client";
import App from "../app/App";
import { AuthContext, type AuthState } from "../app/auth";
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

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); window.localStorage.clear(); });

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
  it("leads with recovery for three audiences, shows the whole platform, and offers the free Denial X-ray as the way in", async () => {
    // the site's settings are fixed at build time (site.config.ts): nothing is fetched
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    vi.stubEnv("VITE_WHATSAPP", "+20 101 468 9818");
    vi.stubEnv("VITE_MEETING_MINUTES", "45");
    mount(<HomePage />, "/", auth(null));
    // the promise, with the market and its system named, and the brand line above it
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Get denied NPHIES claims paid before their deadline runs out");
    expect(screen.getByText(/Every denied riyal has a/)).toBeInTheDocument();
    expect(screen.getByText(/in Saudi Arabia/)).toBeInTheDocument();
    // the category above the promise, and a tour of every service with Recovery first, marked as the core
    expect(screen.getByText("An AI platform for the healthcare revenue cycle")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Explore our services" })).toHaveAttribute("href", "#solutions");
    const tour = within(screen.getByRole("region", { name: "A tour of the platform" }));
    expect(tour.getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["RecoveryCore", "Coding", "Prior auth", "Claim check", "Insights"]);
    expect(tour.getByRole("tab", { selected: true })).toHaveTextContent("Recovery");
    expect(tour.getByText("Ready · approval on file")).toBeInTheDocument();
    expect(tour.getByText(/synthetic data/)).toBeInTheDocument();
    fireEvent.click(tour.getByRole("tab", { name: /Claim check/ }));
    expect(tour.getByRole("tab", { selected: true })).toHaveTextContent("Claim check");
    expect(tour.getByText("SBS code not active on the service date")).toBeInTheDocument();
    // the problem, each fact with its source; the regulatory deadline is 15 days (art. 90-13)
    expect(screen.getByRole("heading", { level: 3, name: "15 days to answer with documents" })).toBeInTheDocument();
    expect(screen.getByText(/art\. 90-13/)).toBeInTheDocument();
    // one paper per line, with the rules' real examples
    expect(screen.getByRole("heading", { level: 2, name: "One paper per line, not the patient's whole file" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "The operative report" })).toBeInTheDocument();
    // three audiences, no insurers
    for (const who of ["Private hospitals and medical complexes", "Revenue-cycle operating companies", "Clinics and small polyclinics"]) {
      expect(screen.getByRole("article", { name: who })).toBeInTheDocument();
    }
    expect(document.body.textContent).not.toMatch(/TPA|third-party administrator/i);
    // the offer: the free X-ray, a validation month on their own data before any contract, then a launch-price
    // subscription; questions answered before booking
    const steps = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(steps.indexOf("A validation month on your data, before any contract")).toBeLessThan(
      steps.indexOf("A subscription at the launch price"));
    expect(steps).toContain("A subscription at the launch price");
    expect(screen.getByText("Does Teriaq send anything to the insurer?")).toBeInTheDocument();
    // the whole platform in the middle of the page: recover (Recovery first) and prevent, every service reachable
    const platform = within(screen.getByRole("region", { name: "One platform for the whole revenue cycle" }));
    expect(platform.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual([
      "/services/recovery", "/services/insights", "/services/prior-auth", "/services/claims", "/services/documentation",
    ]);
    expect(platform.getByRole("group", { name: /Recover/ })).toHaveTextContent("Start here");
    // one call to action everywhere, its length from the build, WhatsApp beside it at the end
    expect(screen.getAllByRole("link", { name: /Get a free Denial X-ray/ }).length).toBeGreaterThanOrEqual(3);
    expect(screen.getAllByText(/^45 minutes/).length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: /Chat with us on WhatsApp/ }).getAttribute("href")).toMatch(/^https:\/\/wa\.me\/201014689818\?text=Hello/);
    expect(fetch).not.toHaveBeenCalled();
    expect(document.body.textContent).not.toMatch(/CEO|in-Kingdom hosting|certified by/i);  // nothing we cannot back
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
    expect(screen.getAllByRole("link", { name: /Get a free Denial X-ray/ }).map((a) => a.getAttribute("href"))).toEqual(["/book", "/book"]);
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
    expect(screen.getByRole("link", { name: /Get a free Denial X-ray/ })).toHaveAttribute("href", "/book");
    await userEvent.click(await screen.findByRole("button", { name: /I have a demo key/ }));
    await userEvent.type(screen.getByLabelText("Demo key"), " tq_demo_abcdefgh ");
    await userEvent.click(screen.getByRole("button", { name: /Open the demo/ }));
    expect(signInDemo).toHaveBeenCalledWith("tq_demo_abcdefgh", "sample");
  });

  it("lets a demo key open its own private space for the prospect's test files", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ demo: true })));
    const signInDemo = vi.fn(async () => {});
    mount(<LoginPage console="app" />, "/login?key=1", auth(null, { signInDemo }), "/login");
    await userEvent.type(await screen.findByLabelText("Demo key"), "tq_demo_abcdefgh");
    await userEvent.click(screen.getByLabelText(/With my own test files/));
    await userEvent.click(screen.getByRole("button", { name: /Open the demo/ }));
    expect(signInDemo).toHaveBeenCalledWith("tq_demo_abcdefgh", "own");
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
    const original = window.scrollTo;
    window.scrollTo = (() => Promise.resolve()) as unknown as typeof window.scrollTo;
    try {
      render(<MemoryRouter initialEntries={["/book"]}><LanguageProvider><SiteApp /></LanguageProvider></MemoryRouter>);
      await userEvent.click(await screen.findByRole("link", { name: "Home" }));
      expect(await screen.findByRole("heading", { level: 1, name: /Get denied NPHIES claims paid/ })).toBeInTheDocument();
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
    expect(screen.getByRole("link", { name: /Get a free Denial X-ray/ })).toHaveAttribute("href", "/book");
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
  const SCHEDULER = "https://calendar.google.com/calendar/appointments/schedules/AcZssZ0-synthetic";

  it("shows the free booking page in a frame, with a plain link beside it, and fetches nothing", () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    vi.stubEnv("VITE_SCHEDULER_URL", SCHEDULER);
    vi.stubEnv("VITE_CONTACT_EMAIL", "ceo@teriaq.example");
    mount(<BookPage />, "/book", auth(null), "/book");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("A free diagnosis session (30 minutes)");
    expect(screen.getByTitle("Teriaq's booking calendar")).toHaveAttribute("src", SCHEDULER);
    const open = screen.getByRole("link", { name: "Open the booking calendar in a new tab" });
    expect(open).toHaveAttribute("href", SCHEDULER);
    expect(open).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByRole("link", { name: "ceo@teriaq.example" })).toHaveAttribute("href", "mailto:ceo@teriaq.example");
    expect(document.body.textContent).not.toMatch(/PayPal|Paymob|fee/i);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("without a booking page offers the contact options, and never frames an address that is not https", () => {
    vi.stubEnv("VITE_SCHEDULER_URL", "javascript:alert(1)");
    vi.stubEnv("VITE_CONTACT_EMAIL", "ceo@teriaq.example");
    vi.stubEnv("VITE_WHATSAPP", "201014689818");
    mount(<BookPage />, "/book", auth(null), "/book");
    expect(document.querySelector("iframe")).toBeNull();
    expect(screen.getAllByText("Write to us or message us on WhatsApp, and we will agree a time with you.").length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: "ceo@teriaq.example" })).toHaveAttribute("href", "mailto:ceo@teriaq.example");
    expect(screen.getByRole("link", { name: "Or message us on WhatsApp" }).getAttribute("href")).toMatch(/^https:\/\/wa\.me\/201014689818\?/);
  });

  it("says it in Arabic too", () => {
    window.localStorage.setItem("rcm.lang", "ar");
    vi.stubEnv("VITE_SCHEDULER_URL", SCHEDULER);
    mount(<BookPage />, "/book", auth(null), "/book");
    expect(screen.getByTitle("تقويم الحجز لدى ترياق")).toHaveAttribute("src", SCHEDULER);
    expect(screen.getByRole("link", { name: "افتح تقويم الحجز في نافذة جديدة" })).toHaveAttribute("href", SCHEDULER);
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

  it("shows the privacy policy with the contact address, Google's booking page and Cloudflare, and no API-era text", () => {
    vi.stubEnv("VITE_CONTACT_EMAIL", "ceo@teriaq.example");
    mount(<LegalPage kind="privacy" />, "/privacy", auth(null), "/privacy");
    expect(screen.getByRole("heading", { level: 1, name: "Privacy policy" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "The demo" })).toBeInTheDocument();
    expect(screen.getByText(/The demo, at demo\.teriaqhealth\.com, holds synthetic data only/)).toBeInTheDocument();
    expect(screen.getByText(/uses Cloudflare Web Analytics\. It counts visits without cookies/)).toBeInTheDocument();
    expect(screen.getByText(/The booking page is Google's/)).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "ceo@teriaq.example" })[0]).toHaveAttribute("href", "mailto:ceo@teriaq.example");
    expect(screen.getByRole("link", { name: /Terms of use/ })).toHaveAttribute("href", "/terms");
    expect(screen.queryByText(/Limited Use/)).toBeNull();
  });

  // payments, fees and the site's own page-view counting left with the booking service (docs/DECISIONS.md, 2026-11-10)
  const GONE = /PayPal|Paymob|\bfees?\b|refund|رسوم|استرد|Limited Use|مرات عرض|page views/i;
  it.each([["en", "privacy", "Privacy policy"], ["en", "terms", "Terms of use"], ["ar", "privacy", "سياسة الخصوصية"],
    ["ar", "terms", "شروط الاستخدام"]] as const)("the %s %s page says nothing of payments, fees or its own counters", (lang, kind, title) => {
    window.localStorage.setItem("rcm.lang", lang);
    mount(<LegalPage kind={kind} />, `/${kind}`, auth(null), `/${kind}`);
    expect(screen.getByRole("heading", { level: 1, name: title })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(GONE);
    expect(document.body.textContent).toMatch(/Google/);
  });

  it("keeps the texts free of payment wording in both languages, section for section", () => {
    for (const doc of [PRIVACY, TERMS]) {
      expect(JSON.stringify(doc)).not.toMatch(GONE);
      expect(doc.sections.ar.map((s) => s.li?.length ?? 0)).toEqual(doc.sections.en.map((s) => s.li?.length ?? 0));
    }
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
