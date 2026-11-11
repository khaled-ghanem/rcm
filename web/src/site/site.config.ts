/**
 * The marketing site's public settings, fixed when it is built: the site calls no API (docs/ARCHITECTURE.md, "Web
 * app"), so nothing here comes from a server. Each value is a VITE_ variable, set from the repository's variables in
 * .github/workflows/pages.yml; empty means "not shown". Only public values belong here: they end up in the page.
 * Read on each call (not once), so a test can set a variable and render again.
 */

const env = () => import.meta.env as Record<string, string | undefined>;
const text = (name: string): string | null => (env()[name] ?? "").trim() || null;
/** An https address only (the scheduler, the service hosts); anything else counts as unset. */
const https = (name: string): string | null => {
  const value = text(name);
  return value && /^https:\/\/[^\s"'<>]+$/.test(value) ? value.replace(/\/+$/, "") : null;
};

/** The service hosts the site's sign-in leads to (MASTER_PLAN.md, "Target architecture"). */
export const SERVICE_HOSTS = { recovery: "https://recovery.teriaqhealth.com", insights: "https://insights.teriaqhealth.com" };

export interface SiteConfig {
  /** The owner's address: the booking page's fallback, the privacy policy and the terms. */
  contactEmail: string | null;
  /** Where subscribers who cannot sign in write; the contact address when unset. */
  supportEmail: string | null;
  /** WhatsApp as wa.me takes it (digits only). */
  whatsapp: string | null;
  linkedinUrl: string | null;
  /** The free booking page (Google Calendar appointment schedule), shown in a frame on /book. */
  schedulerUrl: string | null;
  /** Cloudflare Web Analytics' site token (public: the beacon carries it); null = no beacon. */
  analyticsToken: string | null;
  /** The length of the introductory meeting, in minutes, as the booking page offers it. */
  meetingMinutes: number;
  /** Where each web service signs people in. */
  hosts: { recovery: string; insights: string };
}

export function siteConfig(): SiteConfig {
  const contactEmail = text("VITE_CONTACT_EMAIL");
  const minutes = Number(text("VITE_MEETING_MINUTES") ?? 30);
  return {
    contactEmail,
    supportEmail: text("VITE_SUPPORT_EMAIL") ?? contactEmail,
    whatsapp: (text("VITE_WHATSAPP") ?? "").replace(/\D/g, "") || null,
    linkedinUrl: https("VITE_LINKEDIN_URL"),
    schedulerUrl: https("VITE_SCHEDULER_URL"),
    analyticsToken: text("VITE_CF_ANALYTICS_TOKEN"),
    meetingMinutes: Number.isInteger(minutes) && minutes > 0 ? minutes : 30,
    hosts: {
      recovery: https("VITE_RECOVERY_URL") ?? SERVICE_HOSTS.recovery,
      insights: https("VITE_INSIGHTS_URL") ?? SERVICE_HOSTS.insights,
    },
  };
}
