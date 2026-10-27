/**
 * The site and the platform are two separate builds, usually on two addresses (teriaq.<domain> and app.<domain>).
 * Each links to the other through these; empty means the same address (one server, or development with a proxy).
 */
const env = import.meta.env as Record<string, string | undefined>;
const trim = (url: string | undefined) => (url ?? "").replace(/\/+$/, "");

/** Where the platform lives, for the site's links in (sign in, a service). */
export const APP_URL = trim(env.VITE_APP_URL);
/** Where the marketing site lives, for the platform's links out (book a demo, the home page). */
export const SITE_URL = trim(env.VITE_SITE_URL);

/** Where the demo lives (its own server: demo keys work only there); empty = the platform's address. */
export const DEMO_URL = trim(env.VITE_DEMO_URL);

export const appHref = (path: string) => `${APP_URL}${path}`;
export const siteHref = (path: string) => `${SITE_URL}${path}`;
/** The demo's sign-in with the demo-key field already open (for "I have a demo key"). */
export const demoKeyHref = () => (DEMO_URL ? `${DEMO_URL}/login?key=1` : appHref("/login?key=1"));
