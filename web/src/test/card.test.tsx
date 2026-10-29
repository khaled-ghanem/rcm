import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, vi } from "vitest";
import { forgetSiteSettings } from "../shared/hooks";
import { LanguageProvider } from "../shared/i18n";
import { goTo } from "../site/navigate";
import { BookPage } from "../site/pages/BookPage";
import { BookReturnPage } from "../site/pages/BookReturnPage";

vi.mock("../site/navigate", () => ({ goTo: vi.fn() }));
afterEach(() => { vi.unstubAllGlobals(); vi.mocked(goTo).mockReset(); forgetSiteSettings(); window.sessionStorage.clear(); });

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const ID = "c".repeat(32);
const SLOT = "2026-11-02T08:00:00Z";
const BOOKING = { id: ID, status: "held", start: SLOT, end: "2026-11-02T08:45:00Z", hold_until: null, order_id: null,
  meet_url: null, fee: 2500, currency: "EGP", provider: "paymob", checkout_url: "https://eg.checkout.paymob.com/?x=1", problem: null };
const SITE = { linkedin_url: null, contact_email: "ceo@teriaq.example", support_email: null, booking_fee_usd: 50,
  booking: { open: true, currency: "USD", slot_minutes: 45, paypal_client_id: null, card: { currency: "EGP", amount: 2500 } } };

function server(answers: Record<string, () => Response>) {
  const calls: { path: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const path = url.replace(/^https?:\/\/[^/]+/, "");
    calls.push({ path, body: init?.body ? JSON.parse(String(init.body)) : null });
    for (const [prefix, answer] of Object.entries(answers)) if (path === prefix) return answer();
    if (path === "/v1/site") return json(SITE);
    if (path === "/v1/booking/slots") return json({ slots: [SLOT], slot_minutes: 45 });
    return json({ error: { code: "not_found", message: "no" } }, 404);
  }));
  return calls;
}

function mount(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <LanguageProvider>
        <Routes><Route path="/book" element={<BookPage />} /><Route path="/book/return/:id" element={<BookReturnPage />} /></Routes>
      </LanguageProvider>
    </MemoryRouter>,
  );
}

describe("paying by card (Paymob)", () => {
  it("keeps the time, then sends the visitor to Paymob's page; Confirm is not part of it", async () => {
    const calls = server({ "/v1/booking": () => json(BOOKING, 201) });
    mount("/book");
    await userEvent.click(await screen.findByRole("button", { pressed: false, name: /AM|PM/ }, { timeout: 4000 }));
    await userEvent.type(screen.getByLabelText(/Full name/), "Dr Sara");
    await userEvent.type(screen.getByLabelText(/Work e-mail/), "sara@hospital.example");
    await userEvent.type(screen.getByLabelText(/Hospital or organization/), "Al Noor Hospital");
    expect(screen.queryByRole("button", { name: "Confirm booking" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Pay by card.*2,500 EGP/ }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://eg.checkout.paymob.com/?x=1"));
    expect(calls.find((c) => c.path === "/v1/booking")!.body).toMatchObject({ provider: "paymob", start: SLOT });
    expect(JSON.parse(window.sessionStorage.getItem("teriaq.booking")!)).toEqual({ id: ID, email: "sara@hospital.example" });
  });

  it("back from Paymob: the server checks the signed result and the meeting shows", async () => {
    window.sessionStorage.setItem("teriaq.booking", JSON.stringify({ id: ID, email: "sara@hospital.example" }));
    const calls = server({
      [`/v1/booking/${ID}/paymob-return`]: () => json({ ...BOOKING, status: "confirmed", checkout_url: null, meet_url: "https://meet.google.com/x" }),
    });
    mount(`/book/return/${ID}?id=5&success=true&order=771&hmac=abc`);
    expect(screen.getByText("Confirming your payment…")).toBeInTheDocument();
    expect(await screen.findByText("Your meeting is booked")).toBeInTheDocument();
    expect(screen.getByText(/on its way to .*sara@hospital.example/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open the video link/ })).toHaveAttribute("href", "https://meet.google.com/x");
    expect(calls.find((c) => c.path.endsWith("/paymob-return"))!.body).toEqual({ params: { id: "5", success: "true", order: "771", hmac: "abc" } });
  });

  it("a card that did not pay says so and leads back to choose a time", async () => {
    server({ [`/v1/booking/${ID}/paymob-return`]: () => json(BOOKING) });
    mount(`/book/return/${ID}?id=5&success=false&order=771&hmac=abc`);
    expect(await screen.findByRole("heading", { level: 1, name: "The payment did not go through" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Choose a time again/ })).toHaveAttribute("href", "/book");
  });
});
