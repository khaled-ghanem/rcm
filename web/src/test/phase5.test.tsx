import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, vi } from "vitest";
import type { Me } from "../shared/api/client";
import type { Issue, WorklistPage as Page, WorkRequest } from "../shared/api/worklist";
import { AuthContext } from "../app/auth";
import { AppHeader } from "../app/components/AppHeader";
import { cleanDefinition, parseValue } from "../app/components/rules/RuleEditor";
import { LanguageProvider } from "../shared/i18n";
import { RulesPage } from "../app/pages/RulesPage";
import { TodayPage } from "../app/pages/TodayPage";
import { WorklistPage } from "../app/pages/WorklistPage";
import { productOf, productsOf } from "../shared/products";

const auth = (role = "admin", me: Partial<Me> = {}) => ({
  token: "tok", me: { user: "ad", role, tenant_id: "h1", ...me }, status: "ready" as const, error: null, ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {},
});
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
afterEach(() => { vi.unstubAllGlobals(); window.localStorage.clear(); });

const issue = (over: Partial<Issue> = {}): Issue => ({
  key: "2:model", kind: "documentation", source: "model", code: "MN-1-1", title: "No diagnosis on the request",
  why: "The payer may question it.", fix: "Add the diagnosis.", precision: 0.74, lift: null, row: 2, service: "MRI KNEE",
  service_code: "X1", mark: null, mark_reason: null, ...over,
});
const request = (over: Partial<WorkRequest> = {}): WorkRequest => ({
  request_id: "R1", payer: "BUPA", department: "ORTHO", service_date: "2026-01-14", amount: 6350, at_risk: 4572,
  max_p_cut: 0.72, risk: "high", kinds: ["documentation"], issues: [issue()], corrected: false,
  lines: [{ row: 2, service: "MRI KNEE", service_code: "X1", amount: 5600, light: "yellow", p_cut: 0.72, has_issue: true }], ...over,
});
const page = (requests: WorkRequest[]): Page => ({
  total: requests.length, page: 1, page_size: 25, requests,
  summary: { requests: requests.length, corrected: 0, by_kind: { documentation: requests.length, price: 0, duplicate: 1, no_pa: 0, data: 0, review: 0 },
             by_risk: { high: 1, mid: 0, skip: 0 }, at_risk: 4572, amount: 6350, top_kind: "documentation" },
});

function mount(ui: React.ReactNode, path: string, route: string, role = "admin", me: Partial<Me> = {}) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthContext.Provider value={auth(role, me)}>
        <LanguageProvider>
          <Routes><Route path={route} element={ui} /></Routes>
        </LanguageProvider>
      </AuthContext.Provider>
    </MemoryRouter>,
  );
}

describe("services", () => {
  it("maps paths to services and keeps only the tenant's", () => {
    expect(productOf("/recovery")).toBe("recovery");
    expect(productOf("/recovery/cases")).toBe("recovery");
    expect(productOf("/prior-auth/worklist/b1")).toBe("prior_auth");
    expect(productOf("/batches/x")).toBe("prior_auth");
    expect(productOf("/claims")).toBe("claims");
    expect(productOf("/insights")).toBe("insights");
    expect(productOf("/")).toBeNull();
    expect(productOf("/admin/rules")).toBeNull();
    expect(productsOf(undefined)).toEqual(["recovery", "prior_auth", "claims", "documentation", "insights"]);
    expect(productsOf(["insights", "claims"])).toEqual(["recovery", "claims", "insights"]); // claims used to include recovery
  });

  it("the platform's switcher offers only the person's services, recovery first, and a viewer no upload", async () => {
    mount(<AppHeader />, "/claims", "/claims", "viewer", { products: ["claims", "insights"] });
    await userEvent.click(screen.getByRole("button", { name: /Claim Check/ })); // it names the service in use
    const menu = screen.getByRole("menu");
    const items = within(menu).getAllByRole("menuitem").map((a) => a.getAttribute("href"));
    expect(items).toEqual(["/recovery", "/claims", "/insights", "/"]);
    expect(within(menu).getByRole("menuitem", { name: /Claim Check/ })).toHaveAttribute("aria-current", "page");
    const entries = within(menu).getAllByRole("menuitem");
    expect(entries[0]).toHaveFocus(); // the keyboard lands inside the menu
    await userEvent.keyboard("{ArrowDown}");
    expect(entries[1]).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.queryByRole("link", { name: /Upload a file/ })).toBeNull(); // a viewer does not upload
    expect(screen.queryByRole("link", { name: /Book the free diagnosis session/ })).toBeNull(); // nothing to sell in the platform
  });

  it("the account menu opens the admin console only for a session from the admin sign-in", async () => {
    mount(<AppHeader />, "/", "/", "admin", { console: "admin", name: "Khaled" });
    await userEvent.click(screen.getByRole("button", { name: /Signed in as Khaled/ }));
    expect(screen.getByRole("menuitem", { name: "Admin console" })).toHaveAttribute("href", "/admin");
    expect(screen.getByRole("link", { name: /Upload a file/ })).toHaveAttribute("href", "/upload");
  });
});

