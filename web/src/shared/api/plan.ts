/**
 * What a customer bought and how it is priced (docs/ARCHITECTURE.md): the owner's price book and quotes, the
 * organization's kind, and the customer admin's view of their subscription (which branches each service covers,
 * the four-eyes rule).
 */
import { json, type OrgKind, type ServiceId, type SubscriptionState } from "./client";

export interface PriceBook {
  currency: string;
  /** Per service, per branch, per month: the "from" price (null = not set yet). */
  prices: Partial<Record<ServiceId, number | null>>;
  /** [services at least, % off] */
  bundle: [number, number][];
  /** [from this branch on, % off that branch] */
  branches: [number, number][];
  annual: number;
  /** Extra % off for a selection that is exactly one of the two offers (absent in a book saved before offers). */
  offers?: Partial<Record<OfferId, number>>;
}
export type OfferId = "recover" | "prevent";
export interface QuoteLine { service: ServiceId; branches: number; price_from: number; list_monthly: number; branches_saving: number; net_monthly: number }
export interface Quote {
  currency: string;
  billing: "monthly" | "annual";
  lines: QuoteLine[];
  bundle_pct: number;
  /** The offer the selection is exactly, with its extra discount. */
  offer?: OfferId | null;
  offer_pct?: number;
  annual_pct: number;
  list_monthly: number;
  net_monthly: number;
  saving_monthly: number;
  due_per_period: number;
}
export interface MyService extends SubscriptionState {
  sites_limit: number | null;
  site_ids: number[] | null;
  /** The branches it covers now (null = all of them). */
  covered: number[] | null;
  people: number;
  monthly_price: number | null;
  billing: "monthly" | "annual" | null;
}
export interface MySubscription {
  services: MyService[];
  sites: { id: number; name: string; active: boolean }[];
  recovery: { four_eyes: boolean; small_sar: number; output: "portal" | "fhir"; attachment_mb: number; mn_floor: number;
    reviewer?: "shadow" | "supervised" };
  kind: OrgKind;
}

const put = (body: unknown): RequestInit => ({ method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const getPriceBook = (token: string) => json<PriceBook>("/v1/owner/pricing", undefined, token);
export const savePriceBook = (token: string, book: PriceBook) => json<PriceBook>("/v1/owner/pricing", put(book), token);
export const getQuote = (token: string, selection: Partial<Record<ServiceId, number>>, billing: "monthly" | "annual") =>
  json<Quote>("/v1/owner/pricing/quote", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ selection, billing }) }, token);
export const changeOrganization = (token: string, tenant: string, body: { name?: string; kind?: OrgKind }) =>
  json<{ id: string; name: string; kind: OrgKind }>(`/v1/owner/tenants/${encodeURIComponent(tenant)}`, put(body), token);

export const getMySubscription = (token: string) => json<MySubscription>("/v1/admin/subscription", undefined, token);
export const chooseSites = (token: string, service: ServiceId, siteIds: number[]) =>
  json<MySubscription>(`/v1/admin/subscription/${service}/sites`, put({ site_ids: siteIds }), token);
export const setFourEyes = (token: string, fourEyes: boolean) =>
  json<{ four_eyes: boolean }>("/v1/admin/settings/recovery", put({ four_eyes: fourEyes }), token);
/** Denial Recovery's settings: the small-line threshold, the output (portal: copy and one PDF; fhir: the NPHIES
 * messages for an integration team) and the largest attachment the payer's portal takes. Only the fields sent change. */
export const setRecoverySettings = (token: string, body: { small_sar?: number; output?: "portal" | "fhir"; attachment_mb?: number; mn_floor?: number;
  reviewer?: "shadow" | "supervised" }) =>
  json<MySubscription["recovery"]>("/v1/admin/settings/recovery", put(body), token);
