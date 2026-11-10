/**
 * The branch the workspace is showing (docs/ARCHITECTURE.md, "Tenants and branches"): lists, Insights and uploads follow it. Kept here, with
 * no imports, so every API module can read it; the app sets it (app/components/Branch.tsx). null = all the branches
 * the person sees.
 */
let current: number | null = null;

export function setCurrentBranch(id: number | null): void {
  current = id;
}

export function currentBranch(): number | null {
  return current;
}

/** The address with the branch added (`site` for lists and Insights, `site_id` for an upload). */
export function withBranch(path: string, key: "site" | "site_id" = "site"): string {
  if (current == null) return path;
  return `${path}${path.includes("?") ? "&" : "?"}${key}=${current}`;
}