describe("WorklistPage", () => {
  it("shows the requests, filters by kind and marks an issue done", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (url.startsWith("/v1/batches/b1/requests")) return json(page([request(), request({ request_id: "R2", at_risk: 100, risk: "mid" })]));
      if (url === "/v1/batches/b1/marks") return json({ issue_key: "2:model", status: "done" });
      if (url === "/v1/batches/b1") return json({ batch_id: "b1", status: "done", filename: "jan.xlsx", rows_total: 2, rows_done: 2, error: null });
      return json({ error: { code: "not_found", message: url } }, 404);
    }));
    mount(<WorklistPage />, "/worklist/b1", "/worklist/:id");
    expect(await screen.findByRole("heading", { name: /Request R1/ })).toBeInTheDocument();
    expect(screen.getByText("Corrected 0 of 2")).toBeInTheDocument();
    expect(screen.getByText(/alert precision 74% on months it did not see/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Duplicate/ }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("kind=duplicate"))).toBe(true));
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(calls.some((c) => c.url === "/v1/batches/b1/marks")).toBe(true));
    const body = JSON.parse(String(calls.find((c) => c.url === "/v1/batches/b1/marks")!.init!.body));
    expect(body).toMatchObject({ issue_key: "2:model", request_id: "R1", status: "done", kind: "documentation" });
  });

  it("asks why before saving 'not a problem', and viewers cannot mark", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (url.startsWith("/v1/batches/b1/requests")) return json(page([request()]));
      if (url === "/v1/batches/b1/marks") return json({ issue_key: "2:model", status: "dismissed" });
      return json({ batch_id: "b1", status: "done", filename: "jan.xlsx", rows_total: 1, rows_done: 1, error: null });
    }));
    const view = mount(<WorklistPage />, "/worklist/b1", "/worklist/:id");
    await userEvent.click(await screen.findByRole("button", { name: "Not a problem?" }));
    await userEvent.selectOptions(screen.getByLabelText("Why is it not a problem?"), "intended");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.url === "/v1/batches/b1/marks")).toBe(true));
    expect(JSON.parse(String(calls.find((c) => c.url === "/v1/batches/b1/marks")!.init!.body))).toMatchObject({ status: "dismissed", reason: "intended" });
    view.unmount();
    mount(<WorklistPage />, "/worklist/b1", "/worklist/:id", "viewer");
    expect(await screen.findByRole("heading", { name: /Request R1/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Done" })).toBeNull();
  });
});

