// After `npm run build` (app + site), `build:recovery` and `build:insights`; `check:bundles -- site` checks only the
// site (the Pages workflow). The marketing site calls no API: its bundle holds no "/v1/" string at all
// (src/site/site.config.ts), and it ships its Cloudflare headers and redirects: the CSP frames the scheduler and every
// link under /app leads to the demo host, nowhere else. Each single-service bundle carries no page of the other
// service (src/shared/target.ts). Component names do not survive minification, so each page is found by a test id
// string its component renders: the triage's queue list for Recovery, the intelligence figures for Insights.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const MARKERS = { recovery: '"tri-queues"', insights: '"intel-kpis"' };
const BUILDS = { recovery: { has: "recovery", lacks: "insights" }, insights: { has: "insights", lacks: "recovery" } };

function bundle(build) {
  const dir = join("dist", build, "assets");
  if (!existsSync(dir)) throw new Error(`${dir} is missing: run npm run build:${build} first`);
  return readdirSync(dir).filter((f) => f.endsWith(".js")).map((f) => readFileSync(join(dir, f), "utf8")).join("\n");
}

const DEMO_HOST = /^https:\/\/demo\.teriaqhealth\.com(\/|$)/;

/** The rules of a Cloudflare _redirects file whose source is /app or under it: { from, to }. */
function appRedirects(text) {
  return text.split("\n").map((line) => line.trim()).filter((line) => line && !line.startsWith("#"))
    .map((line) => line.split(/\s+/)).filter(([from]) => from === "/app" || from.startsWith("/app/"))
    .map(([from, to = ""]) => ({ from, to }));
}

const only = process.argv.slice(2);
const wanted = (build) => only.length === 0 || only.includes(build);
let failed = false;
for (const [build, { has, lacks }] of Object.entries(BUILDS).filter(([b]) => wanted(b))) {
  const code = bundle(build);
  // the build's own page must be found, or the marker no longer means anything
  const own = code.includes(MARKERS[has]);
  const other = code.includes(MARKERS[lacks]);
  console.log(`${build}: ${own ? "has" : "MISSING"} its ${has} page; ${other ? "CARRIES" : "no"} ${lacks} page`);
  failed ||= !own || other;
}
// the marketing site is static: not one API path, not even in a sentence
if (wanted("site")) {
  const site = bundle("site");
  const paths = [...new Set(site.match(/\/v1\/[\w/{}.-]*/g) ?? [])];
  console.log(`site: ${paths.length ? `CALLS ${paths.join(", ")}` : "no API path"}`);
  failed ||= paths.length > 0;
  // Cloudflare Pages reads these two files from the output; the CSP must allow the scheduler the page frames
  const missing = ["_headers", "_redirects"].filter((f) => !existsSync(join("dist", "site", f)));
  const headers = missing.includes("_headers") ? "" : readFileSync(join("dist", "site", "_headers"), "utf8");
  // the policy line itself: the file's comments also say "frame-src"
  const frames = (headers.match(/^\s*Content-Security-Policy:[^\n]*?frame-src ([^;\n]+)/m)?.[1] ?? "").trim().split(/\s+/);
  const scheduler = (process.env.VITE_SCHEDULER_URL ?? "").trim();
  const framed = !scheduler || frames.includes(new URL(scheduler).origin);
  console.log(`site: ${missing.length ? `MISSING ${missing.join(", ")}` : "_headers and _redirects"}; ` +
    `${framed ? "the CSP frames the scheduler" : `the CSP does NOT allow ${scheduler} in frame-src`}`);
  failed ||= missing.length > 0 || !framed;
  // /app was the demo's address (subscribers use app.teriaqhealth.com): a redirect under it goes to the demo host only
  const redirects = missing.includes("_redirects") ? [] : appRedirects(readFileSync(join("dist", "site", "_redirects"), "utf8"));
  const stray = redirects.filter((r) => !DEMO_HOST.test(r.to));
  const covered = ["/app", "/app/*"].every((from) => redirects.some((r) => r.from === from));
  console.log(`site: /app redirects ${stray.length ? `LEAD ELSEWHERE (${stray.map((r) => `${r.from} -> ${r.to}`).join(", ")})` : "lead to the demo host"}` +
    `${covered ? "" : "; /app or /app/* has NO redirect"}`);
  failed ||= stray.length > 0 || !covered;
}

if (failed) {
  console.error("check:bundles failed");
  process.exit(1);
}
