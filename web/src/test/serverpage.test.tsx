import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { AuthContext } from "../app/auth";
import ControlApp from "../control/App";
import { LanguageProvider } from "../shared/i18n";

// The main server from Control: Start and Stop (Stop asks first), five actions per deployment (Deploy asks first, with a
// checked tag), live progress, and the last actions with their output.
const owner = { token: "synthetic", me: { user: "ad", role: "admin", tenant_id: "teriaq", platform_owner: true }, status: "ready" as const,
  error: null, ended: null, signIn: async () => {}, signInDemo: async () => {}, signOut: () => {} };
const money = { currency: "SAR", period: "2026-11", contracted_mrr_minor: 0, invoiced_minor: 0, collected_minor: 0, outstanding_minor: 0, recorded_costs_minor: 0, net_cash_minor: 0 };
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const done = { id: "a1", deployment: "demo", action: "deploy", tag: "v1.2.3", command_id: "cmd-1", status: "success", running: false,
  output: "deployed v1.2.3 (abc) to demo", requested_by: "ad", requested_at: "2026-11-11T10:00:00Z", finished_at: "2026-11-11T10:05:00Z" };

function status(over: Record<string, unknown> = {}) {
  return { configured: true, error: null, instance: { id: "i-016f35b58bffb5e84", state: "running", type: "m7i-flex.large",
    launched_at: "2026-11-11T08:00:00Z" }, deployments: [
    { name: "demo", demo: true, running: null, report: { name: "Demo", last_seen: "2026-11-11T10:00:00Z", release: "abc123", api_ready: true, stale: false } },
    { name: "recovery", demo: false, running: null, report: null }], ...over };
}

let dataRows: unknown[] = [];
let receiptRows: unknown[] = [];
function control(server = status(), actions: unknown[] = [done], lang = "en", refuse?: { code: string }) {
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST" && url.startsWith("/v1/control/server/")) {
      if (refuse) return reply({ error: { code: refuse.code, message: "refused", details: [] } }, 409);
      return reply(url.endsWith("/actions") ? { ...done, id: "a2", status: "pending", running: true } : { state: "stopping" }, 202);
    }
    if (url === "/v1/control/server/status") return reply(server);
    if (url === "/v1/control/server/actions") return reply({ actions });
    if (url === "/v1/control/server/data") return reply({ deployments: dataRows, drill_days: 30 });
    if (url === "/v1/control/server/purges") return reply({ receipts: receiptRows });
    if (url === "/v1/control/organizations") return reply({ organizations: [{ id: "o1", tenant_id: "hospital-a", name: "Al Noor Hospital", kind: "hospital", status: "active", created_at: "2026-11-01T10:00:00Z" }] });
    if (url.includes("/overview")) return reply({ finance: money, deployments: [], customers: 0, alerts: [], notifications: { configured: true, pending: 0 } });
    if (url.includes("/customers")) return reply({ customers: [] });
    if (url.includes("/finance")) return reply({ summary: money, invoices: [], contracts: [], costs: [] });
    if (url.includes("/usage")) return reply({ usage: [] });
    return reply({ events: [] });
  });
  vi.stubGlobal("fetch", fetcher);
  localStorage.setItem("rcm.lang", lang);
  render(<MemoryRouter><LanguageProvider><AuthContext.Provider value={owner}><ControlApp /></AuthContext.Provider></LanguageProvider></MemoryRouter>);
  return fetcher;
}

const posts = (fetcher: ReturnType<typeof control>) => fetcher.mock.calls.filter(([, init]) => init?.method === "POST")
  .map(([url, init]) => [url, init?.body ? JSON.parse(String(init.body)) : null]);

afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); });

async function open(name = "Main server") {
  fireEvent.click(await screen.findByRole("button", { name }));
  await screen.findByTestId("deployment-demo");
}

