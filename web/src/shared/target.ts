/**
 * Which platform build this is (docs/ARCHITECTURE.md, "Web app"). VITE_TARGET is replaced at build time, so a
 * single-service build ("recovery" or "insights", each on its own domain) carries only its own service's pages; the
 * "app" build is the demo (suite) with every service. Nothing else reads the target: the API stays same-origin.
 */
import type { Product } from "./products";

export type ServiceBuild = Extract<Product, "recovery" | "insights">;

const TARGET: string | undefined = import.meta.env.VITE_TARGET;

/** The one service of a single-service build; null in the suite. */
export const SERVICE: ServiceBuild | null = TARGET === "recovery" ? "recovery" : TARGET === "insights" ? "insights" : null;