describe("TodayPage", () => {
  it("summarizes the newest checked file and lists what to start with", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url.startsWith("/v1/batches?kind=audit")) return json({ batches: [
        { batch_id: "b2", filename: "feb.xlsx", status: "running", rows_total: null, created_at: "2026-10-23T08:00:00Z" },
        { batch_id: "b1", filename: "jan.xlsx", status: "done", rows_total: 2, created_at: "2026-10-22T08:00:00Z" }] });
      if (url.startsWith("/v1/batches/b1/requests")) return json(page([request()]));
      if (url.startsWith("/v1/outcomes/intelligence")) return json({ empty: true });
      return json({ error: { code: "not_found", message: url } }, 404);
    }));
    mount(<TodayPage />, "/", "/");
    expect(await screen.findByText(/You have 1 requests to correct or review before sending, with 4,572 SAR at risk/)).toBeInTheDocument();
    expect(screen.getByText("No diagnosis on the request")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Start correcting/ })).toHaveAttribute("href", "/prior-auth/worklist/b1");
    expect(screen.getByText("feb.xlsx")).toBeInTheDocument();
    expect(screen.getByText("No payer answers yet")).toBeInTheDocument();
  });
});

describe("RulesPage", () => {
  const summary = { key: "AD-DUP", pack: "learned", source: null, title: "Duplicate service", title_ar: "خدمة مكررة", family: "AD",
                    action: "soft", status: "draft", serving_version: null, latest_version: 1, latest_status: "draft", stats: null, measured_at: null };
  const version = (over: object = {}) => ({
    number: 1, status: "draft", stats: null, measure_state: null, measure_error: null, created_by: "ad", created_at: null,
    measured_at: null, approved_by: null, approved_at: null, activated_at: null,
    definition: { id: "AD-DUP", title: "Duplicate service", family: "AD", action: "soft", message: "Repeated.",
                  when: { all: [{ field: "dup_service_in_request", op: "is_true" }] } }, ...over,
  });
  it("shows the logic, measures a draft and shows the effect", async () => {
    let measured = false;
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      if (url === "/v1/admin/rules/meta") return json({ packs: [], actions: ["soft", "hard", "info"], families: [], operators: ["eq", "is_true"], statuses: [], version_actions: [], fields: ["dup_service_in_request"] });
      if (url.startsWith("/v1/admin/rules/AD-DUP/versions/1/measure")) { measured = true; return json(version({ measure_state: "running" }), 202); }
      if (url === "/v1/admin/rules/AD-DUP") {
        const stats = { support: 2809, precision: 0.525, lift: 2.06, base_rate: 0.255, verdict: "warning_ok",
                        simulation: { current: { alerted_lines: 10, alert_share: 0.154, alert_precision: 0.74 }, warning: { alerted_lines: 12, alert_share: 0.16, alert_precision: 0.71 }, note: { alerted_lines: 10, alert_share: 0.154, alert_precision: 0.74, noted_share: 0.01 } } };
        return json({ ...summary, versions: [measured ? version({ status: "measured", stats, measure_state: "done" }) : version()], events: [] });
      }
      if (url.startsWith("/v1/admin/rules")) return json({ rules: [summary] });
      return json({ error: { code: "not_found", message: url } }, 404);
    }));
    mount(<RulesPage />, "/admin/rules", "/admin/rules");
    expect(await screen.findByText("dup_service_in_request")).toBeInTheDocument();
    expect(screen.getByText("is yes")).toBeInTheDocument();
    expect(screen.getByText("Not measured yet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Measure on history" }));
    expect(await screen.findByText(/fit for a warning/)).toBeInTheDocument();
    expect(calls).toContain("POST /v1/admin/rules/AD-DUP/versions/1/measure");
    expect(screen.getByRole("button", { name: "Approve" })).toBeInTheDocument();
  });

  it("the builder sends typed values and only the accepted keys", () => {
    expect(parseValue("in", "BUPA, TAWUNIYA")).toEqual(["BUPA", "TAWUNIYA"]);
    expect(parseValue("gt", "300")).toBe(300);
    expect(parseValue("is_true", "x")).toBeUndefined();
    const clean = cleanDefinition({ id: "AD-X ", title: " T ", family: "AD", action: "soft", message: "M", chi_code: "",
      when: { all: [{ field: "f", op: "is_true", value: "ignored" }] }, scope: { payers: [] } } as never);
    expect(clean).toMatchObject({ id: "AD-X", title: "T", chi_code: null, scope: null, when: { all: [{ field: "f", op: "is_true" }] } });
    expect("value" in clean.when.all[0]).toBe(false);
  });
});