it("shows the server, each deployment's last report and the last actions with their output", async () => {
  control();
  await open();
  expect(screen.getByTestId("server-instance")).toHaveTextContent("Running");
  expect(screen.getByTestId("server-instance")).toHaveTextContent("m7i-flex.large");
  const demo = screen.getByTestId("deployment-demo");
  expect(demo).toHaveTextContent("abc123");
  expect(demo).toHaveTextContent("ready");
  expect(within(demo).getByRole("button", { name: "Reset the demo" })).toBeInTheDocument();
  expect(within(screen.getByTestId("deployment-recovery")).queryByRole("button", { name: "Reset the demo" })).toBeNull();
  expect(screen.getByText("deployed v1.2.3 (abc) to demo")).toBeInTheDocument();
  expect(screen.getByText("Completed")).toBeInTheDocument();
});

it("sends one action per button with the deployment and no tag", async () => {
  const fetcher = control();
  await open();
  const demo = screen.getByTestId("deployment-demo");
  fireEvent.click(within(demo).getByRole("button", { name: "Restart" }));
  await waitFor(() => expect(posts(fetcher)).toEqual([["/v1/control/server/actions", { deployment: "demo", action: "restart", tag: "" }]]));
  // a button stays disabled while its request is on its way, so each click waits for the one before
  for (const [name, count] of [["Back up now", 2], ["Reset the demo", 3], ["Check", 4]] as const) {
    await waitFor(() => expect(within(demo).getByRole("button", { name })).toBeEnabled());
    fireEvent.click(within(demo).getByRole("button", { name }));
    await waitFor(() => expect(posts(fetcher)).toHaveLength(count));
  }
  expect(posts(fetcher).map(([, body]) => body.action)).toEqual(["restart", "backup", "demo-reset", "status"]);
});

