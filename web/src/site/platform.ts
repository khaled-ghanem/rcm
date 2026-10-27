import { APP_URL } from "../shared/links";

/**
 * The platform (the subscribers' services) runs on another server that may be stopped, while the site stays up. The
 * site's sign-in links go through /signin, which asks here first, so a visitor never lands on a browser error page.
 */

/** True when the platform's server answers (any answer: a cross-site check cannot read it, only that it came). */
export async function platformUp(timeoutMs = 5000): Promise<boolean> {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), timeoutMs);
  try {
    await fetch(`${APP_URL}/favicon.svg?up=${Date.now()}`, { mode: "no-cors", cache: "no-store", signal: stop.signal });
    return true;
  } catch {
    return false; // no answer: the server is stopped, unreachable, or too slow
  } finally {
    clearTimeout(timer);
  }
}

/** Leave the site for the platform. `replace`, so the browser's Back returns to the page before /signin, not into it. */
export function openPlatform(url: string): void {
  window.location.replace(url);
}
