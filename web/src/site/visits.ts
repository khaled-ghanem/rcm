import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { apiUrl } from "../shared/api/client";

/**
 * What one page view tells the site's counter: the page, and where the visitor came from (the campaign's utm_source,
 * else the referring site's host; nothing when they came from the site itself or typed the address).
 */
export function visitOf(pathname: string, search: string, referrer: string, host: string): { path: string; source: string | null } {
  let source = new URLSearchParams(search).get("utm_source") ?? "";
  if (!source && referrer) {
    try {
      const from = new URL(referrer).hostname;
      if (from !== host) source = from;
    } catch {
      // not an address: no source
    }
  }
  return { path: pathname, source: source || null };
}

/**
 * One page view for the site's own counter (rcm.booking.visits), as daily totals: no cookie, no identifier, nothing
 * about the person. Skipped when the browser asks not to be tracked or cannot send a beacon.
 */
export function useVisitBeacon(): void {
  const { pathname } = useLocation();
  useEffect(() => {
    if (typeof navigator === "undefined" || typeof navigator.sendBeacon !== "function" || navigator.doNotTrack === "1") return;
    const visit = visitOf(pathname, window.location.search, document.referrer, window.location.hostname);
    navigator.sendBeacon(apiUrl("/v1/site/visit"), new Blob([JSON.stringify(visit)], { type: "application/json" }));
  }, [pathname]);
}
