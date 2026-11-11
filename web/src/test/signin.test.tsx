import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";
import { LanguageProvider } from "../shared/i18n";
import { SignInPage, signInHref } from "../site/pages/SignInPage";

afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

function mount(path: string) {
  return render(<MemoryRouter initialEntries={[path]}><LanguageProvider><SignInPage /></LanguageProvider></MemoryRouter>);
}

describe("SignInPage", () => {
  it("leads to each web service's own host, the one asked for first, and fetches nothing", () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    mount("/signin?next=%2Finsights");
    const rows = screen.getAllByRole("listitem").filter((li) => li.dataset.testid?.startsWith("signin-"));
    expect(rows.map((li) => li.dataset.testid)).toEqual(["signin-insights", "signin-recovery"]);
    expect(within(rows[0]).getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href", "https://insights.teriaqhealth.com/login?next=%2Finsights");
    expect(within(rows[1]).getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "https://recovery.teriaqhealth.com/login");
    expect(within(rows[1]).getByRole("link", { name: "Admin sign-in" })).toHaveAttribute(
      "href", "https://recovery.teriaqhealth.com/admin/login");
    expect(screen.getByText(/are APIs/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Get a free Denial X-ray/ })).toHaveAttribute("href", "/book");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("takes the hosts and the support address from the build", () => {
    vi.stubEnv("VITE_RECOVERY_URL", "https://recovery.example.test/");
    vi.stubEnv("VITE_SUPPORT_EMAIL", "help@teriaq.example");
    mount("/signin");
    expect(within(screen.getByTestId("signin-recovery")).getByRole("link", { name: "Sign in" }))
      .toHaveAttribute("href", "https://recovery.example.test/login");
    expect(screen.getByRole("link", { name: "Contact your administrator" }).getAttribute("href")).toMatch(/^mailto:help@teriaq\.example\?subject=/);
  });

  it("opens the admin door when asked, and never sends anyone to another site or another service's page", () => {
    const host = "https://recovery.teriaqhealth.com";
    expect(signInHref(host, "recovery", new URLSearchParams("to=admin"))).toBe(`${host}/admin/login`);
    expect(signInHref(host, "recovery", new URLSearchParams("next=/recovery/report"))).toBe(`${host}/login?next=%2Frecovery%2Freport`);
    expect(signInHref(host, "recovery", new URLSearchParams("next=//evil.example"))).toBe(`${host}/login`);
    expect(signInHref(host, "recovery", new URLSearchParams("next=https://evil.example"))).toBe(`${host}/login`);
    expect(signInHref(host, "recovery", new URLSearchParams("next=/insights"))).toBe(`${host}/login`);
  });
});