it("stops the server only after a confirmation", async () => {
  const fetcher = control();
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Stop" }));
  expect(screen.getByText(/Stop the main server\?/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(posts(fetcher)).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Stop" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await waitFor(() => expect(posts(fetcher)).toEqual([["/v1/control/server/stop", null]]));
});

it("starts a stopped server without asking", async () => {
  const fetcher = control(status({ instance: { id: "i-1", state: "stopped", type: "m7i-flex.large", launched_at: null } }));
  await open();
  expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Start" }));
  await waitFor(() => expect(posts(fetcher)).toEqual([["/v1/control/server/start", null]]));
  // and while it is stopped no action can be sent
  expect(within(screen.getByTestId("deployment-demo")).getByRole("button", { name: "Restart" })).toBeDisabled();
});

it("deploys only a release tag, and only after a confirmation that names it", async () => {
  const fetcher = control();
  await open();
  const demo = screen.getByTestId("deployment-demo");
  const tag = within(demo).getByLabelText("Release tag for demo");
  fireEvent.change(tag, { target: { value: "main; rm -rf /" } });
  fireEvent.click(within(demo).getByRole("button", { name: "Deploy" }));
  expect(await screen.findByText("Write a release tag like v1.2.3.")).toBeInTheDocument();
  expect(posts(fetcher)).toEqual([]);
  fireEvent.change(tag, { target: { value: "v2026.11.2" } });
  fireEvent.click(within(demo).getByRole("button", { name: "Deploy" }));
  expect(screen.getByText(/Deploy v2026\.11\.2 to demo\?/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await waitFor(() => expect(posts(fetcher)).toEqual([["/v1/control/server/actions", { deployment: "demo", action: "deploy", tag: "v2026.11.2" }]]));
});

it("shows a running action and blocks the deployment's buttons until it ends", async () => {
  const running = { ...done, id: "a3", status: "in_progress", running: true, output: "" };
  control(status({ deployments: [{ name: "demo", demo: true, running, report: null }] }), [running]);
  await open();
  const demo = screen.getByTestId("deployment-demo");
  expect(demo).toHaveTextContent("Deploy: In progress");
  for (const name of ["Restart", "Back up now", "Reset the demo", "Deploy", "Check"]) {
    expect(within(demo).getByRole("button", { name })).toBeDisabled();
  }
});

it("says when another action is already running", async () => {
  control(status(), [done], "en", { code: "action_running" });
  await open();
  fireEvent.click(within(screen.getByTestId("deployment-demo")).getByRole("button", { name: "Restart" }));
  expect(await screen.findByText("An action is already running there. Wait for it to end.")).toBeInTheDocument();
});

it("says so when the server actions are not set up", async () => {
  control(status({ configured: false, instance: null, deployments: [] }));
  fireEvent.click(await screen.findByRole("button", { name: "Main server" }));
  expect(await screen.findByText(/Server actions are off/)).toBeInTheDocument();
});

it("is in Arabic too", async () => {
  control(status(), [done], "ar");
  await open("الخادم الرئيسي");
  expect(screen.getByTestId("server-instance")).toHaveTextContent("يعمل");
  expect(within(screen.getByTestId("deployment-demo")).getByRole("button", { name: "إعادة العرض لحالته الأولى" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "إيقاف" }));
  expect(screen.getByText(/إيقاف الخادم الرئيسي؟/)).toBeInTheDocument();
});

// ---- the five services: deploy with a release tag, retire, and the manual Cloudflare steps ----

const svc = (service: string, over: Record<string, unknown> = {}) => ({ service, state: "not_deployed", step: "", tag: "", error: "",
  hostname: service === "recovery" || service === "insights" ? `${service}.teriaqhealth.com` : "api.teriaqhealth.com",
  prefix: service === "prior_auth" ? "/prior-auth/" : service === "claims" ? "/claims/" : service === "documentation" ? "/documentation/" : null,
  subscribed: true, running: null, manual: null, ...over });
const services = [svc("recovery"), svc("insights", { state: "running", tag: "v1.2.3" }),
  svc("prior_auth", { state: "deploying", step: "routes" }), svc("claims", { subscribed: false }),
  svc("documentation", { state: "failed", error: "provision_failed" })];

it("shows each service's state, address and what can be done with it", async () => {
  control(status({ services }));
  await open();
  expect(screen.getByTestId("service-recovery")).toHaveTextContent("Not deployed");
  expect(screen.getByTestId("service-recovery")).toHaveTextContent("recovery.teriaqhealth.com");
  expect(within(screen.getByTestId("service-recovery")).getByRole("button", { name: "Deploy service" })).toBeInTheDocument();
  expect(screen.getByTestId("service-insights")).toHaveTextContent("Running");
  expect(within(screen.getByTestId("service-insights")).getByRole("button", { name: "Retire" })).toBeInTheDocument();
  expect(within(screen.getByTestId("service-insights")).queryByRole("button", { name: "Deploy service" })).toBeNull();
  expect(screen.getByTestId("service-prior_auth")).toHaveTextContent("Deploying: adding its address");
  expect(screen.getByTestId("service-prior_auth")).toHaveTextContent("api.teriaqhealth.com/prior-auth/");
  expect(within(screen.getByTestId("service-prior_auth")).queryByRole("button")).toBeNull();
  expect(screen.getByTestId("service-claims")).toHaveTextContent("No organization has an active subscription");
  expect(within(screen.getByTestId("service-claims")).queryByRole("button", { name: "Deploy service" })).toBeNull();
  expect(screen.getByTestId("service-documentation")).toHaveTextContent("provision_failed");
});

it("deploys a service only with a release tag and after a confirmation that names its address", async () => {
  const fetcher = control(status({ services }));
  await open();
  const row = screen.getByTestId("service-recovery");
  const tag = within(row).getByLabelText(/Release tag for/);
  fireEvent.change(tag, { target: { value: "latest" } });
  fireEvent.click(within(row).getByRole("button", { name: "Deploy service" }));
  expect(await screen.findByText("Write a release tag like v1.2.3.")).toBeInTheDocument();
  expect(posts(fetcher)).toEqual([]);
  fireEvent.change(tag, { target: { value: "v2026.11.3" } });
  fireEvent.click(within(row).getByRole("button", { name: "Deploy service" }));
  expect(screen.getByText(/Deploy Recovery with v2026\.11\.3\? .*recovery\.teriaqhealth\.com/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(posts(fetcher)).toEqual([]);
  fireEvent.click(within(row).getByRole("button", { name: "Deploy service" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await waitFor(() => expect(posts(fetcher)).toEqual([["/v1/control/server/services/recovery/deploy", { tag: "v2026.11.3" }]]));
});

it("retires a service only after a confirmation", async () => {
  const fetcher = control(status({ services }));
  await open();
  fireEvent.click(within(screen.getByTestId("service-insights")).getByRole("button", { name: "Retire" }));
  expect(screen.getByText(/Retire Insights\? It is backed up and stopped/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await waitFor(() => expect(posts(fetcher)).toEqual([["/v1/control/server/services/insights/retire", null]]));
});

it("shows the exact manual steps when Control has no Cloudflare token", async () => {
  const manual = { action: "add", hostname: "insights.teriaqhealth.com", origin: "http://localhost:8212", tunnel: "teriaq-app" };
  control(status({ services: [svc("insights", { state: "running", manual })] }));
  await open();
  expect(screen.getByTestId("manual-insights")).toHaveTextContent(
    "In Cloudflare Zero Trust, Networks, Tunnels, teriaq-app, add the public hostname insights.teriaqhealth.com with the service http://localhost:8212.");
});

it("shows the services in Arabic too", async () => {
  control(status({ services }), [done], "ar");
  await open("الخادم الرئيسي");
  expect(screen.getByTestId("service-recovery")).toHaveTextContent("غير منشورة");
  expect(within(screen.getByTestId("service-insights")).getByRole("button", { name: "إيقاف الخدمة" })).toBeInTheDocument();
  expect(screen.getByTestId("service-prior_auth")).toHaveTextContent("قيد النشر: إضافة عنوانها");
});

// ---- backups and restore drills ----

const drill = { at: "2026-11-11T09:00:00Z", backup: "rcm-20261110T000000Z.db", ok: true, seconds: 7, integrity: "ok", tables: 41,
  missing: [], rows: 1200, live_rows: 1215 };

it("lists each deployment's backup copies and its last drill, and starts both from the deployment's row", async () => {
  dataRows = [{ name: "demo", backups: [{ name: "rcm-20261110T000000Z.db", bytes: 81920, time: 1789000000 }],
    listed_at: "2026-11-11T09:00:00Z", last_drill: { ...drill, ok: false, integrity: "malformed" }, last_ok_drill: drill },
    { name: "recovery", backups: null, listed_at: null, last_drill: null, last_ok_drill: null }];
  const fetcher = control();
  await open();
  const demo = screen.getByTestId("data-demo");
  expect(demo).toHaveTextContent("1 copies");
  expect(demo).toHaveTextContent("rcm-20261110T000000Z.db · 80 KB");
  expect(demo).toHaveTextContent("Failed");
  expect(demo).toHaveTextContent("41 tables, 1200 rows in the copy, 1215 live, 7 s");
  expect(screen.getByTestId("data-recovery")).toHaveTextContent("Not listed yet");
  expect(screen.getByTestId("data-recovery")).toHaveTextContent("None yet");
  const row = screen.getByTestId("deployment-demo");
  fireEvent.click(within(row).getByRole("button", { name: "Restore drill" }));
  await waitFor(() => expect(posts(fetcher)).toEqual([["/v1/control/server/actions", { deployment: "demo", action: "restore-drill", tag: "" }]]));
  await waitFor(() => expect(within(row).getByRole("button", { name: "List backups" })).toBeEnabled());
  fireEvent.click(within(row).getByRole("button", { name: "List backups" }));
  await waitFor(() => expect(posts(fetcher).map(([, b]) => b.action)).toEqual(["restore-drill", "backups"]));
  dataRows = [];
});

it("shows backups and drills in Arabic too", async () => {
  dataRows = [{ name: "demo", backups: [], listed_at: "2026-11-11T09:00:00Z", last_drill: drill, last_ok_drill: drill }];
  control(status(), [done], "ar");
  await open("الخادم الرئيسي");
  expect(screen.getByTestId("data-demo")).toHaveTextContent("لا توجد نسخة بعد");
  expect(screen.getByTestId("data-demo")).toHaveTextContent("نجحت");
  expect(within(screen.getByTestId("deployment-demo")).getByRole("button", { name: "تجربة استرجاع" })).toBeInTheDocument();
  dataRows = [];
});

// ---- purging an organization ----

it("purges an organization only with its name typed again, a reason and a confirmation", async () => {
  const fetcher = control();
  await open();
  const form = screen.getByRole("button", { name: "Purge the organization" }).closest("form")!;
  fireEvent.change(within(form).getByLabelText("Deployment"), { target: { value: "demo" } });
  fireEvent.change(within(form).getByLabelText("Organization"), { target: { value: "hospital-a" } });
  fireEvent.change(within(form).getByLabelText("Type the organization's name again"), { target: { value: "Al Noor" } });
  fireEvent.change(within(form).getByLabelText("Why"), { target: { value: "The X-ray report was delivered" } });
  fireEvent.click(within(form).getByRole("button", { name: "Purge the organization" }));
  expect(await screen.findByText("The name does not match the organization's name in Control.")).toBeInTheDocument();
  fireEvent.change(within(form).getByLabelText("Type the organization's name again"), { target: { value: "al noor hospital" } });
  fireEvent.change(within(form).getByLabelText("Why"), { target: { value: "short" } });
  fireEvent.click(within(form).getByRole("button", { name: "Purge the organization" }));
  expect(await screen.findByText("Write a reason of at least 8 characters.")).toBeInTheDocument();
  fireEvent.change(within(form).getByLabelText("Why"), { target: { value: "The X-ray report was delivered" } });
  fireEvent.click(within(form).getByRole("button", { name: "Purge the organization" }));
  expect(screen.getByText(/Purge Al Noor Hospital from demo\? Its data is deleted there/)).toBeInTheDocument();
  expect(posts(fetcher)).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await waitFor(() => expect(posts(fetcher)).toEqual([["/v1/control/server/purges", { deployment: "demo", tenant_id: "hospital-a",
    organization_name: "al noor hospital", reason: "The X-ray report was delivered" }]]));
});

it("shows each receipt as counts and what backups still hold, never a row", async () => {
  receiptRows = [{ id: "r1", deployment: "insights", tenant_id: "hospital-a", organization_id: "o1", organization_name: "Al Noor Hospital",
    reason: "The X-ray report was delivered", status: "done", tables: { claims: 3, tenants: 1 }, rows: 4,
    files: { found: 2, removed: 2, failed: 0 }, backups: [{ name: "b1.bin", made: "2026-11-10", ages_out: "2026-11-24" }],
    host_backups: [{ name: "rcm-1.db", time: 1789000000 }], requested_by: "ad", requested_at: "2026-11-11T10:00:00Z",
    completed_at: "2026-11-11T10:01:00Z" }];
  control();
  await open();
  const row = screen.getByTestId("receipt-hospital-a");
  expect(row).toHaveTextContent("Purged");
  expect(row).toHaveTextContent("4 rows in 2 tables, 2 files (0 not removed)");
  expect(row).toHaveTextContent("claims: 3");
  expect(row).toHaveTextContent("1 encrypted backups and 1 server copies; the last ages out 24 Nov 2026");
  receiptRows = [];
});

it("offers the purge in Arabic too", async () => {
  control(status(), [done], "ar");
  await open("الخادم الرئيسي");
  expect(screen.getByRole("button", { name: "حذف بيانات الجهة" })).toBeInTheDocument();
  expect(screen.getByLabelText("اكتب اسم الجهة مرة أخرى")).toBeInTheDocument();
});
