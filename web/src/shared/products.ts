import type { IconName } from "./components/Icon";
import type { MsgKey } from "./i18n";

/**
 * Teriaq's services. Each one stands alone (a tenant may have any of them: `/v1/me` products) and has its own home,
 * views and main action. Denial Recovery comes first: it is the one that brings money back.
 */
export type Product = "recovery" | "prior_auth" | "claims" | "documentation" | "insights";
export const PRODUCT_ORDER: readonly Product[] = ["recovery", "prior_auth", "claims", "documentation", "insights"];

/**
 * What the site sells (docs/service_review.md): two offers, each made of services. "Recover" brings back what was
 * denied and shows where it is lost; "prevent" stops the next denial before the request is sent. The services stay
 * separate in the platform; the offers are how a visitor meets them.
 */
export type Offer = "recover" | "prevent";
export const OFFERS: Record<Offer, readonly Product[]> = {
  recover: ["recovery", "insights"],
  prevent: ["prior_auth", "claims", "documentation"],
};
export const offerOf = (id: Product): Offer => (OFFERS.recover.includes(id) ? "recover" : "prevent");

export interface ServiceView {
  to: string;
  label: MsgKey;
  /** Active only on exactly this path. */
  end?: boolean;
}

export interface Service {
  id: Product;
  home: string;
  /** The public page that introduces the service to someone who does not know it yet. */
  intro: string;
  icon: IconName;
  /** The service's main action (also the first thing its empty state offers). */
  action: { to: string; label: MsgKey; icon: IconName };
  views: ServiceView[];
}

export const SERVICES: Record<Product, Service> = {
  recovery: {
    id: "recovery",
    home: "/recovery",
    intro: "/services/recovery",
    icon: "recover",
    action: { to: "/recovery#intake", label: "svc.recovery.action", icon: "upload" },
    views: [
      { to: "/recovery", label: "svc.recovery.view.triage", end: true },
      { to: "/recovery/queue", label: "svc.recovery.view.queue" },
      { to: "/recovery/cases", label: "svc.recovery.view.cases" },
      { to: "/recovery/cards", label: "svc.recovery.view.cards" },
      { to: "/recovery/style", label: "svc.recovery.view.style" },
      { to: "/recovery/report", label: "svc.recovery.view.report" },
    ],
  },
  prior_auth: {
    id: "prior_auth",
    home: "/prior-auth",
    intro: "/services/prior-auth",
    icon: "review",
    action: { to: "/prior-auth#intake", label: "svc.prior_auth.action", icon: "upload" },
    views: [
      { to: "/prior-auth", label: "svc.prior_auth.view.overview", end: true },
      { to: "/prior-auth/worklist", label: "svc.prior_auth.view.worklist" },
      { to: "/prior-auth/live", label: "svc.prior_auth.view.live" },
    ],
  },
  claims: {
    id: "claims",
    home: "/claims",
    intro: "/services/claims",
    icon: "scan",
    action: { to: "/claims", label: "svc.claims.action", icon: "scan" },
    views: [],
  },
  documentation: {
    id: "documentation",
    home: "/documentation",
    intro: "/services/documentation",
    icon: "mic",
    action: { to: "/documentation", label: "svc.documentation.action", icon: "mic" },
    views: [
      { to: "/documentation", label: "svc.documentation.view.dictation", end: true },
      { to: "/documentation/codes", label: "svc.documentation.view.codes" },
    ],
  },
  insights: {
    id: "insights",
    home: "/insights",
    intro: "/services/insights",
    icon: "chart",
    action: { to: "/insights#upload", label: "svc.insights.action", icon: "upload" },
    views: [],
  },
};

/** The service a path belongs to; null for the shared pages (home, upload, admin, sign-in). */
export function productOf(pathname: string): Product | null {
  if (pathname.startsWith("/recovery")) return "recovery";
  if (pathname.startsWith("/prior-auth") || pathname.startsWith("/batches")) return "prior_auth";
  if (pathname.startsWith("/claims")) return "claims";
  if (pathname.startsWith("/documentation")) return "documentation";
  if (pathname.startsWith("/insights")) return "insights";
  return null;
}

/** The service an introduction page's slug names (`/services/<slug>`), or null. */
export function productOfSlug(slug: string): Product | null {
  return PRODUCT_ORDER.find((p) => SERVICES[p].intro === `/services/${slug}`) ?? null;
}

/** Where a service link leads: the service itself for a signed-in person, its introduction for a visitor. */
export const serviceLink = (id: Product, signedIn: boolean) => (signedIn ? SERVICES[id].home : SERVICES[id].intro);

/** The tenant's services in display order; an older server that does not list them means all of them. "claims"
 * included recovery before it became a service of its own. */
export function productsOf(listed: readonly string[] | undefined): Product[] {
  if (!listed) return [...PRODUCT_ORDER];
  const have = new Set(listed);
  if (have.has("claims")) have.add("recovery");
  return PRODUCT_ORDER.filter((p) => have.has(p));
}
