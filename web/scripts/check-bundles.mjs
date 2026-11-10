// After `npm run build:recovery` and `npm run build:insights`: each single-service bundle carries no page of the other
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

let failed = false;
for (const [build, { has, lacks }] of Object.entries(BUILDS)) {
  const code = bundle(build);
  // the build's own page must be found, or the marker no longer means anything
  const own = code.includes(MARKERS[has]);
  const other = code.includes(MARKERS[lacks]);
  console.log(`${build}: ${own ? "has" : "MISSING"} its ${has} page; ${other ? "CARRIES" : "no"} ${lacks} page`);
  failed ||= !own || other;
}
if (failed) {
  console.error("check:bundles failed");
  process.exit(1);
}
