import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, vi } from "vitest";
import { forgetSiteSettings } from "../shared/hooks";
import { LanguageProvider } from "../shared/i18n";
import { SignInPage, signInTarget } from "../site/pages/SignInPage";
import { openPlatform, platformUp } from "../site/platform";

vi.mock("../site/platform", () => ({ platformUp: vi.fn(), openPlatform: vi.fn() }));
afterEach(() => { vi.mocked(platformUp).mockReset(); vi.mocked(openPlatform).mockReset(); vi.unstubAllGlobals(); forgetSiteSettings(); });

function mount(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <LanguageProvider><Routes><Route path="/signin" element={<SignInPage />} /></Routes></LanguageProvider>
    </MemoryRouter>,
  );
}

describe("SignInPage", () => {
  it("goes on to the platform's sign-in when its server answers, keeping the page asked for", async () => {
    vi.mocked(platformUp).mockResolvedValue(true);
    mount("/signin?next=%2Fclaims");
    expect(screen.getByText("Opening the platform…")).toBeInTheDocument();
    await waitFor(() => expect(openPlatform).toHaveBeenCalledWith("/login?next=%2Fclaims"));
  });

  it("says the platform is for subscribers and how to try Teriaq when its server does not answer", async () => {
    vi.mocked(platformUp).mockResolvedValue(false);
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ support_email: "support@teriaq.example" }))));
    mount("/signin");
    expect(await screen.findByRole("heading", { level: 1, name: "The platform is for subscribers" })).toBeInTheDocument();
    expect(screen.getByText("To try Teriaq, book a demo first.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Book the free diagnosis session/ })).toHaveAttribute("href", "/book");
    expect(screen.getByRole("link", { name: /I have a demo key/ })).toHaveAttribute("href", "/login?key=1");
    const contact = await screen.findByRole("link", { name: "Contact your administrator" });
    expect(contact.getAttribute("href")).toBe("mailto:support@teriaq.example?subject=Teriaq%20platform%20access");
    expect(openPlatform).not.toHaveBeenCalled();
    vi.mocked(platformUp).mockResolvedValue(true);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(openPlatform).toHaveBeenCalledWith("/login"));
  });

  it("opens the admin door when asked, and never sends anyone to another site", () => {
    expect(signInTarget(new URLSearchParams("to=admin"))).toBe("/admin/login");
    expect(signInTarget(new URLSearchParams("next=//evil.example"))).toBe("/login");
    expect(signInTarget(new URLSearchParams("next=https://evil.example"))).toBe("/login");
  });
});
